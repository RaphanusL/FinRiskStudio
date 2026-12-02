"""Pinned public knowledge. Business words retrieve candidate sources, never verdicts."""
from datetime import date
import hashlib
import json
from pathlib import Path
import re

from .db import atomic

PACK = Path(__file__).resolve().parents[2] / "knowledge_packs"
# Expand legal concepts into searchable source language. No mapping to answers or card IDs.
TOPICS = (
    ("收款", "付款", "收付", "汇款", "跨境汇款"),
    ("代收", "代付", "第三方收付", "委托收款", "收汇主体"),
    ("虚拟账户", "虚拟账号", "余额", "储值支付工具"),
    ("无牌", "借牌", "套牌", "无牌经营"),
    ("收单", "属地经营", "牌照范围", "跨境汇款"),
    ("收汇", "单笔限额", "支付机构外汇业务"),
    ("账期", "回款", "挂账", "对账", "时间差"),
    ("转运", "转口", "过境", "战略物品"),
    ("两用物项", "出口管制", "受控物项"),
    ("代理行", "清算行", "代理银行", "银行通道"),
    ("ubo", "实益拥有人", "受益所有人", "受益人穿透"),
    ("珠宝", "钻石", "宝石", "dpms"),
    ("补签", "补录", "倒签", "事后补造"),
    ("返利", "出口退税", "退税", "差额举证"),
    ("kyc", "身份资料", "尽职调查", "记录留存"),
    ("市场采购", "外综服", "1039"),
    ("地下钱庄", "对敲", "私下换汇", "地下对敲"),
)
NOTICE_STATUSES = ("consultation", "upcoming", "pending", "pending_effective")


def _region_aliases():
    names = {}
    for line in Path(__file__).with_name("region_names.tsv").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        code, chinese, english = line.split("\t")
        names[chinese] = names[english.casefold()] = code
    names.update(dict.fromkeys(("境内", "内地", "大陆", "深圳", "cn-psp"), "CN"))
    names.update(dict.fromkeys(("香港", "经港", "hong kong", "hk-mso"), "HK"))
    names.update({"沙特": "SA", "阿联酋": "AE", "澳门": "MO", "台湾": "TW",
                  "uk": "GB", "uae": "AE", "欧盟": "EU", "ofac": "EXTRATERRITORIAL"})
    return names


REGIONS = _region_aliases()
REGION_PATTERN = re.compile("|".join(
    re.escape(name) if not name.isascii() else r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])"
    for name in sorted(REGIONS, key=len, reverse=True)))


def jurisdiction_scope(conn, query):
    catalog = {r[0] for r in conn.execute(
        "SELECT DISTINCT jurisdiction FROM knowledge_items WHERE source_tier='public_core'")}
    covered = {area for label in catalog for area in label.split("-")}
    mentioned = {REGIONS[m[0]] for m in REGION_PATTERN.finditer(query.casefold())}
    # Unqualified two-letter strings such as VA and PE also denote financial concepts.
    mentioned.update(re.findall(r"(?:法域|司法辖区|jurisdiction)\s*[:：=]?\s*([A-Z]{2})\b", query))
    if any(term in query.casefold() for term in ("代理行", "代理银行", "制裁", "us person")):
        mentioned.add("EXTRATERRITORIAL")
    available = mentioned & covered
    allowed = {label for label in catalog if available.intersection(label.split("-"))}
    return (allowed if mentioned else catalog), sorted(mentioned - covered)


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
    areas, _ = jurisdiction_scope(conn, query)
    if jurisdictions is not None:
        areas &= {jurisdictions} if isinstance(jurisdictions, str) else set(jurisdictions)
    if not areas:
        return []
    statuses = ((legal_status,) if isinstance(legal_status, str) else
                ("in_force",) if legal_status is None else tuple(legal_status))
    if not statuses:
        return []
    text = query.casefold()
    profile_text = profile if isinstance(profile, str) else json.dumps(profile, ensure_ascii=False)
    profile_text = profile_text.casefold()
    concepts = [group for group in TOPICS if any(term in text for term in group)] if expand else []
    profile_concepts = [group for group in TOPICS if group not in concepts and
                        any(term in profile_text for term in group)] if expand else []

    def matches(words):
        terms = list(dict.fromkeys(grams(words)))[:240]
        if not terms:
            return {}
        expression = " OR ".join('"' + t + '"' for t in terms)
        return dict(conn.execute("SELECT id, -bm25(knowledge_fts) FROM knowledge_fts "
                                 "WHERE knowledge_fts MATCH ?", (expression,)))

    scores = matches(query)
    for groups, factor in ((concepts, .65), (profile_concepts, .15)):
        if groups:
            extra = matches(" ".join(term for group in groups for term in group))
            for key, value in extra.items():
                scores[key] = scores.get(key, 0) + factor * value
    if not scores:
        return []
    best_score = max(scores.values())
    rows = conn.execute("SELECT * FROM knowledge_items WHERE source_tier='public_core' "
                        "AND (effective_to IS NULL OR effective_to > ?)", (day,))
    ranked = []
    for row in rows:
        key = row["id"]
        if row["jurisdiction"] not in areas or key not in scores:
            continue
        item = json.loads(row["payload_json"])
        data = item["payload"]
        status = row["legal_status"]
        start = row["effective_from"]
        if status == "in_force" and start and start > day:
            status = "pending_effective"
        if status not in statuses:
            continue
        if status in NOTICE_STATUSES:
            known_since = data.get("publication_date") or row["original_verified_date"]
        else:
            known_since = start or row["original_verified_date"]
        if known_since > day:
            continue
        score = scores[key]
        title = data["title"].casefold()
        if status in NOTICE_STATUSES and score < best_score * .32:
            continue
        if any(group[-1] in title for group in concepts):
            score += best_score * .6
        ranked.append((score, key, row, item, status))
    floor = max((r[0] for r in ranked), default=0) * .32
    ranked = sorted((r for r in ranked if r[0] >= floor), key=lambda r: (-r[0], r[1]))
    output = []
    for _, _, row, item, status in ranked[:min(6, limit)]:
        data = item["payload"]
        primary = data.get("core_rule_and_thresholds") or "\n".join(
            data[k] for k in ("verified_official_facts", "penalty_outcome", "architectural_takeaway")
            if data.get(k))
        boundaries = data.get("distinguishing_boundaries") or [
            e["condition"] for e in data.get("scoped_statutory_exceptions", [])]
        notes = row["transition_notes"] or ""
        if any(stamp > day for stamp in re.findall(r"\d{4}-\d{2}-\d{2}", notes)):
            notes = ""
        output.append(dict(id=row["id"], title=data["title"], jurisdiction=row["jurisdiction"],
                           source_url=data.get("source_url"), legal_status=status,
                           effective_from=row["effective_from"], effective_to=row["effective_to"], original_verified_date=row["original_verified_date"],
                           transition_notes=notes, reasons=["FTS5 BM25"],
                           content=primary, exceptions=boundaries, kind=item["kind"]))
    return output
