"""Pinned public knowledge. Business words retrieve candidate sources, never verdicts."""
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import yaml

from .db import atomic

PACK = Path(__file__).resolve().parents[2] / "knowledge_packs"
# Expand legal concepts into searchable source language. No mapping to answers or card IDs.
TOPICS = (
    ("收款", "付款", "收付", "汇款", "跨境汇款"),
    ("代收", "代付", "第三方收付", "委托收款", "收汇主体"),
    ("虚拟户", "虚拟账户", "虚拟账号", "余额", "储值支付工具"),
    ("无牌", "借牌", "套牌", "无牌经营"),
    ("收单", "属地经营", "牌照范围", "跨境汇款"),
    ("远程签", "本地商户", "当地持牌", "持牌合作", "mvts", "汇款及价值转移服务"),
    ("收汇", "单笔限额", "单笔承做上限", "支付机构外汇业务"),
    ("账期", "回款", "挂账", "对账", "时间差"),
    ("转运", "转口", "过境", "战略物品"),
    ("两用物项", "出口管制", "受控物项"),
    ("代理行", "清算行", "代理银行", "银行通道"),
    ("ubo", "实益拥有人", "受益所有人", "受益人穿透"),
    ("珠宝", "钻石", "宝石", "dpms"),
    ("补签", "补录", "补写", "倒签", "事后补造"),
    ("返利", "出口退税", "退税", "差额举证"),
    ("kyc", "身份资料", "尽职调查", "记录留存"),
    ("回传", "个人资料出境", "个人信息出境", "资料跨境传输", "数据出境"),
    ("市场采购", "外综服", "1039"),
    ("地下钱庄", "对敲", "私下换汇", "地下对敲"),
    ("嵌套", "下游商户", "下游支付", "nesting", "穿透账户", "代理行尽调"),
    ("报文", "wire stripping", "电汇透明", "iso 20022", "汇款人信息"),
    ("隔离账户", "备付金", "保障客户资金", "safeguarding", "客户资金保障"),
    ("传感器", "两用", "转运中枢", "出口管制规避"),
    ("集团持股", "合计持股", "50 percent", "50%", "合计持有"),
    ("灰名单", "加强监控", "高风险国家", "风险为本"),
    ("二手奢侈品", "二奢", "中古", "奢侈品", "奢品", "珍稀皮革", "cites"),
    ("二手工程机械", "二手机械", "工程机械", "旧机电", "挖掘机", "整机编号", "融资租赁", "中登网"),
    ("资金链", "货物链", "主体分离", "供货关系", "采购价", "销售主体", "主体不一致"),
)
NOTICE_STATUSES = ("consultation", "upcoming", "pending", "pending_effective")
PACK_FILES = (("cn-hk-v0.1.0.json", "manifest.json"),
              ("psp-intl-v0.2.1.json", "psp-intl-v0.2.1.manifest.json"),
              ("category-risks-v0.1.2.json", "category-risks-v0.1.2.manifest.json"),
              ("arch-patterns-v0.1.0.json", "arch-patterns-v0.1.0.manifest.json"))

# These are search routes, never assertions of domestic law. EU-EBA is a
# comparative framework for GB, not the UK regulator.
REGIONAL_ROUTES = {
    "SEA": set("BN KH ID LA MY MM PH SG TH TL VN".split()),
    "APG": set("AF AU BD BN BT CA CK CN FJ HK ID IN JP KH KR LA LK MH MM MN MO MV MY NP NR NU NZ PG PH PK PW SB SG TH TL TO TV TW US VN VU WS".split()),
    "MENAFATF": set("AE BH DJ DZ EG IQ JO KW LB LY MA MR OM PS QA SA SD SO SY TN YE".split()),
    "EU-EBA": set("AT BE BG CY CZ DE DK EE ES EU FI FR GB GR HR HU IE IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK".split()),
}
REGIONAL_TERMS = {"SEA": ("东南亚",), "APG": ("东南亚", "亚太", "亚太反洗钱组织"),
                  "MENAFATF": ("中东", "北非"), "EU-EBA": ("欧洲", "欧洲银行管理局")}
