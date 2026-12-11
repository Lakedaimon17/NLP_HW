from fastapi.testclient import TestClient

from app.main import create_app


def test_health_without_authentication(tmp_path):
    with TestClient(create_app(tmp_path / "health.sqlite3")) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
