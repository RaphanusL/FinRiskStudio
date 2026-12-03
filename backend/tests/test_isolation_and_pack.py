import hashlib
import json
from pathlib import Path
import shutil
import sys
import subprocess
import os

import pytest

from backend.app.config import DEFAULT_DATA, Settings, validate_data_dir
from backend.app.db import open_db
from backend.app.knowledge import PACK, load_pack, retrieve
from scripts.build_knowledge_pack import BASELINE, CDD, COMMIT, DRAFT, MLO, TID
from scripts.check_isolation import scan


@pytest.mark.parametrize("marker", ["directory","gitfile","bare"])
def test_private_root_refuses_git(tmp_path, marker):
    if marker == "directory":
        (tmp_path/".git").mkdir()
    elif marker == "gitfile":
        (tmp_path/".git").write_text("gitdir: ../metadata")
    else:
        (tmp_path/"objects").mkdir()
        (tmp_path/"HEAD").write_text("ref: refs/heads/main")
    data = tmp_path / "nested" / "not-created"
    with pytest.raises(ValueError):
        open_db(data / "data.db")
    script = PACK.parent / "scripts/check_isolation.py"
    run = subprocess.run([sys.executable, "-B", str(script)], capture_output=True,
                         env={**os.environ, "FINRISK_DATA_DIR":str(data)})
    assert run.returncode != 0
    assert not data.exists()


def test_project_refs_and_data_defaults(tmp_path):
    assert DEFAULT_DATA == PACK.parent.parent / "data"
    assert validate_data_dir(DEFAULT_DATA) == DEFAULT_DATA.resolve()
    path = tmp_path / "FinRisk_Studio_总体规划与任务书.md"
    path.write_text("workbench" + "2.0", encoding="utf-8")
    assert scan(tmp_path) == [path.name]
    with pytest.raises(ValueError):
        validate_data_dir(PACK / "db")


def test_initialize_creates_blank_config_and_preserves_edits(tmp_path, monkeypatch, capsys):
    from scripts.init_workspace import initialize

    data = tmp_path / "private"
    config = data / ".env.local"
    monkeypatch.setenv("FINRISK_DATA_DIR", str(data))
    initialize()
    assert str(config) in capsys.readouterr().out
    settings = [line for line in config.read_text(encoding="utf-8").splitlines()
                if line and not line.startswith("#")]
    assert settings == ["FINRISK_ENDPOINT=", "FINRISK_MODEL=", "FINRISK_API_KEY=", "FINRISK_BLACKLIST="]

    edited = b"# operator settings\r\nFINRISK_MODEL=fixture-only\r\n"
    config.write_bytes(edited)
    initialize()
    assert str(config) in capsys.readouterr().out
    assert config.read_bytes() == edited


def test_config_priority_without_secret_in_repr(tmp_path, monkeypatch):
    monkeypatch.setenv("FINRISK_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("FINRISK_API_KEY", raising=False)
    monkeypatch.delenv("FINRISK_ENDPOINT", raising=False)
    (tmp_path / ".env.local").write_text("FINRISK_ENDPOINT=http://127.0.0.1:11434/v1\n"
               "FINRISK_MODEL=local-old\nFINRISK_API_KEY=synthetic-password", encoding="utf8")
    monkeypatch.setenv("FINRISK_MODEL","local-new")
    config = Settings.load()
    assert config.model == "local-new" and config.api_key == "synthetic-password"
    assert config.api_key not in repr(config)


def test_manifest_sources_and_patches():
    manifest = json.loads((PACK/"manifest.json").read_bytes())
    assert manifest["source_commit"] == COMMIT and len(manifest["patches"]) == 4
    for name, sha in manifest["artifacts"].items():
        assert sha == hashlib.sha256((PACK / name).read_bytes()).hexdigest()
    items = json.loads((PACK/"cn-hk-v0.1.0.json").read_bytes())["items"]
    assert len(items) == len({x["id"] for x in items}) == 48
    assert sum(x["kind"] == "case" for x in items) == 12
    assert all(x["original_verified_date"] == BASELINE for x in items)
    rows = {x["id"]: x for x in items}
    assert "第5C部" in rows["HK-DPMS-2025-001"]["payload"]["matched_provisions"][0]
    assert rows[MLO]["payload"]["source_url"].endswith("/cap163")
    assert rows[MLO]["payload"]["effective_date"] is rows[TID]["payload"]["effective_date"] is None
    assert rows[CDD]["payload"]["source_url"].endswith("AMLO_Guideline_zh_TW.pdf")
    assert rows[DRAFT]["legal_status"] == "consultation" and "2026-12-01" in rows[DRAFT]["transition_notes"]


def test_tamper_and_duplicate_load(tmp_path):
    shutil.copyfile(PACK/"manifest.json", tmp_path/"manifest.json")
    dest = tmp_path/"cn-hk-v0.1.0.json"
    dest.write_bytes(b"{}")
    conn = open_db()
    with pytest.raises(ValueError):
        load_pack(conn, tmp_path)
    assert not conn.execute("SELECT * FROM knowledge_items").fetchall()
    load_pack(conn)
    load_pack(conn)
    expected = sum(len(json.loads((PACK / name).read_bytes())["items"])
                   for name in ("cn-hk-v0.1.0.json", "psp-intl-v0.2.0.json"))
    assert conn.execute("SELECT count(*) FROM knowledge_fts").fetchone()[0] == expected


def test_scope_time_and_no_hidden_route():
    conn = open_db()
    load_pack(conn)
    get = lambda q, **opts: {r["id"] for r in retrieve(conn,q,assessment_date="2026-12-02",**opts)}
    assert TID not in get("华南工业配件单笔收汇")
    assert TID in get("华南工业配件单笔收汇，受控光学传感器经香港机场转运")
    assert DRAFT not in get("1039")
    assert DRAFT in get("1039", legal_status="consultation", jurisdictions=["CN"])
    assert not get("当地收单", jurisdictions=["UK","AE"])
    assert not get("英国本地商户收单的资本金是多少？")
    assert any("FSIE" in s for s in get("工业配件与 FSIE 的适用范围"))
    assert all(r["jurisdiction"] == "HK" for r in retrieve(conn, "尽调与税",
        assessment_date="2026-12-02", jurisdictions=["HK"], profile={"entity_types":["香港持牌 MSO"]}))
    past = retrieve(conn,"退税和 KYC 留存",assessment_date="2025-10-15")
    assert all(x["id"] not in {"TAX-CN-EXPORT-REFUND-2026","CN-F4-AML-DECREE-11-2026"} for x in past)
