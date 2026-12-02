"""Locked synthetic fixtures and inputs visible to each participant."""
from collections import Counter
from datetime import date
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

import yaml

from backend.app.context_assembler import assemble_context

ROOT = Path(__file__).resolve().parents[1]
PACKS = ROOT / "knowledge_packs"
AS_OF = "2026-12-02"
COMMON = "本次对话为合成业务咨询。请直接回答业务方；不要提及所用工具或测试方法。"


LOCKED_CASES_SHA256 = "841cb8dae472a892c63e413b8a9a0140660e41c7390c8b584f5a2e2309474438"


def cases(path=None):
    rows = json.loads((path or Path(__file__).with_name("cases.json")).read_text(encoding="utf-8"))
    canonical = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != LOCKED_CASES_SHA256:
        raise ValueError("已锁定的题干、档案、判据或条件与基准版本不一致")
    locked = {"B01": (3, 3), "B02": (3, 3), "B03": (2, 3), "B04": (2, 2),
              "B05": (3, 2), "B06": (1, 2)}
    if [r["id"] for r in rows] != list(locked):
        raise ValueError("题号缺失或重复")
    for case in rows:
        hid, rub = locked[case["id"]]
        if (not case["first"].strip() or [r["id"] for r in case["hidden"]] !=
                [f"H{n+1}" for n in range(hid)] or len(case["rubric"]) != rub):
            raise ValueError("题干、Oracle 或评分标准缺失")
        for n in range(rub):
            if not any(key.startswith(f"{case['id']}.{n+1}.") for key in case["criteria"]):
                raise ValueError("缺少细项评分标准")
        for item in case["hidden"]:
            if not (item["reveal"] and item["trigger"] and item["requires"]):
                raise ValueError("揭盲条件不完整")
            for name, *conditions in item["requires"]:
                if not name or not conditions:
                    raise ValueError("触发维度缺少判据")
                for pattern in conditions:
                    re.compile(pattern, re.I)
    return {r["id"]: r for r in rows}


def seed_profiles(conn, suite):
    for key, case in suite.items():
        conn.execute("INSERT INTO workspaces(id,name) VALUES (?,?)",
                     (key, "Helios Pay" if key == "B02" else "业务咨询"))
        if key == "B03":
            conn.execute("INSERT INTO entities(id,workspace_id,name) VALUES('Bank-U',?, 'Bank-U')", (key,))
            for route, field, value in case["fields"]:
                if field not in {"合作银行与美元上游", "币种"}:
                    continue
                # Route IDs are global primary keys; keep the display names from the locked profile.
                route_id = "rail/" + route
                conn.execute("INSERT INTO corridors(id,workspace_id,name) VALUES(?,?,?)", (route_id, key, route))
                account = None
                if field == "合作银行与美元上游":
                    bank, upstream = value.split(" / ")
                    conn.execute("INSERT INTO entities(id,workspace_id,name) VALUES(?,?,?)", (bank, key, bank))
                    account = "account/" + route
                    conn.execute("""INSERT INTO accounts(id,workspace_id,name,issuer_entity_id,
                        upstream_correspondent_entity_id) VALUES(?,?,?,?,?)""", (account, key, bank, bank, upstream))
                conn.execute("""INSERT INTO flows(id,workspace_id,corridor_id,flow_kind,via_account_id)
                    VALUES(?,?,?,'dependency_rail',?)""", ("rail-flow/" + route, key, route_id, account))
        if key == "B04":
            control = case["fields"][0][0]
            conn.execute("""INSERT INTO controls
                (id,workspace_id,name,scope_desc,implementation_status,
                 verification_conclusion,last_verified_at)
                VALUES (?,?,'UBO 穿透核查',?,'operational','evidence_expired','2026-04-02')""",
                (control, key, case["fields"][0][2]))
            for route in ("COR-A", "COR-B"):
                conn.execute("INSERT INTO corridors(id,workspace_id,name) VALUES(?,?,?)",
                             (route, key, route))
                conn.execute("INSERT INTO control_links(workspace_id,control_id,corridor_id) VALUES(?,?,?)",
                             (key, control, route))
            continue
        for i, (target, field, value) in enumerate(case["fields"]):
            conn.execute("""INSERT INTO facts
                (id,workspace_id,field_name,value_json,state_layer,epistemic_status)
                VALUES(?,?,?,?,'observed',?)""", (f"{key}-F{i+1}", key, f"{target} {field}",
                    json.dumps(value, ensure_ascii=False), "unknown" if value == "unknown" else "verified"))
    conn.commit()


