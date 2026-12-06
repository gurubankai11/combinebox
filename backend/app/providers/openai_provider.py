import asyncio
import time
from collections.abc import AsyncIterator
import openai

from app.config import settings
from app.providers.base import (
    ChatMessage,
    ProviderAdapter,
    ProviderDiagnosticResult,
    ProviderDiagnosticStep,
    ProviderNormalizedError,
    ProviderResponse,
    StreamChunk,
)
from app.safety.key_vault import KeyVault, key_vault

DEFAULT_OPENAI_MODELS = [
    "gpt-4o",
    "gpt-4o-mini",
    "o3-mini",
    "gpt-4.1",
]


class OpenAIProvider(ProviderAdapter):
    provider_name = "openai"

    def __init__(self, vault: KeyVault | None = None) -> None:
        self._vault = vault or key_vault

    def _get_client(self) -> openai.AsyncOpenAI:
        raw_key, _ = self._vault.get_key("openai")
        if not raw_key:
            raise ProviderNormalizedError(
                provider="openai",
                category="auth",
                message="OpenAI API key is not configured.",
                retryable=False,
                status_code=401,
            )
        return openai.AsyncOpenAI(
            api_key=raw_key,
            timeout=settings.request_timeout_seconds,
            max_retries=0,
        )

    def handle_provider_error(self, exc: Exception) -> ProviderNormalizedError:
        if isinstance(exc, ProviderNormalizedError):
            return exc
        if isinstance(exc, asyncio.CancelledError):
            return ProviderNormalizedError("openai", "cancelled", "Request cancelled.", False)
        if isinstance(exc, openai.AuthenticationError):
            return ProviderNormalizedError("openai", "auth", f"OpenAI authentication failed: {exc}", False, 401)
        if isinstance(exc, openai.PermissionDeniedError):
            return ProviderNormalizedError("openai", "auth", f"OpenAI permission denied: {exc}", False, 403)
        if isinstance(exc, openai.NotFoundError):
            return ProviderNormalizedError("openai", "not_found", f"OpenAI model not found: {exc}", False, 404)
        if isinstance(exc, openai.RateLimitError):
            return ProviderNormalizedError("openai", "rate_limit", f"OpenAI rate limit/quota exceeded: {exc}", True, 429)
        if isinstance(exc, openai.APITimeoutError):
            return ProviderNormalizedError("openai", "timeout", f"OpenAI request timed out: {exc}", True, 408)
        if isinstance(exc, (openai.InternalServerError, openai.APIConnectionError)):
            return ProviderNormalizedError("openai", "server", f"OpenAI server/connection error: {exc}", True, 503)
        return ProviderNormalizedError("openai", "unknown", str(exc), False)

    async def send_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> ProviderResponse:
        client = self._get_client()
        payload = [{"role": "system", "content": system_prompt}] + [
            {"role": m.role, "content": m.content} for m in messages
        ]
        attempts = 0
        start = time.perf_counter()

        while True:
            if abort_event and abort_event.is_set():
                raise ProviderNormalizedError("openai", "cancelled", "Aborted before request.", False)
            try:
                kwargs: dict[str, object] = {
                    "model": model,
                    "messages": payload,
                }
                if not model.startswith("o"):
                    kwargs["temperature"] = temperature
                    kwargs["max_tokens"] = max_tokens
                else:
                    kwargs["max_completion_tokens"] = max_tokens

                resp = await client.chat.completions.create(**kwargs)
                text = resp.choices[0].message.content or "" if resp.choices else ""
                in_tok = getattr(resp.usage, "prompt_tokens", 0) or 0
                out_tok = getattr(resp.usage, "completion_tokens", 0) or 0
                elapsed = round((time.perf_counter() - start) * 1000.0, 2)
                return ProviderResponse(
                    provider="openai",
                    model=model,
                    content=text,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    duration_ms=elapsed,
                    is_mock=False,
                )
            except Exception as exc:
                norm = self.handle_provider_error(exc)
                attempts += 1
                if norm.retryable and attempts <= settings.max_retries:
                    await asyncio.sleep(min(2.0 ** attempts, 6.0))
                    continue
                raise norm from exc

    async def stream_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        client = self._get_client()
        payload = [{"role": "system", "content": system_prompt}] + [
            {"role": m.role, "content": m.content} for m in messages
        ]
        kwargs: dict[str, object] = {
            "model": model,
            "messages": payload,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if not model.startswith("o"):
            kwargs["temperature"] = temperature
            kwargs["max_tokens"] = max_tokens
        else:
            kwargs["max_completion_tokens"] = max_tokens

        in_tok = 0
        out_tok = 0
        try:
            stream = await client.chat.completions.create(**kwargs)
            async for chunk in stream:
                if abort_event and abort_event.is_set():
                    await stream.close()
                    raise ProviderNormalizedError("openai", "cancelled", "Stream aborted.", False)
                if getattr(chunk, "usage", None):
                    in_tok = getattr(chunk.usage, "prompt_tokens", in_tok) or in_tok
                    out_tok = getattr(chunk.usage, "completion_tokens", out_tok) or out_tok
                if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                    yield StreamChunk(delta=chunk.choices[0].delta.content)
            yield StreamChunk(delta="", input_tokens=in_tok, output_tokens=out_tok, done=True)
        except Exception as exc:
            raise self.handle_provider_error(exc) from exc

    async def get_available_models(self) -> list[str]:
        raw_key, _ = self._vault.get_key("openai")
        if not raw_key:
            return list(DEFAULT_OPENAI_MODELS)
        try:
            client = self._get_client()
            page = await client.models.list()
            ids = [
                m.id
                for m in page.data
                if any(m.id.startswith(p) for p in ("gpt-4", "gpt-5", "o1", "o3", "o4"))
            ]
            return sorted(ids)[:25] if ids else list(DEFAULT_OPENAI_MODELS)
        except Exception:
            return list(DEFAULT_OPENAI_MODELS)

    async def check_connection(self, model: str) -> ProviderDiagnosticResult:
        raw_key, source = self._vault.get_key("openai")
        steps: list[ProviderDiagnosticStep] = []
        if not raw_key:
            steps.append(ProviderDiagnosticStep("1. Key Present", False, "No OpenAI API key configured"))
            return ProviderDiagnosticResult(
                provider="openai",
                configured=False,
                storage=source,
                healthy=False,
                selected_model=model,
                latency_ms=None,
                error_category="auth",
                message="Configure OPENAI_API_KEY in Settings (OS Keyring) or backend/.env.",
                steps=steps,
            )

        steps.append(ProviderDiagnosticStep("1. Key Present", True, f"Loaded from {source}"))
        start = time.perf_counter()
        try:
            resp = await self.send_message(
                messages=[ChatMessage(role="user", content="Reply with OK")],
                system_prompt="Reply only OK.",
                model=model,
                temperature=0.0,
                max_tokens=8,
            )
            latency = round((time.perf_counter() - start) * 1000.0, 1)
            steps.append(ProviderDiagnosticStep("2. Endpoint Reachable", True, "api.openai.com TLS OK"))
            steps.append(ProviderDiagnosticStep("3. Auth & Quota Valid", True, "200 OK authenticated"))
            steps.append(ProviderDiagnosticStep("4. Model Accessible", True, f"Model '{resp.model}' responded"))
            return ProviderDiagnosticResult(
                provider="openai",
                configured=True,
                storage=source,
                healthy=True,
                selected_model=model,
                latency_ms=latency,
                error_category=None,
                message=f"Connected to {model} ({latency} ms).",
                steps=steps,
            )
        except Exception as exc:
            norm = self.handle_provider_error(exc)
            latency = round((time.perf_counter() - start) * 1000.0, 1)
            steps.append(ProviderDiagnosticStep("2. Diagnostic Probe", False, norm.message))
            return ProviderDiagnosticResult(
                provider="openai",
                configured=True,
                storage=source,
                healthy=False,
                selected_model=model,
                latency_ms=latency,
                error_category=norm.category,
                message=norm.message,
                steps=steps,
            )
