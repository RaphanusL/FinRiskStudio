"""Workspace registry, append-only control testing and evidence verification."""

from datetime import date, datetime, timezone
import re
import sqlite3
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from . import impact
from .db import atomic
from .org_profile import (
    ParseDraftInput,
    ProfileCommitInput,
    ProfileDraftPayload,
    RiskControlsInput,
    commit_profile_snapshot,
    get_onboarding_presets,
    get_risk_controls,
    parse_org_profile_draft,
    preview_profile_diff,
    upsert_risk_controls,
)
from .proposals import (
    AccountFields,
    Closed,
    CorridorFields,
    DateText,
    EntityFields,
    FlowFields,
    LicenseFields,
    Package,
    TABLES,
    Text,
    _insert_object,
    _validate_in_workspace,
    guard_profile_write,
    validate_package,
)


def rows(db, sql, params=()):
    return [dict(r) for r in db.execute(sql, params)]


def one(db, sql, params):
    row = db.execute(sql, params).fetchone()
    if row is None:
        raise HTTPException(404, "记录不存在或不属于该工作区")
    return dict(row)


def insert(db, table, fields):
    db.execute(
        f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
        tuple(fields.values()),
    )


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Name(Closed):
    name: Text


class CreateWorkspace(Closed):
    name: Text
    template: Literal["blank", "hk_mso", "hk_sg_hub", "cn_hk_dual_hub"] = "blank"


class Bind(Closed):
    workspace_id: Text


class DefaultWorkspace(Closed):
    is_default: bool


class Evidence(Closed):
    description: Text
    sensitivity: Literal["public", "internal", "confidential", "restricted_str"] = "internal"
    provenance: Literal["local_only", "manually_redacted", "synthetic"] = "local_only"


class Control(Closed):
    name: Text
    scope_desc: Text
    implementation_status: Literal["not_built", "designed", "implemented_unverified", "operational"] = (
        "not_built"
    )
    corridor_ids: list[Text] = []
    entity_ids: list[Text] = []


class Verify(Closed):
    verified_note: Text


class Sample(Closed):
    tested_at: DateText
    test_method: Literal["sampling", "reperformance", "walkthrough", "inquiry_only"]
    sample_size: int | None = None
    scope_covered: Text
    conclusion: Literal["verified_effective_in_scope", "deficient", "inconclusive"]
    evidence_id: Text | None = None
    findings_note: Text
    review_due_date: DateText | None = None


class QuickProfileInput(Closed):
    text: Text


class ApplyPackageInput(Closed):
    package: Package


