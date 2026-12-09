"""Packet 3A.2 tests: endpoint normalization, graded diagnostics, workspace templates, and launcher scripts."""

from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from backend.app.model_settings import ModelInput, ModelStore, normalize_endpoint
from backend.app.studio import create_app

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  https://api.deepseek.com/v1/  ", "https://api.deepseek.com/v1"),
        ("https://api.deepseek.com/v1/chat/completions", "https://api.deepseek.com/v1"),
        ("https://api.deepseek.com/v1/Chat/Completions///", "https://api.deepseek.com/v1"),
        ("http://127.0.0.1:11434/v1/chat/completions/", "http://127.0.0.1:11434/v1"),
        ("https://api.openai.com/v1///", "https://api.openai.com/v1"),
    ],
)
def test_normalize_endpoint_strips_whitespace_slashes_and_completions(raw, expected):
    assert normalize_endpoint(raw) == expected
    parsed = ModelInput(endpoint=raw, model="deepseek-chat", api_key="sk-test")
    assert parsed.endpoint == expected


def test_model_save_persists_normalized_endpoint_and_reuses_key(tmp_path):
    called_urls = []

    async def ok_provider(request):
        called_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}]},
        )

    store = ModelStore(tmp_path)
    app = create_app(tmp_path / "norm.db", store, httpx.MockTransport(ok_provider))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.put(
            "/api/settings/model",
            json={
                "endpoint": "  https://api.deepseek.com/v1/Chat/Completions/  ",
                "model": "deepseek-chat",
                "api_key": "sk-synthetic-demo",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["endpoint"] == "https://api.deepseek.com/v1"
        assert called_urls == ["https://api.deepseek.com/v1/chat/completions"]
        assert store.status()["endpoint"] == "https://api.deepseek.com/v1"

        # Testing again with trailing /chat/completions still matches stored endpoint and reuses saved key
        test_resp = client.post(
            "/api/settings/model/test",
            json={
                "endpoint": "https://api.deepseek.com/v1/chat/completions",
                "model": "deepseek-chat",
                "api_key": None,
            },
        )
        assert test_resp.status_code == 200
        assert test_resp.json() == {"ok": True}


@pytest.mark.parametrize(
    ("status_code", "expected_fragment"),
    [
        (401, "鉴权未通过（HTTP 401/403）"),
        (403, "鉴权未通过（HTTP 401/403）"),
        (402, "账户可用额度不足（HTTP 402）"),
        (404, "接口路径或模型标识不存在（HTTP 404）"),
        (429, "请求频率或配额受限（HTTP 429）"),
        (503, "HTTP 503"),
    ],
)
def test_model_connectivity_graded_http_errors(tmp_path, status_code, expected_fragment):
    async def error_provider(request):
        return httpx.Response(status_code, json={"error": {"message": "synthetic"}})

    app = create_app(tmp_path / f"http-{status_code}.db", ModelStore(tmp_path), httpx.MockTransport(error_provider))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        for method, path in (("POST", "/api/settings/model/test"), ("PUT", "/api/settings/model")):
            resp = client.request(
                method,
                path,
                json={
                    "endpoint": "https://api.example.invalid/v1",
                    "model": "demo-model",
                    "api_key": "sk-demo",
                },
            )
            assert resp.status_code == 400
            assert expected_fragment in resp.json()["detail"]


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda req: httpx.ConnectTimeout("timed out", request=req),
        lambda req: httpx.ConnectError("connection refused", request=req),
    ],
)
def test_model_connectivity_timeout_and_connection_errors(tmp_path, exc_factory):
    async def broken_provider(request):
        raise exc_factory(request)

    app = create_app(tmp_path / "conn-err.db", ModelStore(tmp_path), httpx.MockTransport(broken_provider))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.post(
            "/api/settings/model/test",
            json={
                "endpoint": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5",
                "api_key": None,
            },
        )
        assert resp.status_code == 400
        assert "无法连接目标模型端点" in resp.json()["detail"]


def test_model_connectivity_permission_error_surfaces_gate_reason(tmp_path):
    store = ModelStore(tmp_path)
    store.path.write_text("FINRISK_BLACKLIST=Reply OK\n", encoding="utf-8")

    async def never_called(request):
        raise AssertionError("network must not be reached when egress blocks")

    app = create_app(tmp_path / "perm-err.db", store, httpx.MockTransport(never_called))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.post(
            "/api/settings/model/test",
            json={
                "endpoint": "https://api.example.invalid/v1",
                "model": "demo-model",
                "api_key": "sk-demo",
            },
        )
        assert resp.status_code == 400
        assert "出站已拦截" in resp.json()["detail"]