OVERLAYS = {"INTL", "US-OFAC", *REGIONAL_ROUTES}
US_SIGNALS = ("美元", "美金", "usd", "美国", "美方", "美资", "美籍", "us person",
              "u.s. person", "u.s. bank", "us bank", "us nexus", "dollar", "sanction", "dual-use",
              "export control", "ofac", "制裁", "sdn", "两用", "受控", "出口管制")
EXPORT_SIGNALS = ("两用", "受控", "出口管制", "出口规避", "电子元件", "第三国壳公司",
                  "dual-use", "export control")
TAX_SIGNALS = ("税", "返利", "分润", "定价", "常设机构", "境外收益", "处置收益", "股息",
               "知识产权", "fsie", "tax", "vat", "wht", "dividend")
RAIL_SIGNALS = ("代理行", "代理银行", "清算行", "嵌套", "nesting", "wolfsberg", "cbddq",
                "清算通道", "国际清算", "下游商户", "下游支付", "下游机构",
                "correspondent", "iso 20022", "iso20022", "bcbs", "cpmi", "沃尔夫斯堡")
UN_SIGNALS = ("安理会", "联合国", "unsc", "防扩散", "定向金融制裁")
INTL_SIGNALS = ("intl", "fatf", "tbml", "贸易洗钱", "灰名单", "电汇透明", "汇款人信息",
                "travel rule", "wire stripping", "国际标准")


def _region_aliases():
    names = {}
    for line in Path(__file__).with_name("region_names.tsv").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        code, chinese, english = line.split("\t")
        names[chinese] = names[english.casefold()] = code
    names.update(dict.fromkeys(("境内", "内地", "大陆", "国内", "深圳", "cn-psp", "1039", "市场采购"), "CN"))
    names.update(dict.fromkeys(("香港", "经港", "hong kong", "hk-mso"), "HK"))
    names.update({"沙特": "SA", "阿联酋": "AE", "印尼": "ID", "澳门": "MO", "台湾": "TW",
                  "sg-mpi": "SG", "uk": "GB", "uae": "AE", "欧盟": "EU"})
    return names


REGIONS = _region_aliases()
REGION_PATTERN = re.compile("|".join(
    re.escape(name) if not name.isascii() else r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])"
    for name in sorted(REGIONS, key=len, reverse=True)))


def _mentioned(query):
    mentioned = {REGIONS[m[0]] for m in REGION_PATTERN.finditer(query.casefold())}
    mentioned.update(re.findall(r"(?:法域|司法辖区|jurisdiction)\s*[:：=]?\s*([A-Z]{2})\b", query))
    mentioned.update(re.findall(r"(?<![a-zA-Z0-9])(CN|HK|SG|VN|GB|AE|MY|TH|ID)(?![a-zA-Z0-9])", query))
    return mentioned


def _local_areas(label):
    if label == "CN-HK":
        return {"CN", "HK"}
    return {label} if re.fullmatch("[A-Z]{2}", label) else set()


def jurisdiction_scope(conn, query, assessment_date=None):
    catalog = set()
    covered = set()
    for row in conn.execute("""SELECT DISTINCT jurisdiction, coverage_level, normative_force, legal_status
            FROM knowledge_items WHERE source_tier='public_core'
            AND (? IS NULL OR ((pack_as_of IS NULL OR pack_as_of <= ?)
              AND (effective_from IS NULL OR effective_from <= ?)
              AND (effective_to IS NULL OR effective_to > ?)))""", (assessment_date,) * 4):
        label, coverage, force, status = row
        catalog.add(label)
        if (coverage, force, status) == ("statute_covered", "domestic_hard_law", "in_force"):
            covered.update(_local_areas(label))
    mentioned = _mentioned(query)
    uncovered = mentioned - covered
    allowed = {label for label in catalog if _local_areas(label) and
               (not mentioned or mentioned & _local_areas(label))}
    text = query.casefold()
    us = any(term in text for term in US_SIGNALS)
    rail = any(term in text for term in RAIL_SIGNALS)
    if us or rail:
        allowed.add("EXTRATERRITORIAL")
    if us:
        allowed.add("US-OFAC")
    if us or rail or uncovered or len(mentioned) > 1 or "跨境" in text or any(term in text for term in INTL_SIGNALS + UN_SIGNALS):
        allowed.add("INTL")
    for route, members in REGIONAL_ROUTES.items():
        if (members & uncovered or re.search(r"(?<![a-z])" + re.escape(route.casefold()) + r"(?![a-z])", text) or
                any(term in text for term in REGIONAL_TERMS[route])):
            allowed.add(route)
            allowed.add("INTL")
    return allowed & catalog, sorted(uncovered)


