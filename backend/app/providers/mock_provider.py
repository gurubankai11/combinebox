import asyncio
import time
from collections.abc import AsyncIterator

from app.providers.base import (
    ChatMessage,
    ProviderAdapter,
    ProviderDiagnosticResult,
    ProviderDiagnosticStep,
    ProviderNormalizedError,
    ProviderResponse,
    StreamChunk,
)


class MockProvider(ProviderAdapter):
    """
    Zero-cost deterministic & streaming Mock Provider for full end-to-end testing
    of Modes A/B/C, Peer Review, Kill Switch, Worktrees, and Diff Approvals.
    """

    def __init__(self, target_provider: str = "mock", chunk_delay: float = 0.012) -> None:
        self.provider_name = target_provider
        self._chunk_delay = chunk_delay

    def _build_mock_reply(self, messages: list[ChatMessage], system_prompt: str, model: str) -> str:
        last_user = messages[-1].content if messages else "Analyze workspace."
        lower_sys = system_prompt.lower()
        lower_msg = last_user.lower()

        is_peer_review = "peer review" in lower_msg or "critique" in lower_msg
        wants_code_proposal = "[propose_code]" in lower_msg or "propose file changes" in lower_msg

        if "architect" in lower_sys or self.provider_name == "anthropic":
            persona = "Claude (Senior Software Architect — Mock Mode)"
            focus = (
                "### Verified Facts\n"
                "- Inspected shared project snapshot metadata and active module boundaries.\n"
                "- Protected workspace paths (`frames/`) remain isolated from write operations.\n\n"
                "### Assumptions\n"
                "- Service traffic is single-node local developer orchestration with SQLite WAL persistence.\n\n"
                "### Architectural Recommendations\n"
                "1. Enforce strict adapter interfaces between orchestration state and provider SDKs.\n"
                "2. Keep API credentials exclusively in OS Keyring with log redaction filters enabled.\n"
                "3. Isolate concurrent code generation inside independent Git worktrees prior to human diff approval."
            )
        elif "frontend" in lower_sys or self.provider_name == "gemini":
            persona = "Gemini (Frontend & Design Engineer — Mock Mode)"
            focus = (
                "### Verified Facts\n"
                "- UI workspace targets dark IDE ergonomics (`#0e0f12` canvas, `#15171c` panels).\n"
                "- Real-time token streaming arrives over `/ws` WebSocket events.\n\n"
                "### Assumptions\n"
                "- Operators monitor up to four simultaneous panels on desktop and tablet viewports.\n\n"
                "### UI/UX & Frontend Recommendations\n"
                "1. Keep the Global Kill Switch (`STOP ALL`) persistently reachable in the top header bar.\n"
                "2. Render unified diffs with clear green/red line gutter highlights before approval.\n"
                "3. Display snapshot Merkle badges on every message card to guarantee version provenance."
            )
        else:
            persona = "OpenAI (QA & Technical Problem Solver — Mock Mode)"
            focus = (
                "### Verified Facts\n"
                "- Task cancellation and rate-limit handling are critical failure boundaries in multi-model fan-out.\n\n"
                "### Assumptions\n"
                "- Upstream provider endpoints may return HTTP 429 or stall mid-stream.\n\n"
                "### QA & Correctness Recommendations\n"
                "1. Verify `abort_event` is checked on every streamed chunk so the Kill Switch halts execution immediately.\n"
                "2. Validate snapshot SHA-256 hashes before applying any patch to detect external IDE file drift.\n"
                "3. Cover secret-scrubbing edge cases (`.env`, PEM keys, bearer tokens) with automated pytest assertions."
            )

        review_note = ""
        if is_peer_review:
            review_note = (
                "\n\n### Peer Review Assessment\n"
                "- **Agreement:** Core module boundaries and safety checks are sound.\n"
                "- **Challenge / Risk:** Ensure error retries never re-trigger non-retryable 401/403 auth errors."
            )

        code_block = ""
        if wants_code_proposal:
            ext = "tsx" if self.provider_name == "gemini" else "py"
            sample_file = (
                f"proposals/{self.provider_name}_suggestion.{ext}"
            )
            code_block = (
                f"\n\n```file:{sample_file}\n"
                f"// Generated in Mock Mode by {persona} ({model})\n"
                f"// Task excerpt: {last_user[:70].splitlines()[0]}\n"
                f"export const MOCK_PROPOSAL_SOURCE = '{self.provider_name}';\n"
                f"```\n"
            )

        return f"**[{persona} • `{model}`]**\n\n{focus}{review_note}{code_block}"

    async def send_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> ProviderResponse:
        start = time.perf_counter()
        chunks: list[str] = []
        in_tok = 0
        out_tok = 0
        async for ch in self.stream_message(
            messages=messages,
            system_prompt=system_prompt,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            abort_event=abort_event,
        ):
            if ch.delta:
                chunks.append(ch.delta)
            if ch.done:
                in_tok = ch.input_tokens
                out_tok = ch.output_tokens

        elapsed = round((time.perf_counter() - start) * 1000.0, 2)
        return ProviderResponse(
            provider=self.provider_name,
            model=model,
            content="".join(chunks),
            input_tokens=in_tok,
            output_tokens=out_tok,
            duration_ms=elapsed,
            is_mock=True,
        )

    async def stream_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        full_text = self._build_mock_reply(messages, system_prompt, model)
        words = full_text.split(" ")
        prompt_chars = sum(len(m.content) for m in messages) + len(system_prompt)
        in_tokens = max(24, prompt_chars // 4)
        out_tokens = 0

        for i, word in enumerate(words):
            if abort_event and abort_event.is_set():
                raise ProviderNormalizedError(
                    provider=self.provider_name,
                    category="cancelled",
                    message="Mock stream aborted by Kill Switch / cancellation.",
                    retryable=False,
                )
            piece = word + (" " if i < len(words) - 1 else "")
            out_tokens += 1
            if self._chunk_delay > 0:
                await asyncio.sleep(self._chunk_delay)
            yield StreamChunk(delta=piece)

        yield StreamChunk(delta="", input_tokens=in_tokens, output_tokens=out_tokens, done=True)

    async def check_connection(self, model: str) -> ProviderDiagnosticResult:
        return ProviderDiagnosticResult(
            provider=self.provider_name,
            configured=True,
            storage="mock_mode",
            healthy=True,
            selected_model=model,
            latency_ms=4.2,
            error_category=None,
            message="Mock Mode active — simulated responses enabled ($0.00 API cost).",
            steps=[
                ProviderDiagnosticStep("1. Key Present", True, "Mock Mode bypasses external API keys"),
                ProviderDiagnosticStep("2. Endpoint Reachable", True, "In-process MockProvider active"),
                ProviderDiagnosticStep("3. Auth & Quota Valid", True, "Unlimited zero-cost mock quota"),
                ProviderDiagnosticStep("4. Model Accessible", True, f"Simulated model '{model}' ready"),
            ],
        )

    async def get_available_models(self) -> list[str]:
        catalogs = {
            "anthropic": [
                "claude-sonnet-4-20250514",
                "claude-opus-4-20250514",
                "claude-3-5-haiku-latest",
            ],
            "gemini": [
                "gemini-2.5-pro",
                "gemini-2.5-flash",
            ],
            "openai": [
                "gpt-4o",
                "gpt-4o-mini",
                "o3-mini",
            ],
        }
        return catalogs.get(self.provider_name, ["mock-default-v1"])

    def handle_provider_error(self, exc: Exception) -> ProviderNormalizedError:
        if isinstance(exc, ProviderNormalizedError):
            return exc
        return ProviderNormalizedError(
            provider=self.provider_name,
            category="unknown",
            message=str(exc),
            retryable=False,
        )
