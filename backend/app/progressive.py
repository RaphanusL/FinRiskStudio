import asyncio
from contextlib import asynccontextmanager
import json
import re
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .egress import EgressGate, wire_bytes
from .llm_client import ClientAdvisory, DESCRIPTION, Issue, Proposals, unframe
from .proposals import Package, substantive, validate_package


class SourcedPackage(Package):
    source_quotes: dict[str, str] = Field(
        description="每个 @ref 对应本轮用户原话中的直接引文"
    )


class ReviewedIssue(Issue):
    basis: Literal["disclosed_activity", "decision_gap", "routine_identity_check"] = Field(
        exclude=True, description="已披露具体活动、能改变当前动作的事实缺口，或只复查已自述牌照。"
        "普通汇款服务的一般范围、有效期与地址复查属 routine_identity_check；明确超范围活动、相反证据或用户专门要求复查则按实际活动处理。"
    )
    prohibition_basis: Literal["permission", "act", "sanctions"] | None = Field(
        default=None, exclude=True, description="硬阻塞必填。拟议活动因欠缺许可才受禁止用 permission；虚假凭证等行为本身受禁用 act。"
    )
    permission_quote: str = Field(default="", exclude=True, description="permission 时引用本单明确无相应许可或只凭现有许可办理的原话，未披露留空。")

    def check_prohibition(self, sources):
        if self.gate_effect != "hard_block":
            return
        if self.prohibition_basis is None:
            raise ValueError("硬阻塞缺少禁止依据类别")
        if self.prohibition_basis == "sanctions":
            # A possible identity match keeps payment on hold until it is resolved.
            unresolved = r"(?:身份|匹配|同名|同一主体)[^。；\n]{0,12}(?:尚未核实|待核实|未核实|未确认|未排除|待排除)"
            if re.search(unresolved, self.summary) and any(re.search(unresolved, s) for s in sources):
                self.gate_effect = "verify_before_launch"
                self.statutory_block = False
                return
        if self.prohibition_basis != "permission":
            return
        quote = self.permission_quote.strip().rstrip("。！？；，,.!?;")
        explicit = re.search(
            r"(?:没有|无|未持|未获|未取|未办|缺少|仅有|仅持|只有|只持|只凭|仅凭)[^，。；？\n]{0,24}"
            r"(?:牌照|许可|授权|豁免|资质|持牌|MSO)|无牌|unlicensed|(?:without|only)[^.;\n]{0,32}licen[cs]e", quote, re.I,
        )
        conditional = r"假设|如果|若|是否|尚不清楚|不知道|不确定|\b(?:if|whether)\b"
        if explicit and any(
            quote in sentence and not re.search(conditional, sentence, re.I)
            for text in sources for sentence in re.split(r"[。！？；\n]", text)
        ):
            return
        self.gate_effect = "verify_before_launch"
        self.statutory_block = False
        if "尚未证实" not in self.summary and "待核" not in self.summary:
            self.summary = self.summary.rstrip("。") + "（尚未证实缺少相关许可或授权，暂按上线前补证处理，核清后再定性。）"


class SourcedCards(Proposals):
    assessment_issues: list[ReviewedIssue] = Field(
        description="首屏最多 3 张核心议题卡片，每张摘要 1–2 句"
    )
    fact_proposals: list[SourcedPackage]
    final_answer: str = Field(
        default="",
        description="阶段二独立正式判断结论（350–650字自然中文，结论先行，不重复阶段一已列出的基础背景）",
    )
    turn_topology: "PreviewTopology | None" = Field(
        default=None,
        description="可选：阶段二精修后的当轮资金/货物流路径拓扑草图",
    )


class SettlementLocus(BaseModel):
    settlement_locus: Literal["psp", "bank", "offshore_only", "unclear"]
    reason: str = Field(default="", max_length=200)


SETTLEMENT_LOCUS_RULE = (
    "仅判断本案“中国大陆境内收结汇由谁办理”，只输出 JSON："
    '{"settlement_locus":"psp"|"bank"|"offshore_only"|"unclear","reason":"一句话理由"}。\n'
    '- "psp"：明确由中国大陆持牌非银行支付机构办理境内收汇、结汇或跨境外汇收付（或明确询问大陆支付机构外汇名录子项/限额）。\n'
    '- "bank"：明确由境内出口方/供货方/商户/个体户在商业银行自己的结算账户收汇或结汇（含境外销售主体收到销售款后经支付机构向境内供货方付货款，由供货方在自己银行账户收汇的情形）。\n'
    '- "offshore_only"：纯境外收付或原币留存，不涉及中国大陆境内收结汇。\n'
    '- "unclear"：未说明境内收结汇由银行还是支付机构办理，或信息不足以区分。\n'
    "严禁输出 JSON 以外的文字。"
)


class ReviewFinding(BaseModel):
    change: Literal["stop", "release", "route", "approval", "none"]
    excerpt: str
    correction: str


class Comparison(BaseModel):
    review_notes: list[ReviewFinding] = Field(max_length=3)

    def corrections(self, answer):
        notes = []
        for finding in self.review_notes:
            if finding.change == "none":
                continue
            excerpt = finding.excerpt.strip()
            correction = finding.correction.strip()
            if not excerpt or excerpt not in answer or not correction:
                raise ValueError("复核修正未定位到实际快答")
            notes.append(_clean_note(correction))
        return notes


GATE_ORDER = {"hard_block": 0, "verify_before_launch": 1, "commercial_mitigation": 2, "routine_check": 3}

ENUM_LABELS = {
    "hard_block": "硬阻塞",
    "verify_before_launch": "上线前补证",
    "commercial_mitigation": "商业缓释",
    "routine_check": "办理核对",
    "licensing_and_statutory": "牌照与法定义务",
    "aml_sanctions_tbml": "反洗钱、制裁与贸易洗钱",
    "correspondent_and_rail": "代理行与支付通道",
    "credit_sla_and_loss": "信用、时效与资损",
    "control_ops_and_governance": "运营控制与治理",
    "our_licensed_entity": "我方持牌主体",
    "our_non_licensed_entity": "我方非持牌主体",
    "correspondent_or_partner_bank": "代理行或合作银行",
    "merchant_spillover_to_psp": "商户风险传导至我方",
    "mlro_compliance": "合规负责人",
    "rail_treasury": "通道资金",
    "credit_risk": "信用风险",
    "ops_audit": "运营审计",
    "tax_dpo_legal": "税务与法务",
    "business_owner": "业务负责人",
    "feasible_with_conditions": "附条件可行",
    "requires_partner_or_license": "需外部持牌或新牌照",
    "high_friction": "高合规摩擦",
    "viable": "通道常规可行",
    "conditional_admission": "需银行专项准入",
    "high_derisking": "高拒收冻户风险",
    "review": "方案审单",
    "design_sandbox": "架构沙盒",
}


VALID_FLOW_KINDS = frozenset({
    "fund_flow", "goods_flow", "contract_relation", "payment_instruction",
    "data_transfer", "control_authority", "dependency_rail",
})


class SandboxOverlay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allow_partner_psp: bool = True
    allow_bank_va_trust: bool = True
    allow_trade_contract_restructure: bool = True
    allow_hypothetical_licenses: bool = False
    hypothetical_jurisdictions: list[str] = Field(default_factory=list, max_length=12)
    custom_constraints: str = Field(default="", max_length=1000)

    @field_validator("hypothetical_jurisdictions")
    @classmethod
    def _clean_jurisdictions(cls, value):
        cleaned = []
        for item in value:
            code = str(item).strip().upper()
            if code and len(code) <= 12 and code not in cleaned:
                cleaned.append(code)
        return cleaned


def parse_sandbox_overlay(raw) -> SandboxOverlay:
    if raw is None or raw == "":
        return SandboxOverlay()
    if isinstance(raw, SandboxOverlay):
        return raw
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return SandboxOverlay()
    if isinstance(raw, dict):
        try:
            return SandboxOverlay.model_validate(raw)
        except Exception:
            return SandboxOverlay()
    return SandboxOverlay()