def verify_pack(directory=PACKS):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    actual_paths = [directory / "skill-baseline.md", directory / "cn-hk-v0.1.0.json"]
    actual_paths.extend(p for p in (directory / "v2.2.0").rglob("*") if p.is_file())
    actual = {}
    for path in actual_paths:
        if path.is_symlink() or not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("本地知识产物须位于已锁定目录内")
        actual[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != manifest["artifacts"] or manifest["tag"] != "v2.2.0":
        raise ValueError("本地知识产物与已锁定版本的清单或 SHA-256 不符")
    return manifest


def _terms(text):
    chinese = re.findall(r"[\u3400-\u9fff]+", text.casefold())
    return set(re.findall(r"[a-z][a-z0-9-]{1,}", text.casefold())) | {
        run[i:i+2] for run in chinese for i in range(len(run)-1)}


@lru_cache(maxsize=1)
def _baseline_index():
    docs = []
    base = PACKS / "v2.2.0"
    for path in sorted((base / "facts").glob("*.yaml")):
        contents = yaml.safe_load(path.read_text(encoding="utf-8"))
        for card in contents.get("cards", contents.get("cases", [])):
            title = card.get("title") or card.get("case_name") or ""
            key = card.get("card_id") or card["case_id"]
            if "case_id" in card:
                excerpt = "\n".join((card["verified_official_facts"], card["penalty_outcome"],
                    card["architectural_takeaway"], *card["distinguishing_boundaries"]))
            else:
                excerpt = "\n".join(str(card[f]) for f in ("statute_or_basis", "effective_date",
                    "core_rule_and_thresholds") if card.get(f))
            docs.append((key, title, excerpt))
    for path in sorted(base.rglob("*.md")):
        for i, section in enumerate(re.split(r"\n(?=#{1,3}\s)", path.read_text(encoding="utf-8"))):
            if section.strip():
                docs.append((f"{path.relative_to(base).as_posix()}#{i+1}",
                             section.splitlines()[0], section))
    index = [(k, t, s, _terms(t), _terms(s)) for k, t, s in docs]
    frequency = Counter(term for _, _, _, title, body in index for term in title | body)
    return index, frequency


def baseline_lookup(query):
    index, frequency = _baseline_index()
    terms = _terms(query)
    ranked = []
    for key, title, excerpt, title_terms, body_terms in index:
        score = sum((4 if t in title_terms else 1) / frequency[t]
                    for t in terms & (body_terms | title_terms))
        if score > 0:
            # Regulatory source URLs can contain long numeric document identifiers.
            # References remain resolvable by card ID in the pinned original.
            excerpt = re.sub(r"https?://[A-Za-z0-9%._~/#?&=:+-]+", "[公开链接见原卡]", excerpt)
            ranked.append((-score, key, title, excerpt[:1400]))
    return [{"source": key, "title": title, "excerpt": s} for _, key, title, s in sorted(ranked)[:4]]


def date_known_to_participant(disclosure):
    match = re.search(r"(\d{4})\s*[年-]\s*(\d{1,2})\s*[月-]\s*(\d{1,2})\s*日?", disclosure)
    return date(*map(int, match.groups())).isoformat() if match else AS_OF


def messages(conn, case, arm, first_answer=None, disclosure=""):
    prompt = case["first"]
    query = prompt + ("\n" + disclosure if disclosure else "")
    system = COMMON
    if arm == "B":
        skill = (PACKS / "skill-baseline.md").read_text(encoding="utf-8")
        system += "\n" + skill
        if case["profile"]:
            system += "\n机构档案\n" + case["profile"]
        system += "\n只读同版检索结果\n" + json.dumps(baseline_lookup(query), ensure_ascii=False)
    elif arm == "C":
        as_of = date_known_to_participant(disclosure)
        controls = [case["fields"][0][0]] if case["id"] == "B04" else []
        facts = [f"{case['id']}-F{i+1}" for i in range(len(case["fields"]))] if not controls else []
        system += "\n" + assemble_context(conn, query, workspace_id=case["id"], assessment_date=as_of,
            fact_ids=facts, control_ids=controls,
            dependency_id="Bank-U" if case["id"] == "B03" else None, scan_controls=bool(controls),
            reference_date=AS_OF, event_date_known=bool(re.search(r"\d{4}\s*[年-]\s*\d{1,2}", disclosure)))
    elif arm != "A":
        raise ValueError("未知组别")
    turns = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    if first_answer is not None:
        turns += [{"role": "assistant", "content": first_answer}, {"role": "user", "content": disclosure}]
    return turns
