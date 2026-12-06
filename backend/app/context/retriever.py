import re
from pathlib import Path

from app.context.indexer import IndexedFile, index_project_files, render_directory_tree
from app.safety.secret_guard import (
    is_forbidden_secret_file,
    is_protected_workspace_path,
    scrub_source_content,
)

_TOKEN_SPLIT_RE = re.compile(r"[A-Za-z0-9_]{3,}")


def _score_file_relevance(file_info: IndexedFile, keywords: set[str]) -> int:
    low_path = file_info.rel_path.lower()
    score = 0
    if low_path.startswith("readme") or low_path.endswith("readme.md"):
        score += 25
    if "architecture" in low_path or "agents.md" in low_path or "gemini.md" in low_path:
        score += 20
    if low_path.endswith(("pyproject.toml", "package.json")):
        score += 10

    for kw in keywords:
        if kw in low_path:
            score += 30
    return score


def build_shared_context_bundle(
    root_path: Path,
    task_query: str,
    snapshot_id: str | None = None,
    merkle_root: str | None = None,
    extra_exclusions: list[str] | None = None,
    max_chars: int = 28_000,
    max_files: int = 8,
) -> str:
    """
    Assembles a token-budgeted, secret-scrubbed project context bundle for agents.
    Never sends .env, keys, or protected paths (`frames/`).
    """
    files = index_project_files(root_path, extra_exclusions=extra_exclusions)
    tree_str = render_directory_tree(files)

    keywords = {w.lower() for w in _TOKEN_SPLIT_RE.findall(task_query) if len(w) >= 3}
    ranked = sorted(
        files,
        key=lambda f: (-_score_file_relevance(f, keywords), f.rel_path),
    )

    selected_snippets: list[str] = []
    used_chars = 0

    for item in ranked:
        if len(selected_snippets) >= max_files:
            break
        if is_protected_workspace_path(item.rel_path) or is_forbidden_secret_file(item.rel_path):
            continue
        full_file = (root_path / item.rel_path).resolve()
        try:
            raw_text = full_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        safe_text = scrub_source_content(raw_text)
        truncated = safe_text[:6000]
        if len(safe_text) > 6000:
            truncated += "\n... [truncated for context budget]"

        block = f"--- FILE: {item.rel_path} (sha256: {item.sha256[:12]}) ---\n{truncated}"
        if used_chars + len(block) > max_chars:
            break
        selected_snippets.append(block)
        used_chars += len(block)

    snap_header = (
        f"Snapshot ID: {snapshot_id or 'unversioned'} | Merkle SHA-256: {(merkle_root or 'n/a')[:16]}"
    )
    snippets_joined = "\n\n".join(selected_snippets) if selected_snippets else "(no matching files read)"

    return (
        f"=== SHARED PROJECT CONTEXT ({snap_header}) ===\n"
        f"Project Root: {root_path.name}\n"
        f"Indexed Files ({len(files)}):\n{tree_str}\n\n"
        f"=== RELEVANT SOURCE FILES ===\n{snippets_joined}\n"
        f"=== END PROJECT CONTEXT ==="
    )