def _extract_profile_package(text: str) -> dict:
    """Deterministically extract a confirmable FactProposal package from a 1-sentence profile description."""
    raw = text.strip()
    objects: list[dict] = []
    entity_refs: dict[str, str] = {}

    def ensure_entity(key: str, name: str, entity_kind: str, jurisdiction: str | None) -> str:
        if key in entity_refs:
            return entity_refs[key]
        ref = f"@ent_{len(entity_refs) + 1}"
        fields = {"name": name, "entity_kind": entity_kind}
        if jurisdiction:
            fields["jurisdiction"] = jurisdiction
        objects.append({"ref": ref, "kind": "entity", "fields": fields})
        entity_refs[key] = ref
        return ref

    # 1. Licenses & jurisdictions
    lic_idx = 0
    if re.search(r"香港\s*MSO|HK[\s_-]*MSO|\bMSO\b", raw, re.I):
        hk_ref = ensure_entity("HK", "香港持牌主体（MSO）", "licensed_psp", "HK")
        lic_idx += 1
        objects.append({
            "ref": f"@lic_{lic_idx}",
            "kind": "license",
            "fields": {
                "entity_id": hk_ref,
                "license_kind": "HK_MSO",
                "scope_desc": "货币兑换及跨境汇款服务",
            },
        })
    if re.search(r"新加坡\s*(?:MPI|SPI)|SG[\s_-]*(?:MPI|SPI)|\b(?:MPI|SPI)\b", raw, re.I):
        sg_kind = "SG_SPI" if re.search(r"\bSPI\b", raw, re.I) and not re.search(r"\bMPI\b", raw, re.I) else "SG_MPI"
        sg_ref = ensure_entity("SG", f"新加坡持牌主体（{sg_kind.split('_')[1]}）", "licensed_psp", "SG")
        lic_idx += 1
        objects.append({
            "ref": f"@lic_{lic_idx}",
            "kind": "license",
            "fields": {
                "entity_id": sg_ref,
                "license_kind": sg_kind,
                "scope_desc": "跨境汇款及受规管支付服务",
            },
        })
    if re.search(r"境内支付牌照|非银行支付机构|外汇业务名录|境内持牌支付", raw):
        cn_ref = ensure_entity("CN_PSP", "境内持牌支付主体", "licensed_psp", "CN")
        lic_idx += 1
        objects.append({
            "ref": f"@lic_{lic_idx}",
            "kind": "license",
            "fields": {
                "entity_id": cn_ref,
                "license_kind": "CN_PSP",
                "scope_desc": "境内非银行支付及跨境外汇名录业务",
            },
        })
    if re.search(r"外综服|1039|市场采购备案", raw):
        tr_ref = ensure_entity("CN_TRADE", "境内贸易备案主体", "trade_filing_entity", "CN")
        lic_idx += 1
        objects.append({
            "ref": f"@lic_{lic_idx}",
            "kind": "license",
            "fields": {
                "entity_id": tr_ref,
                "license_kind": "CN_1039_WZF",
                "scope_desc": "外综服或 1039 市场采购贸易备案",
            },
        })
    if re.search(r"无牌|暂无金融牌照|暂无牌照|没有牌照|非持牌", raw) and not entity_refs:
        jur = "HK" if "香港" in raw else "SG" if "新加坡" in raw else "CN" if re.search(r"境内|中国|大陆", raw) else None
        ensure_entity("UNLICENSED", "机构运营主体（暂无金融牌照）", "operating_entity", jur)

    # If no license keyword matched, still detect explicit entity/jurisdiction
    if not entity_refs:
        jur = (
            "HK" if "香港" in raw
            else "SG" if "新加坡" in raw
            else "CN" if re.search(r"中国大陆|境内|内地", raw)
            else "EU" if re.search(r"欧盟|欧洲", raw)
            else "GB" if "英国" in raw
            else "US" if "美国" in raw
            else None
        )
        m_name = re.search(r"(?:我司|主体|公司)(?:为|叫|名称是)?([A-Za-z0-9\u4e00-\u9fff]{2,18}(?:公司|主体|科技|支付|香港|新加坡))", raw)
        ent_name = m_name.group(1) if m_name else (f"{jur or '跨境'}业务主体")
        ensure_entity("DEFAULT", ent_name, "operating_entity", jur)

    primary_ent = next(iter(entity_refs.values()))

    # 2. Partner banks & settlement currencies
    currencies: list[str] = []
    for code, pat in (
        ("USD", r"美元|美金|\bUSD\b"),
        ("HKD", r"港币|港元|\bHKD\b"),
        ("EUR", r"欧元|\bEUR\b"),
        ("SGD", r"新币|新加坡元|\bSGD\b"),
        ("CNH", r"离岸人民币|人民币|\bCNH\b|\bCNY\b"),
        ("GBP", r"英镑|\bGBP\b"),
    ):
        if re.search(pat, raw, re.I) and code not in currencies:
            currencies.append(code)

    bank_matches = re.findall(
        r"(?:汇丰|渣打|星展|中银香港|中国银行|恒生|花旗|摩根大通|大华|华侨|招商永隆|香港某银行|新加坡某银行|[A-Za-z\u4e00-\u9fff]{2,10}银行)",
        raw,
    )
    cleaned_banks: list[str] = []
    for b in bank_matches:
        b = re.sub(r"^(?:在|于|通过|开立|开有|合作|拥有|香港的|新加坡的)", "", b).strip()
        if b and b not in cleaned_banks and len(b) >= 3:
            cleaned_banks.append(b)
    if not cleaned_banks and re.search(r"对公账户|银行账户|隔离专户|结算账户|虚拟户|\bVA\b", raw, re.I):
        cleaned_banks.append("香港合作银行" if "香港" in raw else "新加坡合作银行" if "新加坡" in raw else "合作银行")

    acc_refs: list[str] = []
    acc_kind = (
        "va_segregated"
        if re.search(r"隔离|托管|\bVA\b|虚拟户", raw, re.I)
        else "bank_settlement"
    )
    ccy_suffix = f"（{'/'.join(currencies)}）" if currencies else ""
    for idx, bank_name in enumerate(cleaned_banks[:3], 1):
        ref = f"@acc_{idx}"
        acc_refs.append(ref)
        objects.append({
            "ref": ref,
            "kind": "account",
            "fields": {
                "name": f"{bank_name}对公账户{ccy_suffix}",
                "account_kind": acc_kind,
                "legal_holder_entity_id": primary_ent,
                "instruction_controller_entity_id": primary_ent,
                "legal_ownership_status": "unknown",
                "setoff_waived_status": "unknown",
            },
        })

    if currencies:
        objects.append({
            "ref": "@fact_ccy",
            "kind": "fact",
            "fields": {
                "entity_id": primary_ent,
                "account_id": acc_refs[0] if acc_refs else None,
                "field_name": "settlement_currencies",
                "value": currencies,
                "state_layer": "observed",
                "epistemic_status": "claimed",
            },
        })

    pkg = {"objects": objects}
    validate_package(pkg)
    return pkg


