import asyncio
import json
import re
import time
import uuid
from pathlib import Path

from app.agents.profiles import AGENT_PROFILES, MODEL_AGENT_IDS
from app.agents.registry import ExecutionRegistry, execution_registry
from app.api.ws import ws_manager
from app.context.retriever import build_shared_context_bundle
from app.context.snapshot import capture_project_snapshot
from app.cost.tracker import check_daily_budget, record_usage
from app.db.database import get_db, utc_now_iso
from app.providers.base import ChatMessage, ProviderNormalizedError
from app.providers.manager import ProviderManager, provider_manager
from app.safety.permissions import PermissionLevel
from app.safety.worktree_manager import (
    GitWorktreeManager,
    ProposedFileChange,
    detect_cross_agent_file_conflicts,
    extract_proposed_files,
    worktree_manager,
)


_UI_KEYWORDS = frozenset({
    "ui", "ux", "css", "tailwind", "react", "component", "components", "figma",
    "responsive", "animation", "animations", "layout", "navbar", "frontend", "styling",
})
_ARCH_KEYWORDS = frozenset({
    "architecture", "refactor", "schema", "database", "security", "api", "backend",
    "structure", "modules", "boundaries", "maintainability",
})
_QA_KEYWORDS = frozenset({
    "bug", "bugs", "test", "tests", "pytest", "race", "crash", "performance",
    "benchmark", "qa", "regression", "flaky",
})
_WORD_RE = re.compile(r"[a-z0-9]+")


def classify_task(title: str, description: str) -> str:
    words = set(_WORD_RE.findall(f"{title} {description}".lower()))
    has_ui = bool(words & _UI_KEYWORDS)
    has_arch = bool(words & _ARCH_KEYWORDS)
    has_qa = bool(words & _QA_KEYWORDS)

    matched_domains = sum([has_ui, has_arch, has_qa])
    if matched_domains >= 2:
        return "fullstack"
    if has_ui:
        return "frontend_ui"
    if has_qa:
        return "qa_bugfix"
    if has_arch:
        return "architecture"
    return "general"


def recommend_agents_for_classification(
    classification: str, mode: str, ready_agents: list[str]
) -> list[str]:
    """Intelligent cost-aware agent selection: avoids invoking all models for narrow single-domain tasks."""
    if not ready_agents:
        return []

    if mode in ("peer_review", "managed"):
        # Multi-agent modes prefer at least 2 distinct perspectives when available
        preferred_order = {
            "frontend_ui": ["gemini", "claude", "openai"],
            "qa_bugfix": ["openai", "claude", "gemini"],
            "architecture": ["claude", "openai", "gemini"],
            "fullstack": ["claude", "gemini", "openai"],
            "general": ["claude", "openai", "gemini"],
        }.get(classification, ["claude", "gemini", "openai"])
        chosen = [a for a in preferred_order if a in ready_agents]
        return chosen if classification == "fullstack" else chosen[:2]

    # Mode A (Independent): single specialist for narrow tasks, multi-agent for fullstack
    domain_map = {
        "architecture": ["claude"],
        "frontend_ui": ["gemini"],
        "qa_bugfix": ["openai"],
        "fullstack": ["claude", "gemini", "openai"],
        "general": ["claude"],
    }
    wanted = [a for a in domain_map.get(classification, ["claude"]) if a in ready_agents]
    return wanted if wanted else [ready_agents[0]]


