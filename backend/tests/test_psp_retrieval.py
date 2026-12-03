import json
import shutil

import pytest

from backend.app.context_assembler import assemble_context
from backend.app.db import MIGRATIONS, open_db
from backend.app.knowledge import PACK, PACK_FILES, jurisdiction_scope, load_pack, retrieve
from scripts.measure_psp_retrieval import measure


@pytest.fixture
def db():
    conn = open_db()
    load_pack(conn)
    yield conn
    conn.close()


def test_overlay_cannot_supply_domestic_coverage(db):
    query = "香港、新加坡、越南、英国、阿联酋和印尼的美元收单"
    areas, uncovered = jurisdiction_scope(db, query, "2026-12-03")
    assert uncovered == ["AE", "GB", "ID", "VN"]
    assert {"HK", "SG", "SEA", "INTL", "US-OFAC", "EU-EBA", "APG", "MENAFATF"} <= areas
    db.execute("UPDATE knowledge_items SET jurisdiction='VN' WHERE jurisdiction='SEA'")
    assert "VN" in jurisdiction_scope(db, "越南", "2026-12-03")[1]
    db.execute("DELETE FROM knowledge_items WHERE jurisdiction='SG' AND coverage_level='statute_covered'")
    assert "SG" in jurisdiction_scope(db, "新加坡", "2026-12-03")[1]


@pytest.mark.parametrize("places,expected", [
    ("VN、GB/AE、ID", {"VN", "GB", "AE", "ID"}),
    ("内地及香港", set()),
    ("VA 虚拟账户", set()),
    ("法域：PE", {"PE"}),
])
def test_mentions_and_no_phantom_hyphenated_countries(db, places, expected):
    assert set(jurisdiction_scope(db, places, "2026-12-03")[1]) == expected


def test_us_overlay_is_signal_gated_and_context_labels_reach_model(db):
    def context(q):
        msg = assemble_context(db, q, workspace_id="none", assessment_date="2026-12-03")
        return json.loads(msg.split("本地只读资料\n", 1)[1])

    plain = context("越南当地钱包收单牌照")
    assert plain["uncovered_jurisdictions"] == ["VN"]
    assert {"SEA", "APG", "INTL"} <= {r["jurisdiction"] for r in plain["public_sources"]}
    assert "US-OFAC" not in {r["jurisdiction"] for r in plain["public_sources"]}
    assert all(r["coverage_level"] == "overlay_only" for r in plain["public_sources"])
    queried = context("新加坡跨境支付法下客户资金保障；美元代理行对越南嵌套账户的尽调")
    sources = queried["public_sources"]
    assert {"SG", "SEA", "APG", "INTL", "US-OFAC"} <= {r["jurisdiction"] for r in sources}
    assert {"domestic_hard_law", "intergovernmental_soft_law",
            "correspondent_banking_standard"} <= {r["normative_force"] for r in sources}
    assert all("business_triggers" not in r for r in sources)
    assert any(r["business_triggers"] for r in retrieve(
        db, "新加坡客户资金保障", assessment_date="2026-12-03") if r["jurisdiction"] == "SG")
    assert queried["uncovered_jurisdictions"] == ["VN"]
    assert len(sources) + len(queried["pending_or_consultation_notices"]) <= 8


def test_product_evidence_is_selective_and_two_way_data_rules_survive(db):
    suite = json.loads((PACK.parent / "evals/psp_cases.json").read_bytes())
    ids = {}
    for scenario in suite["cases"]:
        text = assemble_context(db, scenario["question"], workspace_id="checks",
                                assessment_date=suite["assessment_date"])
        body = json.loads(text.split("本地只读资料\n", 1)[1])
        ids[scenario["id"]] = {r["id"] for r in body["public_sources"]}
    assert {"US-BIS-EXPORT", "US-OFAC-NEXUS"} <= ids["P02"]
    assert {"US-BIS-EXPORT", "US-OFAC-CONTROLS"} <= ids["P03"]
    assert {"HK-P0-FALSE-OR-RETROACTIVE-DOCS", "SG-MAS-AML"} <= ids["P04"]
    assert "SG-MAS-DPT" not in ids["P04"] and not any("FSIE" in card for card in ids["P04"])
    assert {"HK-F5-SCOPED-RETENTION-AND-PDPO", "SG-MAS-AML",
            "CN-F5-DATA-CROSSBORDER-AND-DSL36"} <= ids["P05"]
    assert "SG-MAS-DPT" in {r["id"] for r in retrieve(db, "新加坡 PSN02 数字支付代币客户尽调",
                                                       assessment_date=suite["assessment_date"])}


def test_new_pack_tampering_fails_before_old_rows_are_written(tmp_path):
    for pack, manifest in PACK_FILES:
        shutil.copyfile(PACK / pack, tmp_path / pack)
        shutil.copyfile(PACK / manifest, tmp_path / manifest)
    (tmp_path / PACK_FILES[1][0]).write_text("{}", encoding="utf-8")
    db = open_db()
    with pytest.raises(ValueError, match="SHA-256"):
        load_pack(db, tmp_path)
    assert not db.execute("SELECT id FROM knowledge_items").fetchall()
    db.close()


def test_existing_index_is_searchable_immediately_after_migration(tmp_path, monkeypatch):
    import backend.app.db as kernel

    old = tmp_path / "migrations"
    old.mkdir()
    for path in sorted(MIGRATIONS.glob("*.sql"))[:2]:
        shutil.copyfile(path, old / path.name)
    monkeypatch.setattr(kernel, "MIGRATIONS", old)
    path = tmp_path / "sample.sqlite"
    before = open_db(path)
    item = json.loads((PACK / PACK_FILES[0][0]).read_bytes())["items"][0]
    before.execute("""INSERT INTO knowledge_items(id,jurisdiction,legal_status,original_verified_date,payload_json)
        VALUES (?,'CN','in_force','2026-11-30',?)""", (item["id"], json.dumps(item)))
    before.execute("INSERT INTO knowledge_fts(id,cjk_grams) VALUES (?, '受益')", (item["id"],))
    before.commit()
    before.close()
    monkeypatch.setattr(kernel, "MIGRATIONS", MIGRATIONS)
    after = open_db(path)
    try:
        hit, = retrieve(after, "中国受益", assessment_date="2026-12-02")
        assert (hit["id"], hit["coverage_level"]) == (item["id"], "statute_covered")
        load_pack(after)
        assert after.execute("SELECT title FROM knowledge_fts WHERE id=?", (item["id"],)).fetchone()[0]
    finally:
        after.close()


def test_quota_vs_plain_and_frozen_holdout():
    data = measure()
    assert data["quota"]["hits"] >= data["plain"]["hits"]
    for row in data["rows"]:
        assert row["uncovered"] == row["actual_uncovered"]
        assert len(row["plain"]["returned"]) == len(row["quota"]["returned"])
