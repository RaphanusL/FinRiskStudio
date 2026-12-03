"""Exercise the published proposal contract and synthetic provider responses at the chat boundary."""
from contextlib import closing
import json
from pathlib import Path

import httpx
import pytest

from backend.app.config import Settings
from backend.app.db import open_db
from backend.app.llm_client import DESCRIPTION, LLMClient, MARKER, Proposals, ToolAnswer
from backend.app.proposals import confirm_package, stage_package, start_chat
from evals.run_io import exclusive_run, write_json
from scripts.compare_contracts import compare


FIELDS = {
    "entity": ("name", "entity_kind jurisdiction"),
    "license": ("entity_id license_kind", "scope_desc valid_from valid_to"),
    "account": ("name", "account_kind issuer_entity_id legal_holder_entity_id instruction_controller_entity_id "
                        "upstream_correspondent_entity_id legal_ownership_status setoff_waived_status"),
    "corridor": ("name", "owner_entity_id"),
    "flow": ("corridor_id flow_kind", "from_entity_id to_entity_id via_account_id"),
    "fact": ("field_name value state_layer epistemic_status",
             "entity_id account_id corridor_id flow_id conflict_group_id valid_from valid_to verified_at evidence_ids"),
    "control": ("name scope_desc", "implementation_status verification_conclusion evidence_id last_verified_at "
                                  "review_due_date corridor_ids entity_ids"),
    "evidence": ("description", "status"),
}
ENUMS = {
    "flow_kind": "fund_flow goods_flow contract_relation payment_instruction data_transfer control_authority dependency_rail",
    "state_layer": "planned observed verified_test",
    "epistemic_status": "verified claimed assumed unknown conflicted disproved not_applicable stale",
    "implementation_status": "not_built designed implemented_unverified operational",
    "verification_conclusion": "unverified verified_effective_in_scope deficient evidence_expired",
    "status": "unverified",
}


@pytest.mark.parametrize("model", [Proposals, ToolAnswer])
def test_published_contract(model):
    defs = model.model_json_schema()["$defs"]
    items = defs["Package"]["properties"]["objects"]["items"]
    assert items["discriminator"]["propertyName"] == "kind"
    branches = items["discriminator"]["mapping"]
    assert set(branches) == FIELDS.keys()
    assert {b["$ref"] for b in items["oneOf"]} == set(branches.values())
    for kind, (required, optional) in FIELDS.items():
        branch = defs[branches[kind].split("/")[-1]]
        assert branch["properties"]["kind"]["const"] == kind
        assert set(branch["required"]) == {"kind", "ref", "fields"}
        fields = defs[branch["properties"]["fields"]["$ref"].split("/")[-1]]
        assert branch["additionalProperties"] is fields["additionalProperties"] is False
        assert set(fields["required"]) == set(required.split())
        props = fields["properties"]
        assert set(props) == set(required.split() + optional.split())
        for name in props.keys() & ENUMS.keys():
            values = props[name].get("enum", [props[name].get("const")])
            assert set(values) == set(ENUMS[name].split())


def example():
    values = {
        "license": dict(entity_id="@entity", license_kind="MPI", scope_desc="跨境汇款", valid_to="2027-01-01"),
        "fact": dict(field_name="settlement", value={"days": 1}, entity_id="@entity", flow_id="@flow",
                     evidence_ids=["@evidence"], state_layer="planned", epistemic_status="claimed"),
        "flow": dict(flow_kind="fund_flow", corridor_id="@corridor", via_account_id="@account"),
        "account": dict(name="合成账户", legal_holder_entity_id="@entity"),
        "corridor": dict(name="合成线路", owner_entity_id="@entity"),
        "entity": dict(name="合成签约方"),
        "control": dict(name="核对户名", scope_desc="合成线路", entity_ids=["@entity"], corridor_ids=["@corridor"]),
        "evidence": dict(description="合成会议纪要", status="unverified"),
    }
    return {"assessment_issues": [], "client_advisories": [], "fact_proposals": [{"objects": [
        {"kind": kind, "ref": "@" + kind, "fields": fields} for kind, fields in values.items()]}]}


