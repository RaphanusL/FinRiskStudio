"""One gated transport. A successful parse produces review candidates only."""
from dataclasses import dataclass, field
import json
from typing import Literal, Self
import re
from uuid import uuid4
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .db import atomic
from .egress import EgressGate, wire_bytes
from .proposals import Candidate as Candidate, Package


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Issue(Closed):
    summary: str = Field(min_length=1)
    issue_category: str = Field(min_length=1)
    risk_domain: Literal["licensing_and_statutory", "aml_sanctions_tbml", "correspondent_and_rail",
                         "credit_sla_and_loss", "control_ops_and_governance"]
    liability_bearer: Literal["our_licensed_entity", "our_non_licensed_entity",
                              "correspondent_or_partner_bank", "merchant_spillover_to_psp"]
    gate_effect: Literal["hard_block", "verify_before_launch", "commercial_mitigation", "routine_check"]
    owner_role: Literal["mlro_compliance", "rail_treasury", "credit_risk", "ops_audit",
                        "tax_dpo_legal", "business_owner"]
    statutory_block: bool
    evidence_refs: list[str]

    @model_validator(mode="after")
    def check_gate(self) -> Self:
        if self.statutory_block != (self.gate_effect == "hard_block"):
            raise ValueError("statutory_block must agree with gate_effect")
        return self


class ClientAdvisory(Closed):
    summary: str = Field(min_length=1)
    merchant_impact: str = Field(min_length=1)
    suggested_client_adjustment: str = Field(min_length=1)


class Proposals(Closed):
    assessment_issues: list[Issue]
    client_advisories: list[ClientAdvisory]
    fact_proposals: list[Package]


    @model_validator(mode="after")
    def merchant_only(self) -> Self:
        required = re.compile(r"KYCC|工厂(?:名|清)单|完整(?:的)?(?:汇款|支付)报文", re.I)
        seen = {i.summary.strip() for i in self.assessment_issues}
        kept = []
        for item in self.client_advisories:
            if item.summary not in seen and not required.search(" ".join(item.model_dump().values())):
                kept.append(item)
                seen.add(item.summary)
        self.client_advisories = kept
        return self


class ToolAnswer(Proposals):
    answer: str = Field(min_length=1)


def unframe(raw):
    """Allow a Markdown fence and one known closing line around otherwise strict JSON."""
    body, newline, tail = raw.rstrip(" \t\r\n").rpartition("\n")
    if newline and tail.strip(" \t") in ("<<<END>>>", "<<<END_PROPOSALS>>>", "<<</PROPOSALS>>>"):
        raw = body
    lines = raw.strip().splitlines()
    if len(lines) >= 3 and lines[0].lower() in ("```json", "```") and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return raw


MARKER = "<<<PROPOSALS>>>"
SCHEMA = Proposals.model_json_schema()
DESCRIPTION = ("完整输出三个列表，无内容用 []。每个我方议题按主要风险域、责任承担方、门控效力和内部拍板角色分类；"
               "只列有本单触发事实且影响动作的议题。同门控内按对当前承做决定影响递减排列。issue_category 用简短中文；摘要写清触发事实、下一步及解锁证据。"
               "境内展业、签约或入境结算的许可范围由 mlro_compliance 主责，银行品类准入由 rail_treasury 主责，贸易洗钱核验由 mlro_compliance 主责。"
               "仅 hard_block 对应 statutory_block=true，其余门控必须为 false。可正常办理的常规核对项用 routine_check（非阻塞），不得用 verify_before_launch。"
               "本单确需的 KYCC、工厂名单或完整汇款报文归我方补证；对客栏只写商户自担且不影响我方门控的独立动作。商户风险传导至我方须说明传导路径。"
               "fact_proposals 只提议新信息。牌照类型、范围和主体须有材料根据，未知的有效期或范围留空。"
               "只收用户或材料明确陈述的增量；禁止 unknown 或待核空壳，缺口只追问或列 verify_before_launch。每包用 @ref 串起新对象。"
               "存在 @ref 依赖的对象必须放在同一个 fact_proposals[i].objects 数组中，禁止跨包引用 @ref。"
               "fact fields 用 field_name,value,state_layer,epistemic_status 及主体外键；"
               "用户陈述用 claimed。不得把推断写成 verified 或自动批准。"
               "正文用自然中文，勿向用户展示字段名。")
SEPARATOR = ("在自然语言正文后另起一行写 " + MARKER + "，下一行为符合下述结构的 JSON。JSON 末尾不要添加任何结束标记。"
             + DESCRIPTION + "\n" + json.dumps(SCHEMA, ensure_ascii=False))
TOOL = {"type": "function", "function": {"name": "propose_changes",
        "description": DESCRIPTION + " answer 是独立可读正文。", "parameters": ToolAnswer.model_json_schema()}}


@dataclass
class Reply:
    text: str = ""
    raw_text: str = field(default="", repr=False)
    degraded_mode: bool = False
    reason: str = ""
    data: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)
    calls: int = 0


