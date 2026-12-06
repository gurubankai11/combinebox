import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from app.safety.redactor import secret_redactor


@dataclass
class ChatMessage:
    role: str  # "user" | "assistant"
    content: str


@dataclass
class ProviderResponse:
    provider: str
    model: str
    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: float = 0.0
    is_mock: bool = False


@dataclass
class StreamChunk:
    delta: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    done: bool = False


@dataclass
class ProviderDiagnosticStep:
    step: str
    ok: bool
    detail: str


@dataclass
class ProviderDiagnosticResult:
    provider: str
    configured: bool
    storage: str
    healthy: bool
    selected_model: str
    latency_ms: float | None
    error_category: str | None
    message: str
    steps: list[ProviderDiagnosticStep] = field(default_factory=list)


class ProviderNormalizedError(Exception):
    def __init__(
        self,
        provider: str,
        category: str,
        message: str,
        retryable: bool = False,
        status_code: int | None = None,
    ) -> None:
        safe_message = secret_redactor.scrub(message)
        super().__init__(safe_message)
        self.provider = provider
        self.category = category  # auth | rate_limit | timeout | not_found | server | cancelled | unknown
        self.message = safe_message
        self.retryable = retryable
        self.status_code = status_code


class ProviderAdapter(ABC):
    """Unified provider adapter contract required by Section 7."""

    provider_name: str

    @abstractmethod
    async def send_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    async def stream_message(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        abort_event: asyncio.Event | None = None,
    ) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError
        yield StreamChunk(done=True)  # pragma: no cover

    @abstractmethod
    async def check_connection(self, model: str) -> ProviderDiagnosticResult:
        raise NotImplementedError

    @abstractmethod
    async def get_available_models(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def handle_provider_error(self, exc: Exception) -> ProviderNormalizedError:
        raise NotImplementedError

    # CamelCase delegates matching prompt specification
    async def sendMessage(self, *args, **kwargs) -> ProviderResponse:
        return await self.send_message(*args, **kwargs)

    def streamMessage(self, *args, **kwargs) -> AsyncIterator[StreamChunk]:
        return self.stream_message(*args, **kwargs)

    async def checkConnection(self, *args, **kwargs) -> ProviderDiagnosticResult:
        return await self.check_connection(*args, **kwargs)

    async def getAvailableModels(self, *args, **kwargs) -> list[str]:
        return await self.get_available_models(*args, **kwargs)

    def handleProviderError(self, exc: Exception) -> ProviderNormalizedError:
        return self.handle_provider_error(exc)
