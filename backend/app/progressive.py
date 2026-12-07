import asyncio
from contextlib import asynccontextmanager
import json
import re
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
import httpx
from pydantic import BaseModel, Field

from .egress import EgressGate, wire_bytes
from .llm_client import DESCRIPTION, Issue, Proposals, unframe
from .proposals import Package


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
}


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
    r"建议|可以|可(?!能|被|见)|不妨|安排|操作上|方案是"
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
        part = clause.strip()
        if not part or _NEGATION_CUES.search(part) or _is_evasion_consequence_warning(part):
            continue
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
    evasions = detect_evasion_schemes(answer)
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
    r"(?:^|[：:\s，,。/])(?:可以|能做|能办|可办|可承做|正常办理|正常受理|直接办理|直接承做|可直接办理|可直接承做|直接放行)"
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
    first_para = next((p.strip() for p in re.split(r"\n\s*\n|\n", cleaned) if p.strip()), "")
    lead = first_para[:160]
    return bool(_PASS_OPENING_CUES.search(lead)) and not bool(_BLOCK_OR_CONDITIONAL_OPENING_CUES.search(lead))


def align_cards_with_answer(answer: str, cards: dict) -> dict:
    """Downgrade pre-launch blocking cards to routine_check when fast answer is unconditional pass."""
    if not isinstance(cards, dict) or not is_unconditional_pass_answer(answer):
        return cards
    issues = cards.get("assessment_issues")
    if not isinstance(issues, list):
        return cards
    for issue in issues:
        if isinstance(issue, dict) and issue.get("gate_effect") == "verify_before_launch":
            issue["gate_effect"] = "routine_check"
            issue["statutory_block"] = False
    issues.sort(key=lambda item: GATE_ORDER.get(item.get("gate_effect"), 9))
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

    async def cards(self, messages):
        sources = []
        rule = (
            "独立深度核验。仅返回符合 schema 的 JSON，不输出正文。不要虚构主体，缺口只列议题。"
            + DESCRIPTION
            + "先在内部淘汰仅因检索案例或规范举例出现的事项。若题干没有兑换、垫资、留存余额、名单或清算红旗，不要把这些情形列成独立门控。"
            "同一决定只留一张卡，同门控内按以下排序：优先列支付机构自身可能遭受的风险（资金被冻结或止付、被追索或被要求退款、拒付损失、垫资损失、在途资金无法结算、通道被关停等资金层面风险最严峻，合规定性与客户层面风险排在其后），"
            "同时本品类或本结构独有风险优先于地区/贸易方式共有风险、再往后是普适控制；若已有明确禁止动作优先列该动作。"
            "生成卡片前先判断本案资金路径、收结汇发生在哪里（银行还是支付机构、境外还是境内），仅援引 applies_when 与本案路径和角色一致的知识卡。"
            "首屏卡片最多 3 张（assessment_issues 严禁超过 3 项，仅保留最影响当前决定的 1–3 个核心议题，合并同类风险；事实清楚、结构常见的低风险交易给 0–1 张即可）。每项 summary 严格控制在 1–2 句（约 30–70 字），不复述快答全文。"
            "对事实清楚、结构常见、结论为“可以 / 正常办理”的低风险交易，常规核对项必须用非阻塞的 routine_check（办理核对），严禁使用 verify_before_launch（上线前补证）等阻塞性状态；只有有条件承做或不能承做时，才允许使用 verify_before_launch 或 hard_block。不得把“没有材料就拒做/先不入账”作默认阻断，不得把普通国家的例行制裁筛查列为核心风险。"
            "仅披露单一法域牌照不等于明示缺少其他授权。许可状态未披露时一律先补证，不得推断无牌；"
            "法定硬阻塞（hard_block）须填写 prohibition_basis 并在 evidence_refs 中注明触发事实与具体法规或知识卡来源。"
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


def instruct(messages, rule):
    return [
        dict(role="system", content=messages[0]["content"] + "\n本轮输出要求：" + rule),
        *messages[1:],
    ]
