from fastapi.testclient import TestClient

from api.index import app as vercel_app


def test_vercel_entrypoint_serves_routes_with_normal_public_paths():
    with TestClient(vercel_app) as client:
        assert client.get("/").status_code == 200
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["version"] == "0.2.0"


def test_vercel_entrypoint_strips_internal_function_prefix():
    with TestClient(vercel_app) as client:
        # Simulates Vercel passing the rewrite target rather than the public path.
        prefixed = client.get("/api/index.py/api/health")
        assert prefixed.status_code == 200
        assert prefixed.json()["status"] == "ok"
        root = client.get("/api/index.py")
        assert root.status_code == 200
        assert "Finland Student Hub" in root.text
        index_alias = client.get("/api/index/api/universities")
        assert index_alias.status_code == 200
        assert len(index_alias.json()["universities"]) == 36