def grams(value):
    for token in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", value.lower()):
        if "\u3400" <= token[0] <= "\u9fff":
            yield from ([token] if len(token) == 1 else (token[i:i + 2] for i in range(len(token)-1)))
        else:
            yield token


def _allocate(ranked, top, areas, query, limit):
    """Reserve one matching authority per invoked lane, then fill by BM25."""
    selected = {}
    text = query.casefold()
    local = _mentioned(query) & set().union(*(_local_areas(label) for label in areas))

    def take(predicate):
        if len(selected) >= limit:
            return
        for entry in ranked:
            row = entry[2]
            if row["id"] not in selected and predicate(row):
                selected[row["id"]] = entry
                return

    # A cross-border card alone does not explain each side's domestic duties.
    for country in sorted(local):
        take(lambda row: row["jurisdiction"] == country and row["normative_force"] == "domestic_hard_law")
    if any(term in text for term in UN_SIGNALS):
        take(lambda row: row["normative_force"] == "binding_un_sanctions")
    if "US-OFAC" in areas:
        if any(term in text for term in EXPORT_SIGNALS):
            take(lambda row: row["jurisdiction"] == "US-OFAC" and row["normative_force"] == "domestic_hard_law")
        take(lambda row: row["jurisdiction"] == "US-OFAC"
             and row["normative_force"] == "extraterritorial_sanctions")
    if "INTL" in areas:
        if areas & (OVERLAYS - {"INTL"}) or any(
                term in text for term in RAIL_SIGNALS + UN_SIGNALS + INTL_SIGNALS):
            take(lambda row: row["jurisdiction"] == "INTL"
                 and row["normative_force"] == "intergovernmental_soft_law")
        if any(term in text for term in RAIL_SIGNALS):
            take(lambda row: row["jurisdiction"] == "INTL"
                 and row["normative_force"] == "correspondent_banking_standard")
    for route in REGIONAL_ROUTES:
        if route in areas:
            take(lambda row: row["jurisdiction"] == route)
    # A product-specific source is eligible only when the question or attached
    # facts disclose its trigger. Keep such evidence ahead of generic fillers.
    for entry in ranked:
        if len(selected) >= limit:
            break
        if entry[3]["payload"].get("requires_any_trigger"):
            selected.setdefault(entry[1], entry)
    for entry in top:
        if len(selected) >= limit:
            break
        selected.setdefault(entry[1], entry)
    return list(selected.values())


def _load_applicability(directory):
    path = Path(directory) / "card-applicability.yaml"
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return raw.get("cards", {})


def _is_excluded(rules, disclosed):
    for rule in rules or ():
        if any(re.search(pat, disclosed, re.I) for pat in rule.get("exclude_if_any", ())):
            unless = rule.get("unless_any", ())
            if not any(re.search(pat, disclosed, re.I) for pat in unless):
                return True
    return False


def _mentions_material(text, terms):
    # Ignore only the explicitly excluded materials, not other goods in the same order.
    material = "(?:" + "|".join(re.escape(term.casefold()) for term in terms) + ")"
    # "没有黄金准许证" is a missing document, not a denial of the goods.
    excluded = (r"(?:不含有?|不涉及?|没有|无)(?![^，。；\n]{0,12}(?:准许证|许可|证书|鉴定|准入))"
                + r"\s*(?:任何|指明)?" + material
                + r"(?:\s*(?:、|或|和|及|/)\s*" + material + ")*")
    return re.search(material, re.sub(excluded, "", text)) is not None