MODELS = {
    "entities": EntityFields,
    "licenses": LicenseFields,
    "accounts": AccountFields,
    "corridors": CorridorFields,
    "flows": FlowFields,
    "evidences": Evidence,
    "controls": Control,
}


def register_governance(db, store=None, adapter=None):
    api = APIRouter(prefix="/api")

    @api.get("/onboarding/presets")
    async def onboarding_presets():
        return {"presets": get_onboarding_presets()}

    @api.post("/workspaces")
    async def create(form: CreateWorkspace):
        wid = uuid4().hex
        with atomic(db()):
            db().execute(
                "INSERT INTO workspaces(id,name,onboarding_completed,unlicensed_elsewhere_declared) VALUES (?,?,0,1)",
                (wid, form.name.strip()),
            )
        return {
            "id": wid,
            "name": form.name.strip(),
            "template": form.template,
            "onboarding_completed": 0,
            "active_snapshot_id": None,
            "unlicensed_elsewhere_declared": 1,
        }

    @api.post("/workspaces/{wid}/onboarding/parse-draft")
    async def parse_draft(wid: str, form: ParseDraftInput):
        one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
        return await parse_org_profile_draft(db(), wid, form, store=store, adapter=adapter)

    @api.post("/workspaces/{wid}/profile-snapshot/preview-diff")
    async def profile_preview_diff(wid: str, form: ProfileDraftPayload):
        return preview_profile_diff(db(), wid, form)

    @api.post("/workspaces/{wid}/profile-snapshot/commit")
    async def profile_commit(wid: str, form: ProfileCommitInput):
        return commit_profile_snapshot(db(), wid, form)

    @api.get("/workspaces/{wid}/profile-snapshots")
    async def list_profile_snapshots(wid: str):
        one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
        return rows(
            db(),
            """SELECT snapshot_id, workspace_id, revision_no, effective_date, display_label,
                      snapshot_sha256, change_basis, created_at
               FROM org_profile_snapshots WHERE workspace_id=? ORDER BY revision_no DESC""",
            (wid,),
        )

    @api.get("/workspaces/{wid}/profile-snapshots/{snapshot_id}")
    async def get_profile_snapshot(wid: str, snapshot_id: str):
        return one(
            db(),
            "SELECT * FROM org_profile_snapshots WHERE workspace_id=? AND snapshot_id=?",
            (wid, snapshot_id),
        )

    @api.get("/workspaces/{wid}/risk-controls")
    async def read_risk_controls(wid: str):
        return get_risk_controls(db(), wid)

    @api.put("/workspaces/{wid}/risk-controls")
    async def write_risk_controls(wid: str, form: RiskControlsInput):
        return upsert_risk_controls(db(), wid, form)

    @api.patch("/workspaces/{wid}")
    async def rename(wid: str, form: Name):
        with atomic(db()):
            if not db().execute("UPDATE workspaces SET name=? WHERE id=?", (form.name.strip(), wid)).rowcount:
                raise HTTPException(404, "工作区不存在")
        return {"id": wid}

    @api.post("/workspaces/{wid}/default")
    async def set_default(wid: str, form: DefaultWorkspace):
        with atomic(db()):
            one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
            if form.is_default:
                db().execute("UPDATE workspaces SET is_default=0 WHERE is_default=1 AND id<>?", (wid,))
                db().execute("UPDATE workspaces SET is_default=1 WHERE id=?", (wid,))
            else:
                db().execute("UPDATE workspaces SET is_default=0 WHERE id=?", (wid,))
        return {"id": wid, "is_default": 1 if form.is_default else 0}

    @api.post("/sessions/{sid}/bind")
    async def bind(sid: str, form: Bind):
        with atomic(db()):
            session = one(db(), "SELECT workspace_id FROM sessions WHERE id=?", (sid,))
            if session["workspace_id"] not in (None, form.workspace_id):
                raise HTTPException(409, "会话已绑定其他工作区")
            db().execute("UPDATE sessions SET workspace_id=? WHERE id=?", (form.workspace_id, sid))
        return {"workspace_id": form.workspace_id}

    @api.get("/workspaces/{wid}/records")
    async def records(wid: str):
        one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
        result = {
            table: rows(db(), f"SELECT * FROM {table} WHERE workspace_id=? ORDER BY rowid", (wid,))
            for table in (*TABLES.values(), "control_tests", "control_links")
        }
        result["control_impacts"] = impact.scan_control_impacts(db(), wid, date.today().isoformat())
        result["upstream_gaps"] = rows(
            db(),
            """
            SELECT c.id corridor_id,f.id flow_id,
            CASE WHEN f.via_account_id IS NULL THEN 'missing_via_account'
                 ELSE 'missing_upstream_correspondent' END reason
            FROM corridors c LEFT JOIN flows f ON f.corridor_id=c.id AND
              f.flow_kind IN ('fund_flow','dependency_rail','payment_instruction')
            LEFT JOIN accounts a ON a.id=f.via_account_id
            WHERE c.workspace_id=? AND a.upstream_correspondent_entity_id IS NULL""",
            (wid,),
        )
        return result

    @api.post("/workspaces/{wid}/controls/{cid}/tests")
    async def sample(wid: str, cid: str, form: Sample):
        fields = form.model_dump(exclude={"review_due_date"})
        key = uuid4().hex
        with atomic(db()):
            control = one(db(), "SELECT * FROM controls WHERE workspace_id=? AND id=?", (wid, cid))
            if form.review_due_date and form.review_due_date < form.tested_at:
                raise HTTPException(409, "复核日早于测试日")
            insert(db(), "control_tests", dict(id=key, workspace_id=wid, control_id=cid, **fields))
            if not control["last_verified_at"] or form.tested_at >= control["last_verified_at"][:10]:
                db().execute(
                    """UPDATE controls SET verification_conclusion=?, evidence_id=?,
                    last_verified_at=?,review_due_date=? WHERE id=?""",
                    (form.conclusion, form.evidence_id, form.tested_at, form.review_due_date, cid),
                )
        return {"id": key}

    @api.post("/workspaces/{wid}/evidences/{eid}/verify")
    async def verify(wid: str, eid: str, form: Verify):
        with atomic(db()):
            one(db(), "SELECT id FROM evidences WHERE workspace_id=? AND id=?", (wid, eid))
            db().execute(
                "UPDATE evidences SET status='verified',verified_at=?,verified_note=? WHERE id=?",
                (now(), form.verified_note.strip(), eid),
            )
        return {"status": "verified"}

    @api.post("/workspaces/{wid}/evidences/{eid}/{transition}")
    async def evidence_state(wid: str, eid: str, transition: Literal["expire", "withdraw"]):
        status = {"expire": "expired", "withdraw": "withdrawn"}[transition]
        with atomic(db()):
            one(db(), "SELECT id FROM evidences WHERE workspace_id=? AND id=?", (wid, eid))
            db().execute("UPDATE evidences SET status=? WHERE id=?", (status, eid))
        return {"status": status}

    def save(wid, table, body, key=None):
        if table not in MODELS:
            raise HTTPException(404, "档案类别不存在")
        model = MODELS[table]
        with atomic(db()):
            if table in ("entities", "licenses", "accounts"):
                guard_profile_write(db(), wid, editing=key is not None)
            old = one(db(), f"SELECT * FROM {table} WHERE workspace_id=? AND id=?", (wid, key)) if key else {}
            merged = {k: v for k, v in old.items() if k in model.model_fields}
            try:
                fields = model.model_validate(merged | body).model_dump()
            except ValidationError:
                raise HTTPException(422, "请检查档案字段、日期和必填项")
            links = {k: fields.pop(k) for k in ("corridor_ids", "entity_ids") if k in fields}
            if table == "corridors" and fields.get("owner_entity_id"):
                if not db().execute(
                    "SELECT 1 FROM entities WHERE workspace_id=? AND id=? AND is_active=1",
                    (wid, fields["owner_entity_id"]),
                ).fetchone():
                    raise HTTPException(409, "所引用的主体不存在或已停用，仅允许引用当前工作区已启用主体")
            if table == "flows":
                if not db().execute(
                    "SELECT 1 FROM corridors WHERE workspace_id=? AND id=?",
                    (wid, fields["corridor_id"]),
                ).fetchone():
                    raise HTTPException(409, "所引用的业务路径不存在或不属于当前工作区")
                for col in ("from_entity_id", "to_entity_id"):
                    if fields.get(col) and not db().execute(
                        "SELECT 1 FROM entities WHERE workspace_id=? AND id=? AND is_active=1",
                        (wid, fields[col]),
                    ).fetchone():
                        raise HTTPException(409, "所引用的主体不存在或已停用，仅允许引用当前工作区已启用主体")
                if fields.get("via_account_id") and not db().execute(
                    "SELECT 1 FROM accounts WHERE workspace_id=? AND id=? AND is_active=1",
                    (wid, fields["via_account_id"]),
                ).fetchone():
                    raise HTTPException(409, "所引用的通道账户不存在或已停用，仅允许引用当前工作区已启用通道")
            if key:
                if table == "evidences" and fields["description"] != old["description"]:
                    fields.update(status="unverified", verified_at=None, verified_note=None)
                coverage_changed = False
                for name, values in links.items():
                    if name in body:
                        column = name[:-1]
                        previous = {
                            r[0]
                            for r in db().execute(
                                f"SELECT {column} FROM control_links WHERE control_id=? AND {column} IS NOT NULL",
                                (key,),
                            )
                        }
                        coverage_changed |= set(values) != previous
                if table == "controls" and (
                    coverage_changed
                    or fields["scope_desc"] != old["scope_desc"]
                    or fields["implementation_status"] != old["implementation_status"]
                ):
                    fields.update(
                        verification_conclusion="unverified",
                        evidence_id=None,
                        last_verified_at=None,
                        review_due_date=None,
                    )
                db().execute(
                    f"UPDATE {table} SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
                    (*fields.values(), key),
                )
            else:
                key = uuid4().hex
                insert(db(), table, dict(id=key, workspace_id=wid, **fields))
            for name, values in links.items():
                if name not in body:
                    continue
                column = name[:-1]
                db().execute(f"DELETE FROM control_links WHERE control_id=? AND {column} IS NOT NULL", (key,))
                for value in values:
                    insert(db(), "control_links", {"workspace_id": wid, "control_id": key, column: value})
        return {"id": key}

    @api.post("/workspaces/{wid}/quick-extract")
    async def quick_extract(wid: str, form: QuickProfileInput):
        one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
        pkg = _extract_profile_package(form.text)
        return {"workspace_id": wid, "package": pkg}

    @api.post("/workspaces/{wid}/apply-package")
    async def apply_package(wid: str, form: ApplyPackageInput):
        one(db(), "SELECT id FROM workspaces WHERE id=?", (wid,))
        package = form.package.model_dump(exclude_none=True)
        with atomic(db()):
            _validate_in_workspace(db(), wid, package)
            ids = {obj["ref"]: uuid4().hex for obj in package["objects"]}
            for kind in TABLES:
                for obj in package["objects"]:
                    if obj["kind"] == kind:
                        _insert_object(db(), wid, obj, ids)
        return {"workspace_id": wid, "resolved_refs": ids}

    @api.delete("/workspaces/{wid}/flows/{key}")
    async def delete_flow(wid: str, key: str):
        with atomic(db()):
            try:
                deleted = db().execute("DELETE FROM flows WHERE workspace_id=? AND id=?", (wid, key))
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "路径已被事实、评估或变更排查引用，不能删除") from exc
            if not deleted.rowcount:
                raise HTTPException(404, "业务路径不存在")
        return {"id": key}

    @api.post("/workspaces/{wid}/{table}")
    async def add(wid: str, table: str, body: dict):
        return save(wid, table, body)

    @api.patch("/workspaces/{wid}/{table}/{key}")
    async def edit(wid: str, table: str, key: str, body: dict):
        return save(wid, table, body, key)

    return api
