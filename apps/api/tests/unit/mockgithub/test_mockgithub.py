from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from deployone.mockgithub.app import create_app


def test_mock_github_serves_samples_api_and_git(tmp_path: Path) -> None:
    app = create_app(str(tmp_path), "http://mock.test", "test-only-token")
    with TestClient(app) as c:
        assert c.get("/user").status_code == 401
        auth = {"authorization": "Bearer test-only-token"}
        repos = c.get("/user/repos", headers=auth).json()
        assert {r["full_name"] for r in repos} == {"northwind/storefront", "northwind/status-page"}
        assert c.get("/repos/northwind/storefront").status_code == 404
        repo = c.get("/repos/northwind/storefront", headers=auth).json()
        assert repo["clone_url"] == "http://mock.test/northwind/storefront.git" and repo["private"]
        assert (
            c.get("/repos/northwind/storefront/branches", headers=auth).json()[0]["name"] == "main"
        )
        assert c.get("/northwind/storefront.git/info/refs").status_code == 401
        import base64

        basic = {
            "authorization": "Basic " + base64.b64encode(b"x-access-token:test-only-token").decode()
        }
        assert c.get("/northwind/storefront.git/info/refs", headers=basic).status_code == 200
        assert c.get("/northwind/storefront.git/../../state.json", headers=basic).status_code == 404
        hook = c.post(
            "/repos/northwind/storefront/hooks",
            headers=auth,
            json={"config": {"url": "http://127.0.0.1:9/hook", "secret": "s"}},
        ).json()
        out = c.post("/_mock/advance", json={"full_name": "northwind/storefront"}).json()
        assert out["step"] == 2 and out["deliveries"][0]["status"] == 0
        commit = c.get(f"/repos/northwind/storefront/commits/{out['sha']}", headers=auth).json()
        assert commit["commit"]["message"] == "Add the autumn sale banner"
        assert (
            c.delete(f"/repos/northwind/storefront/hooks/{hook['id']}", headers=auth).status_code
            == 204
        )
        made = c.post("/_mock/repos", json={"full_name": "acme/x", "files": {"a.txt": "1"}}).json()
        assert made["full_name"] == "acme/x" and c.get("/repos/acme/x").status_code == 200
