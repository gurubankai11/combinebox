import logging
import re
from threading import RLock

# Known API key & bearer token patterns scrubbed across all logs and HTTP errors
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"AQ\.[0-9A-Za-z_\-]{20,}"),
    re.compile(r"ghp_[0-9A-Za-z]{20,}"),
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9\._\-]{12,}"),
)


class SecretRedactor:
    """Centralized runtime secret scrubber for logs, tracebacks, and API error messages."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._literal_secrets: set[str] = set()

    def register_secret(self, secret: str) -> None:
        cleaned = secret.strip()
        if len(cleaned) >= 8:
            with self._lock:
                self._literal_secrets.add(cleaned)

    def scrub(self, text: str) -> str:
        if not text:
            return text
        result = text
        with self._lock:
            literals = list(self._literal_secrets)
        for secret in literals:
            if secret in result:
                result = result.replace(secret, "[REDACTED_SECRET]")
        for pattern in _SECRET_PATTERNS:
            result = pattern.sub("[REDACTED_KEY]", result)
        return result


secret_redactor = SecretRedactor()


class RedactingLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = secret_redactor.scrub(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    secret_redactor.scrub(a) if isinstance(a, str) else a
                    for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (secret_redactor.scrub(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
        return True


def install_log_redaction() -> None:
    log_filter = RedactingLogFilter()
    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "httpx"):
        logger = logging.getLogger(logger_name)
        if not any(isinstance(f, RedactingLogFilter) for f in logger.filters):
            logger.addFilter(log_filter)
