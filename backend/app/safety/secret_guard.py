import fnmatch
import re
from pathlib import PurePosixPath

from app.config import HARD_PROTECTED_PATHS
from app.safety.redactor import secret_redactor

FORBIDDEN_FILE_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.kdbx",
    "id_rsa*",
    "id_ed25519*",
    "credentials.json",
    "client_secret*.json",
    "*secret*.yaml",
    "*secrets*.json",
    ".npmrc",
    ".pypirc",
)

ALLOWED_ENV_TEMPLATES: frozenset[str] = frozenset({".env.example", ".env.sample", ".env.template"})

_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
)
_INLINE_ASSIGNMENT_RE = re.compile(
    r"""(?im)^(\s*(?:export\s+)?[A-Z0-9_]*(?:API_KEY|SECRET|PASSWORD|PASSWD|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY)[A-Z0-9_]*\s*[:=]\s*)(['"]?)([^\r\n'"]{6,})\2"""
)


def is_protected_workspace_path(rel_posix_path: str) -> bool:
    norm = rel_posix_path.strip("/").replace("\\", "/")
    if not norm:
        return False
    parts = PurePosixPath(norm).parts
    return any(part in HARD_PROTECTED_PATHS for part in parts)


def is_forbidden_secret_file(rel_posix_path: str) -> bool:
    norm = rel_posix_path.strip("/").replace("\\", "/")
    name = PurePosixPath(norm).name
    if name in ALLOWED_ENV_TEMPLATES:
        return False
    low_name = name.lower()
    for pat in FORBIDDEN_FILE_PATTERNS:
        if fnmatch.fnmatch(low_name, pat.lower()):
            return True
    return False


def scrub_source_content(content: str) -> str:
    if not content:
        return content
    text = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY_BLOCK]", content)
    text = _INLINE_ASSIGNMENT_RE.sub(r"\1\2[REDACTED_CREDENTIAL]\2", text)
    return secret_redactor.scrub(text)