def test_workspace_initialization_templates(tmp_path):
    app = create_app(tmp_path / "templates.db", ModelStore(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Onboarding presets return pure form drafts with zero DB writes
        presets_resp = client.get("/api/onboarding/presets")
        assert presets_resp.status_code == 200
        presets = {p["preset_id"]: p for p in presets_resp.json()["presets"]}
        assert {"hk_mso", "hk_sg_hub", "cn_hk_dual_hub", "blank"}.issubset(presets)

        # 2. POST /api/workspaces creates an empty container without silent profile writes
        r_mso = client.post(
            "/api/workspaces",
            json={"name": "机构甲香港单牌照样本", "template": "hk_mso"},
        )
        assert r_mso.status_code == 200
        wid_mso = r_mso.json()["id"]
        assert r_mso.json()["onboarding_completed"] == 0
        rec_before = client.get(f"/api/workspaces/{wid_mso}/records").json()
        assert rec_before["entities"] == [] and rec_before["licenses"] == [] and rec_before["accounts"] == []

        # Commit HK MSO preset draft through two-step change review snapshot
        commit_mso = client.post(
            f"/api/workspaces/{wid_mso}/profile-snapshot/commit",
            json={**presets["hk_mso"]["draft"], "change_basis": "首次建档确认"},
        )
        assert commit_mso.status_code == 200
        assert commit_mso.json()["onboarding_completed"] == 1
        rec_mso = client.get(f"/api/workspaces/{wid_mso}/records").json()
        assert len(rec_mso["entities"]) == 1
        assert rec_mso["entities"][0]["jurisdiction"] == "HK"
        assert len(rec_mso["licenses"]) == 1
        assert rec_mso["licenses"][0]["license_kind"] == "HK_MSO"
        assert "货币兑换" in rec_mso["licenses"][0]["scope_desc"]
        assert rec_mso["licenses"][0]["entity_id"] == rec_mso["entities"][0]["id"]
        assert len(rec_mso["accounts"]) == 1
        assert rec_mso["accounts"][0]["setoff_waived_status"] == "unknown"
        assert rec_mso["accounts"][0]["legal_holder_entity_id"] == rec_mso["entities"][0]["id"]

        # 3. HK + SG dual-hub preset committed through snapshot review
        r_hub = client.post(
            "/api/workspaces",
            json={"name": "机构乙港新双枢纽样本", "template": "hk_sg_hub"},
        )
        assert r_hub.status_code == 200
        wid_hub = r_hub.json()["id"]
        assert client.get(f"/api/workspaces/{wid_hub}/records").json()["entities"] == []
        commit_hub = client.post(
            f"/api/workspaces/{wid_hub}/profile-snapshot/commit",
            json={**presets["hk_sg_hub"]["draft"], "change_basis": "港新双持牌首次建档"},
        )
        assert commit_hub.status_code == 200
        rec_hub = client.get(f"/api/workspaces/{wid_hub}/records").json()
        assert {e["jurisdiction"] for e in rec_hub["entities"]} == {"HK", "SG"}
        assert {l["license_kind"] for l in rec_hub["licenses"]} == {"HK_MSO", "SG_MPI"}
        assert len(rec_hub["accounts"]) == 2

        # 4. Blank workspace (explicit and omitted default)
        for payload in (
            {"name": "空白机构样本A", "template": "blank"},
            {"name": "空白机构样本B"},
        ):
            r_blank = client.post("/api/workspaces", json=payload)
            assert r_blank.status_code == 200
            rec_blank = client.get(f"/api/workspaces/{r_blank.json()['id']}/records").json()
            assert rec_blank["entities"] == []
            assert rec_blank["licenses"] == []
            assert rec_blank["accounts"] == []

        # 5. Invalid template rejected with 422
        assert (
            client.post(
                "/api/workspaces",
                json={"name": "非法模板", "template": "unknown_tpl"},
            ).status_code
            == 422
        )


def test_windows_cmd_launchers_hygiene_and_trial_isolation():
    prod_bytes = (ROOT / "start-studio.cmd").read_bytes()
    trial_bytes = (ROOT / "start-sandbox-trial.cmd").read_bytes()
    assert not prod_bytes.startswith(b"\xef\xbb\xbf")
    assert not trial_bytes.startswith(b"\xef\xbb\xbf")
    # Windows cmd.exe requires CRLF line endings for UTF-8 (chcp 65001) batch scripts
    assert b"\r\n" in prod_bytes and b"\n" not in prod_bytes.replace(b"\r\n", b"")
    assert b"\r\n" in trial_bytes and b"\n" not in trial_bytes.replace(b"\r\n", b"")

    prod = prod_bytes.decode("utf-8")
    trial = trial_bytes.decode("utf-8")
    for script in (prod, trial):
        assert "chcp 65001 >nul" in script
        assert ".venv\\Scripts\\python.exe" in script
        assert "frontend\\dist\\index.html" in script
        assert "scripts\\init_workspace.py" in script
        assert "backend.app.launcher" in script

    assert "data-trial" in trial
    assert "FINRISK_DATA_DIR" in trial
    assert "--port 18765" in trial
    assert ".env.local" in trial
    # Trial launcher must never copy formal finrisk.db
    assert "data\\finrisk.db" not in trial.lower()
