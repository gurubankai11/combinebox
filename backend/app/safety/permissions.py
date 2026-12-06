from enum import IntEnum
from pathlib import PurePosixPath

from app.safety.secret_guard import is_forbidden_secret_file, is_protected_workspace_path


class PermissionLevel(IntEnum):
    READ = 1
    ANALYZE = 2
    PROPOSE = 3
    APPROVED_EXECUTION = 4


# Strict allowlist of test/inspection commands permitted only after explicit human approval
ALLOWED_COMMAND_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("pytest",),
    ("python", "-m", "pytest"),
    ("npm", "test"),
    ("npm", "run", "typecheck"),
    ("npm", "run", "build"),
    ("git", "status"),
    ("git", "diff"),
)


class PermissionDeniedError(Exception):
    pass


class ProtectedPathError(PermissionDeniedError):
    pass


def validate_safe_relative_path(rel_path: str) -> str:
    norm = rel_path.strip().replace("\\", "/").lstrip("/")
    if not norm:
        raise ProtectedPathError("Empty target file path is not allowed.")
    pure = PurePosixPath(norm)
    if ".." in pure.parts or pure.is_absolute() or ":" in norm:
        raise ProtectedPathError(f"Path traversal or absolute path blocked: {rel_path}")
    if is_protected_workspace_path(norm):
        raise ProtectedPathError(
            f"Target '{norm}' is inside a hard-protected directory (frames/) and cannot be modified."
        )
    if is_forbidden_secret_file(norm):
        raise ProtectedPathError(
            f"Target '{norm}' matches a protected credential/secret filename pattern."
        )
    return norm


def validate_allowlisted_command(cmd_tokens: list[str]) -> list[str]:
    if not cmd_tokens:
        raise PermissionDeniedError("Empty command is not allowed.")
    # Reject shell metacharacters
    forbidden_chars = {";", "&", "|", "`", "$", ">", "<", "\n", "\r"}
    for tok in cmd_tokens:
        if any(ch in tok for ch in forbidden_chars):
            raise PermissionDeniedError(f"Shell metacharacters are forbidden in command token: {tok}")

    low_tokens = tuple(t.lower() for t in cmd_tokens)
    for prefix in ALLOWED_COMMAND_PREFIXES:
        if low_tokens[: len(prefix)] == prefix:
            return cmd_tokens

    raise PermissionDeniedError(
        f"Command '{' '.join(cmd_tokens)}' is not in the permitted test/inspection allowlist."
    )
