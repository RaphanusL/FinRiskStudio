"""Pinned public knowledge. Business words retrieve candidate sources, never verdicts."""
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import re

from .db import atomic

PACK = Path(__file__).resolve().parents[2] / "knowledge_packs"
# Catalog annotations are keyed to legal subjects; inputs contain no case IDs or Oracle facts.
TOPICS = [
    ("汇款服务", r"收美元|户收款|远程签约|本地商户收单|代收转付|代收货款", ("HK-F1-MSO-REMITTANCE",)),
    ("主体归属", r"代工厂|加工费|第三方收款|代付工厂", ("CN-F2-ENTITY-MISMATCH-AND-EXCEPTIONS","HK-F1-SVF-DEPOSIT-AND-VA-RIGHTS")),
    ("余额用途", r"留在|余额|随时支用|虚拟账?号|分批付", ("HK-F1-SVF-DEPOSIT-AND-VA-RIGHTS",)),
    ("许可辖区", r"远程签约|境外签约|借牌|套牌", ("HK-P0-UNLICENSED-MSO-AND-PIGGYBACKING","HK-F1-MSO-REMITTANCE")),
    ("收汇额度", r"单笔|协议额度|提额|跨境电商|cn-psp", ("CN-F1-PSP-FX-SCOPE-AND-LIMITS",)),
    ("结算与核验", r"t\s*\+\s*\d|回款方案|对账滞后|跨日挂账|一般贸易", ("CN-F2-TRADE-MODE-SUBSTANTIATION-AND-LAG","CN-F1-PSP-FX-SCOPE-AND-LIMITS")),
    ("出口物项待辨", r"工业配件|光学|受控|传感器|两用物项", ("CN-F3-DUAL-USE-EXPORT",)),
    ("经港实物流", r"经港|香港机场|香港.{0,6}转运", ("HK-F3-TID-STRATEGIC-CONTROL",)),
    ("代理行清算", r"代理行|上游清算|备用通道|主备|清算审查", ("RAIL-F6-DERISKING-AND-OFAC","RAIL-F6-HIGH-FRICTION-CORRIDORS")),
    ("受益人穿透", r"ubo|受益人|持股|尽调补齐", ("HK-F4-AMLO-CDD-THRESHOLDS-AND-EDD","HK-MSO-2025-001")),
    ("贵金属宝石", r"珠宝|钻石|裸钻|dpms", ("HK-F3-DPMS-METALS-AND-STONES",)),
    ("交易商注册边界", r"裸钻|指明现金|未注册.{0,8}(钻石|珠宝)|现金.{0,8}(钻石|珠宝)",
     ("HK-P0-DPMS-UNREGISTERED-CASH-120K","HK-DPMS-2025-001")),
    ("真实补录", r"年底.{0,5}补|倒签|事后补签|尽调补齐", ("HK-P0-FALSE-OR-RETROACTIVE-DOCS",)),
    ("退税差额", r"退税|发票金额|质量返利|credit note", ("TAX-CN-EXPORT-REFUND-2026",)),
    ("留存范围", r"kyc|证件.{0,8}同步|留存|年存好", ("HK-F5-SCOPED-RETENTION-AND-PDPO","CN-F4-AML-DECREE-11-2026","CN-F5-DATA-CROSSBORDER-AND-DSL36")),
    ("换汇抵扣", r"对敲|对冲换汇|进料对口", ("CN-P0-CRYPTO-FX-AND-UNDERGROUND-OFFSET","CN-F2-PROCESSING-TRADE-OFFSET-2023","CN-SPP-SAFE-NETTING-01")),
]


def grams(value):
    for token in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", value.lower()):
        if "\u3400" <= token[0] <= "\u9fff":
            yield from ([token] if len(token) == 1 else (token[i:i + 2] for i in range(len(token)-1)))
        else:
            yield token


def load_pack(conn, directory=PACK):
    directory = Path(directory)
    raw = (directory / "cn-hk-v0.1.0.json").read_bytes()
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if hashlib.sha256(raw).hexdigest() != manifest["sha256"]:
        raise ValueError("知识包 SHA-256 不匹配")
    with atomic(conn):
        for record in json.loads(raw)["items"]:
            row = record["payload"]
            id_ = record["id"]
            blob = json.dumps(record, ensure_ascii=False)
            start = row.get("effective_date") if record["kind"] == "card" else (
                row.get("publication_date") or row.get("decision_date"))
            conn.execute("""INSERT INTO knowledge_items
                (id,jurisdiction,legal_status,effective_from,effective_to,original_verified_date,
                 source_tier,transition_notes,payload_json) VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET jurisdiction=excluded.jurisdiction,
                legal_status=excluded.legal_status,effective_from=excluded.effective_from,
                effective_to=excluded.effective_to,original_verified_date=excluded.original_verified_date,
                source_tier=excluded.source_tier,transition_notes=excluded.transition_notes,
                payload_json=excluded.payload_json""",
                (id_, row["jurisdiction"], record["legal_status"], start, row.get("sunset_date"),
                 record["original_verified_date"], "public_core", record["transition_notes"], blob))
            conn.execute("DELETE FROM knowledge_fts WHERE id=?", (id_,))
            # Index reader-facing text including exceptions, not JSON keys and source URLs.
            index = " ".join([row["title"]] * 3 + [row.get(key, "") for key in
                ("core_rule_and_thresholds","verified_official_facts","architectural_takeaway")]
                + row.get("common_pitfalls", []) + row.get("distinguishing_boundaries", []))
            conn.execute("INSERT INTO knowledge_fts(id,cjk_grams) VALUES(?,?)",
                         (id_, " ".join(grams(index))))