class LLMClient:
    def __init__(self, settings, conn, *, transport=None):
        self.settings = settings
        self.gate = EgressGate(conn)
        self.transport = transport

    def chat(self, messages, *, strategy="plain", provenance=None, sensitivity="public",
             evidence=(), workspace_zone="standard", session_id=None, workspace_id=None):

        if strategy not in {"plain", "delimiter", "tool", "two_step"}:
            raise ValueError("未知输出策略")
        if session_id:
            session = self.gate.db.execute("SELECT workspace_id FROM sessions WHERE id=?", (session_id,)).fetchone()
            if session is None or (workspace_id is not None and workspace_id != session[0]):
                raise ValueError("会话与工作区不匹配")
            workspace_id = session[0]
        reply = Reply()
        raw_answer = ""
        base = self.settings.endpoint.rstrip("/")
        parsed = urlsplit(base)
        if parsed.hostname == "localhost":
            # Pin the local alias to loopback. Never resolve it through DNS or a proxy.
            addr = "127.0.0.1" + (f":{parsed.port}" if parsed.port else "")
            base = urlunsplit((parsed.scheme, addr, parsed.path, "", ""))
        url = base + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = "Bearer " + self.settings.api_key

        def request(turns, **extra):
            payload = dict(model=self.settings.model, messages=turns, temperature=0, **extra)
            codes = self.gate.inspect(base, payload, provenance=provenance, sensitivity=sensitivity,
                                      evidence=evidence, workspace_zone=workspace_zone,
                                      blacklist=self.settings.blacklist, workspace_id=workspace_id)
            if codes:
                raise PermissionError("blocked:" + ",".join(codes))
            reply.calls += 1
            with httpx.Client(timeout=self.settings.timeout, follow_redirects=False, trust_env=False,
                              transport=self.transport) as client:
                result = client.post(url, headers=headers, content=wire_bytes(payload))
                result.raise_for_status()
            body = result.json()
            for key, value in (body.get("usage") or {}).items():
                if key in {"prompt_tokens", "completion_tokens", "total_tokens"} and type(value) is int:
                    reply.usage[key] = reply.usage.get(key, 0) + value
            choice = body["choices"][0]
            if choice.get("finish_reason") in ("length", "content_filter"):
                truncated = choice["message"].get("content") or ""
                reply.text = reply.text or truncated
                reply.raw_text = reply.raw_text or truncated
                raise ValueError("incomplete")
            return choice["message"]

        def policy(note):
            result = [dict(m) for m in messages]
            if result and result[0]["role"] == "system":
                result[0]["content"] += "\n" + note
                return result
            return [{"role": "system", "content": note}, *result]

        try:
            if strategy == "tool":
                msg = request(policy("调用 propose_changes，将完整正文写在 answer 参数中。" + DESCRIPTION),
                              tools=[TOOL], tool_choice={"type": "function", "function": {"name": "propose_changes"}})
            else:
                msg = request(policy(SEPARATOR) if strategy == "delimiter" else messages)
            reply.text = msg.get("content") or ""
            raw_answer = reply.text if isinstance(reply.text, str) else ""
            reply.raw_text = raw_answer
            if strategy != "tool" and (not isinstance(reply.text, str) or not reply.text.strip()):
                raise ValueError("empty prose")
            if strategy == "plain":
                return reply
            if strategy == "tool":
                call, = msg["tool_calls"]
                if call["function"]["name"] != "propose_changes":
                    raise ValueError("wrong tool")
                tool_json = call["function"]["arguments"]
                raw_answer = raw_answer or tool_json
                reply.raw_text = reply.raw_text or tool_json
                payload = json.loads(tool_json)
                if isinstance(payload, dict) and isinstance(payload.get("answer"), str) and payload["answer"].strip():
                    reply.text = payload["answer"].strip()
                arguments = ToolAnswer.model_validate(payload)
                reply.text = arguments.answer
                reply.data = arguments.model_dump(exclude={"answer"}, exclude_unset=True)
                return reply
            elif strategy == "delimiter":
                lines = reply.text.rstrip(" \t\r\n").splitlines()
                if len(lines) >= 3 and lines[-1].strip(" \t") == MARKER:
                    lines = lines[:-1]
                if lines.count(MARKER) != 1:
                    raise ValueError("missing or duplicate separator")
                at = lines.index(MARKER)
                raw = "\n".join(lines[at + 1:])
                reply.text = "\n".join(lines[:at]).strip()
                if not reply.text:
                    raise ValueError("empty prose")
            else:
                extract = ("只从下列原话与答复提取待审变更，绝不新增事实，输出纯 JSON。"
                           + DESCRIPTION + json.dumps(SCHEMA, ensure_ascii=False))
                raw = request([{"role": "system", "content": extract},
                               {"role": "user", "content": json.dumps(
                                   {"context": messages, "answer": reply.text}, ensure_ascii=False)}])["content"]
            parsed_proposals = Proposals.model_validate_json(unframe(raw))
            reply.data = parsed_proposals.model_dump(exclude_unset=True)
        except PermissionError as exc:
            reply.reason = str(exc)
        except httpx.TimeoutException:
            reply.reason = "timeout"
        except httpx.HTTPStatusError as exc:
            reply.reason = f"http_{exc.response.status_code}"
        except httpx.RequestError:
            reply.reason = "network"
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, ValidationError):
            reply.reason = "invalid_response"
        if reply.reason:
            reply.data = {}
            reply.degraded_mode = True
            if session_id and not reply.reason.startswith("blocked:"):
                with atomic(self.gate.db):
                    self.gate.db.execute("""INSERT INTO messages
                        (id,session_id,role,body,degraded_mode,degraded_reason)
                        VALUES(?,?,\'assistant\',?,1,?)""",
                        (uuid4().hex, session_id, raw_answer or reply.text, reply.reason))
        return reply
