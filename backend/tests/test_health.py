from pathlib import Path
from fastapi.testclient import TestClient

from app.db.database import init_db
from app.main import app
from app.safety.redactor import secret_redactor


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["engine_type"] == "local_workspace_orchestrator"
        assert data["antigravity_ide_remote_control"] is False


async def test_sqlite_v2_schema_initializes(tmp_path: Path):
    db_file = tmp_path / "test_orchestrator.db"
    await init_db(db_file)
    assert db_file.exists()


def test_secret_redactor_scrubs_keys():
    secret_redactor.register_secret("my-custom-ultra-secret-token-999")
    raw = "Failed with sk-ant-api03-abcdef1234567890 and AIzaSyA1234567890123456789 and my-custom-ultra-secret-token-999"
    scrubbed = secret_redactor.scrub(raw)
    assert "sk-ant-" not in scrubbed
    assert "AIzaSy" not in scrubbed
    assert "my-custom-ultra-secret-token-999" not in scrubbed