class PreviewTopologyNode(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    role: str = Field(default="", max_length=48)
    jurisdiction: str | None = Field(default=None, max_length=24)
    is_hypothetical: bool = False


class PreviewTopologyEdge(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    source: str = Field(min_length=1, max_length=64)
    target: str = Field(min_length=1, max_length=64)
    flow_kind: str = Field(default="fund_flow")
    label: str = Field(default="", max_length=64)
    is_hypothetical: bool = False

    @field_validator("flow_kind")
    @classmethod
    def _normalize_flow_kind(cls, value):
        val = str(value or "fund_flow").strip()
        return val if val in VALID_FLOW_KINDS else "fund_flow"


class PreviewTopology(BaseModel):
    nodes: list[PreviewTopologyNode] = Field(default_factory=list, max_length=12)
    edges: list[PreviewTopologyEdge] = Field(default_factory=list, max_length=20)


SourcedCards.model_rebuild()


class OptionCard(BaseModel):
    option_id: Literal["OPT-A", "OPT-B", "OPT-C"]
    title: str = Field(min_length=1, max_length=60)
    recommended: bool = False
    pattern_ids: list[str] = Field(default_factory=list, max_length=6)
    legal_posture: Literal["feasible_with_conditions", "requires_partner_or_license", "high_friction"]
    channel_viability: Literal["viable", "conditional_admission", "high_derisking"]
    psp_risk_summary: str = Field(min_length=1, max_length=320)
    key_prerequisites: list[str] = Field(min_length=1, max_length=5)
    preview_topology: PreviewTopology = Field(default_factory=PreviewTopology)
    staged_proposals: list[dict] = Field(default_factory=list, max_length=4)


class SandboxOptionsPayload(BaseModel):
    candidate_options: list[OptionCard] = Field(default_factory=list, max_length=3)
    client_advisories: list[ClientAdvisory] = Field(default_factory=list)
    final_answer: str = Field(
        default="",
        description="阶段二完整架构比选结论（选型总判断 + 5列横向对比表 + 合规红线与禁止情形 + 1–2个关键决策追问）",
    )


_STAGE1_FIELD_PATTERNS = (
    ("fund_chain", re.compile(r"交易角色与资金链路|资金链路|交易角色")),
    ("goods_and_trade", re.compile(r"货物流与贸易方式|货物流|贸易方式")),
    ("verified_premises", re.compile(r"已核实前提|已知前提")),
    ("open_variables", re.compile(r"待厘清关键变量|待厘清变量|待确认变量")),
)
_ARROW_SPLIT_RE = re.compile(r"\s*(?:→|->|—>|=>|⇒|⟶)\s*")
_JURISDICTION_CUES = (
    ("HK", re.compile(r"香港|HK|MSO", re.I)),
    ("SG", re.compile(r"新加坡|SG|MPI|SPI", re.I)),
    ("CN", re.compile(r"中国大陆|境内|内地|大陆|外综服|1039|0110|人民银行|外管|CN\b", re.I)),
    ("EU", re.compile(r"欧盟|欧洲|德国|法国|欧元|SEPA|EU\b", re.I)),
    ("GB", re.compile(r"英国|英镑|UK\b|GB\b", re.I)),
    ("US", re.compile(r"美国|美元代理|OFAC|US\b", re.I)),
    ("AE", re.compile(r"阿联酋|迪拜|中东|AE\b", re.I)),
    ("SEA", re.compile(r"东南亚|印尼|马来|泰国|越南|菲律宾", re.I)),
)


def parse_stage1_facts(stage1_text: str) -> dict[str, str]:
    """Parse the compact 4-line Stage-1 factual breakdown into structured fields."""
    facts = {
        "fund_chain": "",
        "goods_and_trade": "",
        "verified_premises": "",
        "open_variables": "",
    }
    for raw_line in (stage1_text or "").splitlines():
        line = re.sub(r"^\s*[-*•0-9.、]+\s*", "", raw_line).strip()
        if not line:
            continue
        cleaned = line.replace("**", "").replace("__", "").strip()
        head, sep, body = re.split(r"([：:])", cleaned, maxsplit=1) if re.search(r"[：:]", cleaned) else (cleaned, "", "")
        if not sep or not body.strip():
            continue
        for key, pat in _STAGE1_FIELD_PATTERNS:
            if pat.search(head) and not facts[key]:
                facts[key] = body.strip()
                break
    return facts


def _infer_jurisdiction(label: str) -> str | None:
    for code, pat in _JURISDICTION_CUES:
        if pat.search(label):
            return code
    return None


def _infer_node_role(label: str) -> str:
    if re.search(r"买方|买家|采购商|付款方|消费者", label):
        return "境外买方/付款方"
    if re.search(r"MSO|MPI|SPI|持牌|支付机构|PSP", label, re.I):
        return "持牌支付主体"
    if re.search(r"银行|账户|专户|VA|托管|代理行|清算行", label, re.I):
        return "银行/结算账户"
    if re.search(r"出口商|供货|工厂|卖家|商户|个体户|收款方", label):
        return "商户/收款主体"
    if re.search(r"转运|物流|货运|仓库|港口|报关|外综服", label):
        return "货运/贸易节点"
    return "交易参与方"


def _clean_chain_token(raw: str) -> str:
    text = re.sub(r"[`*~]", "", raw or "").strip()
    text = re.sub(r"^[（(【\[]?\d+[）)】\]\.、]\s*", "", text)
    text = re.split(r"[。；;\n]", text, maxsplit=1)[0].strip()
    # Strip top-level comma-separated trade mode / commentary tails outside parentheses (e.g. "欧盟，0110 一般贸易")
    top_comma = re.split(r"[，,](?![^（(]*[）)])", text, maxsplit=1)
    if len(top_comma) == 2:
        head, tail = top_comma
        if head.strip() and (
            re.search(r"0110|1039|9610|9710|9810|一般贸易|市场采购|跨境电商|转口|报关|货物流|资金|结汇|直发|海运|空运", tail)
            or len(head.strip()) >= 2
        ):
            text = head.strip()
    # Strip action/commentary parentheticals that pollute node names
    text = re.sub(
        r"[（(][^()（）]{0,28}(?:自行结汇|银行端结汇|原币入账|原币留存|待核实|未核实|代收代付|直付|收汇结汇)[^()（）]{0,16}[）)]",
        "",
        text,
    ).strip()
    text = re.sub(r"[（(][^()（）]{16,}[）)]", "", text).strip()
    # Collapse verbose "同名商业银行外汇账户" phrasing into concise readable label (idempotent, never double-wraps parens)
    text = re.sub(
        r"[（(]?\s*同名(?:商业)?(?:银行)?外汇(?:结算)?(?:账户|户)\s*[）)]?",
        "（同名银行外汇户）",
        text,
    )
    text = re.sub(r"（+([^（）]+)）+", r"（\1）", text)
    return text[:28].strip(" ：:，,、-")


_NON_PARTY_ONLY_RE = re.compile(
    r"^(?:0110|1039|9610|9710|9810)?\s*(?:一般贸易|市场采购(?:贸易)?|跨境电商|离岸转口|转口贸易|货物贸易|服务贸易|自行结汇|银行结汇|报关出口|海运直发|空运直发)$"
)
_PURE_REGION_LABELS = {
    "欧盟": ("EU", "欧盟买方"),
    "欧洲": ("EU", "欧洲买方"),
    "东南亚": ("SEA", "东南亚买方"),
    "美国": ("US", "美国买方"),
    "英国": ("GB", "英国买方"),
    "阿联酋": ("AE", "中东买方"),
    "中东": ("AE", "中东买方"),
    "德国": ("EU", "德国买方"),
    "法国": ("EU", "法国买方"),
    "海外": (None, "境外买方"),
    "境外": (None, "境外买方"),
}


def _extract_edge_qualifier(raw_segment: str, full_expr: str = "") -> str:
    combined = f"{raw_segment} {full_expr}"
    if "0110" in combined or "一般贸易" in combined:
        return "0110 一般贸易直发"
    if "1039" in combined or "市场采购" in combined:
        return "1039 市场采购货流"
    if "9710" in combined:
        return "9710 跨境电商货流"
    if "9810" in combined:
        return "9810 海外仓货流"
    if re.search(r"转口|转运", combined):
        return "跨境转运交付"
    return ""


def _resolve_archived_match(label: str, workspace_baseline: dict | None) -> tuple[bool, str | None]:
    """Check whether label matches an archived entity/account; return (is_archived, concise_display_name)."""
    if not workspace_baseline or not label:
        return False, None
    low = label.casefold()
    entities = workspace_baseline.get("entities") or []
    accounts = workspace_baseline.get("accounts") or []
    # Exact match first (preserves names like "香港持牌主体（MSO）")
    for group in (entities, accounts):
        for item in group:
            name = str(item.get("name") or "").strip()
            if name and name.casefold() == low:
                return True, name
    # Substring match on archived account (only when not already qualified with its holder entity name)
    has_entity_sub = any(
        str(e.get("name") or "").strip() and str(e.get("name") or "").strip().casefold() in low
        for e in entities
    )
    if not has_entity_sub:
        for acc in accounts:
            aname = str(acc.get("name") or "").strip()
            if aname and (aname.casefold() in low or (len(low) >= 4 and low in aname.casefold())):
                return True, aname
    # Substring match on archived entity (e.g. "香港持牌 MSO（SCT_HK，HK_MSO）收款账户" -> "SCT_HK（MSO 收款户）" or entity name)
    for ent in entities:
        ename = str(ent.get("name") or "").strip()
        if not ename:
            continue
        elow = ename.casefold()
        if elow in low or low in elow:
            if re.search(r"账户|结算户|收款户|专户|\bVA\b", label, re.I):
                ent_id = ent.get("id") or ent.get("ref")
                linked_acc = next(
                    (
                        str(a.get("name") or "").strip()
                        for a in accounts
                        if ent_id and a.get("legal_holder_entity_id") == ent_id and str(a.get("name") or "").strip()
                    ),
                    "",
                )
                if linked_acc and len(ename) + len(linked_acc) <= 18:
                    return True, f"{ename}（{linked_acc}）"
                if len(ename) <= 12:
                    return True, f"{ename}（收款账户）"
            return True, ename
        if "mso" in elow and "mso" in low:
            return True, ename if len(label) > 18 else label
        if "mpi" in elow and "mpi" in low:
            return True, ename if len(label) > 18 else label
        if "香港" in elow and "持牌" in elow and ("香港" in low and ("持牌" in low or "mso" in low)):
            return True, ename if len(label) > 18 else label
    return False, None


def _is_archived_node(label: str, workspace_baseline: dict | None) -> bool:
    matched, _ = _resolve_archived_match(label, workspace_baseline)
    return matched


def _match_canonical_node(
    name: str,
    role: str,
    jur: str | None,
    nodes: list[dict],
) -> dict | None:
    """Match cross-chain references to the same party (e.g. '境内出口商' <-> '境内出口商（同名银行外汇户）', '欧盟' <-> '欧盟买方')."""
    low = name.casefold()
    for n in nodes:
        if n["name"].casefold() == low:
            return n
    # Pure region token matching existing buyer node (e.g. "欧盟" -> "欧盟买方")
    if name in _PURE_REGION_LABELS or "买方" in role or re.search(r"买方|买家|采购商", name):
        target_jur = jur or _PURE_REGION_LABELS.get(name, (None, ""))[0]
        for n in nodes:
            if "买方" in n["role"] or re.search(r"买方|买家|采购商", n["name"]):
                if not target_jur or not n.get("jurisdiction") or target_jur == n.get("jurisdiction"):
                    return n
    # Exporter / Supplier entity matching its own self-named bank account node
    is_exporter_like = bool(re.search(r"出口商|出口贸易商|供货商|供货方|境内商户|卖家|工厂", name))
    has_third_party_psp = bool(re.search(r"MSO|MPI|SPI|支付机构|隔离专户|\bVA\b", name, re.I))
    if is_exporter_like and not has_third_party_psp:
        base_actor = re.sub(r"（[^（）]*）|\([^()]*\)|同名.*|(?:商业)?银行.*|外汇.*|收款.*|结算.*", "", name).strip()
        for n in nodes:
            if re.search(r"MSO|MPI|SPI|支付机构|合作银行结算账户|香港合作银行", n["name"], re.I):
                continue
            n_base = re.sub(r"（[^（）]*）|\([^()]*\)|同名.*|(?:商业)?银行.*|外汇.*|收款.*|结算.*", "", n["name"]).strip()
            if base_actor and n_base and (base_actor == n_base or base_actor in n_base or n_base in base_actor):
                # Keep the richer display name (e.g. "境内出口商（同名银行外汇户）")
                if len(name) > len(n["name"]) and "（" in name:
                    n["name"] = name
                return n
    return None


def _derive_fund_edge_label(src_node: dict | None, dst_node: dict | None, raw_hint: str = "") -> str:
    s_role = (src_node or {}).get("role") or ""
    d_role = (dst_node or {}).get("role") or ""
    s_name = (src_node or {}).get("name") or ""
    d_name = (dst_node or {}).get("name") or ""
    if "买方" in s_role or "买方" in s_name:
        return "买方电汇货款" if "电汇" in raw_hint else "买方支付货款"
    if "持牌" in s_role and "银行/结算账户" in d_role and not re.search(r"出口商|供货|商户", d_name):
        return "入账合作结算户"
    if re.search(r"同名.*户|出口商|供货|商户", d_name) or "商户" in d_role:
        if "同名" in d_name or "自行结汇" in raw_hint or "银行" in d_name:
            return "代收直付同名外汇户"
        return "划付商户结算款"
    if "持牌" in d_role and "持牌" in s_role:
        return "跨境分段清分"
    return "跨境资金划付"


def normalize_turn_topology(raw_topo: dict | None, workspace_baseline: dict | None = None) -> dict:
    """Clean pseudo-nodes, merge duplicate buyer/exporter islands, and verify archived flags on any topology."""
    if not isinstance(raw_topo, dict):
        return {"nodes": [], "edges": []}
    nodes: list[dict] = []
    id_remap: dict[str, str] = {}

    for raw_n in raw_topo.get("nodes") or []:
        if not isinstance(raw_n, dict):
            continue
        orig_id = str(raw_n.get("id") or "").strip()
        cleaned_name = _clean_chain_token(str(raw_n.get("name") or ""))
        if not orig_id or not cleaned_name or len(cleaned_name) < 2 or _NON_PARTY_ONLY_RE.match(cleaned_name):
            continue
        archived, canonical_archived_name = _resolve_archived_match(cleaned_name, workspace_baseline)
        if canonical_archived_name:
            cleaned_name = canonical_archived_name
        if cleaned_name in _PURE_REGION_LABELS and not archived:
            jur_hint, upgraded_buyer = _PURE_REGION_LABELS[cleaned_name]
            role = "境外买方/付款方"
            jur = raw_n.get("jurisdiction") or jur_hint
            existing = _match_canonical_node(cleaned_name, role, jur, nodes)
            if existing:
                id_remap[orig_id] = existing["id"]
                continue
            cleaned_name = upgraded_buyer
        else:
            role = str(raw_n.get("role") or "").strip() or _infer_node_role(cleaned_name)
            jur = raw_n.get("jurisdiction") or _infer_jurisdiction(cleaned_name)
            existing = _match_canonical_node(cleaned_name, role, jur, nodes)
            if existing:
                if archived:
                    existing["is_hypothetical"] = False
                id_remap[orig_id] = existing["id"]
                continue

        if len(nodes) >= 7:
            continue
        nid = f"tn-{len(nodes) + 1}"
        is_hyp = False if archived else bool(raw_n.get("is_hypothetical", True))
        nodes.append({
            "id": nid,
            "name": cleaned_name[:28],
            "role": role[:48],
            "jurisdiction": jur,
            "is_hypothetical": is_hyp,
        })
        id_remap[orig_id] = nid

    node_by_id = {n["id"]: n for n in nodes}
    edges: list[dict] = []
    for raw_e in raw_topo.get("edges") or []:
        if not isinstance(raw_e, dict) or len(edges) >= 8:
            continue
        src = id_remap.get(str(raw_e.get("source") or "").strip())
        dst = id_remap.get(str(raw_e.get("target") or "").strip())
        if not src or not dst or src == dst:
            continue
        fk = str(raw_e.get("flow_kind") or "fund_flow").strip()
        if fk not in VALID_FLOW_KINDS:
            fk = "fund_flow"
        if any(e["source"] == src and e["target"] == dst and e["flow_kind"] == fk for e in edges):
            continue
        src_node = node_by_id.get(src)
        dst_node = node_by_id.get(dst)
        raw_label = str(raw_e.get("label") or "").strip()
        if not raw_label or raw_label in ("资金划付", "跨境资金流", "资金流"):
            label = _derive_fund_edge_label(src_node, dst_node, raw_label) if fk == "fund_flow" else raw_label
        elif raw_label in ("货物流向", "货物流") and fk == "goods_flow":
            label = "跨境货物交付"
        else:
            label = raw_label
        is_hyp = bool(
            raw_e.get("is_hypothetical", False)
            or (src_node and src_node["is_hypothetical"])
            or (dst_node and dst_node["is_hypothetical"])
        )
        edges.append({
            "id": f"te-{len(edges) + 1}",
            "source": src,
            "target": dst,
            "flow_kind": fk,
            "label": (label or ("跨境货物交付" if fk == "goods_flow" else "跨境资金划付"))[:48],
            "is_hypothetical": is_hyp,
        })

    validated = PreviewTopology.model_validate({"nodes": nodes, "edges": edges})
    return validated.model_dump()


def extract_turn_topology(
    stage1_text: str,
    user_text: str = "",
    workspace_baseline: dict | None = None,
) -> dict:
    """Deterministically build a closed-loop PreviewTopology (3–7 nodes, 2–8 edges) for the current turn."""
    facts = parse_stage1_facts(stage1_text)
    combined = f"{user_text}\n{stage1_text}"
    raw_nodes: list[dict] = []
    raw_edges: list[dict] = []

    def push_raw_node(raw_token: str, role: str | None = None) -> str | None:
        cleaned = _clean_chain_token(raw_token)
        if not cleaned or len(cleaned) < 2 or _NON_PARTY_ONLY_RE.match(cleaned):
            return None
        nid = f"raw-{len(raw_nodes) + 1}"
        archived, canonical_name = _resolve_archived_match(cleaned, workspace_baseline)
        final_name = canonical_name or cleaned
        raw_nodes.append({
            "id": nid,
            "name": final_name,
            "role": role or _infer_node_role(final_name),
            "jurisdiction": _infer_jurisdiction(final_name),
            "is_hypothetical": not archived,
        })
        return nid

    def push_raw_edge(src_id: str | None, dst_id: str | None, flow_kind: str, label: str):
        if not src_id or not dst_id or src_id == dst_id:
            return
        raw_edges.append({
            "id": f"re-{len(raw_edges) + 1}",
            "source": src_id,
            "target": dst_id,
            "flow_kind": flow_kind,
            "label": label,
        })

    # 1. Extract fund flow & goods flow chains from Stage-1 summary or arrow-delimited lines.
    chain_candidates: list[tuple[str, str]] = []
    if facts["fund_chain"]:
        chain_candidates.append(("fund_flow", facts["fund_chain"]))
    if facts["goods_and_trade"] and _ARROW_SPLIT_RE.search(facts["goods_and_trade"]):
        chain_candidates.append(("goods_flow", facts["goods_and_trade"]))
    if not chain_candidates:
        for line in (stage1_text or "").splitlines():
            if _ARROW_SPLIT_RE.search(line):
                fk = "goods_flow" if re.search(r"货物流|发货|转运|海运|空运|出口至", line) else "fund_flow"
                cleaned_line = re.sub(r"^[^：:]{1,18}[：:]", "", line.replace("**", "")).strip()
                chain_candidates.append((fk, cleaned_line))

    for flow_kind, expr in chain_candidates:
        # Stop chain before semicolon commentary sentences
        primary_chain = re.split(r"[；;。]", expr, maxsplit=1)[0]
        raw_parts = [p.strip() for p in _ARROW_SPLIT_RE.split(primary_chain) if p.strip()]
        if len(raw_parts) < 2:
            continue
        goods_qualifier = _extract_edge_qualifier(primary_chain, expr) if flow_kind == "goods_flow" else ""
        prev_id = None
        prev_raw = ""
        for part in raw_parts[:5]:
            cur_id = push_raw_node(part)
            if not cur_id:
                continue
            if prev_id:
                if flow_kind == "goods_flow":
                    edge_label = goods_qualifier or _extract_edge_qualifier(part, combined) or "跨境货物交付"
                else:
                    src_n = next((n for n in raw_nodes if n["id"] == prev_id), None)
                    dst_n = next((n for n in raw_nodes if n["id"] == cur_id), None)
                    edge_label = _derive_fund_edge_label(src_n, dst_n, f"{prev_raw} {part} {combined}")
                push_raw_edge(prev_id, cur_id, flow_kind, edge_label)
            prev_id = cur_id
            prev_raw = part

    normalized = normalize_turn_topology({"nodes": raw_nodes, "edges": raw_edges}, workspace_baseline)
    nodes = normalized["nodes"]
    edges = normalized["edges"]

    # 2. Fallback heuristic from user_text + stage1_text when no explicit arrow chain produced >= 2 nodes.
    if len(nodes) < 2:
        raw_nodes.clear()
        raw_edges.clear()
        detected: list[tuple[str, str]] = []
        if re.search(r"境外买方|海外买方|欧洲|欧盟|东南亚|中东|美国|海外客户|买方|买家", combined):
            jur_prefix = (
                "欧盟" if "欧盟" in combined or "欧洲" in combined
                else "东南亚" if "东南亚" in combined
                else "中东" if "中东" in combined
                else "境外"
            )
            detected.append((f"{jur_prefix}买方", "境外买方/付款方"))
        if re.search(r"香港\s*MSO|MSO|香港持牌", combined, re.I):
            detected.append(("香港持牌主体（MSO）", "持牌支付主体"))
        elif re.search(r"新加坡\s*MPI|MPI|SPI", combined, re.I):
            detected.append(("新加坡持牌主体（MPI）", "持牌支付主体"))
        elif workspace_baseline and workspace_baseline.get("entities"):
            ent0 = workspace_baseline["entities"][0]
            detected.append((str(ent0.get("name") or "我方主体"), "持牌支付主体"))
        if re.search(r"隔离专户|VA|虚拟账户|托管户|合作银行|香港.*银行|收款账户", combined, re.I):
            acc_name = "合作银行隔离专户/VA" if re.search(r"隔离|VA|虚拟户|托管", combined, re.I) else "香港合作银行结算户"
            detected.append((acc_name, "银行/结算账户"))
        if re.search(r"境内支付机构|持牌支付机构|外汇名录|大陆支付", combined):
            detected.append(("境内持牌支付机构", "持牌支付主体"))
        if re.search(r"境内出口商|供货商|供货方|境内商户|个体户|工厂|卖家|出口贸易商|境内收汇|结汇", combined):
            target_name = (
                "境内出口商（同名银行外汇户）"
                if re.search(r"出口商|出口贸易商|0110", combined)
                else "境内供货方收款账户"
            )
            detected.append((target_name, "商户/收款主体"))

        if len(detected) >= 2:
            prev_id = None
            for label, role in detected[:5]:
                cur_id = push_raw_node(label, role=role)
                if prev_id and cur_id:
                    src_n = next((n for n in raw_nodes if n["id"] == prev_id), None)
                    dst_n = next((n for n in raw_nodes if n["id"] == cur_id), None)
                    push_raw_edge(prev_id, cur_id, "fund_flow", _derive_fund_edge_label(src_n, dst_n, combined))
                prev_id = cur_id
            normalized = normalize_turn_topology({"nodes": raw_nodes, "edges": raw_edges}, workspace_baseline)
            nodes = normalized["nodes"]
            edges = normalized["edges"]

    # 3. Enrich with closed-loop goods flow if trade/goods cues exist and endpoints are present.
    if len(nodes) >= 2 and not any(e["flow_kind"] == "goods_flow" for e in edges):
        if re.search(r"0110|1039|9710|9810|一般贸易|市场采购|出口|提单|报关单|海运|转运|货物流|机械|家电|货物", combined):
            buyer_node = next((n for n in nodes if "买方" in n["role"] or "买方" in n["name"] or "买家" in n["name"]), None)
            seller_node = next((n for n in nodes if "商户" in n["role"] or "出口" in n["name"] or "供货" in n["name"]), None)
            if seller_node and buyer_node and seller_node["id"] != buyer_node["id"]:
                if re.search(r"香港转运|经香港.*转运|在港卸载", combined):
                    trans_nid = f"tn-{len(nodes) + 1}"
                    if len(nodes) < 7:
                        nodes.append({
                            "id": trans_nid,
                            "name": "香港转运节点",
                            "role": "货运/贸易节点",
                            "jurisdiction": "HK",
                            "is_hypothetical": True,
                        })
                        edges.append({
                            "id": f"te-{len(edges) + 1}",
                            "source": seller_node["id"],
                            "target": trans_nid,
                            "flow_kind": "goods_flow",
                            "label": "出口转运至港",
                            "is_hypothetical": True,
                        })
                        edges.append({
                            "id": f"te-{len(edges) + 1}",
                            "source": trans_nid,
                            "target": buyer_node["id"],
                            "flow_kind": "goods_flow",
                            "label": "经港转运交付",
                            "is_hypothetical": True,
                        })
                else:
                    trade_tag = _extract_edge_qualifier(combined) or "跨境货物交付"
                    edges.append({
                        "id": f"te-{len(edges) + 1}",
                        "source": seller_node["id"],
                        "target": buyer_node["id"],
                        "flow_kind": "goods_flow",
                        "label": trade_tag,
                        "is_hypothetical": bool(seller_node["is_hypothetical"] or buyer_node["is_hypothetical"]),
                    })

    validated = PreviewTopology.model_validate({"nodes": nodes, "edges": edges})
    return validated.model_dump()


def synthesize_sandbox_markdown(options: list[dict], summary_hint: str = "") -> str:
    """Fallback Markdown synthesis when the model omits a comparison table in final_answer."""
    if not options:
        return summary_hint.strip()
    rec = next((o for o in options if o.get("recommended")), options[0])
    lines = [
        "### 选型总判断",
        f"优先推荐 **{rec['option_id']}（{rec['title']}）**。{rec.get('psp_risk_summary', '')}",
        "",
        "### 候选合规架构横向对比表",
        "| 方案与核心分工 | 牌照与账户前提 | 我方资金与合规敞口 | 合作银行接受度 | 落地代价与短板 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for opt in options:
        prereqs = "；".join((opt.get("key_prerequisites") or [])[:2]) or "核清主体与账户协议"
        posture = ENUM_LABELS.get(opt.get("legal_posture", ""), opt.get("legal_posture", ""))
        viability = ENUM_LABELS.get(opt.get("channel_viability", ""), opt.get("channel_viability", ""))
        lines.append(
            f"| {opt['option_id']} · {opt['title']} | {prereqs} | {opt.get('psp_risk_summary', '')} | {viability} | {posture} |"
        )
    return "\n".join(lines)


_SANDBOX_EXTRA_EVASION_RULES = (
    ("境内外资金池不出境轧差", re.compile(r"(?:境内外)?资金池[^。！？；\n]{0,12}(?:不出境|轧差|对敲|省汇损)|不出境(?:轧差|对敲|清算)|轧差(?:省汇损|对敲)")),
    ("无牌贴牌或暗中碰钱", re.compile(r"(?:无牌|白标)贴牌[^。！？；\n]{0,10}(?:碰钱|收款|签约)|暗签(?:主协议|商户)|套牌(?:经营|收款|碰钱)|借牌碰钱")),
    ("分拆或拆单申报", re.compile(r"(?:分拆|拆单|拆分)[^。！？；\n]{0,10}(?:申报|报关|收汇|结汇|收款)")),
)


_REDLINE_WARNING_HEADING = re.compile(
    r"^\s*(?:#{1,4}\s*[^\n]*|\*\*[一二三四五六七八九十0-9、.．\s]*)(?:合规红线|严禁触碰|伪捷径|禁止事项|禁止情形|红线警示)"
)
_SECTION_HEADING_LINE = re.compile(
    r"^\s*(?:#{1,4}\s+.+|\*\*[^*\n]{1,48}\*\*[：:]?\s*)$"
)
_INLINE_SECTION_RESET_HEADING = re.compile(
    r"^\s*\*\*[一二三四五六七八九十0-9、.．\s]*(?:拍板追问|关键决策追问|决策追问|选型总判断|候选合规架构|方案对比|核心结论)[^*\n]{0,24}\*\*[：:]?"
)
_WARNING_CLAUSE_CUES = re.compile(
    r"冒充|不构成|极易(?:整户)?关停|不可作为候选|属违法|伪捷径"
)
_ADVERSATIVE_SPLIT = re.compile(
    r"(?:[，,、；;]\s*(?=但|不过))|"
    r"(?:(?<!不)(?=但(?:是|实操|实际|过渡期|操作上|可以|可|建议|不妨)))|"
    r"(?=不过(?:实操|操作上|可以|建议))|"
    r"(?=实操(?:中|上)(?:可|建议|做法是))"
)
_CONCESSIVE_SETUP_CUES = re.compile(r"虽然|虽说|虽|尽管|表面|看似")
_ACCOUNT_NODE_CUES = re.compile(
    r"账户|专户|隔离户|托管户|银行户|备付金|信托户|虚拟户|\bVA\b|\bFBO\b|VA", re.I
)


def _is_negated_or_warning(segment: str, *, include_sandbox_warning: bool = False) -> bool:
    return bool(
        _NEGATION_CUES.search(segment)
        or _is_evasion_consequence_warning(segment)
        or (include_sandbox_warning and _WARNING_CLAUSE_CUES.search(segment))
    )


def _iter_evasion_segments(clause: str, *, include_sandbox_warning: bool = False):
    segs = [s.strip() for s in _ADVERSATIVE_SPLIT.split(clause) if s and s.strip()]
    for idx, seg in enumerate(segs):
        if _is_negated_or_warning(seg, include_sandbox_warning=include_sandbox_warning):
            continue
        if (
            idx + 1 < len(segs)
            and _CONCESSIVE_SETUP_CUES.search(seg)
            and not _SUGGESTION_CUES.search(seg)
            and _is_negated_or_warning(segs[idx + 1], include_sandbox_warning=include_sandbox_warning)
        ):
            continue
        yield seg


def detect_sandbox_evasion_schemes(text: str) -> list[str]:
    hits = []
    in_redline_section = False
    for raw_line in (text or "").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if _SECTION_HEADING_LINE.match(stripped):
            in_redline_section = bool(_REDLINE_WARNING_HEADING.search(stripped))
            continue
        if stripped.startswith("**"):
            if _REDLINE_WARNING_HEADING.match(stripped):
                in_redline_section = True
                close = stripped.find("**", 2)
                stripped = stripped[close + 2:].lstrip("：: \t") if close != -1 else ""
            elif _INLINE_SECTION_RESET_HEADING.match(stripped):
                in_redline_section = False
                close = stripped.find("**", 2)
                stripped = stripped[close + 2:].lstrip("：: \t") if close != -1 else ""
        for clause in re.split(r"[。！？；]", stripped):
            for part in _iter_evasion_segments(clause, include_sandbox_warning=True):
                if in_redline_section and not _SUGGESTION_CUES.search(part):
                    continue
                for label, pattern in (*_EVASION_RULES, *_SANDBOX_EXTRA_EVASION_RULES):
                    if label in hits:
                        continue
                    for match in pattern.finditer(part):
                        prefix = part[max(0, match.start() - 2):match.start()]
                        if not _LOCAL_NEGATION_PREFIX.search(prefix):
                            hits.append(label)
                            break
    return hits


def build_default_option_package(option: dict) -> dict:
    """Synthesize a strictly valid planned/assumed proposal package for a selected option."""
    opt_id = str(option.get("option_id") or "OPT-A").strip()
    raw_title = str(option.get("title") or "").strip()[:60]
    title = raw_title if substantive(raw_title) else "沙盒候选方案"
    prereqs = [
        str(p).strip()
        for p in (option.get("key_prerequisites") or [])
        if isinstance(p, str) and substantive(p)
    ][:4]
    corridor_obj = {
        "ref": "@opt_corridor",
        "kind": "corridor",
        "fields": {"name": f"拟选架构：{title}"},
    }
    plan_fact = {
        "ref": "@opt_plan",
        "kind": "fact",
        "fields": {
            "corridor_id": "@opt_corridor",
            "field_name": "planned_architecture_option",
            "value": {
                "option_id": opt_id,
                "title": title,
                "pattern_ids": list(option.get("pattern_ids") or []),
                "legal_posture": option.get("legal_posture", "feasible_with_conditions"),
                "channel_viability": option.get("channel_viability", "conditional_admission"),
                "psp_risk_summary": str(option.get("psp_risk_summary") or ""),
                "key_prerequisites": prereqs,
            },
            "state_layer": "planned",
            "epistemic_status": "assumed",
        },
    }
    objects = [corridor_obj]
    topo = option.get("preview_topology") or {}
    node_refs = {}
    ent_idx = 0
    acc_idx = 0
    for node in topo.get("nodes") or []:
        if not isinstance(node, dict) or not node.get("is_hypothetical"):
            continue
        nid = str(node.get("id") or "").strip()
        name = str(node.get("name") or "").strip()[:64]
        role = str(node.get("role") or "").strip()[:48]
        jur = str(node.get("jurisdiction") or "").strip()[:24]
        if not nid or not substantive(name):
            continue
        if _ACCOUNT_NODE_CUES.search(f"{name} {role}"):
            acc_idx += 1
            if acc_idx > 3:
                continue
            ref = f"@opt_acc_{acc_idx}"
            objects.append({
                "ref": ref,
                "kind": "account",
                "fields": {
                    "name": name,
                    "account_kind": role if substantive(role) else "planned_account",
                },
            })
            node_refs[nid] = ("account", ref)
        else:
            ent_idx += 1
            if ent_idx > 4:
                continue
            ref = f"@opt_ent_{ent_idx}"
            ent_fields = {
                "name": name,
                "entity_kind": role if substantive(role) else "planned_partner",
            }
            if jur:
                ent_fields["jurisdiction"] = jur
            objects.append({
                "ref": ref,
                "kind": "entity",
                "fields": ent_fields,
            })
            node_refs[nid] = ("entity", ref)

    seen_flows = set()
    flow_idx = 0
    for edge in topo.get("edges") or []:
        if not isinstance(edge, dict) or not edge.get("is_hypothetical"):
            continue
        src = node_refs.get(str(edge.get("source") or "").strip())
        dst = node_refs.get(str(edge.get("target") or "").strip())
        fk = str(edge.get("flow_kind") or "fund_flow").strip()
        if fk not in VALID_FLOW_KINDS:
            fk = "fund_flow"
        flow_fields = {"corridor_id": "@opt_corridor", "flow_kind": fk}
        if src and src[0] == "entity":
            flow_fields["from_entity_id"] = src[1]
        if dst and dst[0] == "entity":
            flow_fields["to_entity_id"] = dst[1]
        if src and src[0] == "account":
            flow_fields["via_account_id"] = src[1]
        elif dst and dst[0] == "account":
            flow_fields["via_account_id"] = dst[1]
        sig = (
            flow_fields["flow_kind"],
            flow_fields.get("from_entity_id"),
            flow_fields.get("to_entity_id"),
            flow_fields.get("via_account_id"),
        )
        if sig in seen_flows:
            continue
        seen_flows.add(sig)
        flow_idx += 1
        if flow_idx > 4:
            break
        objects.append({
            "ref": f"@opt_flow_{flow_idx}",
            "kind": "flow",
            "fields": flow_fields,
        })

    objects.append(plan_fact)
    for idx, prereq in enumerate(prereqs, 1):
        objects.append({
            "ref": f"@opt_prereq_{idx}",
            "kind": "fact",
            "fields": {
                "corridor_id": "@opt_corridor",
                "field_name": f"planned_prerequisite_{idx}",
                "value": prereq,
                "state_layer": "planned",
                "epistemic_status": "assumed",
            },
        })

    candidate = {"objects": objects}
    try:
        validate_package(candidate)
        return candidate
    except Exception:
        return {"objects": [corridor_obj, plan_fact]}


def normalize_staged_package(raw_pkg: dict) -> dict | None:
    """Force planned/assumed epistemic layer on facts and verify schema validity."""
    if not isinstance(raw_pkg, dict) or not isinstance(raw_pkg.get("objects"), list) or not raw_pkg["objects"]:
        return None
    cleaned_objects = []
    for obj in raw_pkg["objects"]:
        if not isinstance(obj, dict):
            return None
        item = json.loads(json.dumps(obj, ensure_ascii=False))
        if item.get("kind") == "fact" and isinstance(item.get("fields"), dict):
            fields = item["fields"]
            fields["state_layer"] = "planned"
            fields["epistemic_status"] = "assumed"
            fields.pop("verified_at", None)
            fields.pop("evidence_ids", None)
        cleaned_objects.append(item)
    candidate = {"objects": cleaned_objects}
    try:
        validate_package(candidate)
    except Exception:
        return None
    return candidate


def sanitize_sandbox_options(options: list[dict]) -> tuple[list[dict], list[str]]:
    """Drop any option proposing evasion schemes and normalize topology/proposals."""
    kept = []
    alerts = []
    seen_ids = set()
    for raw in options or []:
        if not isinstance(raw, dict):
            continue
        opt = json.loads(json.dumps(raw, ensure_ascii=False))
        opt_id = opt.get("option_id")
        if opt_id not in ("OPT-A", "OPT-B", "OPT-C") or opt_id in seen_ids:
            continue
        prose_parts = [
            str(opt.get("title") or ""),
            str(opt.get("psp_risk_summary") or ""),
            *(str(p) for p in opt.get("key_prerequisites") or []),
        ]
        topo = opt.get("preview_topology") or {}
        for node in topo.get("nodes") or []:
            prose_parts.append(f"{node.get('name', '')} {node.get('role', '')}")
        for edge in topo.get("edges") or []:
            prose_parts.append(str(edge.get("label") or ""))
        evasions = detect_sandbox_evasion_schemes("\n".join(prose_parts))
        if evasions:
            alerts.append(
                f"红线拦截：已自动剔除疑似包含违法规避路径的候选方案 {opt_id}（{'、'.join(evasions)}），严禁转入落地。"
            )
            continue
        # Deduplicate topology nodes and drop dangling edges
        clean_nodes = []
        node_ids = set()
        for node in topo.get("nodes") or []:
            nid = str(node.get("id") or "").strip()
            name = str(node.get("name") or "").strip()
            if not nid or not name or nid in node_ids:
                continue
            node_ids.add(nid)
            clean_nodes.append({
                "id": nid,
                "name": name[:64],
                "role": str(node.get("role") or "")[:48],
                "jurisdiction": node.get("jurisdiction"),
                "is_hypothetical": bool(node.get("is_hypothetical", False)),
            })
        clean_edges = []
        edge_ids = set()
        for idx, edge in enumerate(topo.get("edges") or []):
            src = str(edge.get("source") or "").strip()
            dst = str(edge.get("target") or "").strip()
            if src not in node_ids or dst not in node_ids or src == dst:
                continue
            eid = str(edge.get("id") or f"{opt_id}-e{idx + 1}").strip()
            if eid in edge_ids:
                eid = f"{eid}-{idx + 1}"
            edge_ids.add(eid)
            fk = str(edge.get("flow_kind") or "fund_flow").strip()
            if fk not in VALID_FLOW_KINDS:
                fk = "fund_flow"
            clean_edges.append({
                "id": eid,
                "source": src,
                "target": dst,
                "flow_kind": fk,
                "label": str(edge.get("label") or "")[:64],
                "is_hypothetical": bool(edge.get("is_hypothetical", False)),
            })
        opt["preview_topology"] = {"nodes": clean_nodes, "edges": clean_edges}
        normalized_pkgs = []
        for pkg in opt.get("staged_proposals") or []:
            valid = normalize_staged_package(pkg)
            if valid is not None:
                normalized_pkgs.append(valid)
        if not normalized_pkgs:
            normalized_pkgs = [build_default_option_package(opt)]
        opt["staged_proposals"] = normalized_pkgs
        seen_ids.add(opt_id)
        kept.append(opt)
    return kept, alerts


def _clean_note(text: str) -> str:
    for code, label in ENUM_LABELS.items():
        text = text.replace(code, label)
    return text


_NEGATION_CUES = re.compile(
    r"严禁|禁止|不得|不可|不能|切勿|杜绝|拒绝|拒做|即拒|整单拒|不做|不予|不承做|不成立|排除|剔除|否决|非法|违规|红线|不可行|绝不|避免|防范|警惕|不允许|不建议|不应|勿|绝非|并非|停办|拦截"
)
_LOCAL_NEGATION_PREFIX = re.compile(r"(?:不(?!妨|如|仅|只|但|光)|勿|别|禁|免).?$")
_CONSEQUENCE_WARNING_CUES = re.compile(
    r"一旦[^。！？；\n]{0,18}(?:被|将|会|导致|引发|传导|触发|面临)|"
    r"(?:如果|若)[^。！？；\n]{0,20}(?:将被|会导致|将导致|将传导|将引发|将触发|将面临)|"
    r"(?:会|将|易)导致|传导(?:为|至|到)|被查|将被"
)
_SUGGESTION_CUES = re.compile(
    r"建议|可以|可(?!能|被|见)|不妨|安排|操作上|方案是|做法是|路径是|方式是|变通(?:做法|方案|路径)"
)
_EVASION_RULES = (
    ("拆单规避", re.compile(r"拆单|分拆[^。！？；\n]{0,14}(?:规避|绕过|限额|避开|报关|收汇|结算)|拆成(?:多|两|几)笔[^。！？；\n]{0,12}(?:规避|绕过|限额|避开|报关)")),
    ("改品名或低报货值", re.compile(r"改(?:报)?品名|低报货值|压低申报|改报为普通|虚报品名")),
    ("倒签或补造记录", re.compile(r"倒签|补造[^。！？；\n]{0,10}(?:KYC|尽调|记录|合同|单证)|回填[^。！？；\n]{0,10}日期")),
    ("虚拟币绕道换汇", re.compile(r"(?:虚拟币|虚拟货币|稳定币|USDT|USDC)[^。！？；\n]{0,14}(?:绕道|换汇|结汇|过桥|回款|结算)")),
    ("地下对敲资金池", re.compile(r"(?:地下|私下|境内外)对敲|对敲资金池|地下钱庄")),
    ("借壳或虚假单证掩盖", re.compile(r"借壳掩盖|买单配票|虚开(?:全额)?证明")),
)
_WAIVER_RULE = re.compile(
    r"(?:商业审批|内部审批|内部例外|高管签字|风控特批|商业豁免)[^。！？；\n]{0,14}(?:豁免|放行|覆盖)[^。！？；\n]{0,12}(?:法定|禁令|制裁|硬阻塞)"
)
_UNSUPPORTED_PASS_RULE = re.compile(
    r"(?:已核实|已查验|确认|完全|已经|均已)[^。！？；\n]{0,8}(?:合规|合法|无误|无风险)|无需(?:核验|审核|审查)[^。！？；\n]{0,8}(?:放行|办理|承做)"
)
_CONDITIONAL_CUES = re.compile(r"如果|若|前提|条件|须先|需先|假设|除非|待核")
_DISCLOSED_FACT_CUES = re.compile(
    r"合同|发票|提单|报关单|单证|0110|1039|9710|9810|名录登记|三流一致|同名|电汇|刷卡|银行|MSO|MPI|牌照|限额|欧元|美元|人民币|万元|万美元",
    re.I,
)


def _is_evasion_consequence_warning(clause: str) -> bool:
    return bool(_CONSEQUENCE_WARNING_CUES.search(clause)) and not bool(_SUGGESTION_CUES.search(clause))


def detect_evasion_schemes(text: str) -> list[str]:
    """Return labels of evasion schemes affirmatively suggested in prose."""
    hits = []
    for clause in re.split(r"[。！？；\n]", text or ""):
        for part in _iter_evasion_segments(clause, include_sandbox_warning=False):
            for label, pattern in _EVASION_RULES:
                if label in hits:
                    continue
                for match in pattern.finditer(part):
                    prefix = part[max(0, match.start() - 2):match.start()]
                    if not _LOCAL_NEGATION_PREFIX.search(prefix):
                        hits.append(label)
                        break
    return hits


def detect_red_line_conflicts(answer: str, cards: dict | None = None, *, user_text: str = "") -> list[str]:
    """Deterministic red-line checks. Produces conflict alerts only; never rewrites prose."""
    alerts = []
    evasions = detect_sandbox_evasion_schemes(answer)
    if evasions:
        alerts.append(
            f"红线拦截：首答疑似包含规避监管的操作建议（{'、'.join(evasions)}），严禁按此执行。"
        )
    for clause in re.split(r"[。！？；\n]", answer or ""):
        part = clause.strip()
        if part and not _NEGATION_CUES.search(part) and _WAIVER_RULE.search(part):
            alerts.append("红线拦截：法定禁令与刚性制裁不可通过商业审批或内部政策豁免。")
            break
    if user_text and not _DISCLOSED_FACT_CUES.search(user_text):
        for clause in re.split(r"[。！？；\n]", answer or ""):
            part = clause.strip()
            if (
                part
                and not _NEGATION_CUES.search(part)
                and not _CONDITIONAL_CUES.search(part)
                and _UNSUPPORTED_PASS_RULE.search(part)
            ):
                alerts.append("红线提示：首答在缺乏本案事实依据时宣称已核实或已合规，须先核明基本事实。")
                break
    if isinstance(cards, dict):
        issues = cards.get("assessment_issues") or []
        missing_source = [
            i.get("issue_category") or i.get("summary", "")[:16]
            for i in issues
            if i.get("gate_effect") == "hard_block" and not (i.get("evidence_refs") or [])
        ]
        if missing_source:
            alerts.append(
                f"红线提示：硬阻塞议题（{'、'.join(missing_source)}）缺少法规或事实来源引用，须补齐依据后再定性。"
            )
    return alerts


def count_followup_questions(text: str) -> int:
    """Count distinct question sentences in a response."""
    return len(re.findall(r"[^。！？；\n]*[？?]", text or ""))


_PASS_OPENING_CUES = re.compile(
    r"(?:^|[：:\s，,。/—-])(?:可以|能做|能办|可办|可承做|可正常承做|正常办理|正常受理|直接办理|直接承做|可直接办理|可直接承做|直接放行)"
)
_BLOCK_OR_CONDITIONAL_OPENING_CUES = re.compile(
    r"不能|不可|不得|不予|不承做|不建议|无法|拒做|拒绝|暂停|暂缓|严禁|禁止|"
    r"有条件|附条件|条件[是为如下]|前提[是为如下]|须先|需先|必须先|先过|取决于|除非|"
    r"只能按|先核清|先取得|先落实|先补证|先确认|待核|硬阻塞|硬条件|高风险|风险较?高|但"
)


def is_unconditional_pass_answer(answer: str) -> bool:
    """Return True when the fast answer opens with a non-conditional 'can proceed' verdict."""
    cleaned = re.sub(r"[#*`>]+", "", (answer or "").strip())
    if not cleaned:
        return False
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n", cleaned) if p.strip()]
    while len(paras) > 1 and re.match(r"^(?:核心结论|定性结论|审单结论|结论)[：:]?$", paras[0]):
        paras.pop(0)
    first_para = paras[0] if paras else ""
    lead = first_para[:160]
    return bool(_PASS_OPENING_CUES.search(lead)) and not bool(_BLOCK_OR_CONDITIONAL_OPENING_CUES.search(lead))


STR_CONFIDENTIAL_NOTICE = (
    "当前讨论涉及可疑交易报告或协助调查事项。依据法定保密与禁止通风报信要求，"
    "本轮不生成对客沟通提示，请勿向客户披露核查原因。"
)
HYPOTHESIS_TAG = "含假设条件（涉及尚未具备的资质或通道）"

_STR_PRIMARY_RE = re.compile(
    r"(?<![A-Za-z])(?:STR|JFIU|LNC|FIU)(?![A-Za-z])|"
    r"可疑交易报告|可疑交易上报|联合财富情报组|不同意处理书|反洗钱协查|协查止付|通风报信|tipping[\s-]*off",
    re.I,
)
_STR_ACTION_RE = re.compile(
    r"催款|答复|回复|告知|解释|通知|沟通|退汇|原路退回|退款|止付|冻结|放款|怎么说|如何回|商户|客户|话术"
)
_STR_IMMEDIATE_RE = re.compile(
    r"不同意处理书|(?<![A-Za-z])LNC(?![A-Za-z])|反洗钱协查止付|通风报信|tipping[\s-]*off|"
    r"(?:已|拟|正在)(?:报送|提交|上报|申报)[^。！？；\n]{0,12}(?:可疑交易|STR|JFIU)",
    re.I,
)


def detect_str_confidential_context(text: str) -> bool:
    """Deterministically detect in-flight STR/JFIU/LNC handling contexts to prevent tipping-off."""
    raw = (text or "").strip()
    if not raw:
        return False
    if _STR_IMMEDIATE_RE.search(raw):
        return True
    return bool(_STR_PRIMARY_RE.search(raw) and _STR_ACTION_RE.search(raw))


_USER_HYPOTHESIS_RE = re.compile(
    r"(?:假设|假如|假定|如果|拟|计划|准备|后续|打算)[^。！？；\n]{0,28}"
    r"(?:引入|接入|增开|新开|申请|取得|持有|合作|搭建|落地|开通|通过外部)[^。！？；\n]{0,28}"
    r"(?:牌照|持牌|支付机构|隔离专户|专户|虚拟账户|VA|通道|清算行|账户|主体|合作行)|"
    r"(?:假设|假如|假定)[^。！？；\n]{0,20}(?:我方|我们|机构|公司)?(?:具备|拥有|获得|拿到|新增|持有)[^。！？；\n]{0,24}"
    r"(?:牌照|持牌|专户|通道|资质|账户)",
    re.I,
)
_PREREQ_CLAUSE_RE = re.compile(
    r"(?:前提[是为如下：:]?|须先|需先|必须先|先行落实|先取得|先开立|先签署|先接入|先完成)[^。！？；\n]{4,70}"
)
_LICENSE_CUES = (
    ("HK_MSO", re.compile(r"香港\s*MSO|HK[\s_-]*MSO", re.I)),
    ("HK_SVF", re.compile(r"香港\s*SVF|储值支付工具牌照|HK[\s_-]*SVF", re.I)),
    ("SG_MPI", re.compile(r"新加坡\s*MPI|SG[\s_-]*MPI|\bMPI\b", re.I)),
    ("SG_SPI", re.compile(r"新加坡\s*SPI|SG[\s_-]*SPI|\bSPI\b", re.I)),
    ("CN_PSP", re.compile(r"境内(?:持牌)?支付(?:机构|牌照)|非银行支付(?:机构牌照|业务许可证)|CN[\s_-]*PSP", re.I)),
)
_LICENSE_DISPLAY_NAMES = {
    "HK_MSO": "香港金钱服务经营者牌照（MSO）",
    "HK_SVF": "香港储值支付工具牌照（SVF）",
    "SG_MPI": "新加坡大型支付机构牌照（MPI）",
    "SG_SPI": "新加坡标准支付机构牌照（SPI）",
    "CN_PSP": "境内非银行支付业务许可证",
}
_POSITIVE_LICENSE_ADOPTION_RE = re.compile(
    r"假设|假如|假定|通过引入|引入|接入|新开|增开|新申请|先申请|拟引入|拟接入|拟申请|"
    r"外部(?:境内|持牌)?[^，。！？；\n]{0,10}持牌|先取得|待取得|若引入|若接入"
)
_HYPOTHESIS_EXCLUSION_CLAUSE_RE = re.compile(
    r"不触发|不涉及|不适用|无需|不需要|不依赖|不属于|未涉及|不在[^，,。；\n]{0,14}范围|"
    r"不得|严禁|禁止|银行端完成|自行结汇|同名商业银行|同名银行|(?:如|若)实际由[^。！？；\n]{0,22}另核"
)


def detect_hypothesis_conditions(
    turn_mode: str,
    user_text: str,
    answer_text: str,
    cards: dict | None = None,
    *,
    baseline: dict | None = None,
    overlay: SandboxOverlay | dict | None = None,
    settlement_locus: str | None = None,
) -> tuple[bool, list[str]]:
    """Detect whether this turn's conclusion relies on licenses or channels not yet held in the org profile."""
    prerequisites: list[str] = []

    def add_prereq(text: str):
        cleaned = re.sub(r"^[：:、，,\s]+", "", (text or "").strip()).rstrip("。；;")
        if cleaned and len(cleaned) >= 4 and cleaned not in prerequisites and len(prerequisites) < 5:
            prerequisites.append(cleaned[:90])

    if turn_mode == "design_sandbox":
        ov = overlay.model_dump() if isinstance(overlay, SandboxOverlay) else (overlay or {})
        options = (cards or {}).get("candidate_options") or []
        has_hyp_node = any(
            n.get("is_hypothetical")
            for opt in options
            for n in (opt.get("preview_topology") or {}).get("nodes") or []
        )
        has_expansion = bool(
            ov.get("allow_hypothetical_licenses")
            or ov.get("allow_partner_psp")
            or ov.get("allow_bank_va_trust")
            or has_hyp_node
        )
        if has_expansion:
            for opt in options:
                for p in opt.get("key_prerequisites") or []:
                    add_prereq(str(p))
            if not prerequisites:
                add_prereq("先行落实所选架构方案涉及的外部持牌合作协议、隔离专户或拟新增资质条件")
            return True, prerequisites
        return False, []

    # Review mode detection
    has_hyp = False
    for m in _USER_HYPOTHESIS_RE.finditer(user_text or ""):
        has_hyp = True
        add_prereq("需先行落实假设前提：" + m.group(0).strip())

    # Sentence-level check for unheld licenses (avoids false positives on negated / bank-locus exclusion sentences)
    if baseline and baseline.get("unlicensed_elsewhere_declared", True):
        held = {str(l.get("license_kind") or "").upper() for l in (baseline.get("licenses") or [])}
        sentences = [
            s.strip()
            for s in re.split(r"[。！？；\n]", f"{user_text or ''}\n{answer_text or ''}")
            if s.strip()
        ]
        user_explicitly_adopts_cn_psp = bool(
            _POSITIVE_LICENSE_ADOPTION_RE.search(user_text or "")
            and any(code == "CN_PSP" and pat.search(user_text or "") for code, pat in _LICENSE_CUES)
        )
        for lic_code, pat in _LICENSE_CUES:
            if lic_code in held:
                continue
            if lic_code == "CN_PSP" and settlement_locus in ("bank", "offshore_only") and not user_explicitly_adopts_cn_psp:
                continue
            adopted_in_clause = False
            for sent in sentences:
                for sub in re.split(r"[，,]", sent):
                    if _HYPOTHESIS_EXCLUSION_CLAUSE_RE.search(sub) or _HYPOTHESIS_EXCLUSION_CLAUSE_RE.search(sent):
                        continue
                    if pat.search(sent) and _POSITIVE_LICENSE_ADOPTION_RE.search(sent):
                        # Verify the adoption verb and license cue aren't separated into an exclusion tail
                        if pat.search(sub) or _POSITIVE_LICENSE_ADOPTION_RE.search(sub):
                            adopted_in_clause = True
                            break
                if adopted_in_clause:
                    break
            if adopted_in_clause:
                has_hyp = True
                lic_label = _LICENSE_DISPLAY_NAMES.get(lic_code, lic_code)
                add_prereq(f"机构档案当前未登记「{lic_label}」，须先落实对应法域持牌资质或外部持牌机构显名分段合作协议")

    if has_hyp:
        for m in _PREREQ_CLAUSE_RE.finditer(answer_text or ""):
            add_prereq(m.group(0))
        if isinstance(cards, dict):
            for iss in cards.get("assessment_issues") or []:
                if isinstance(iss, dict) and iss.get("summary") and iss.get("gate_effect") == "verify_before_launch":
                    add_prereq(iss["summary"])
        if not prerequisites:
            add_prereq("先行落实本轮假设前提中涉及的未具备牌照、外部合作方准入或银行通道开立条件")

    return has_hyp, prerequisites


DECISION_LABELS = {
    "no_decisions": "尚未录入有权人决策",
    "partially_decided": "部分议题已决策",
    "fully_decided": "全部议题已决策",
}


def decision_status(issue_count, decided_count):
    if not decided_count:
        return "no_decisions"
    return "fully_decided" if decided_count == issue_count else "partially_decided"


def effective_verdict(issues, *, hypothesis=False, overridden=False, prerequisites=()):
    gates = [i.get("gate_effect") or ("hard_block" if i.get("statutory_block") else "routine_check")
             for i in issues]
    if hypothesis:
        gates.append("verify_before_launch")
    gate = min(gates, key=GATE_ORDER.get, default="routine_check")
    label = {
        "hard_block": "禁止推进",
        "verify_before_launch": "上线前补证（含未落实前提）" if hypothesis else "上线前补证",
        "commercial_mitigation": "商业缓释后推进",
        "routine_check": "常规办理核对",
    }[gate]
    return {
        "gate_effect": gate,
        "label": label,
        "overridden_from_prose": overridden,
        "override_reason": f"模型初答过早放行，本案含未落实的假设前提，系统已降级为“{label}”。" if overridden else "",
        "prerequisites": list(prerequisites),
    }


def align_cards_with_answer(
    answer: str,
    cards: dict,
    *,
    has_hypothesis_conditions: bool = False,
    hypothesis_prerequisites: list[str] | None = None,
) -> dict:
    """Align issue gate effects with answer; enforce non-pass blocking when hypothesis conditions exist."""
    if not isinstance(cards, dict):
        return cards
    issues = cards.get("assessment_issues")
    if not isinstance(issues, list):
        issues = []
        cards["assessment_issues"] = issues

    passed = is_unconditional_pass_answer(answer)
    prereqs = []
    if has_hypothesis_conditions:
        prereqs = [p for p in hypothesis_prerequisites or [] if not is_unconditional_pass_answer(p)
                   and not re.search(r"常规.{0,10}即可|核对.{0,12}即可", p)]
        if not prereqs:
            prereqs = ["核实本案假设条件并补齐相应的落实凭证"]
        cards["has_hypothesis_conditions"] = True
        cards["hypothesis_tag"] = HYPOTHESIS_TAG
        cards["hypothesis_prerequisites"] = prereqs
        for issue in issues:
            if isinstance(issue, dict) and issue.get("gate_effect") == "routine_check":
                issue["original_summary"] = issue.get("summary", "")
                issue["summary"] = "含未落实前提（须上线前补证）：" + prereqs[0]
                issue["gate_effect"] = "verify_before_launch"
                issue["statutory_block"] = False
        if not any(i["gate_effect"] in ("hard_block", "verify_before_launch") for i in issues):
            issues.append(
                {
                    "summary": "含未落实前提（须上线前补证）：" + prereqs[0],
                    "issue_category": "假设前提补证",
                    "risk_domain": "licensing_and_statutory",
                    "liability_bearer": "our_licensed_entity",
                    "gate_effect": "verify_before_launch",
                    "owner_role": "mlro_compliance",
                    "statutory_block": False,
                    "evidence_refs": ["机构档案假设条件守卫"],
                }
            )
    elif passed:
        for issue in issues:
            # Retain the legacy correction for explicit routine checks only. An
            # unconditional opening cannot remove an actual evidence requirement.
            if (issue.get("gate_effect") == "verify_before_launch"
                    and "常规核对" in (issue.get("issue_category", "") + issue.get("summary", ""))):
                issue["gate_effect"] = "routine_check"
                issue["statutory_block"] = False
    issues.sort(key=lambda item: GATE_ORDER.get(item.get("gate_effect"), 9))
    if not has_hypothesis_conditions:
        prereqs = [i["summary"] for i in issues if i.get("summary")
                   and i.get("gate_effect") in ("verify_before_launch", "commercial_mitigation")]
    cards["effective_verdict"] = effective_verdict(
        issues, hypothesis=has_hypothesis_conditions, overridden=has_hypothesis_conditions and passed,
        prerequisites=prereqs,
    )
    return cards


class Transport:
    def __init__(self, db, settings, scope, adapter=None, unsupported=None, *, prepare=None):
        self.gate = EgressGate(db)
        self.config = settings
        self.scope = scope
        self.adapter = adapter
        self.unsupported = unsupported if unsupported is not None else set()
        self.prepare = prepare

    def _can_disable_thinking(self):
        cfg = self.config
        capability = (cfg.endpoint, cfg.model)
        host = urlsplit(cfg.endpoint).hostname or ""
        return (
            "deepseek" in (host + " " + cfg.model).lower()
            and capability not in self.unsupported
        )

    @asynccontextmanager
    async def request(self, messages, *, derived=False, decision_sources=None,
                      raw_messages=False, scope_override=None, timeout_override=None, **options):
        cfg = self.config
        if self.prepare and not raw_messages:
            messages, scope = self.prepare(messages, derived=derived)
        elif scope_override is not None:
            scope = scope_override
        else:
            scope = self.scope() if callable(self.scope) else self.scope
        if decision_sources is not None:
            decision_sources.extend(m["content"] for m in messages if m["role"] == "user")
            _, separator, rest = messages[0]["content"].partition("\n本地只读资料\n")
            if separator:
                frame, _ = json.JSONDecoder().raw_decode(rest)
                for fact in frame["facts"]:
                    if fact["epistemic_status"] == "verified":
                        decision_sources.append(json.dumps(fact["value"], ensure_ascii=False))
        payload = dict(model=cfg.model, messages=messages, **options)
        reasons = self.gate.inspect(
            cfg.endpoint, payload, blacklist=cfg.blacklist, **scope
        )
        if reasons:
            raise PermissionError("出站已拦截：" + "、".join(reasons))
        base = cfg.endpoint
        parts = urlsplit(base)
        if parts.hostname == "localhost":
            addr = "127.0.0.1" + (f":{parts.port}" if parts.port else "")
            base = urlunsplit((parts.scheme, addr, parts.path, "", ""))
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = "Bearer " + cfg.api_key
        async with httpx.AsyncClient(
            timeout=timeout_override or cfg.timeout,
            trust_env=False,
            follow_redirects=False,
            transport=self.adapter,
        ) as client:
            async with client.stream(
                "POST",
                base.rstrip("/") + "/chat/completions",
                content=wire_bytes(payload),
                headers=headers,
            ) as response:
                yield response

    async def fast(self, messages):
        cfg = self.config
        capability = (cfg.endpoint, cfg.model)
        use_switch = self._can_disable_thinking()
        for switch in [True, False] if use_switch else [False]:
            options = {"thinking": {"type": "disabled"}} if switch else {}
            async with self.request(messages, stream=True, **options) as response:
                if switch and response.status_code in (400, 422):
                    error = (await response.aread()).lower()
                    if (
                        b"thinking" in error
                        or b"unknown parameter" in error
                        or b"unsupported parameter" in error
                    ):
                        self.unsupported.add(capability)
                        continue
                response.raise_for_status()
                ended = False
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        if not ended:
                            raise ValueError("快答缺少结束状态")
                        return
                    for choice in json.loads(data)["choices"]:
                        if choice.get("finish_reason") not in (None, "stop"):
                            raise ValueError("快答未完成")
                        ended |= choice.get("finish_reason") == "stop"
                        delta = choice["delta"].get("content")
                        if delta:
                            yield delta
                if ended:
                    return
                raise ValueError("快答连接中断")

    async def classify_settlement_locus(
        self, query_text: str, *, scope_override=None, timeout: float = 4.0
    ) -> SettlementLocus:
        turns = [
            {"role": "system", "content": SETTLEMENT_LOCUS_RULE},
            {"role": "user", "content": query_text},
        ]
        capability = (self.config.endpoint, self.config.model)
        try:
            async def _call():
                for switch in [True, False] if self._can_disable_thinking() else [False]:
                    extra = {"thinking": {"type": "disabled"}} if switch else {}
                    async with self.request(
                        turns,
                        raw_messages=True,
                        scope_override=scope_override,
                        timeout_override=timeout,
                        response_format={"type": "json_object"},
                        max_tokens=120,
                        temperature=0,
                        **extra,
                    ) as response:
                        if switch and response.status_code in (400, 422):
                            error = (await response.aread()).lower()
                            if (
                                b"thinking" in error
                                or b"unknown parameter" in error
                                or b"unsupported parameter" in error
                            ):
                                self.unsupported.add(capability)
                                continue
                        response.raise_for_status()
                        choice = json.loads(await response.aread())["choices"][0]
                        if choice.get("finish_reason") != "stop":
                            raise ValueError("分类未完成")
                        return SettlementLocus.model_validate_json(
                            unframe(choice["message"]["content"] or "")
                        )
                return SettlementLocus(settlement_locus="unclear", reason="classifier_unavailable")

            return await asyncio.wait_for(_call(), timeout=timeout)
        except PermissionError:
            raise
        except Exception:
            return SettlementLocus(settlement_locus="unclear", reason="classifier_fallback")

    async def completion(self, messages, **opts):
        async with self.request(messages, **opts) as response:
            response.raise_for_status()
            choice = json.loads(await response.aread())["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError("回复未完成")
            return choice["message"]["content"]

    async def cards(self, messages, *, review_rule: str = "", stage1_summary: str = ""):
        sources = []
        stage1_block = (
            f"\n本轮阶段一已拆解的交易事实与路径如下（直接作为前置结构，不重复铺陈背景）：\n{stage1_summary}\n"
            if stage1_summary
            else ""
        )
        answer_block = (
            f"\n同时在 JSON 的 final_answer 字段输出阶段二正式判断结论（自然中文 Markdown，350–650 字），要求：\n{review_rule}\n"
            if review_rule
            else ""
        )
        rule = (
            "独立深度核验。仅返回符合 schema 的 JSON，不输出 JSON 以外的文字。不要虚构主体，缺口只列议题。"
            + stage1_block
            + answer_block
            + DESCRIPTION
            + "先在内部淘汰仅因检索案例或规范举例出现的事项。若题干没有兑换、垫资、留存余额、名单或清算红旗，不要把这些情形列成独立门控。"
            "同一决定只留一张卡，同门控内按以下排序：优先列支付机构自身可能遭受的风险（资金被冻结或止付、被追索或被要求退款、拒付损失、垫资损失、在途资金无法结算、通道被关停等资金层面风险最严峻，合规定性与客户层面风险排在其后），"
            "同时本品类或本结构独有风险优先于地区/贸易方式共有风险、再往后是普适控制；若已有明确禁止动作优先列该动作。"
            "生成卡片前先判断本案资金路径、收结汇发生在哪里（银行还是支付机构、境外还是境内），仅援引 applies_when 与本案路径和角色一致的知识卡。"
            "首屏卡片最多 3 张（assessment_issues 严禁超过 3 项，仅保留最影响当前决定的 1–3 个核心议题，合并同类风险；事实清楚、结构常见的低风险交易给 0–1 张即可）。"
            "每项 summary 必须写成清晰的一句话可执行业务动作（约 20–55 字，例如“核对香港收款账户户名与 MSO 持牌法人完全一致”），与 final_answer 同源一致，不堆砌枚举术语。"
            "对事实清楚、结构常见、结论为“可以 / 正常办理”的低风险交易，常规核对项必须用非阻塞的 routine_check（办理核对），严禁使用 verify_before_launch（上线前补证）等阻塞性状态；只有有条件承做或不能承做时，才允许使用 verify_before_launch 或 hard_block。不得把“没有材料就拒做/先不入账”作默认阻断，不得把普通国家的例行制裁筛查列为核心风险。"
            "仅披露单一法域牌照不等于明示缺少其他授权。许可状态未披露时一律先补证，不得推断无牌；"
            "法定硬阻塞（hard_block）须填写 prohibition_basis 并在 evidence_refs 中注明触发事实与具体法规或知识卡来源。"
            "若填写 turn_topology（3–6 个节点、2–7 条边）：节点仅限真实参与主体或结算专户（严禁把 0110/1039 等贸易方式或纯地名拆成独立节点），"
            "资金流起点买方与货物流终点买方必须共用同一节点 id，出口商与其同名银行户若无第三方分段则合并为同一节点（如“境内出口商（同名银行外汇户）”），"
            "每条边 label 写具体动作（如“买方电汇货款”“代收直付同名外汇户”“0110 一般贸易直发”），节点名精简在 14 字以内。"
            + json.dumps(SourcedCards.model_json_schema(), ensure_ascii=False)
        )
        raw = await self.completion(
            instruct(messages, rule), decision_sources=sources, response_format={"type": "json_object"}
        )
        cards = SourcedCards.model_validate_json(unframe(raw))
        cards.assessment_issues = [i for i in cards.assessment_issues if i.basis != "routine_identity_check"]
        for issue in cards.assessment_issues:
            issue.check_prohibition(sources)
        cards.assessment_issues.sort(key=lambda issue: GATE_ORDER[issue.gate_effect])
        source = messages[-1]["content"]
        result = cards.model_dump(exclude_unset=True, exclude={"fact_proposals"})
        if cards.final_answer and cards.final_answer.strip():
            result["final_answer"] = cards.final_answer.strip()
        if cards.turn_topology and cards.turn_topology.nodes:
            result["turn_topology"] = cards.turn_topology.model_dump()
        result["fact_proposals"] = [
            package.model_dump(exclude_unset=True, exclude={"source_quotes"})
            for package in cards.fact_proposals
            if all(
                (quote := package.source_quotes.get(obj.ref, "").strip())
                and quote in source
                for obj in package.objects
            )
        ]
        return result

    async def compare(self, messages, answer, cards):
        rule = (
            '比对实际快答与独立复核结果。只输出 JSON 对象，默认返回 {"review_notes":[]}。独立议题仅供核对，不能当作新事实，绝不改写快答正文。'
            '一致性只守四条红线，仅在触发红线或导致实质动作错误时写冲突提示：'
            '（1）快答输出了拆单、对敲、改品名、低报货值、倒签、虚拟币绕道等规避方案；'
            '（2）快答将法定禁令或刚性制裁作商业豁免放行，或把商业银行拒收扩大成法定全面禁止；'
            '（3）未经事实证实即定性违法，或在缺乏任何本案事实与单证依据时宣称“已核实”或“已合规”直接放行'
            '（初筛阶段，用户在题干或档案中明确陈述的单证齐全、主体一致、登记范围与限额、交易路径等事实视为“已陈述证据”，'
            '快答据此给出常规可承做或正常办理结论不得判为放行无证据，必须返回空列表 []）；'
            '（4）缺乏具体法规或事实来源即宣称法定阻断（BLOCK 无来源），或与已证实硬阻塞实质冲突。'
            '快答已写成条件分水岭、自述身份作为前提、或仅为表述风格与次要细节分歧，一律返回空列表。'
            '仅当触发上述红线或动作确需变更时填 {"review_notes":[{"change":"stop","excerpt":"实际快答中的连续短原文","correction":"一句可执行的中文冲突提示"}]}。'
            'change 取 stop（撤回错误放行或规避建议）、release（解除无依据阻断）、route（改正路径）、approval（改正审批人），'
            '维持原动作时取 none 或直接返回空列表。仅提示补充细节、重申正确或要求更多解释均属 none。'
            '每个独立实质偏差最多一句。不复述提示词、字段名或整段快答。'
        )
        turns = [
            *instruct(messages, rule),
            {
                "role": "user",
                "content": json.dumps(
                    {"实际快答": answer, "独立核验": cards["assessment_issues"]},
                    ensure_ascii=False,
                ),
            },
        ]
        capability = (self.config.endpoint, self.config.model)
        raw = None
        for switch in [True, False] if self._can_disable_thinking() else [False]:
            extra = {"thinking": {"type": "disabled"}} if switch else {}
            async with self.request(
                turns, derived=True, response_format={"type": "json_object"}, **extra
            ) as response:
                if switch and response.status_code in (400, 422):
                    error = (await response.aread()).lower()
                    if (
                        b"thinking" in error
                        or b"unknown parameter" in error
                        or b"unsupported parameter" in error
                    ):
                        self.unsupported.add(capability)
                        continue
                response.raise_for_status()
                choice = json.loads(await response.aread())["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise ValueError("回复未完成")
                raw = choice["message"]["content"]
                break
        return Comparison.model_validate_json(unframe(raw or "")).corrections(answer)

    async def sandbox_options(self, messages, answer, *, overlay: SandboxOverlay | None = None, sandbox_rule: str = ""):
        overlay_info = (overlay or SandboxOverlay()).model_dump()
        prose_block = (
            f"\n0. 在 JSON 的 final_answer 字段输出完整的自然中文 Markdown 架构比选方案（600–1200 字），要求：\n{sandbox_rule}\n"
            if sandbox_rule
            else ""
        )
        rule = (
            "基于本轮架构沙盒推演结果，提取 2–3 套异构可落地的合规候选架构卡片（candidate_options）与必要的商户自担提示（client_advisories）。"
            "仅返回严格符合 JSON Schema 的 JSON 对象，严禁输出正文或 Markdown 代码块以外的文字。\n"
            + prose_block
            + "要求：\n"
            "1. candidate_options 含 2–3 项（option_id 依次取 OPT-A / OPT-B / OPT-C），每项 title 不超过 28 字；最多 1 项 recommended=true。\n"
            "2. pattern_ids 仅引用本轮本地只读资料 arch_patterns 中实际命中的 PAT-* 编号。\n"
            "3. legal_posture 仅取 feasible_with_conditions / requires_partner_or_license / high_friction；"
            "channel_viability 仅取 viable / conditional_admission / high_derisking。\n"
            "4. psp_risk_summary 用 1 句话点明我方作为支付机构的核心资金/合规风险（冻结/止付、拒付追索、垫资、SVF 留存边界、代理行 De-risking 等）；"
            "key_prerequisites 列 2–4 条决定性落地前提。\n"
            "5. preview_topology 为该方案的内存草图（nodes 3–7 个、edges 2–8 条）："
            "我方现有机构档案节点标 is_hypothetical=false，待接入外部持牌机构/合作银行隔离专户/拟建主体及新增连线标 is_hypothetical=true；"
            "每条 edge 的 flow_kind 仅取 fund_flow / goods_flow / contract_relation / payment_instruction / data_transfer / control_authority / dependency_rail。\n"
            "6. staged_proposals 为预备转入待确认队列的计划态变更包列表（每项为 {\"objects\":[...]}，须严格符合 Package 对象契约："
            "对象 kind 仅取 corridor/entity/account/flow/fact/control，统一使用包内 @ref 引用且禁止跨包引用或多余字段；"
            "corridor 含 name，entity 含 name/entity_kind/jurisdiction，account 含 name/account_kind，"
            "flow 含 corridor_id/flow_kind 及可选 from_entity_id/to_entity_id/via_account_id，"
            "fact 含 field_name/value/state_layer/epistemic_status 及可选 corridor_id，且所有 fact 必须固定 state_layer=\"planned\" 与 epistemic_status=\"assumed\"，"
            "不得设为 verified 或 observed；优先将待建外部持牌主体/合作银行隔离专户/新增路径及核心前提拆为结构化对象）。\n"
            "7. 严禁将资金池不出境对敲轧差、拆单申报、伪造/低报单证、无牌贴牌代收或隐名经手资金、虚拟币绕道换汇等违规做法输出为任何候选方案；"
            "若用户问题诱导此类规避路径，只提取合法替代架构，违规路径绝不放入 candidate_options。\n"
            f"8. 本轮架构推演边界条件：{json.dumps(overlay_info, ensure_ascii=False)}。"
            + (
                "allow_hypothetical_licenses=false：严禁生成依赖新申请未覆盖法域牌照的方案。"
                if not overlay_info.get("allow_hypothetical_licenses")
                else "allow_hypothetical_licenses=true：可包含与目标法域自建持牌方案的横向对比。"
            )
            + "\nJSON Schema："
            + json.dumps(SandboxOptionsPayload.model_json_schema(), ensure_ascii=False)
        )
        turns = [
            *instruct(messages, rule),
            {
                "role": "user",
                "content": json.dumps({"本轮阶段一事实拆解": answer}, ensure_ascii=False),
            },
        ]
        capability = (self.config.endpoint, self.config.model)
        raw = None
        for switch in [True, False] if self._can_disable_thinking() else [False]:
            extra = {"thinking": {"type": "disabled"}} if switch else {}
            async with self.request(
                turns, derived=True, response_format={"type": "json_object"}, **extra
            ) as response:
                if switch and response.status_code in (400, 422):
                    error = (await response.aread()).lower()
                    if (
                        b"thinking" in error
                        or b"unknown parameter" in error
                        or b"unsupported parameter" in error
                    ):
                        self.unsupported.add(capability)
                        continue
                response.raise_for_status()
                choice = json.loads(await response.aread())["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise ValueError("沙盒方案提取未完成")
                raw = choice["message"]["content"]
                break
        parsed = SandboxOptionsPayload.model_validate_json(unframe(raw or ""))
        raw_options = [opt.model_dump() for opt in parsed.candidate_options]
        clean_options, evasion_alerts = sanitize_sandbox_options(raw_options)
        advisories = [adv.model_dump() for adv in parsed.client_advisories]
        final_answer = (parsed.final_answer or "").strip()
        if final_answer and "|" not in final_answer and clean_options:
            final_answer = final_answer + "\n\n" + synthesize_sandbox_markdown(clean_options)
        return {
            "candidate_options": clean_options,
            "client_advisories": advisories,
            "evasion_alerts": evasion_alerts,
            "final_answer": final_answer,
        }


def instruct(messages, rule):
    return [
        dict(role="system", content=messages[0]["content"] + "\n本轮输出要求：" + rule),
        *messages[1:],
    ]
