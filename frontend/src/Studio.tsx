import { useEffect, useRef, useState } from "react"
import { Workflow, SquarePen, Activity, ArrowUp } from "lucide-react"
import { Button } from "./components/ui/button"
import { Modal } from "./components/ui/dialog"
import { EditDialog, items, type Editor } from "./Governance"
import { Assessments } from "./Assessments"
import { Archive, Library } from "./WorkspaceData"
import { PrivateKnowledge } from "./PrivateKnowledge"
import { RegWatch } from "./RegWatch"
import { ModelDialog } from "./ModelDialog"
import {
  api,
  errText,
  words,
  type Session,
  type RuntimeIdentity,
  type Status,
  type Snapshot,
  type Row,
  type Turn,
  type Cards,
} from "./studio-api"

export function App() {
  const [page, view] = useState("工作台"),
    [sessions, list] = useState<Session[]>([]),
    [spaces, setSpaces] = useState<Row[]>([]),
    [wid, workspace] = useState(""),
    [records, archive] = useState<Record<string, Row[]>>({})
  const [status, configure] = useState<Status | null>(null),
    [identity, setIdentity] = useState<RuntimeIdentity | null>(null),
    [settings, open] = useState(false),
    [data, snapshot] = useState<Snapshot | null>(null),
    [turns, write] = useState<Turn[]>([])
  const [question, input] = useState(""),
    [disclose, consent] = useState<string | null>(""),
    [date, day] = useState(""),
    [busy, working] = useState(false),
    [error, fail] = useState(""),
    [selected, selectTurn] = useState("")
  const [decision, chooseDecision] = useState<{ id: string; i: number } | null>(
      null,
    ),
    [reason, reasonText] = useState("")
  const [editor, edit] = useState<Editor | null>(null),
    [aid, assessment] = useState("")
  const active = useRef(""),
    run = useRef<AbortController | null>(null),
    sequence = useRef(0),
    consentRequest = useRef(0),
    bottom = useRef<HTMLDivElement>(null)
  async function lists() {
    const [s, w] = await Promise.all([
      api<Session[]>("sessions"),
      api<Row[]>("workspaces"),
    ])
    list(s)
    setSpaces(w)
    return s
  }
  async function refresh(sid: string) {
    const stamp = sequence.current
    const d = await api<Snapshot>("sessions/" + sid)
    if (active.current !== sid || sequence.current !== stamp) return
    snapshot(d)
    write(d.turns)
    workspace(d.session.workspace_id || "")
    await lists()
  }
  function stop() {
    sequence.current++
    consent((value) => value ?? "")
    run.current?.abort()
    run.current = null
    working(false)
    write((ts) =>
      ts.map((t) =>
        ["streaming", "reviewing"].includes(t.state)
          ? { ...t, state: "cancelled" }
          : t,
      ),
    )
  }
  function switchTo(id: string) {
    stop()
    active.current = id
    selectTurn("")
    consent("")
    day("")
    snapshot(null)
    write([])
    input("")
    fail("")
    view("工作台")
    if (id) void refresh(id).catch((e) => fail(errText(e)))
  }
  useEffect(() => {
    void api<RuntimeIdentity>("runtime-identity")
      .then(setIdentity)
      .catch(() => {})
    void api<Status>("settings/model")
      .then((s) => {
        configure(s)
        open(!s.configured)
      })
      .catch((e) => fail(errText(e)))
    void lists()
      .then((s) => {
        if (s[0]) switchTo(s[0].id)
      })
      .catch((e) => fail(errText(e)))
    return () => run.current?.abort()
  }, [])
  useEffect(() => {
    consentRequest.current++
    consent("")
  }, [wid])
  useEffect(() => {
    let valid = true
    archive({})
    if (wid)
      void api<Record<string, Row[]>>("workspaces/" + wid + "/records")
        .then((r) => {
          if (valid) archive(r)
        })
        .catch((e) => fail(errText(e)))
    return () => {
      valid = false
    }
  }, [wid, data])
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "nearest" })
  }, [turns.at(-1)?.answer, turns.length])
  async function confirmDisclosure(checked: boolean) {
    const request = ++consentRequest.current
    consent(checked ? null : "")
    if (!checked) return
    const stamp = sequence.current
    try {
      const query = new URLSearchParams({ for_disclosure: "true" })
      if (wid) query.set("workspace_id", wid)
      const latest = await api<Status>("settings/model?" + query)
      if (stamp !== sequence.current || request !== consentRequest.current) return
      if (latest.revision !== status?.revision || latest.endpoint !== status?.endpoint ||
          latest.model !== status?.model || !latest.disclosure_scope) {
        consent("")
        configure(latest)
        fail("模型配置已变更，请重新确认外发范围")
        return
      }
      consent(latest.disclosure_scope)
    } catch (e) {
      if (stamp === sequence.current && request === consentRequest.current) {
        consent("")
        fail(errText(e))
      }
    }
  }
  async function send() {
    const text = question.trim()
    if (!text || (status?.mode === "external" && !disclose)) return
    if (!status?.configured) {
      open(true)
      return
    }
    stop()
    const controller = new AbortController()
    run.current = controller
    working(true)
    fail("")
    input("")
    selectTurn("")
    const current = () =>
      run.current === controller && !controller.signal.aborted
    try {
      let sid = active.current
      if (!sid) {
        const s = await api<Session>("sessions", "POST", {
          title: text.slice(0, 32),
          workspace_id: wid || null,
        })
        if (!current()) return
        active.current = sid = s.id
        await lists()
      }
      if (!current()) return
      const response = await fetch("/api/sessions/" + sid + "/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          provenance: disclose ? "manually_redacted" : "local_only",
          disclosure_scope: disclose || undefined,
          event_date: date || null,
        }),
        signal: controller.signal,
      })
      if (response.status === 412 && current()) {
        consent("")
        input((draft) => draft || text)
        const latest = await api<Status>("settings/model")
        if (current()) configure(latest)
      }
      if (!response.ok) throw Error((await response.json()).detail)
      const reader = response
        .body!.pipeThrough(new TextDecoderStream())
        .getReader()
      let buffer = ""
      while (current()) {
        const part = await reader.read()
        if (part.done) break
        buffer += part.value
        let at
        while ((at = buffer.indexOf("\n\n")) >= 0) {
          const frame = buffer.slice(0, at)
          buffer = buffer.slice(at + 2)
          const [name, payload] = frame.split("\n")
          const v = JSON.parse(payload.slice(6))
          if (!current() || v.session_id !== sid) continue
          if (name === "event: turn_started")
            write((ts) => [
              ...ts,
              {
                id: v.turn_id,
                question: text,
                answer: "",
                state: "streaming",
                review_json: null,
              },
            ])
          if (name === "event: stage1_delta")
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id ? { ...t, answer: t.answer + v.text } : t,
              ),
            )
          if (name === "event: stage1_done")
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id ? { ...t, state: "reviewing" } : t,
              ),
            )
          if (name === "event: cards_ready" || name === "event: stage2_done")
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id
                  ? {
                      ...t,
                      state:
                        name === "event: stage2_done"
                          ? "complete"
                          : "reviewing",
                      review_json: JSON.stringify(v),
                    }
                  : t,
              ),
            )
          if (name === "event: failed") {
            if (v.disclosure_invalid) consent("")
            fail(v.reason)
          }
        }
      }
      if (current()) await refresh(sid)
    } catch (e) {
      if (current()) fail(errText(e))
    } finally {
      if (current()) {
        working(false)
        run.current = null
      }
    }
  }
  const chosen = turns.find((t) => t.id === selected) || turns.at(-1)
  const cards: Cards | null = chosen?.review_json
    ? JSON.parse(chosen.review_json)
    : null
  const renderIssue = (i: Cards["assessment_issues"][number], n: number) => {
    const d = data?.decisions.find(
      (d) => d.turn_id === chosen!.id && d.issue_index === n,
    )
    return (
      <article key={n}>
        <div className="badges">
          {[i.gate_effect, i.risk_domain, i.liability_bearer, i.owner_role].map((v) => (
            <span className={v} key={v}>{words[v]}</span>
          ))}
        </div>
        <p>{i.summary}</p>
        {d ? (
          <small>已记录 · {d.rationale}</small>
        ) : i.gate_effect === "routine_check" ? (
          <small className="routine-note">常规办理核对（非阻塞）</small>
        ) : (
          <Button
            size="sm"
            variant="outline"
            disabled={i.gate_effect !== "commercial_mitigation"}
            onClick={() => {
              reasonText("")
              chooseDecision({ id: chosen!.id, i: n })
            }}
          >
            {i.gate_effect === "hard_block"
              ? "禁止内部豁免"
              : i.gate_effect === "verify_before_launch"
                ? "须补证"
                : "记录商业风险决定"}
          </Button>
        )}
      </article>
    )
  }
  async function action(path: string, body?: unknown) {
    try {
      await api(path, "POST", body)
      await refresh(active.current)
    } catch (e) {
      fail(errText(e))
    }
  }
  const proposals =
    data?.proposals.filter(
      (p) => p.status === "pending" && p.source_message_id === chosen?.id,
    ) || []
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-icon">
            <Workflow size={20} />
          </span>
          <strong>
            FinRisk <span>Studio</span>
          </strong>
          <small className="brand-ver">v{identity?.version || "0.3.0"}</small>
        </div>
        <nav>
          {["工作台", "档案", "定稿与待办", "法规库"].map((p) => (
            <button
              key={p}
              aria-current={page === p ? "page" : undefined}
              onClick={() => {
                if (page !== p && busy) stop()
                view(p)
              }}
            >
              {p}
            </button>
          ))}
        </nav>
        <button
          className={
            "endpoint studio-endpoint" +
            (status?.mode === "external" ? " endpoint-external" : "")
          }
          onClick={() => open(true)}
        >
          <i />
          {status?.configured
            ? (status.mode === "ollama" ? "本机 · " : "外部 API · ") +
              status.model
            : "配置模型"}
        </button>
      </header>
      <div className="body">
        <aside className="sidebar">
          <button className="quick" onClick={() => switchTo("")}>
            <SquarePen size={16} />
            新建快问
          </button>
          <label className="nav-label">
            机构档案
            <select
              aria-label="选择机构档案"
              value={wid}
              onChange={(e) => {
                switchTo("")
                workspace(e.target.value)
                view("档案")
              }}
            >
              <option value="">未挂载档案</option>
              {spaces.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <div className="space-actions">
            <button
              onClick={() =>
                edit({
                  title: "新建工作区",
                  fields: [
                    { key: "name", label: "工作区名称", required: true },
                  ],
                  save: async (v) => {
                    const r = await api<{ id: string }>("workspaces", "POST", v)
                    await lists()
                    if (!active.current || data?.session.workspace_id) {
                      switchTo("")
                      workspace(r.id)
                      view("档案")
                    }
                  },
                })
              }
            >
              新建工作区
            </button>
            {wid && (
              <button
                onClick={() =>
                  edit({
                    title: "重命名工作区",
                    fields: [
                      {
                        key: "name",
                        label: "工作区名称",
                        value: spaces.find((s) => s.id === wid)?.name,
                        required: true,
                      },
                    ],
                    save: async (v) => {
                      await api("workspaces/" + wid, "PATCH", v)
                      await lists()
                    },
                  })
                }
              >
                重命名
              </button>
            )}
            {data && !data.session.workspace_id && (
              <button
                onClick={() =>
                  edit({
                    title: "绑定当前会话",
                    fields: [
                      {
                        key: "workspace_id",
                        label: "工作区",
                        options: items(spaces),
                        required: true,
                      },
                    ],
                    save: async (v) => {
                      await api(
                        "sessions/" + data.session.id + "/bind",
                        "POST",
                        v,
                      )
                      await refresh(data.session.id)
                    },
                  })
                }
              >
                绑定当前会话
              </button>
            )}
          </div>
          <div className="nav-label">历史会话</div>
          {sessions.map((s) => (
            <button
              key={s.id}
              className={
                "corridor " + (s.id === active.current ? "selected" : "")
              }
              onClick={() => switchTo(s.id)}
            >
              {s.title}
            </button>
          ))}
        </aside>
        {page === "工作台" ? (
          <main className="workspace">
            <section className="conversation">
              <div className="thread-head">
                <div className="crumb">机构风控工作台</div>
                <h1>
                  {sessions.find((s) => s.id === active.current)?.title ||
                    "一句话快问"}
                </h1>
              </div>
              <div className="transcript">
                {!turns.length && (
                  <div className="quick-empty">
                    <SquarePen />
                    <h2>从一个业务问题开始</h2>
                  </div>
                )}
                {turns.map((t) => {
                  const c: Cards | null = t.review_json
                    ? JSON.parse(t.review_json)
                    : null
                  return (
                    <div key={t.id} className="turn">
                      <div className="question">
                        <span className="user-label">我</span>
                        <p>{t.question}</p>
                      </div>
                      <div className="reply">
                        <div className="reply-id">
                          <Activity size={14} />
                          研判助手
                        </div>
                        <p className="prose-answer">{t.answer}</p>
                        <button
                          className="review-note"
                          onClick={() => selectTurn(t.id)}
                        >
                          {t.state !== "complete"
                            ? words[t.state]
                            : c?.deep_verified
                              ? "复核完成"
                              : c
                              ? "深度复核修正"
                                : words[t.state]}
                        </button>
                        {c?.review_notes.map((n) => (
                          <p className="correction" key={n}>
                            {n}
                          </p>
                        ))}
                      </div>
                    </div>
                  )
                })}
                <div ref={bottom} />
              </div>
              <form
                className="composer"
                onSubmit={(e) => {
                  e.preventDefault()
                  void send()
                }}
              >
                <textarea
                  aria-label="输入问题"
                  placeholder="描述资金路径，或补充一条事实…"
                  value={question}
                  onChange={(e) => input(e.target.value)}
                />
                <div>
                  <label>
                    <input
                      type="date"
                      aria-label="业务发生日"
                      value={date}
                      onChange={(e) => day(e.target.value)}
                    />
                  </label>
                  {status?.mode === "external" && (
                    <label>
                      <input
                        type="checkbox"
                        checked={disclose !== ""}
                        onChange={(e) => void confirmDisclosure(e.target.checked)}
                      />{" "}
                      {wid
                        ? "本会话后续材料及所选档案已脱敏，可发往当前模型"
                        : "本会话后续材料已脱敏，可发往当前模型"}
                    </label>
                  )}
                  {busy && (
                    <button type="button" onClick={stop}>
                      停止
                    </button>
                  )}
                  <Button
                    aria-label="发送问题"
                    disabled={
                      !question.trim() ||
                      (status?.mode === "external" && !disclose)
                    }
                  >
                    <ArrowUp size={16} />
                  </Button>
                </div>
              </form>
            </section>
            <aside className="rail studio-rail">
              <h2>评审栏</h2>
              {turns.length > 1 && (
                <select
                  aria-label="评审轮次"
                  value={chosen?.id}
                  onChange={(e) => selectTurn(e.target.value)}
                >
                  {turns.map((t, i) => (
                    <option key={t.id} value={t.id}>
                      第 {i + 1} 轮 · {t.question.slice(0, 14)}
                    </option>
                  ))}
                </select>
              )}
              <section>
                <h3>我方风险与责任议题</h3>
                {!cards?.assessment_issues.length && (
                  <p className="subtle">
                    {chosen?.state === "reviewing"
                      ? "正在核验法域、方向与门控…"
                      : "暂无议题"}
                  </p>
                )}
                {cards?.assessment_issues.slice(0, 3).map((i, n) => renderIssue(i, n))}
                {(cards?.assessment_issues.length || 0) > 3 && (
                  <details>
                    <summary>其余 {(cards?.assessment_issues.length || 0) - 3} 项次要议题</summary>
                    {cards?.assessment_issues.slice(3).map((i, offset) => renderIssue(i, offset + 3))}
                  </details>
                )}
              </section>
              {chosen?.state === "complete" && cards && (
                <Button
                  variant="outline"
                  onClick={() => {
                    if (!data?.session.workspace_id) {
                      fail("请先在左栏绑定当前会话")
                      return
                    }
                    const entities = items(records.entities)
                    if (cards.assessment_issues.length && !entities.length) {
                      fail("请先在档案页新增风险承受主体")
                      return
                    }
                    edit({
                      title: "转入研判草稿",
                      fields: cards.assessment_issues.map((i, n) => ({
                        key: String(n),
                        label: i.summary + " · 承受主体",
                        required: true,
                        options: entities,
                        value: entities.length === 1 ? entities[0][0] : "",
                      })),
                      save: async (v) => {
                        const r = await api<{ id: string }>(
                          "turns/" + chosen.id + "/promote",
                          "POST",
                          {
                            entity_ids: cards.assessment_issues.map(
                              (_, n) => v[String(n)],
                            ),
                          },
                        )
                        assessment(r.id)
                        view("定稿与待办")
                      },
                    })
                  }}
                >
                  转入研判草稿
                </Button>
              )}
              <details>
                <summary>
                  对客方案提示（商户自担） ·{" "}
                  {cards?.client_advisories.length || 0}
                </summary>
                {cards?.client_advisories.map((a, i) => (
                  <article key={i}>
                    <b>{a.summary}</b>
                    <p>{a.merchant_impact}</p>
                    <p>{a.suggested_client_adjustment}</p>
                  </article>
                ))}
              </details>
              <section>
                <h3>待审档案与牌照 · {proposals.length}</h3>
                {proposals.map((p) => (
                  <article key={p.id}>
                    {JSON.parse(p.package_json).objects.map(
                      (o: { ref: string; kind: string; fields: Row }) => (
                        <p key={o.ref}>
                          {o.fields.name ||
                            o.fields.license_kind ||
                            o.fields.field_name ||
                            o.fields.description ||
                            o.fields.flow_kind}{" "}
                          {o.fields.value !== undefined
                            ? JSON.stringify(o.fields.value)
                            : ""}
                        </p>
                      ),
                    )}
                    <Button
                      size="sm"
                      onClick={() => action("proposals/" + p.id + "/confirm")}
                    >
                      确认入账
                    </Button>{" "}
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => action("proposals/" + p.id + "/ignore")}
                    >
                      忽略
                    </Button>
                  </article>
                ))}
              </section>
            </aside>
          </main>
        ) : (
          <main className="pages">
            {page === "档案" ? (
              <Archive
                key={wid}
                wid={wid}
                records={records}
                refresh={async () =>
                  archive(await api("workspaces/" + wid + "/records"))
                }
              />
            ) : (
              <SectionViews key={page + wid + aid} title={page}
                labels={page === "定稿与待办" ? ["评估定稿与待办", "变更冲击排查"] : ["公开法规与标准", "机构私有口径"]}>
                {page === "法规库" ? <Library /> : wid ? (
                <Assessments
                  wid={wid}
                  initial={aid}
                  records={records}
                />
                ) : <p className="empty">请先选择工作区。</p>}
                {!wid ? <p className="empty">请先选择工作区。</p> : page === "法规库"
                  ? <PrivateKnowledge wid={wid} records={records} />
                  : <RegWatch wid={wid} records={records} />}
              </SectionViews>
            )}
          </main>
        )}
      </div>
      {error && (
        <div role="alert" className="studio-error">
          {error} <button onClick={() => fail("")}>关闭</button>
        </div>
      )}
      {settings && status && (
        <ModelDialog
          status={status}
          close={() => open(false)}
          saved={(s) => {
            configure(s)
            open(false)
            stop()
            consent("")
          }}
        />
      )}
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
      {decision && (
        <Modal title="记录商业风险决定" close={() => chooseDecision(null)}>
          <label className="studio-form">
            接受残余风险的依据
            <textarea
              value={reason}
              onChange={(e) => reasonText(e.target.value)}
            />
          </label>
          <Button
            disabled={!reason.trim()}
            onClick={() => {
              void action(
                "turns/" + decision.id + "/issues/" + decision.i + "/decision",
                { rationale: reason },
              )
              chooseDecision(null)
            }}
          >
            保存决定
          </Button>
        </Modal>
      )}
    </div>
  )
}

function SectionViews({ title, labels, children }: {
  title: string
  labels: [string, string]
  children: [React.ReactNode, React.ReactNode]
}) {
  const [tab, select] = useState(0)
  return (
    <div className="document governance">
      <h1>{title}</h1>
      <div className="gov-tabs" role="group" aria-label={title + "视图"}>
        {labels.map((label, i) => (
          <button key={label} aria-pressed={i === tab} onClick={() => select(i)}>{label}</button>
        ))}
      </div>
      {children[tab]}
    </div>
  )
}
