"""Single-worker, loopback Studio API and its built React client."""

import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import date
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field

from . import __version__
from .assessments import register_assessments
from .governance import register_governance, rows
from .config import DEFAULT_DATA, ROOT, endpoint_type
from .context_assembler import (
    STUDIO_CONTRACT,
    assemble_context,
    externally_allowed,
    has_psp_settlement_candidates,
    linked_evidence,
)
from .db import atomic, open_db
from .egress import EgressGate
from .knowledge import PACK_FILES, load_pack, retrieve, NOTICE_STATUSES
from .model_settings import ModelInput, ModelStore
from .private_knowledge import private_metadata, register_private_knowledge
from .regwatch import register_regwatch
from .progressive import Transport, align_cards_with_answer, detect_red_line_conflicts, instruct
from .proposals import confirm_package, ignore_package, stage_package


class SessionInput(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    workspace_id: str | None = None


class SessionRename(BaseModel):
    title: str = Field(max_length=200)


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    provenance: Literal["local_only", "manually_redacted", "synthetic"] = "local_only"
    event_date: date | None = None
    disclosure_scope: str | None = Field(default=None, min_length=64, max_length=64)


class Decision(BaseModel):
    rationale: str = Field(min_length=1, max_length=2048)


def _merge_scope(scope, earlier):
    for field in ("facts", "controls", "evidence_ids", "private_knowledge_ids", "related_private_knowledge_ids"):
        scope[field] = sorted(set(scope[field]) | set(earlier.get(field, [])))
    scope["private_knowledge_versions"].update(earlier.get("private_knowledge_versions", {}))
    scope["restricted"] |= earlier["restricted"]


def _collect_private_refs(target, frame):
    for field in ("workspace_private_knowledge", "stale_private_knowledge_alerts"):
        inherited = (frame.get("prior_private_references") or {}).get(field, [])
        for ref in inherited + frame.get(field, []):
            target.setdefault(field, {})[ref["id"]] = ref


def _remove_private_advice(cards, frames):
    refs = {}
    for frame in frames:
        _collect_private_refs(refs, frame)
    phrases = {value.strip().casefold() for group in refs.values() for ref in group.values()
               for field in ("title", "body", "applicability_conditions") if (value := ref.get(field))}
    cards["client_advisories"] = [
        advice for advice in cards["client_advisories"]
        if not any(phrase in " ".join(advice.values()).casefold() for phrase in phrases)
    ]


def create_app(db_path=DEFAULT_DATA / "finrisk.db", store=None, adapter=None):
    store = store or ModelStore(Path(db_path).parent)
    active = {}
    unsupported = set()
    settings_lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        db = app.state.db = open_db(db_path, check_same_thread=False)
        try:
            load_pack(db)
            with atomic(db):
                db.execute(
                    "UPDATE chat_turns SET state='cancelled' WHERE state IN ('streaming','reviewing')"
                )
            yield
        finally:
            tasks = list(active.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            db.close()

    app = FastAPI(
        title="FinRisk Studio",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def local_only(req: Request, call_next):
        host = req.url.hostname
        origin = req.headers.get("origin")
        if host not in {"localhost", "127.0.0.1", "::1"} or (
            origin and origin != str(req.base_url).rstrip("/")
        ):
            return JSONResponse({"detail": "仅限本机同源访问"}, 403)
        reply = await call_next(req)
        reply.headers["Cache-Control"] = "no-store"
        reply.headers["X-Content-Type-Options"] = "nosniff"
        return reply

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        return JSONResponse({"detail": "请求字段无效"}, 422)

    @app.exception_handler(ValueError)
    @app.exception_handler(sqlite3.IntegrityError)
    async def conflict(req, exc):
        reasons = {"existing waiver conflicts with statutory block":"此议题已有豁免决策。请先撤回草稿中的豁免，再改为法定硬阻塞。",
                   "statutory block forbids waiver":"法定硬阻塞禁止接受残余风险或批准内部政策例外。",
                   "resolution note required":"请填写结项或取消原因。",
                   "closing requires dated verified evidence":"关闭待办须选择本工作区已核验的证据。",
                   "effective test requires verified evidence":"有效结论须有已核验证据。"}
        return JSONResponse({"detail": reasons.get(str(exc),"数据不完整或操作与当前状态冲突")}, 409)

    def db():
        return app.state.db

    def session(sid):
        found = db().execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not found:
            raise HTTPException(404, "会话不存在")
        return found

    def disclosure_scope(wid, endpoint, model, revision):
        digest = hashlib.sha256(json.dumps([wid, endpoint, model, revision]).encode())
        if wid:
            # Only changes to the mounted material or destination invalidate a chat consent.
            for table in ("facts", "controls", "control_links", "control_tests", "fact_evidences",
                          "evidences", "private_knowledge"):
                for row in db().execute(f"SELECT * FROM {table} WHERE workspace_id=? ORDER BY rowid", (wid,)):
                    digest.update(json.dumps([table, tuple(row)], ensure_ascii=False).encode())
            name = db().execute("SELECT name FROM workspaces WHERE id=?", (wid,)).fetchone()
            if name:
                digest.update(name[0].encode())
        return digest.hexdigest()

    @app.get("/api/runtime-identity")
    async def runtime_identity():
        resolved_db = Path(db_path).resolve()
        is_test = resolved_db.parent != DEFAULT_DATA.resolve()
        return {
            "app": "FinRisk Studio",
            "version": __version__,
            "instance": "test" if is_test else "production",
            "isolated_data_dir": is_test,
            "data_dir_name": resolved_db.parent.name,
            "db_name": resolved_db.name,
            "knowledge_packs": [name for name, _ in PACK_FILES],
        }

    @app.get("/api/settings/model")
    async def settings(for_disclosure: bool = False, workspace_id: str | None = None):
        status = store.status()
        if for_disclosure and status["mode"] == "external":
            status["disclosure_scope"] = disclosure_scope(
                workspace_id, status["endpoint"], status["model"], status["revision"]
            )
        return status

    @app.get("/api/settings/ollama/models")
    async def ollama():
        url = "http://127.0.0.1:11434/api/tags"
        if EgressGate(db()).inspect(url, {}, provenance="synthetic"):
            raise HTTPException(403, "探测已拦截")
        try:
            async with httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=3, transport=adapter
            ) as client:
                r = await client.get(url)
                r.raise_for_status()
                return {"models": [m["name"] for m in r.json()["models"]]}
        except (httpx.HTTPError, KeyError, ValueError):
            return {"models": []}

    @app.post("/api/settings/model/test")
    @app.put("/api/settings/model")
    async def configure(form: ModelInput, request: Request):
        async with settings_lock:
            cfg = store.settings(form)
            t = Transport(db(), cfg, {"provenance": "synthetic"}, adapter)
            try:
                async with t.request(
                    [{"role": "user", "content": "Reply OK."}], max_tokens=16
                ) as result:
                    result.raise_for_status()
                    if not json.loads(await result.aread())["choices"][0]["message"]:
                        raise ValueError()
            except (httpx.HTTPError, PermissionError, ValueError, KeyError, IndexError):
                raise HTTPException(400, "测试失败，请核对端点、模型及凭据")
            if request.method == "PUT":
                store.save(cfg)
                for task in active.values():
                    task.cancel()
                return store.status()
            return {"ok": True}

    @app.get("/api/workspaces")
    async def workspaces():
        return rows(db(), "SELECT * FROM workspaces ORDER BY is_default DESC, rowid DESC")

    @app.get("/api/sessions")
    async def sessions():
        return rows(db(), "SELECT * FROM sessions ORDER BY rowid DESC")

    @app.post("/api/sessions")
    async def new(form: SessionInput):
        sid = uuid4().hex
        with atomic(db()):
            db().execute(
                "INSERT INTO sessions(id,title,workspace_id) VALUES(?,?,?)",
                (sid, form.title, form.workspace_id),
            )
        return {"id": sid}

    @app.patch("/api/sessions/{sid}")
    async def rename_session(sid: str, form: SessionRename):
        session(sid)
        title = form.title.strip()
        if not title:
            raise HTTPException(422, "会话标题不能为空")
        if len(title) > 80:
            raise HTTPException(422, "会话标题不能超过 80 字")
        with atomic(db()):
            db().execute("UPDATE sessions SET title=? WHERE id=?", (title, sid))
        return {"id": sid, "title": title}

    @app.delete("/api/sessions/{sid}")
    async def delete_session(sid: str):
        session(sid)
        has_assessment = db().execute(
            "SELECT 1 FROM assessments WHERE session_id=? LIMIT 1", (sid,)
        ).fetchone()
        has_confirmed = db().execute(
            "SELECT 1 FROM fact_proposals WHERE session_id=? AND status='confirmed' LIMIT 1",
            (sid,),
        ).fetchone()
        if has_assessment or has_confirmed:
            raise HTTPException(
                409,
                "该会话已关联研判评估或已入账档案，为保留审计链不可删除，可重命名整理",
            )
        running = active.pop(sid, None)
        if running:
            running.cancel()
            with suppress(asyncio.CancelledError):
                await running
        with atomic(db()):
            # Re-verify inside the write transaction before cascading delete.
            if db().execute(
                "SELECT 1 FROM assessments WHERE session_id=? LIMIT 1", (sid,)
            ).fetchone() or db().execute(
                "SELECT 1 FROM fact_proposals WHERE session_id=? AND status='confirmed' LIMIT 1",
                (sid,),
            ).fetchone():
                raise HTTPException(
                    409,
                    "该会话已关联研判评估或已入账档案，为保留审计链不可删除，可重命名整理",
                )
            db().execute(
                "DELETE FROM chat_risk_decisions WHERE turn_id IN (SELECT id FROM chat_turns WHERE session_id=?)",
                (sid,),
            )
            db().execute("DELETE FROM chat_turns WHERE session_id=?", (sid,))
            db().execute("DELETE FROM fact_proposals WHERE session_id=?", (sid,))
            db().execute("DELETE FROM messages WHERE session_id=?", (sid,))
            db().execute("DELETE FROM sessions WHERE id=?", (sid,))
        return {"deleted": True, "id": sid}

    @app.get("/api/knowledge")
    async def knowledge(q: str = "跨境支付", as_of: date | None = None):
        day = (as_of or date.today()).isoformat()
        return dict(
            current=retrieve(db(), q, assessment_date=day),
            notices=retrieve(
                db(), q, assessment_date=day, legal_status=NOTICE_STATUSES
            ),
        )

    @app.get("/api/sessions/{sid}")
    async def state(sid: str):
        return dict(
            session=dict(session(sid)),
            turns=rows(
                db(),
                """SELECT t.*,q.body question,a.body answer
            FROM chat_turns t JOIN messages q ON t.id=q.id JOIN messages a ON t.answer_id=a.id
            WHERE t.session_id=? ORDER BY t.rowid""",
                (sid,),
            ),
            proposals=rows(
                db(),
                "SELECT * FROM fact_proposals WHERE session_id=? ORDER BY rowid DESC",
                (sid,),
            ),
            decisions=rows(
                db(),
                """SELECT d.* FROM chat_risk_decisions d JOIN chat_turns t ON d.turn_id=t.id
            WHERE t.session_id=?""",
                (sid,),
            ),
        )

    @app.post("/api/proposals/{pid}/{action}")
    async def resolve(pid: str, action: Literal["confirm", "ignore"]):
        return (confirm_package if action == "confirm" else ignore_package)(db(), pid)

    @app.post("/api/turns/{tid}/issues/{index}/decision")
    async def decide(tid: str, index: int, form: Decision):
        with atomic(db()):
            db().execute(
                "INSERT INTO chat_risk_decisions(turn_id,issue_index,rationale) VALUES(?,?,?)",
                (tid, index, form.rationale),
            )
        return {"saved": True}

    @app.post("/api/sessions/{sid}/ask")
    async def ask(sid: str, form: Question):
        current = session(sid)
        cfg = store.settings()

        def scope_matches():
            return form.disclosure_scope == disclosure_scope(
                session(sid)["workspace_id"], cfg.endpoint, cfg.model, store.revision()
            )

        if form.disclosure_scope and not scope_matches():
            raise HTTPException(412, "模型配置或挂载档案已变更，请重新确认外发范围")
        previous = active.get(sid)
        if previous:
            previous.cancel()
        tid, aid = uuid4().hex, uuid4().hex
        wid = current["workspace_id"]
        # Only include prior turns whose disclosure permits this destination.
        history = rows(
            db(),
            """SELECT q.body question,a.body answer,t.state,t.disclosure,t.review_json FROM chat_turns t
            JOIN messages q ON q.id=t.id JOIN messages a ON a.id=t.answer_id
            WHERE t.session_id=? ORDER BY t.rowid DESC LIMIT 8""",
            (sid,),
        )
        external = endpoint_type(cfg.endpoint) == "external_remote"
        include_profile = bool(wid) and (
            not external or form.provenance in {"manually_redacted", "synthetic"}
        )
        # Build the system message again immediately before each network send,
        # including capability retries. Earlier model output cannot be redacted reliably.
        messages = [dict(role="system", content=""), dict(role="user", content=form.text)]
        context_at_send = {}
        generated_inputs = []
        locus_state = {"locus": None, "reason": ""}
        attached = {
            table: [r[0] for r in db().execute(f"SELECT id FROM {table} WHERE workspace_id=?", (wid,))]
            if include_profile else []
            for table in ("facts", "controls")
        }

        def evidence_now(scope, assessment_day):
            linked = linked_evidence(db(), wid, scope["facts"], scope["controls"])
            original = rows(db(), "SELECT id,provenance,sensitivity FROM evidences WHERE workspace_id=? "
                            "AND id IN (SELECT value FROM json_each(?))", (wid, json.dumps(scope["evidence_ids"])))
            if len(original) != len(set(scope["evidence_ids"])):
                original.append({"provenance": "local_only", "sensitivity": "internal"})
            return linked + original + private_metadata(db(), wid, scope, assessment_day)

        def prepare(stage_messages, *, derived):
            if form.disclosure_scope and not scope_matches():
                raise PermissionError("模型配置或挂载档案已变更，请重新确认外发范围")
            day = date.today().isoformat()
            assessment_day = form.event_date.isoformat() if form.event_date else day
            scope = {}
            prompt = assemble_context(
                db(), form.text, workspace_id=wid if include_profile else None, corridor_id=current["corridor_id"],
                fact_ids=attached["facts"], control_ids=attached["controls"],
                assessment_date=assessment_day,
                reference_date=day, event_date_known=bool(form.event_date), external=external, disclosure=scope,
                contract=STUDIO_CONTRACT,
                settlement_locus=locus_state["locus"],
                settlement_reason=locus_state["reason"],
            )
            frame = json.loads(prompt.split("\n本地只读资料\n", 1)[1])
            history_messages = []
            earlier_refs = {}
            for h in reversed(history):
                if h["state"] != "complete" or not h["review_json"]:
                    continue
                review = json.loads(h["review_json"])
                prior = review.get("disclosure_scope")
                meta = evidence_now(prior, assessment_day) if prior else []
                scope["restricted"] |= any(e["sensitivity"] == "restricted_str" for e in meta)
                if external and (h["disclosure"] == "local_only" or not prior or
                                 any(not externally_allowed(e) for e in meta)):
                    continue
                if any(e.get("stale_reference") for e in meta):
                    continue
                if prior:
                    _merge_scope(scope, prior)
                    _collect_private_refs(earlier_refs, review.get("turn_context") or {})
                notes = review["review_notes"]
                answer = h["answer"] + ("\n深度复核修正：" + " ".join(notes) if notes else "")
                history_messages.extend([dict(role="user", content=h["question"]), dict(role="assistant", content=answer)])
            meta = evidence_now(scope, assessment_day)
            if derived:
                for previous, previous_frame in generated_inputs:
                    meta.extend(evidence_now(previous, assessment_day))
                    _merge_scope(scope, previous)
                    _collect_private_refs(earlier_refs, previous_frame)
                if not external and any(e.get("stale_reference") for e in meta):
                    raise PermissionError("口径版本或复核状态已改变，请重新提问")
            if earlier_refs:
                for field, refs in earlier_refs.items():
                    for ref in frame.get(field, []):
                        refs.pop(ref["id"], None)
                frame["prior_private_references"] = {k: list(v.values()) for k, v in earlier_refs.items()}
            if not derived:
                generated_inputs.append((scope, frame))
            context_at_send.update(frame=frame, scope=scope)
            focus = (
                "\n本轮已答清的事实直接用作前提，绝不重问已知事实；仅保留仍会改变结论或动作的关键缺口。"
                "不要索取可识别客户的名称或账户来回答路径问题。"
                if history_messages
                else ""
            )
            output = [dict(role="system", content=prompt + focus + stage_messages[0]["content"]),
                      *history_messages, *stage_messages[1:]]
            return output, dict(provenance=form.provenance, workspace_id=wid, evidence=meta,
                                sensitivity="restricted_str" if scope["restricted"] else "internal")

        with atomic(db()):
            db().executemany(
                "INSERT INTO messages(id,session_id,role,body) VALUES(?,?,?,?)",
                [(tid, sid, "user", form.text), (aid, sid, "assistant", "")],
            )
            db().execute(
                "INSERT INTO chat_turns VALUES(?,?,?,'streaming',NULL,?)",
                (tid, sid, aid, form.provenance if external else "local_only"),
            )
        wire = Transport(db(), cfg, {}, adapter, unsupported, prepare=prepare)
        queue = asyncio.Queue()

        def event(name, **fields):
            data = json.dumps(
                dict(turn_id=tid, session_id=sid, **fields), ensure_ascii=False
            )
            queue.put_nowait(f"event: {name}\ndata: {data}\n\n")

        async def work():
            answer = ""
            cards_task = None
            try:
                day = date.today().isoformat()
                assessment_day = form.event_date.isoformat() if form.event_date else day
                if has_psp_settlement_candidates(db(), form.text, assessment_date=assessment_day):
                    if form.disclosure_scope and not scope_matches():
                        raise PermissionError("模型配置或挂载档案已变更，请重新确认外发范围")
                    pre_scope = {}
                    assemble_context(
                        db(), form.text, workspace_id=wid if include_profile else None,
                        corridor_id=current["corridor_id"], fact_ids=attached["facts"],
                        control_ids=attached["controls"], assessment_date=assessment_day,
                        reference_date=day, event_date_known=bool(form.event_date),
                        external=external, disclosure=pre_scope, contract=STUDIO_CONTRACT,
                    )
                    pre_meta = evidence_now(pre_scope, assessment_day)
                    locus_query = "\n".join(
                        [*(h["question"] for h in reversed(history) if h["state"] == "complete"), form.text]
                    )
                    classified = await wire.classify_settlement_locus(
                        locus_query,
                        scope_override=dict(
                            provenance=form.provenance,
                            workspace_id=wid,
                            evidence=pre_meta,
                            sensitivity="restricted_str" if pre_scope.get("restricted") else "internal",
                        ),
                    )
                    locus_state["locus"] = classified.settlement_locus
                    locus_state["reason"] = classified.reason

                # Schedule the quick connection first, then run the independent deep assessment.
                async def fast():
                    nonlocal answer
                    rule = (
                        "站在支付机构风控负责人视角，直接向业务负责人输出自然中文首答，严禁输出 JSON。\n"
                        "1. 锐度优先与低风险比例原则：第一段直接回答“能不能做”。对事实清楚、结构常见的低风险交易，"
                        "直接给“可以 / 正常办理”，加 1–2 个常规核对点；不得把“没有材料就拒做 / 先不入账”作为默认分支，"
                        "不得把普通非敏感国家的例行制裁筛查写成核心风险。对存在关键分歧或高风险结构的交易，"
                        "明确给出有条件的“能”或“不能”，写明 2–3 个决定性条件及成立与不成立时的动作。"
                        "严禁用“暂缓核证”“需进一步核实”“视具体情况而定”替代明确结论。\n"
                        "2. 特异性与支付机构自身风险优先：判断时优先关注支付机构自身可能遭受的风险，其中资金层面最严峻"
                        "（资金被冻结或止付、被追索或被要求退款、拒付损失、垫资损失、在途资金无法结算、通道被关停），"
                        "合规定性与客户层面风险排在其后；在具体风险展开上按“本品类或本结构独有风险 → 本地区或本贸易方式共有风险 → 普适控制”排序，"
                        "常规客户尽调、普通国家例行制裁筛查、银行一般同意这类普适控制最多一句带过，不得写成核心风险。\n"
                        "3. 先判路径再用卡、不把未披露事实当已知、严守红线：援引知识前先判断本案资金路径与收结汇发生地（银行还是支付机构、境外还是境内），"
                        "再对照 applies_when 决定援引哪些卡片，不适用本案路径的规则不得套用。"
                        "用户没有说明的我方资质、名录登记子项、核定限额、资金存放位置等未披露事实，只能以条件句表述（“若……则……”），严禁断言“我方子项不含 / 已含”。"
                        "严禁输出拆单、对敲、改品名、低报货值、倒签、虚拟币绕道等规避方案；法定禁令不可商业豁免；"
                        "未经证实不得定性违法，缺乏任何事实依据时不得宣称已核实或已合规；法定阻断须引用具体法规或来源。\n"
                        "4. 追问规范：非低风险问题在首答结尾给 1–3 个会改变结论的追问（每条只问 1 个“答案不同、结论就不同”的本案关键事实，全篇问号不超过 3 个）；"
                        "低风险问题给 0–1 个追问（事实充分时可给 0 个，无需凑问题）；不重复问已陈述的事实，不在追问中索要整批单证。\n"
                        "5. 篇幅与风格：快答正文目标 400–800 字，硬上限 1,000 字（事实清楚的低风险简单交易 250–450 字，复杂结构 500–800 字，绝不超过 1,000 字）；"
                        "结论先行、直截了当，不铺垫背景、不重复题干；引用法规写正式名称，勿暴露内部知识卡英文编号，不刷免责声明，不说教，不堆砌通用审查清单。"
                    )
                    if locus_state["locus"] == "unclear":
                        rule += (
                            "\n补充要求：本案境内收结汇由银行还是中国大陆持牌支付机构办理尚未明确，"
                            "请把“境内收结汇由银行还是支付机构办理”列为追问之一，并按两种路径简述适用差异。"
                        )
                    async for delta in wire.fast(instruct(messages, rule)):
                        answer += delta
                        event("stage1_delta", text=delta)
                    if not answer.strip():
                        raise ValueError("快答为空")

                fast_task = asyncio.create_task(fast())
                await fast_task
                with atomic(db()):
                    db().execute("UPDATE messages SET body=? WHERE id=?", (answer, aid))
                    db().execute(
                        "UPDATE chat_turns SET state='reviewing' WHERE id=?", (tid,)
                    )
                event("stage1_done")
                cards_task = asyncio.create_task(wire.cards(messages))
                cards = await cards_task
                align_cards_with_answer(answer, cards)
                _remove_private_advice(cards, [frame for _, frame in generated_inputs])
                event("cards_ready", **dict(cards, review_notes=[], deep_verified=False))
                notes = await wire.compare(messages, answer, cards)
                user_material = "\n".join(
                    [*(h["question"] for h in reversed(history) if h["state"] == "complete"), form.text]
                )
                for alert in detect_red_line_conflicts(answer, cards, user_text=user_material):
                    if alert not in notes:
                        notes.append(alert)
                cards.update(review_notes=notes, deep_verified=not notes, disclosure_scope=context_at_send["scope"],
                             turn_context=context_at_send["frame"])
                with atomic(db()):
                    for package in cards["fact_proposals"]:
                        stage_package(db(), sid, package, tid)
                    db().execute(
                        "UPDATE chat_turns SET state='complete',review_json=? WHERE id=?",
                        (json.dumps(cards, ensure_ascii=False), tid),
                    )
                event("stage2_done", **cards)
            except asyncio.CancelledError:
                finish("cancelled", answer)
                event("cancelled")
                raise
            except Exception as exc:
                finish("failed", answer)
                reason = (
                    str(exc)
                    if isinstance(exc, PermissionError)
                    else "模型回复未完成，请检查连接或重试"
                )
                event("failed", reason=reason, disclosure_invalid=isinstance(exc, PermissionError))
            finally:
                if cards_task:
                    cards_task.cancel()
                    await asyncio.gather(cards_task, return_exceptions=True)
                if active.get(sid) is asyncio.current_task():
                    active.pop(sid, None)
                queue.put_nowait(None)

        def finish(status, answer):
            with atomic(db()):
                db().execute(
                    "UPDATE messages SET body=?,degraded_mode=1,degraded_reason=? WHERE id=?",
                    (answer, status, aid),
                )
                db().execute("UPDATE chat_turns SET state=? WHERE id=?", (status, tid))

        # Cancellation may arrive before the new task gets its first event-loop slice.
        def settled(done):
            if (
                done.cancelled()
                and db()
                .execute("SELECT state FROM chat_turns WHERE id=?", (tid,))
                .fetchone()[0]
                == "streaming"
            ):
                finish("cancelled", "")
                event("cancelled")
                queue.put_nowait(None)
            if active.get(sid) is done:
                active.pop(sid, None)

        event("turn_started")
        task = active[sid] = asyncio.create_task(work())
        task.add_done_callback(settled)

        async def stream():
            try:
                while (item := await queue.get()) is not None:
                    yield item
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    app.include_router(register_assessments(db, db_path, store))
    app.include_router(register_private_knowledge(db))
    app.include_router(register_regwatch(db))
    app.include_router(register_governance(db))
    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="studio")
    return app


app = create_app()
