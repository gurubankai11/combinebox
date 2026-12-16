import asyncio
import json
import uuid
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.agents.orchestrator import (
    classify_task,
    orchestrator,
    recommend_agents_for_classification,
)
from app.agents.profiles import MODEL_AGENT_IDS
from app.agents.registry import execution_registry
from app.db.database import get_db, utc_now_iso
from app.providers.base import ProviderNormalizedError
from app.providers.manager import provider_manager

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=2, max_length=20000)
    project_id: str | None = "proj_default"
    selection_mode: Literal["manual", "auto"] = "manual"
    selected_agents: list[Literal["claude", "gemini", "openai"]] = Field(default_factory=list)
    mode: Literal["independent", "peer_review", "managed"] = "independent"
    permission_level: int = Field(default=2, ge=1, le=4)
    max_turns: int = Field(default=6, ge=1, le=15)
    mock_mode_override: bool | None = None
    run_async: bool = True


class DirectChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=12000)
    project_id: str | None = "proj_default"


@router.get("/recommend-agents")
async def preview_agent_routing(title: str = "", description: str = "", mode: str = "independent"):
    classification = classify_task(title, description)
    ready = await orchestrator.get_ready_agent_ids()
    recommended = recommend_agents_for_classification(classification, mode, ready)
    return {
        "classification": classification,
        "ready_agents": ready,
        "recommended_agents": recommended,
    }


@router.get("")
async def list_tasks():
    conn = await get_db()
    try:
        cur = await conn.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT 50")
        rows = []
        for r in await cur.fetchall():
            d = dict(r)
            d["selected_agents"] = json.loads(d.pop("selected_agents_json", "[]"))
            d["conflicts"] = json.loads(d.pop("conflicts_json", "[]"))
            rows.append(d)
    finally:
        await conn.close()
    return {"tasks": rows}


@router.get("/{task_id}")
async def get_task_detail(task_id: str):
    conn = await get_db()
    try:
        cur = await conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found.")
        task_dict = dict(row)
        task_dict["selected_agents"] = json.loads(task_dict.pop("selected_agents_json", "[]"))
        task_dict["conflicts"] = json.loads(task_dict.pop("conflicts_json", "[]"))

        cur_msgs = await conn.execute(
            "SELECT * FROM agent_messages WHERE task_id = ? ORDER BY created_at ASC",
            (task_id,),
        )
        messages = [dict(m) for m in await cur_msgs.fetchall()]

        cur_appr = await conn.execute(
            "SELECT * FROM approvals WHERE task_id = ? ORDER BY created_at ASC",
            (task_id,),
        )
        approvals = []
        for a in await cur_appr.fetchall():
            ad = dict(a)
            ad["files_changed"] = [f["path"] for f in json.loads(ad.pop("files_changed_json", "[]"))]
            approvals.append(ad)
    finally:
        await conn.close()

    return {"task": task_dict, "messages": messages, "approvals": approvals}


@router.post("")
async def create_and_run_task(body: CreateTaskRequest):
    use_mock = (
        body.mock_mode_override
        if body.mock_mode_override is not None
        else await provider_manager.is_mock_mode_enabled()
    )
    ready_agents = await orchestrator.get_ready_agent_ids(use_mock_override=use_mock)
    classification = classify_task(body.title, body.description)

    if body.selection_mode == "auto":
        chosen = recommend_agents_for_classification(classification, body.mode, ready_agents)
    else:
        # Preserve exact user-selected order & validate readiness
        chosen = [a for a in body.selected_agents if a in MODEL_AGENT_IDS]
        if not chosen:
            raise HTTPException(
                status_code=400,
                detail="Select at least one agent (Claude, Gemini, or OpenAI), or switch to Auto selection.",
            )
        not_ready = [a for a in chosen if a not in ready_agents]
        if not_ready:
            raise HTTPException(
                status_code=400,
                detail=f"Selected agent(s) {not_ready} do not have API keys configured. Configure keys in Settings or enable Mock Mode.",
            )

    if not chosen:
        raise HTTPException(
            status_code=400,
            detail="No ready AI providers available. Configure at least one API key in Settings or enable Mock Mode.",
        )

    task_id = f"task_{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()

    conn = await get_db()
    try:
        resolved_project_id: str | None = None
        if body.project_id:
            cur_p = await conn.execute("SELECT id FROM projects WHERE id = ?", (body.project_id,))
            if await cur_p.fetchone():
                resolved_project_id = body.project_id

        await conn.execute(
            """
            INSERT INTO tasks (
                id, project_id, title, description, classification,
                selection_mode, mode, permission_level, status,
                selected_agents_json, max_turns, mock_mode, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                resolved_project_id,
                body.title,
                body.description,
                classification,
                body.selection_mode,
                body.mode,
                body.permission_level,
                json.dumps(chosen),
                body.max_turns,
                1 if use_mock else 0,
                now,
                now,
            ),
        )
        await conn.commit()
    finally:
        await conn.close()

    if body.run_async:
        asyncio.create_task(orchestrator.execute_task(task_id))
        return {
            "task_id": task_id,
            "status": "running",
            "classification": classification,
            "selected_agents": chosen,
            "mock_mode": use_mock,
        }

    result = await orchestrator.execute_task(task_id)
    return result


@router.post("/{task_id}/cancel")
async def cancel_running_task(task_id: str):
    cancelled = await execution_registry.cancel_task(task_id)
    return {"task_id": task_id, "cancelled": cancelled}


@router.get("/agents/{agent_id}/messages")
async def get_direct_agent_messages(agent_id: str):
    conn = await get_db()
    try:
        cur = await conn.execute(
            """
            SELECT * FROM agent_messages
            WHERE agent_id = ?
            ORDER BY created_at DESC LIMIT 40
            """,
            (agent_id,),
        )
        rows = list(reversed([dict(r) for r in await cur.fetchall()]))
    finally:
        await conn.close()
    return {"agent_id": agent_id, "messages": rows}


@router.post("/agents/{agent_id}/chat")
async def chat_with_individual_agent(agent_id: str, body: DirectChatRequest):
    if agent_id not in MODEL_AGENT_IDS:
        raise HTTPException(status_code=400, detail=f"Agent '{agent_id}' does not accept direct model prompts.")
    ready = await orchestrator.get_ready_agent_ids()
    if agent_id not in ready:
        raise HTTPException(
            status_code=400,
            detail=f"Agent '{agent_id}' is not configured. Add its API key in Settings or enable Mock Mode.",
        )
    try:
        res = await orchestrator.send_direct_agent_chat(
            agent_id=agent_id,
            user_prompt=body.prompt,
            project_id=body.project_id,
        )
        return res
    except ProviderNormalizedError as exc:
        raise HTTPException(
            status_code=exc.status_code or 502,
            detail=f"[{exc.provider} / {exc.category}] {exc.message}",
        ) from exc