def retrieve(conn, query, *, assessment_date, jurisdictions=None, profile="", limit=6,
             legal_status=None, expand=True):
    day = date.fromisoformat(assessment_date).isoformat()
    if not query.strip() or limit < 1:
        return []
    text = query.casefold()
    profile_text = profile.casefold() if isinstance(profile, str) else json.dumps(profile, ensure_ascii=False).casefold()
    if (expand and re.search(r"英国|阿联酋|英国金融行为监管局|阿联酋央行", text)
            and not re.search(r"香港|境内|内地|大陆|中国|hk-mso|cn-psp", text + profile_text)):
        return []
    weights = Counter()
    reasons = {}
    if expand:
        for name, pattern, ids in TOPICS:
            explicit = re.search(pattern, text)
            if explicit or re.search(pattern, profile_text):
                for i, id_ in enumerate(ids):
                    # Profile is secondary evidence and cannot override explicit user intent.
                    weights[id_] += (10 if explicit else 3) / (1 + i * .12)
                    reasons.setdefault(id_, []).append(name)
    terms = list(dict.fromkeys(grams(query)))[:160]
    expression = " OR ".join('"' + t + '"' for t in terms)
    ranks = {}
    if expression:
        hits = conn.execute("""SELECT id FROM knowledge_fts WHERE knowledge_fts MATCH ?
                               ORDER BY bm25(knowledge_fts),id""", (expression,))
        ranks = {r[0]: n for n, r in enumerate(hits)}
    candidates = list(dict.fromkeys([*weights, *ranks]))
    if not candidates:
        return []
    statuses = [legal_status] if isinstance(legal_status, str) else list(legal_status or ("in_force",))
    clauses = ["source_tier = \'public_core\'", "id IN (" + ",".join("?" * len(candidates)) + ")",
               "legal_status IN (" + ",".join("?" * len(statuses)) + ")",
               "(effective_from <= ? OR (effective_from IS NULL AND original_verified_date <= ?))",
               "(effective_to IS NULL OR effective_to > ?)"]
    params = [*candidates, *statuses, day, day, day]
    if jurisdictions is not None:
        areas = [jurisdictions] if isinstance(jurisdictions, str) else list(jurisdictions)
        clauses.append("jurisdiction IN (" + ",".join("?" * len(areas)) + ")")
        params.extend(areas)
    rows = conn.execute("SELECT * FROM knowledge_items WHERE " + " AND ".join(clauses), params).fetchall()
    payloads = {r["id"]: json.loads(r["payload_json"]) for r in rows}
    # Retain explicitly named technical subjects even within a mixed colloquial question.
    acronyms = set(re.findall(r"(?<![a-z0-9])[a-z]{3,}(?![a-z0-9])", text))
    # An entity type or generic diligence activity alone does not activate unrelated prohibitions.
    acronyms -= {"mso", "psp", "kyc", "bank", "cor", "aml"}
    if expand and weights:
        for r in rows:
            title = payloads[r["id"]]["payload"]["title"].casefold()
            for word in sorted(acronyms):
                if re.search(r"(?<![a-z])" + word + r"(?![a-z])", title):
                    weights[r["id"]] += 6
                    reasons.setdefault(r["id"], []).append(word.upper())
        rows = [r for r in rows if r["id"] in weights]
    role_aliases = {"cn-psp": "中国大陆持牌支付机构", "hk-mso": "香港持牌 MSO", "dpms": "交易商"}
    roles = [label for alias, label in role_aliases.items() if alias in profile_text]
    if isinstance(profile, dict):
        roles.extend(str(x) for x in profile.get("entity_types", []))
    for r in rows:
        entities = payloads[r["id"]]["payload"].get("applies_to_entities", [])
        matched = [role for role in roles if any(role in entity for entity in entities)]
        if expand and matched:
            weights[r["id"]] += 0.25
            reasons.setdefault(r["id"], []).extend(matched)
    rows.sort(key=lambda r: (-weights[r["id"]], ranks.get(r["id"], 999), r["id"]))
    output = []
    for row in rows[:min(6, limit)]:
        item = payloads[row["id"]]
        data = item["payload"]
        primary = data.get("core_rule_and_thresholds") or data.get("verified_official_facts","")
        boundaries = data.get("distinguishing_boundaries") or [
            e["condition"] for e in data.get("scoped_statutory_exceptions", [])]
        output.append(dict(id=row["id"], title=data["title"], jurisdiction=row["jurisdiction"],
                           source_url=data.get("source_url"), legal_status=row["legal_status"],
                           effective_from=row["effective_from"], effective_to=row["effective_to"], original_verified_date=row["original_verified_date"],
                           transition_notes=row["transition_notes"], reasons=reasons.get(row["id"], ["FTS5"]),
                           content=primary, exceptions=boundaries, kind=item["kind"]))
    return output
