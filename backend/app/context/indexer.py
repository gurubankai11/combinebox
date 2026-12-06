import fnmatch
import hashlib
from dataclasses import dataclass
from pathlib import Path

from app.config import DEFAULT_EXCLUDED_DIRS
from app.safety.secret_guard import is_forbidden_secret_file, is_protected_workspace_path

TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
        ".md",
        ".txt",
        ".html",
        ".css",
        ".scss",
        ".sql",
        ".sh",
        ".ps1",
        ".dockerfile",
    }
)
MAX_INDEXABLE_BYTES = 256 * 1024  # 256 KB per file


@dataclass
class IndexedFile:
    rel_path: str
    size_bytes: int
    sha256: str


def _load_gitignore_patterns(root: Path) -> list[str]:
    gitignore = root / ".gitignore"
    if not gitignore.is_file():
        return []
    patterns: list[str] = []
    try:
        for raw in gitignore.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue
            patterns.append(line.rstrip("/"))
    except OSError:
        pass
    return patterns


def _matches_exclusion(rel_posix: str, parts: tuple[str, ...], patterns: list[str], extra_dirs: set[str]) -> bool:
    for part in parts[:-1]:
        if part in extra_dirs:
            return True
    name = parts[-1]
    if name in extra_dirs:
        return True
    for pat in patterns:
        if fnmatch.fnmatch(rel_posix, pat) or fnmatch.fnmatch(name, pat):
            return True
        if any(fnmatch.fnmatch(p, pat) for p in parts):
            return True
    return False


def index_project_files(
    root_path: Path, extra_exclusions: list[str] | None = None
) -> list[IndexedFile]:
    root = root_path.resolve()
    if not root.is_dir():
        return []

    excluded_dirs = set(DEFAULT_EXCLUDED_DIRS)
    if extra_exclusions:
        excluded_dirs.update(extra_exclusions)
    gitignore_pats = _load_gitignore_patterns(root)

    indexed: list[IndexedFile] = []
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        try:
            rel = entry.relative_to(root)
        except ValueError:
            continue

        rel_posix = rel.as_posix()
        parts = rel.parts

        if is_protected_workspace_path(rel_posix):
            continue
        if _matches_exclusion(rel_posix, parts, gitignore_pats, excluded_dirs):
            continue
        if is_forbidden_secret_file(rel_posix):
            continue

        suffix = entry.suffix.lower()
        is_readme_or_template = entry.name.lower().startswith(("readme", "dockerfile", "makefile")) or entry.name == ".env.example"
        if suffix not in TEXT_EXTENSIONS and not is_readme_or_template:
            continue

        try:
            stat = entry.stat()
            if stat.st_size > MAX_INDEXABLE_BYTES:
                continue
            raw_bytes = entry.read_bytes()
            if b"\x00" in raw_bytes[:2048]:
                continue
            digest = hashlib.sha256(raw_bytes).hexdigest()
            indexed.append(
                IndexedFile(
                    rel_path=rel_posix,
                    size_bytes=stat.st_size,
                    sha256=digest,
                )
            )
        except OSError:
            continue

    indexed.sort(key=lambda f: f.rel_path)
    return indexed


def render_directory_tree(files: list[IndexedFile], max_entries: int = 120) -> str:
    if not files:
        return "(empty or no indexable source files)"
    lines = [f.rel_path for f in files[:max_entries]]
    if len(files) > max_entries:
        lines.append(f"... (+{len(files) - max_entries} additional files)")
    return "\n".join(lines)
