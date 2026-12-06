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
    assessment_issues: list[ReviewedIssue]
    fact_proposals: list[SourcedPackage]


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


GATE_ORDER = {"hard_block": 0, "verify_before_launch": 1, "commercial_mitigation": 2}

ENUM_LABELS = {
    "hard_block": "硬阻塞",
    "verify_before_launch": "上线前补证",
    "commercial_mitigation": "商业缓释",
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
    async def request(self, messages, *, derived=False, decision_sources=None, **options):
        cfg = self.config
        if self.prepare:
            messages, scope = self.prepare(messages, derived=derived)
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
            timeout=cfg.timeout,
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
            "同一决定只留一张卡，题干相同时优先列监管许可、具体通道准入和交易真实性；若已有明确禁止动作优先列该动作。每项摘要用一两句。"
            "仅披露单一法域牌照不等于明示缺少其他授权。许可状态未披露时一律先补证，不得推断无牌；硬阻塞须填写 prohibition_basis。"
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
            '比对实际快答与独立复核结果。只输出 JSON 对象，默认返回 {"review_notes":[]}。独立议题仅供核对，不能当作新事实。'
            '判断照快答做是否会错误放行、错误阻断、走错资金路径或由无权人批准。'
            '只有能指出具体错误、题干或资料依据，以及因此必须改变的动作才写修正。'
            '快答已写成条件、自述身份作为前提、正确暂缓待核、遗漏不改变当前动作的细节，一律返回空列表。'
            '若快答放行虚假凭证，或把银行拒收扩大成法定全面禁止，必须纠正该动作。'
            '仅当动作确需变更时填 {"review_notes":[{"change":"stop","excerpt":"实际快答中的连续短原文","correction":"一句可执行的中文改正"}]}。'
            'change 取 stop（撤回错误放行）、release（解除错误阻断）、route（改正路径）、approval（改正审批人），'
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