def load_pack(conn, directory=PACK):
    directory = Path(directory)
    records = []
    for filename, manifest_name in PACK_FILES:
        raw = (directory / filename).read_bytes()
        manifest = json.loads((directory / manifest_name).read_bytes())
        if hashlib.sha256(raw).hexdigest() != manifest["sha256"]:
            raise ValueError(f"知识包 SHA-256 不匹配: {filename}")
        records.extend(json.loads(raw)["items"])
    if len(records) != len({r["id"] for r in records}):
        raise ValueError("公开知识卡片 ID 冲突")
    applicability = _load_applicability(directory)
    with atomic(conn):
        for record in records:
            id_ = record["id"]
            if id_ in applicability:
                record = json.loads(json.dumps(record, ensure_ascii=False))
                overlay = applicability[id_]
                for field in ("applies_when", "required_signals", "excludes_when"):
                    if field in overlay and not record["payload"].get(field):
                        record["payload"][field] = overlay[field]
            row = record["payload"]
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
            core = " ".join([row.get(key, "") for key in
                ("core_rule_and_thresholds","verified_official_facts","architectural_takeaway")]
                + row.get("common_pitfalls", []) + row.get("distinguishing_boundaries", []))
            columns = (row["title"], " ".join(row.get("business_triggers", [])), core)
            conn.execute("INSERT INTO knowledge_fts(id,title,business_triggers,core_rule) VALUES(?,?,?,?)",
                         (id_, *(" ".join(grams(column)) for column in columns)))


def retrieve(conn, query, *, assessment_date, jurisdictions=None, profile="", limit=8,
             legal_status=None, expand=True, balanced=True,
             exclude_ids=None, ignore_excludes_for=None, include_arch_patterns=False):
    day = date.fromisoformat(assessment_date).isoformat()
    if not query.strip() or limit < 1:
        return []
    areas, uncovered = jurisdiction_scope(conn, query, day)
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
        return dict(conn.execute("SELECT id, -bm25(knowledge_fts, 0, 3, 5, 1) FROM knowledge_fts "
                                 "WHERE knowledge_fts MATCH ?", (expression,)))

    scores = matches(query)
    for groups, factor in ((concepts, .65), (profile_concepts, .15)):
        if groups:
            extra = matches(" ".join(term for group in groups for term in group))
            for key, value in extra.items():
                scores[key] = scores.get(key, 0) + factor * value
    # Regional cards are relevant to an explicit corridor even when a question
    # uses only its ISO country code. Do not broaden scope to other regions.
    if areas & OVERLAYS and (uncovered or areas & REGIONAL_ROUTES.keys()):
        for key, value in matches("跨境支付 走廊 牌照 区域评估 风险为本").items():
            scores[key] = scores.get(key, 0) + .12 * value
    if not scores:
        return []
    best_score = max(scores.values())
    rows = conn.execute("SELECT * FROM knowledge_items WHERE source_tier='public_core' "
                        "AND (pack_as_of IS NULL OR pack_as_of <= ?) "
                        "AND (effective_to IS NULL OR effective_to > ?)", (day, day))
    ranked = []
    for row in rows:
        key = row["id"]
        if not include_arch_patterns and key.startswith("PAT-"):
            continue
        if row["jurisdiction"] not in areas or key not in scores:
            continue
        if exclude_ids and key in exclude_ids:
            continue
        item = json.loads(row["payload_json"])
        data = item["payload"]
        disclosed = text + "\n" + profile_text
        for key_name in ("requires_any_trigger", "required_signals"):
            required = data.get(key_name)
            if required and not any(
                re.search(r"(?<![a-z0-9])" + re.escape(term.casefold()) + r"(?![a-z0-9])", disclosed)
                if term.isascii() else term.casefold() in disclosed
                for term in required
            ):
                break
        else:
            required = None
        if required is not None:
            continue
        if data.get("material_triggers") and not _mentions_material(disclosed, data["material_triggers"]):
            continue
        if not (ignore_excludes_for and key in ignore_excludes_for) and _is_excluded(data.get("excludes_when"), disclosed):
            continue
        if data.get("obligation_type") == "tax_rule" and not any(
                term in text or term in profile_text for term in TAX_SIGNALS):
            continue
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
    ranked.sort(key=lambda r: (-r[0], r[1]))
    floor = ranked[0][0] * .32 if ranked else 0
    top = [r for r in ranked if not balanced or r[0] >= floor][:limit]
    if balanced and areas & OVERLAYS and statuses == ("in_force",):
        top = _allocate(ranked, top, areas, query, limit)
    output = []
    for _, _, row, item, status in top:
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
        output[-1].update(normative_force=row["normative_force"], coverage_level=row["coverage_level"],
                          business_triggers=data.get("business_triggers", []),
                          source_titles=[s["title"] for s in data.get("sources", [])])
        if data.get("applies_when"):
            output[-1]["applies_when"] = data["applies_when"]
        if data.get("evidence_basis"):
            output[-1]["evidence_basis"] = data["evidence_basis"]
    return output


