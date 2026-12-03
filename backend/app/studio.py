"""Single-worker, loopback Studio API and its built React client."""

import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import date
import json
import sqlite3
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field

from .config import DEFAULT_DATA, ROOT, endpoint_type
from .context_assembler import assemble_context
from .db import atomic, open_db
from .egress import EgressGate
from .knowledge import load_pack, retrieve, NOTICE_STATUSES
from .model_settings import ModelInput, ModelStore
from .progressive import Transport, instruct
from .proposals import TABLES, confirm_package, ignore_package, stage_package


class SessionInput(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    workspace_id: str | None = None


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    provenance: Literal["local_only", "manually_redacted", "synthetic"] = "local_only"
    event_date: date | None = None


class Decision(BaseModel):
    rationale: str = Field(min_length=1, max_length=2048)


def rows(db, sql, params=()):
    return [dict(r) for r in db.execute(sql, params)]


def create_app(db_path=DEFAULT_DATA / "finrisk.db", store=None, adapter=None):
    store = store or ModelStore()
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

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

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
        return JSONResponse({"detail": "数据不完整或操作与当前状态冲突"}, 409)

    def db():
        return app.state.db

    def session(sid):
        found = db().execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not found:
            raise HTTPException(404, "会话不存在")
        return found

    @app.get("/api/settings/model")
    async def settings():
        return store.status()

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
        return rows(db(), "SELECT * FROM workspaces ORDER BY rowid DESC")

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

    @app.get("/api/workspaces/{wid}/records")
    async def records(wid: str):
        return {
            table: rows(db(), f"SELECT * FROM {table} WHERE workspace_id=?", (wid,))
            for table in TABLES.values()
        }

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
        previous = active.get(sid)
        if previous:
            previous.cancel()
        tid, aid = uuid4().hex, uuid4().hex
        wid = current["workspace_id"]
        today = date.today().isoformat()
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
        messages = [
            {
                "role": "system",
                "content": assemble_context(
                    db(),
                    form.text,
                    workspace_id=wid if include_profile else None,
                    fact_ids=[
                        r[0]
                        for r in db().execute(
                            "SELECT id FROM facts WHERE workspace_id=?", (wid,)
                        )
                    ]
                    if include_profile
                    else (),
                    control_ids=[
                        r[0]
                        for r in db().execute(
                            "SELECT id FROM controls WHERE workspace_id=?", (wid,)
                        )
                    ]
                    if include_profile
                    else (),
                    assessment_date=form.event_date.isoformat()
                    if form.event_date
                    else today,
                    reference_date=today,
                    event_date_known=bool(form.event_date),
                ),
            }
        ]
        for h in reversed(history):
            if h["disclosure"] == "local_only" and external:
                continue
            messages.append(dict(role="user", content=h["question"]))
            if h["answer"]:
                notes = json.loads(h["review_json"])["review_notes"] if h["review_json"] else []
                prior = h["answer"] + ("\n深度复核修正：" + " ".join(notes) if notes else "")
                messages.append(dict(role="assistant", content=prior))
        messages.append(dict(role="user", content=form.text))
        with atomic(db()):
            db().executemany(
                "INSERT INTO messages(id,session_id,role,body) VALUES(?,?,?,?)",
                [(tid, sid, "user", form.text), (aid, sid, "assistant", "")],
            )
            db().execute(
                "INSERT INTO chat_turns VALUES(?,?,?,'streaming',NULL,?)",
                (tid, sid, aid, form.provenance if external else "local_only"),
            )
        wire = Transport(
            db(),
            cfg,
            dict(provenance=form.provenance, workspace_id=wid),
            adapter,
            unsupported,
        )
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
                # Schedule the quick connection first, then run the independent deep assessment.
                async def fast():
                    nonlocal answer
                    rule = "只给自然中文快答：先结论，四层按题取舍，最后1–3个关键追问。合计约120–180字，不输出 JSON。"
                    async for delta in wire.fast(instruct(messages, rule)):
                        answer += delta
                        event("stage1_delta", text=delta)
                    if not answer.strip():
                        raise ValueError("快答为空")

                fast_task = asyncio.create_task(fast())
                cards_task = asyncio.create_task(wire.cards(messages))
                await fast_task
                with atomic(db()):
                    db().execute("UPDATE messages SET body=? WHERE id=?", (answer, aid))
                    db().execute(
                        "UPDATE chat_turns SET state='reviewing' WHERE id=?", (tid,)
                    )
                event("stage1_done")
                cards = await cards_task
                event("cards_ready", **dict(cards, review_notes=[], deep_verified=False))
                notes = await wire.compare(messages, answer, cards)
                cards.update(review_notes=notes, deep_verified=not notes)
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
                event("failed", reason=reason)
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

    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="studio")
    return app


app = create_app()