class MultiAgentOrchestrator:
    def __init__(
        self,
        prov_mgr: ProviderManager | None = None,
        exec_reg: ExecutionRegistry | None = None,
        wt_mgr: GitWorktreeManager | None = None,
    ) -> None:
        self._providers = prov_mgr or provider_manager
        self._registry = exec_reg or execution_registry
        self._worktrees = wt_mgr or worktree_manager

    async def get_ready_agent_ids(self, use_mock_override: bool | None = None, db_path: Path | None = None) -> list[str]:
        states = await self._providers.list_provider_states(db_path)
        prov_ready = {
            str(s["provider"]): (True if use_mock_override else bool(s["ready"]))
            for s in states
            if bool(s["enabled"])
        }
        return [
            agent_id
            for agent_id in MODEL_AGENT_IDS
            if prov_ready.get(AGENT_PROFILES[agent_id].provider, False)
        ]

    async def _run_single_agent_turn(
        self,
        *,
        task_id: str | None,
        agent_id: str,
        phase: str,
        turn_index: int,
        snapshot_id: str | None,
        messages: list[ChatMessage],
        use_mock: bool,
        abort_event: asyncio.Event | None,
        db_path: Path | None = None,
    ) -> dict[str, object]:
        profile = AGENT_PROFILES[agent_id]
        await check_daily_budget(is_mock=use_mock, db_path=db_path)

        model = await self._providers.get_selected_model(profile.provider, db_path)
        adapter = self._providers.get_adapter(profile.provider, use_mock=use_mock)

        await ws_manager.broadcast(
            "agent_status",
            {
                "task_id": task_id,
                "agent_id": agent_id,
                "phase": phase,
                "status": "streaming",
                "model": model,
                "is_mock": use_mock,
            },
        )

        start = time.perf_counter()
        chunks: list[str] = []
        in_tok = 0
        out_tok = 0

        try:
            async for chunk in adapter.stream_message(
                messages=messages,
                system_prompt=profile.system_prompt,
                model=model,
                abort_event=abort_event,
            ):
                if chunk.delta:
                    chunks.append(chunk.delta)
                    await ws_manager.broadcast(
                        "agent_stream_delta",
                        {
                            "task_id": task_id,
                            "agent_id": agent_id,
                            "phase": phase,
                            "delta": chunk.delta,
                        },
                    )
                if chunk.done:
                    in_tok = chunk.input_tokens
                    out_tok = chunk.output_tokens
        except Exception as exc:
            norm = adapter.handle_provider_error(exc)
            # Self-heal retired/404 model IDs automatically on first turn
            if not use_mock and norm.category == "not_found" and not chunks:
                fallback_model = await self._providers.pick_next_fallback_model(
                    profile.provider, model, norm.message, db_path
                )
                if fallback_model and fallback_model != model:
                    model = fallback_model
                    try:
                        async for chunk in adapter.stream_message(
                            messages=messages,
                            system_prompt=profile.system_prompt,
                            model=model,
                            abort_event=abort_event,
                        ):
                            if chunk.delta:
                                chunks.append(chunk.delta)
                                await ws_manager.broadcast(
                                    "agent_stream_delta",
                                    {
                                        "task_id": task_id,
                                        "agent_id": agent_id,
                                        "phase": phase,
                                        "delta": chunk.delta,
                                    },
                                )
                            if chunk.done:
                                in_tok = chunk.input_tokens
                                out_tok = chunk.output_tokens
                        norm = None
                    except Exception as retry_exc:
                        norm = adapter.handle_provider_error(retry_exc)

            if norm is not None:
                await record_usage(
                    provider=profile.provider,
                    model=model,
                    task_id=task_id,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    is_mock=use_mock,
                    status=norm.category,
                    db_path=db_path,
                )
                await ws_manager.broadcast(
                    "agent_status",
                    {
                        "task_id": task_id,
                        "agent_id": agent_id,
                        "phase": phase,
                        "status": "failed",
                        "error": norm.message,
                    },
                )
                raise norm from exc

        content = "".join(chunks)
        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        est_cost = await record_usage(
            provider=profile.provider,
            model=model,
            task_id=task_id,
            input_tokens=in_tok,
            output_tokens=out_tok,
            is_mock=use_mock,
            status="success",
            db_path=db_path,
        )

        msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        conn = await get_db(db_path)
        try:
            await conn.execute(
                """
                INSERT INTO agent_messages (
                    id, task_id, agent_id, snapshot_id, phase, role, content,
                    turn_index, input_tokens, output_tokens, estimated_cost_usd, duration_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    task_id,
                    agent_id,
                    snapshot_id,
                    phase,
                    content,
                    turn_index,
                    in_tok,
                    out_tok,
                    est_cost,
                    duration_ms,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await ws_manager.broadcast(
            "agent_status",
            {
                "task_id": task_id,
                "agent_id": agent_id,
                "phase": phase,
                "status": "completed",
                "message_id": msg_id,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "estimated_cost_usd": est_cost,
                "duration_ms": duration_ms,
            },
        )

        return {
            "message_id": msg_id,
            "agent_id": agent_id,
            "phase": phase,
            "content": content,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "estimated_cost_usd": est_cost,
            "duration_ms": duration_ms,
        }

    async def send_direct_agent_chat(
        self,
        agent_id: str,
        user_prompt: str,
        project_id: str = "proj_default",
        db_path: Path | None = None,
    ) -> dict[str, object]:
        """Independent 1-on-1 conversation in the Agent Workspace panel."""
        if agent_id not in MODEL_AGENT_IDS:
            raise ValueError(f"Unsupported chat agent: {agent_id}")

        use_mock = await self._providers.is_mock_mode_enabled(db_path)
        conn = await get_db(db_path)
        try:
            # Persist user message in this agent's isolated direct chat history
            await conn.execute(
                """
                INSERT INTO agent_messages (
                    id, task_id, agent_id, snapshot_id, phase, role, content, turn_index, created_at
                ) VALUES (?, NULL, ?, NULL, 'direct_chat', 'user', ?, 0, ?)
                """,
                (f"msg_{uuid.uuid4().hex[:12]}", agent_id, user_prompt, utc_now_iso()),
            )
            await conn.commit()

            cur = await conn.execute(
                """
                SELECT role, content FROM agent_messages
                WHERE task_id IS NULL AND agent_id = ?
                ORDER BY created_at ASC LIMIT 16
                """,
                (agent_id,),
            )
            history = [ChatMessage(role=r["role"], content=r["content"]) for r in await cur.fetchall()]

            cur_proj = await conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
            proj_row = await cur_proj.fetchone()
        finally:
            await conn.close()

        if proj_row and int(proj_row["permission_level"]) >= PermissionLevel.READ:
            root = Path(proj_row["root_path"])
            if root.is_dir():
                snap = await capture_project_snapshot(project_id, root, db_path=db_path)
                ctx_bundle = build_shared_context_bundle(
                    root_path=root,
                    task_query=user_prompt,
                    snapshot_id=snap.id,
                    merkle_root=snap.merkle_root_sha256,
                )
                history[-1] = ChatMessage(
                    role="user",
                    content=f"{ctx_bundle}\n\nUSER MESSAGE:\n{user_prompt}",
                )

        return await self._run_single_agent_turn(
            task_id=None,
            agent_id=agent_id,
            phase="direct_chat",
            turn_index=len(history),
            snapshot_id=None,
            messages=history,
            use_mock=use_mock,
            abort_event=None,
            db_path=db_path,
        )

    async def execute_task(self, task_id: str, db_path: Path | None = None) -> dict[str, object]:
        """Full orchestrated workflow supporting Modes A, B, C, snapshots, worktrees, and Kill Switch."""
        exec_ctx = await self._registry.register_task(task_id)
        current_task = asyncio.current_task()
        if current_task:
            await self._registry.attach_asyncio_task(task_id, current_task)

        try:
            conn = await get_db(db_path)
            try:
                cur = await conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
                task_row = await cur.fetchone()
                if not task_row:
                    raise ValueError(f"Task '{task_id}' not found.")

                project_id = task_row["project_id"]
                proj_row = None
                if project_id:
                    cur_proj = await conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
                    proj_row = await cur_proj.fetchone()
            finally:
                await conn.close()

            title = str(task_row["title"])
            description = str(task_row["description"])
            mode = str(task_row["mode"])  # independent | peer_review | managed
            perm_level = int(task_row["permission_level"])
            max_turns = max(1, int(task_row["max_turns"]))
            use_mock = bool(task_row["mock_mode"]) or (await self._providers.is_mock_mode_enabled(db_path))
            selected_agents: list[str] = json.loads(task_row["selected_agents_json"])

            # Capture immutable ProjectSnapshot before dispatching any agent (Refinement #5)
            snapshot_id: str | None = None
            merkle_sha: str | None = None
            project_root: Path | None = None
            context_bundle = "(Read permission disabled)"

            if proj_row:
                project_root = Path(proj_row["root_path"])
                exclusions = json.loads(proj_row["excluded_patterns"])
                if project_root.is_dir() and perm_level >= PermissionLevel.READ:
                    snap = await capture_project_snapshot(
                        project_id=project_id,
                        root_path=project_root,
                        extra_exclusions=exclusions,
                        db_path=db_path,
                    )
                    snapshot_id = snap.id
                    merkle_sha = snap.merkle_root_sha256
                    context_bundle = build_shared_context_bundle(
                        root_path=project_root,
                        task_query=f"{title}\n{description}",
                        snapshot_id=snapshot_id,
                        merkle_root=merkle_sha,
                        extra_exclusions=exclusions,
                    )

            conn = await get_db(db_path)
            try:
                await conn.execute(
                    "UPDATE tasks SET status = 'running', snapshot_id = ?, mock_mode = ?, updated_at = ? WHERE id = ?",
                    (snapshot_id, 1 if use_mock else 0, utc_now_iso(), task_id),
                )
                await conn.commit()
            finally:
                await conn.close()

            await ws_manager.broadcast(
                "task_updated",
                {
                    "task_id": task_id,
                    "status": "running",
                    "snapshot_id": snapshot_id,
                    "selected_agents": selected_agents,
                    "mode": mode,
                },
            )

            propose_directive = ""
            if perm_level >= PermissionLevel.PROPOSE:
                propose_directive = (
                    "\n\n[PROPOSE_CODE] Permission Level allows proposing code changes. "
                    "If code edits are warranted, output complete candidate files using ```file:relative/path.ext blocks. "
                    "They will be quarantined inside your isolated Git worktree pending human approval."
                )

            turns_used = 0
            primary_outputs: dict[str, str] = {}
            review_outputs: dict[str, str] = {}

            # --- MODE A: INDEPENDENT PARALLEL ANALYSIS ---
            if mode == "independent":
                prompt = (
                    f"{context_bundle}\n\n"
                    f"=== TASK ({task_id}) ===\nTitle: {title}\nDescription: {description}{propose_directive}"
                )

                async def _run_indep(ag: str) -> tuple[str, dict[str, object]]:
                    res = await self._run_single_agent_turn(
                        task_id=task_id,
                        agent_id=ag,
                        phase="analysis",
                        turn_index=1,
                        snapshot_id=snapshot_id,
                        messages=[ChatMessage(role="user", content=prompt)],
                        use_mock=use_mock,
                        abort_event=exec_ctx.abort_event,
                        db_path=db_path,
                    )
                    return ag, res

                subtasks = [asyncio.create_task(_run_indep(ag)) for ag in selected_agents[:max_turns]]
                for st in subtasks:
                    await self._registry.attach_asyncio_task(task_id, st)
                results = await asyncio.gather(*subtasks)
                turns_used += len(results)
                for ag, res in results:
                    primary_outputs[ag] = str(res["content"])

            # --- MODE B: SEQUENTIAL LEAD + PARALLEL PEER REVIEW ---
            elif mode == "peer_review":
                lead_agent = selected_agents[0]
                reviewers = selected_agents[1:] if len(selected_agents) > 1 else []
                lead_prompt = (
                    f"{context_bundle}\n\n"
                    f"=== INITIAL SOLUTION REQUEST ({task_id}) ===\nTitle: {title}\nDescription: {description}{propose_directive}"
                )
                lead_res = await self._run_single_agent_turn(
                    task_id=task_id,
                    agent_id=lead_agent,
                    phase="initial_solution",
                    turn_index=1,
                    snapshot_id=snapshot_id,
                    messages=[ChatMessage(role="user", content=lead_prompt)],
                    use_mock=use_mock,
                    abort_event=exec_ctx.abort_event,
                    db_path=db_path,
                )
                turns_used += 1
                primary_outputs[lead_agent] = str(lead_res["content"])

                if reviewers and turns_used < max_turns:
                    allowed_reviewers = reviewers[: max(0, max_turns - turns_used)]

                    async def _run_reviewer(rev_ag: str) -> tuple[str, dict[str, object]]:
                        rev_prompt = (
                            f"{context_bundle}\n\n"
                            f"=== PEER REVIEW REQUEST ({task_id}) ===\n"
                            f"Original Task: {title} — {description}\n\n"
                            f"Inspect {AGENT_PROFILES[lead_agent].display_name}'s initial proposal below. "
                            f"Challenge unverified assumptions, identify bugs/risks, and suggest concrete improvements:\n\n"
                            f"--- BEGIN {lead_agent.upper()} PROPOSAL ---\n{primary_outputs[lead_agent]}\n--- END PROPOSAL ---"
                        )
                        res = await self._run_single_agent_turn(
                            task_id=task_id,
                            agent_id=rev_ag,
                            phase="peer_review",
                            turn_index=2,
                            snapshot_id=snapshot_id,
                            messages=[ChatMessage(role="user", content=rev_prompt)],
                            use_mock=use_mock,
                            abort_event=exec_ctx.abort_event,
                            db_path=db_path,
                        )
                        return rev_ag, res

                    rev_tasks = [asyncio.create_task(_run_reviewer(r)) for r in allowed_reviewers]
                    for rt in rev_tasks:
                        await self._registry.attach_asyncio_task(task_id, rt)
                    rev_results = await asyncio.gather(*rev_tasks)
                    turns_used += len(rev_results)
                    for rev_ag, res in rev_results:
                        review_outputs[rev_ag] = str(res["content"])

            # --- MODE C: MANAGED SPECIALIZED DEVELOPMENT ---
            else:
                role_assignments = {
                    "claude": "Focus on system architecture, data/API contracts, security boundaries, and maintainability.",
                    "gemini": "Focus on frontend component hierarchy, UX states, responsive layout, and visual polish.",
                    "openai": "Focus on failure modes, race conditions, validation edge cases, and automated test coverage.",
                }

                async def _run_managed(ag: str) -> tuple[str, dict[str, object]]:
                    sub_brief = role_assignments.get(ag, "Provide specialist technical analysis.")
                    m_prompt = (
                        f"{context_bundle}\n\n"
                        f"=== MANAGED SUBTASK ASSIGNMENT ({task_id}) ===\n"
                        f"Overall Objective: {title}\nDetails: {description}\n"
                        f"Your Specialized Assignment: {sub_brief}{propose_directive}"
                    )
                    res = await self._run_single_agent_turn(
                        task_id=task_id,
                        agent_id=ag,
                        phase="managed_subtask",
                        turn_index=1,
                        snapshot_id=snapshot_id,
                        messages=[ChatMessage(role="user", content=m_prompt)],
                        use_mock=use_mock,
                        abort_event=exec_ctx.abort_event,
                        db_path=db_path,
                    )
                    return ag, res

                m_tasks = [asyncio.create_task(_run_managed(ag)) for ag in selected_agents[:max_turns]]
                for mt in m_tasks:
                    await self._registry.attach_asyncio_task(task_id, mt)
                m_results = await asyncio.gather(*m_tasks)
                turns_used += len(m_results)
                for ag, res in m_results:
                    primary_outputs[ag] = str(res["content"])

            # --- STAGE CODE PROPOSALS IN ISOLATED WORKTREES & DETECT CONFLICTS ---
            all_outputs = {**primary_outputs, **review_outputs}
            agent_proposals: dict[str, list[ProposedFileChange]] = {}
            staged_approvals: list[dict[str, object]] = []

            if perm_level >= PermissionLevel.PROPOSE and project_root and project_root.is_dir():
                for ag, text in all_outputs.items():
                    props = extract_proposed_files(text)
                    if props:
                        agent_proposals[ag] = props
                        staged = await self._worktrees.stage_agent_proposals(
                            task_id=task_id,
                            agent_id=ag,
                            snapshot_id=snapshot_id,
                            project_root=project_root,
                            proposals=props,
                            db_path=db_path,
                        )
                        if staged:
                            staged_approvals.append(staged)

            conflicts = detect_cross_agent_file_conflicts(agent_proposals)

            # Local Lead Orchestrator Consolidated Synthesis
            consolidated = self._build_consolidated_report(
                task_id=task_id,
                title=title,
                mode=mode,
                snapshot_id=snapshot_id,
                merkle_sha=merkle_sha,
                primary_outputs=primary_outputs,
                review_outputs=review_outputs,
                conflicts=conflicts,
                staged_approvals=staged_approvals,
            )

            final_status = "awaiting_approval" if staged_approvals else "completed"
            now = utc_now_iso()
            conn = await get_db(db_path)
            try:
                await conn.execute(
                    """
                    UPDATE tasks
                    SET status = ?, consolidated_output = ?, conflicts_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (final_status, consolidated, json.dumps(conflicts), now, task_id),
                )
                await conn.execute(
                    """
                    INSERT INTO agent_messages (
                        id, task_id, agent_id, snapshot_id, phase, role, content, turn_index, created_at
                    ) VALUES (?, ?, 'orchestrator', ?, 'consolidation', 'assistant', ?, ?, ?)
                    """,
                    (
                        f"msg_{uuid.uuid4().hex[:12]}",
                        task_id,
                        snapshot_id,
                        consolidated,
                        turns_used + 1,
                        now,
                    ),
                )
                await conn.commit()
            finally:
                await conn.close()

            result_payload = {
                "task_id": task_id,
                "status": final_status,
                "snapshot_id": snapshot_id,
                "conflicts": conflicts,
                "staged_approvals": staged_approvals,
                "consolidated_output": consolidated,
            }
            await ws_manager.broadcast("task_completed", result_payload)
            return result_payload

        except (asyncio.CancelledError, ProviderNormalizedError) as exc:
            is_cancel = isinstance(exc, asyncio.CancelledError) or (
                isinstance(exc, ProviderNormalizedError) and exc.category == "cancelled"
            )
            new_status = "killed" if exec_ctx.killed else ("cancelled" if is_cancel else "failed")
            conn = await get_db(db_path)
            try:
                await conn.execute(
                    "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                    (new_status, utc_now_iso(), task_id),
                )
                await conn.commit()
            finally:
                await conn.close()

            await ws_manager.broadcast(
                "task_updated",
                {"task_id": task_id, "status": new_status, "error": str(exc)},
            )
            raise
        finally:
            await self._registry.unregister_task(task_id)

    def _build_consolidated_report(
        self,
        *,
        task_id: str,
        title: str,
        mode: str,
        snapshot_id: str | None,
        merkle_sha: str | None,
        primary_outputs: dict[str, str],
        review_outputs: dict[str, str],
        conflicts: list[dict[str, object]],
        staged_approvals: list[dict[str, object]],
    ) -> str:
        lines: list[str] = [
            f"## Consolidated Orchestrator Report — `{title}`",
            f"- **Coordinator:** Local Workspace Execution Engine *(distinct from Antigravity IDE)*",
            f"- **Task ID:** `{task_id}` | **Collaboration Mode:** `{mode}`",
            f"- **Analyzed Snapshot:** `{snapshot_id or 'none'}` (`{(merkle_sha or 'n/a')[:12]}`)",
            f"- **Participating Models:** {', '.join(AGENT_PROFILES[a].display_name for a in list(primary_outputs.keys()) + list(review_outputs.keys()))}",
            "",
        ]

        if conflicts:
            lines.append("### Cross-Agent Conflicts Detected")
            for c in conflicts:
                lines.append(f"- **Conflict on `{c['file']}`:** {c['summary']}")
            lines.append("")
        else:
            lines.append("### Conflict Check")
            lines.append("- Zero cross-agent file collisions detected.")
            lines.append("")

        if staged_approvals:
            lines.append("### Quarantined Code Proposals (Human Approval Required)")
            for appr in staged_approvals:
                lines.append(
                    f"- **Approval `{appr['approval_id']}`** from `{appr['agent_id']}` — "
                    f"files: `{', '.join(appr['files'])}` *(staged in isolated worktree; main workspace untouched)*"
                )
            lines.append("")

        lines.append("### Executive Synthesis by Agent")
        for ag, content in primary_outputs.items():
            excerpt = content.strip().splitlines()[0] if content.strip() else "(empty)"
            lines.append(f"- **{AGENT_PROFILES[ag].display_name} ({AGENT_PROFILES[ag].role_title}):** Completed primary analysis ({len(content)} chars) — {excerpt}")
        for ag, content in review_outputs.items():
            lines.append(f"- **{AGENT_PROFILES[ag].display_name} (Peer Reviewer):** Completed independent critique ({len(content)} chars).")

        return "\n".join(lines)


orchestrator = MultiAgentOrchestrator()