def retrieve_arch_patterns(conn, query, *, assessment_date, profile="", overlay=None, limit=5):
    """Retrieve positive PSP architecture pattern cards exclusively for design_sandbox mode."""
    day = date.fromisoformat(assessment_date).isoformat()
    if limit < 1:
        return []
    overlay = overlay if isinstance(overlay, dict) else {}
    disallowed_families = set()
    if overlay.get("allow_partner_psp") is False:
        disallowed_families.add("partner_split")
    if overlay.get("allow_bank_va_trust") is False:
        disallowed_families.add("fund_segregation")
    if overlay.get("allow_trade_contract_restructure") is False:
        disallowed_families.update({"trade_structure", "export_alignment"})

    text = (query or "").casefold()
    profile_text = profile if isinstance(profile, str) else json.dumps(profile, ensure_ascii=False)
    profile_text = profile_text.casefold()
    concepts = [group for group in TOPICS if any(term in text for term in group)]

    def matches(words):
        terms = list(dict.fromkeys(grams(words)))[:240]
        if not terms:
            return {}
        expression = " OR ".join('"' + t + '"' for t in terms)
        return dict(conn.execute(
            "SELECT id, -bm25(knowledge_fts, 0, 3, 5, 1) FROM knowledge_fts "
            "WHERE id LIKE 'PAT-%' AND knowledge_fts MATCH ?",
            (expression,),
        ))

    scores = matches(query or "")
    if concepts:
        extra = matches(" ".join(term for group in concepts for term in group))
        for key, value in extra.items():
            scores[key] = scores.get(key, 0.0) + 0.65 * value
    if profile_text.strip():
        for key, value in matches(profile_text).items():
            scores[key] = scores.get(key, 0.0) + 0.2 * value

    rows = conn.execute(
        "SELECT * FROM knowledge_items WHERE id LIKE 'PAT-%' AND source_tier='public_core' "
        "AND legal_status='in_force' "
        "AND (pack_as_of IS NULL OR pack_as_of <= ?) "
        "AND (effective_to IS NULL OR effective_to > ?)",
        (day, day),
    )
    ranked = []
    combined = text + "\n" + profile_text
    for row in rows:
        item = json.loads(row["payload_json"])
        data = item["payload"]
        if data.get("pattern_family") in disallowed_families:
            continue
        score = float(scores.get(row["id"], 0.0))
        trigger_hits = sum(
            1 for term in data.get("business_triggers", []) if term.casefold() in combined
        )
        score += trigger_hits * 2.5
        ranked.append((score, row["id"], row, data))
    ranked.sort(key=lambda r: (-r[0], r[1]))
    chosen = [r for r in ranked if r[0] > 0][:limit]
    if len(chosen) < min(3, len(ranked)):
        seen = {r[1] for r in chosen}
        for entry in ranked:
            if entry[1] not in seen:
                chosen.append(entry)
                seen.add(entry[1])
            if len(chosen) >= min(3, len(ranked)):
                break
    return [
        dict(
            id=row["id"],
            title=data["title"],
            pattern_family=data.get("pattern_family"),
            coverage_level=row["coverage_level"],
            applies_when=data.get("applies_when"),
            applicable_scenarios=data.get("applicable_scenarios", []),
            license_and_account_prerequisites=data.get("license_and_account_prerequisites", []),
            solves_bottleneck=data.get("solves_bottleneck", ""),
            cost_and_side_effects=data.get("cost_and_side_effects", ""),
            failure_boundaries=data.get("failure_boundaries", []),
            content=data.get("core_rule_and_thresholds", ""),
        )
        for _, _, row, data in chosen
    ]
