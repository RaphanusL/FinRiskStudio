from hashlib import sha256
import json

import pytest
from pydantic import ValidationError
import yaml

from scripts.build_psp_pack import Card, NAME, PACK_DIR, compile_pack


def test_official_pack_rebuild_and_manifest():
    source = (PACK_DIR / (NAME + ".yaml")).read_bytes()
    compiled, manifest = compile_pack(source)
    assert compiled == (PACK_DIR / (NAME + ".json")).read_bytes()
    assert manifest == (PACK_DIR / (NAME + ".manifest.json")).read_bytes()
    hashes = json.loads(manifest)
    assert hashes["sha256"] == sha256(compiled).hexdigest()
    for name, expected in hashes["artifacts"].items():
        assert expected == sha256((PACK_DIR / name).read_bytes()).hexdigest()
    items = json.loads(compiled)["items"]
    assert len(items) == hashes["counts"]["card"] == len({row["id"] for row in items})
    assert all(row["payload"]["source_url"] == row["payload"]["sources"][0]["url"]
               and row["payload"]["card_id"] == row["id"] for row in items)


def test_official_pack_coverage_and_dynamic_controls():
    records = json.loads((PACK_DIR / (NAME + ".json")).read_bytes())["items"]
    cards = {row["id"]: row["payload"] for row in records}
    assert {c["jurisdiction"] for c in cards.values() if c["coverage_level"] == "statute_covered"} == {
        "CN", "HK", "SG"}
    assert {"SEA", "INTL", "US-OFAC", "APG", "MENAFATF", "EU-EBA"} == {
        c["jurisdiction"] for c in cards.values() if c["coverage_level"] == "overlay_only"}
    assert {c["normative_force"] for c in cards.values()} == {
        "binding_un_sanctions", "extraterritorial_sanctions", "domestic_hard_law",
        "intergovernmental_soft_law", "correspondent_banking_standard"}
    for key in ["INTL-UNSC-FREEZE", "HK-UNSC-MEASURES", "CN-UNSC-MEASURES", "US-OFAC-NEXUS",
                "US-OFAC-OWNERSHIP", "INTL-FATF-R7", "INTL-FATF-R19"]:
        assert cards[key]["screening_baseline"] == "2026-12-03"
        assert cards[key]["live_screening_required"] is True
    assert "PSN02" in cards["SG-MAS-DPT"]["requires_any_trigger"]
    controls_scope = cards["US-OFAC-CONTROLS"]["requires_any_trigger"]
    assert "报文筛查" in cards["US-OFAC-CONTROLS"]["business_triggers"]
    assert "筛查" in controls_scope and "付款人" not in controls_scope


@pytest.mark.parametrize("invalid", [
    {"coverage_level": "statute_covered", "jurisdiction": "SEA"},
    {"normative_force": "nonbinding_but_mandatory"},
    {"sources": []},
    {"sources": [{"title": "无 URL", "url": "localhost"}]},
    {"business_triggers": []},
    {"screening_baseline": None, "live_screening_required": True},
])
def test_rejects_invalid_official_card(invalid):
    sample = yaml.safe_load((PACK_DIR / (NAME + ".yaml")).read_bytes())["cards"][0]
    with pytest.raises(ValidationError):
        Card.model_validate({**sample, **invalid})