@pytest.mark.parametrize("strategy", ["delimiter", "tool", "two_step"])
@pytest.mark.parametrize("fault", ["valid", "cross_package", "invented_field", "state_layer", "epistemic_status", "status"])
def test_review_package_over_wire(strategy, fault):
    data = example()
    objects = data["fact_proposals"][0]["objects"]
    by_kind = {obj["kind"]: obj["fields"] for obj in objects}
    if fault == "cross_package":
        data["fact_proposals"].append({"objects": [objects.pop()]})
    elif fault == "invented_field":
        by_kind["account"]["holder_ref"] = by_kind["account"].pop("legal_holder_entity_id")
    elif fault in {"state_layer", "epistemic_status"}:
        by_kind["fact"][fault] = "confirmed"
    elif fault == "status":
        by_kind["evidence"]["status"] = "verified"
    prose = "先核对签约主体。会议纪要所述的次日结算安排仍待核实。"
    def provider(request):
        payload = json.loads(request.content)
        system = payload["messages"][0]["content"]
        msg = {"content": prose, "reasoning_content": "fixture reasoning"}
        if "tools" in payload:
            assert DESCRIPTION in payload["tools"][0]["function"]["description"]
            msg.update(content=None, tool_calls=[{"function": {"name": "propose_changes",
                       "arguments": json.dumps(dict(answer=prose, **data))}}])
        elif DESCRIPTION in system:
            raw = json.dumps(data)
            msg["content"] = raw if strategy == "two_step" else prose + "\n" + MARKER + "\n" + raw
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    with closing(open_db()) as db:
        client = LLMClient(Settings("https://fixture.invalid/v1", "fixture"), db, transport=httpx.MockTransport(provider))
        session, message = start_chat(db, "合成材料")
        result = client.chat([{"role": "user", "content": "合成材料"}], strategy=strategy, provenance="synthetic")
        assert result.calls == (2 if strategy == "two_step" else 1)
        assert result.text == prose
        if fault == "valid":
            assert not result.degraded_mode and result.data == data
            draft = stage_package(db, session, result.data["fact_proposals"][0], message)
            assert db.execute("SELECT count(*) FROM facts").fetchone()[0] == 0
            ids = confirm_package(db, draft)
            assert len(ids) == 8 and db.execute("SELECT entity_id FROM facts").fetchone()[0] == ids["@entity"]
            assert tuple(db.execute("SELECT entity_id,license_kind FROM licenses").fetchone()) == (ids["@entity"], "MPI")
        else:
            assert result.degraded_mode and result.reason == "invalid_response" and result.data == {}


def test_timeout_on_wire(tmp_path, monkeypatch):
    monkeypatch.setenv("FINRISK_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FINRISK_ENDPOINT", "http://127.0.0.1/v1")
    monkeypatch.setenv("FINRISK_MODEL", "fixture")
    monkeypatch.setenv("FINRISK_API_KEY", "fixture-only")
    monkeypatch.delenv("FINRISK_TIMEOUT", raising=False)
    def check(seconds):
        def provider(req):
            assert set(req.extensions["timeout"].values()) == {seconds}
            return httpx.Response(200, json={"choices": [{"message": {"content": "合成答复"}}]})
        with closing(open_db()) as db:
            client = LLMClient(Settings.load(), db, transport=httpx.MockTransport(provider))
            assert not client.chat([{"role": "user", "content": "合成"}]).degraded_mode
    check(180)
    (tmp_path / ".env.local").write_text("FINRISK_TIMEOUT=51.5\n", encoding="utf-8")
    check(51.5)
    monkeypatch.setenv("FINRISK_TIMEOUT", "73")
    check(73)
    for invalid in ("0", "-1", "nan", "inf", "invalid"):
        monkeypatch.setenv("FINRISK_TIMEOUT", invalid)
        with pytest.raises(ValueError):
            Settings.load()


def test_private_output_and_run_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "load", lambda: Settings("http://127.0.0.1/v1", "fixture", data_dir=tmp_path))
    with pytest.raises(ValueError, match="私有子目录"):
        compare(live=True, out=tmp_path.parent, workers=3)
    with exclusive_run(tmp_path / "shared"):
        with pytest.raises(ValueError, match="运行中"):
            compare(live=True, out=tmp_path / "shared", workers=3)
    assert not (tmp_path / "shared/private-results.json").exists()


def test_interrupted_windows_state_replace_keeps_last_checkpoint(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    write_json(path, ["first"])
    replace = Path.replace
    attempts = []
    def busy_once(temp, destination):
        attempts.append(json.loads(destination.read_bytes()))
        if len(attempts) == 1:
            exc = PermissionError("temporarily in use")
            exc.winerror = 5
            raise exc
        return replace(temp, destination)
    monkeypatch.setattr(Path, "replace", busy_once)
    write_json(path, ["first", "second"])
    assert attempts == [["first"], ["first"]]
    assert json.loads(path.read_bytes()) == ["first", "second"]
