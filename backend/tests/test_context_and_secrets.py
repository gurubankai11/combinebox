import json
from pathlib import Path

from app.context.indexer import index_project_files
from app.context.retriever import build_shared_context_bundle
from app.context.snapshot import capture_project_snapshot, check_snapshot_drift
from app.db.database import get_db, init_db, utc_now_iso


async def test_secret_guard_and_protected_frames_exclusion(tmp_path: Path):
    # Create mock project with normal source, .env secret, private key, and protected frames/
    (tmp_path / "README.md").write_text("# Demo Project\nArchitecture overview", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "service.py").write_text(
        'OPENAI_API_KEY = "sk-live-verysecret1234567890"\ndef add(a, b): return a + b\n',
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-real-secret-key-999999\n", encoding="utf-8")
    (tmp_path / "server.pem").write_text("-----BEGIN PRIVATE KEY-----\nSECRET\n-----END PRIVATE KEY-----", encoding="utf-8")
    (tmp_path / "frames").mkdir()
    (tmp_path / "frames" / "frame_0001.txt").write_text("must never be indexed", encoding="utf-8")

    indexed = index_project_files(tmp_path)
    rel_paths = {f.rel_path for f in indexed}

    assert "README.md" in rel_paths
    assert "src/service.py" in rel_paths
    assert ".env" not in rel_paths
    assert "server.pem" not in rel_paths
    assert "frames/frame_0001.txt" not in rel_paths

    bundle = build_shared_context_bundle(tmp_path, "Check service architecture")
    assert "sk-live-verysecret" not in bundle
    assert "sk-ant-real-secret" not in bundle
    assert "[REDACTED_CREDENTIAL]" in bundle


async def test_project_snapshot_merkle_and_drift_detection(tmp_path: Path):
    db_file = tmp_path / "snap.db"
    await init_db(db_file)

    proj_dir = tmp_path / "repo"
    proj_dir.mkdir()
    target_file = proj_dir / "main.py"
    target_file.write_text("print('v1')\n", encoding="utf-8")

    conn = await get_db(db_file)
    await conn.execute(
        "INSERT INTO projects (id, name, root_path, permission_level, excluded_patterns, created_at) VALUES (?, ?, ?, 2, ?, ?)",
        ("proj_test", "TestRepo", str(proj_dir), json.dumps([]), utc_now_iso()),
    )
    await conn.commit()
    await conn.close()

    snap = await capture_project_snapshot("proj_test", proj_dir, db_path=db_file)
    assert snap.file_count == 1
    assert len(snap.merkle_root_sha256) == 64

    # Clean before edit
    assert await check_snapshot_drift(snap.id, proj_dir, db_path=db_file) == []

    # Simulate external user edit in IDE -> drift detected!
    target_file.write_text("print('v2 edited externally')\n", encoding="utf-8")
    drifted = await check_snapshot_drift(snap.id, proj_dir, db_path=db_file)
    assert drifted == ["main.py"]
