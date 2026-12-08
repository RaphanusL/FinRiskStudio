import { useEffect, useRef, useState } from "react"
import {
  Workflow,
  SquarePen,
  Activity,
  ArrowUp,
  Copy,
  Check,
  Pencil,
  Trash2,
  SlidersHorizontal,
} from "lucide-react"
import { Button } from "./components/ui/button"
import { Modal } from "./components/ui/dialog"
import { CustomSelect } from "./components/ui/select"
import { EditDialog, items, type Editor } from "./Governance"
import { Assessments } from "./Assessments"
import { Archive, Library } from "./WorkspaceData"
import { PrivateKnowledge } from "./PrivateKnowledge"
import { RegWatch } from "./RegWatch"
import { ModelDialog } from "./ModelDialog"
import { SafeMarkdown } from "./SafeMarkdown"
import {
  api,
  errText,
  words,
  type Session,
  type Workspace,
  type RuntimeIdentity,
  type Status,
  type Snapshot,
  type Row,
  type Turn,
  type Cards,
} from "./studio-api"

function formatClientAdvisories(advisories: Cards["client_advisories"]): string {
  return advisories
    .map(
      (a, idx) =>
        `${idx + 1}. ${a.summary}\n影响：${a.merchant_impact}\n建议动作：${a.suggested_client_adjustment}`,
    )
    .join("\n\n")
}

async function writeClipboard(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return
    } catch {
      // Fallback below for restricted clipboard contexts.
    }
  }
  const el = document.createElement("textarea")
  el.value = text
  el.setAttribute("readonly", "")
  el.style.position = "fixed"
  el.style.opacity = "0"
  document.body.appendChild(el)
  el.select()
  document.execCommand("copy")
  document.body.removeChild(el)
}

function defaultWorkspaceId(list: Workspace[]): string {
  return list.find((w) => Number(w.is_default) === 1)?.id || ""
}

function makeSessionTitle(raw: string): string {
  const text = raw.replace(/\s+/g, " ").trim()
  if (text.length <= 28) return text
  const slice = text.slice(0, 28)
  const punct = slice.search(/[，。？！；、,.?!;](?=[^，。？！；、,.?!;]*$)/)
  if (punct >= 14) return slice.slice(0, punct) + "…"
  return slice + "…"
}

function formatProposalObject(fields: Row): string {
  const label =
    fields.name ||
    fields.license_kind ||
    fields.field_name ||
    fields.description ||
    (fields.flow_kind ? words[fields.flow_kind] || fields.flow_kind : "")
  if (fields.value === undefined) return label
  const val =
    typeof fields.value === "string"
      ? fields.value
      : JSON.stringify(fields.value)
  return label ? `${label}：${val}` : val
}

export function App() {
  const [page, view] = useState("工作台"),
    [sessions, list] = useState<Session[]>([]),
    [spaces, setSpaces] = useState<Workspace[]>([]),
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
  const [copiedKey, setCopiedKey] = useState(""),
    [sessionQuery, setSessionQuery] = useState(""),
    [onlyCurrentSpace, setOnlyCurrentSpace] = useState(false),
    [deleteTarget, setDeleteTarget] = useState<Session | null>(null)
  const active = useRef(""),
    run = useRef<AbortController | null>(null),
    sequence = useRef(0),
    consentRequest = useRef(0),
    copyTimer = useRef<number | null>(null),
    bottom = useRef<HTMLDivElement>(null)
  async function lists() {
    const [s, w] = await Promise.all([
      api<Session[]>("sessions"),
      api<Workspace[]>("workspaces"),
    ])
    list(s)
    setSpaces(w)
    return { sessions: s, workspaces: w }
  }
  async function copyContent(key: string, text: string) {
    try {
      await writeClipboard(text)
      setCopiedKey(key)
      if (copyTimer.current) window.clearTimeout(copyTimer.current)
      copyTimer.current = window.setTimeout(() => setCopiedKey(""), 1800)
    } catch {
      fail("复制失败，请手动选中文本复制")
    }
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
  function startQuickAsk(spaceList: Workspace[] = spaces) {
    switchTo("")
    workspace(defaultWorkspaceId(spaceList))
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
      .then(({ sessions: s, workspaces: w }) => {
        if (s[0]) switchTo(s[0].id)
        else {
          const defId = defaultWorkspaceId(w)
          if (defId) workspace(defId)
        }
      })
      .catch((e) => fail(errText(e)))
    return () => {
      run.current?.abort()
      if (copyTimer.current) window.clearTimeout(copyTimer.current)
    }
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
          title: makeSessionTitle(text),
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
      <article key={n} className="issue-card">
        <div className="issue-head">
          <span className={"gate-badge " + i.gate_effect}>
            {words[i.gate_effect] || i.gate_effect}
          </span>
          <span className="issue-domain">
            {words[i.risk_domain] || i.risk_domain}
          </span>
        </div>
        <p className="issue-summary">{i.summary}</p>
        <div className="issue-meta">
          <span>{words[i.liability_bearer] || i.liability_bearer}</span>
          <span>·</span>
          <span>{words[i.owner_role] || i.owner_role}</span>
        </div>
        {d ? (
          <small className="issue-recorded">已记录 · {d.rationale}</small>
        ) : i.gate_effect === "routine_check" ? null : (
          <div className="issue-action">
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
          </div>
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
  const currentSpace = spaces.find((s) => s.id === wid)
  const isCurrentDefault = Number(currentSpace?.is_default) === 1
  const spaceNameMap = new Map(spaces.map((s) => [s.id, s.name]))
  const trimmedQuery = sessionQuery.trim().toLowerCase()
  const visibleSessions = sessions.filter((s) => {
    if (onlyCurrentSpace && wid && s.workspace_id !== wid) return false
    if (trimmedQuery && !s.title.toLowerCase().includes(trimmedQuery)) return false
    return true
  })
  async function toggleDefaultWorkspace() {
    if (!wid) return
    try {
      await api("workspaces/" + wid + "/default", "POST", {
        is_default: !isCurrentDefault,
      })
      await lists()
    } catch (e) {
      fail(errText(e))
    }
  }
  async function confirmDeleteSession() {
    if (!deleteTarget) return
    const target = deleteTarget
    setDeleteTarget(null)
    try {
      await api("sessions/" + target.id, "DELETE")
      const { workspaces: latestSpaces } = await lists()
      if (active.current === target.id) {
        startQuickAsk(latestSpaces)
      }
    } catch (e) {
      fail(errText(e))
    }
  }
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
          title="点击配置或切换问答模型"
          onClick={() => open(true)}
        >
          <i />
          <span>
            {status?.configured
              ? (status.mode === "ollama" ? "本机 · " : "外部 API · ") +
                status.model
              : "配置模型"}
          </span>
          <SlidersHorizontal size={12} className="endpoint-gear" />
        </button>
      </header>
      <div className="body">
        <aside className="sidebar">
          <button className="quick" onClick={() => startQuickAsk()}>
            <SquarePen size={16} />
            新建快问
          </button>
          <div className="sidebar-section">
            <div className="nav-label">机构档案</div>
            <CustomSelect
              ariaLabel="选择机构档案"
              value={wid}
              onValueChange={(nextWid) => {
                if (page === "工作台") {
                  if (active.current || turns.length > 0) switchTo("")
                  workspace(nextWid)
                } else {
                  workspace(nextWid)
                }
              }}
              options={[
                { value: "", label: "未挂载档案" },
                ...spaces.map((s) => ({
                  value: s.id,
                  label: s.name,
                  badge: Number(s.is_default) === 1 ? "默认" : undefined,
                })),
              ]}
            />
            <div className="space-actions">
              <button
                type="button"
                onClick={() =>
                  edit({
                    title: "新建机构档案",
                    fields: [
                      { key: "name", label: "档案名称", required: true },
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
                新建
              </button>
              {wid && (
                <button
                  type="button"
                  onClick={() =>
                    edit({
                      title: "重命名机构档案",
                      fields: [
                        {
                          key: "name",
                          label: "档案名称",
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
              {wid && (
                <button type="button" onClick={() => void toggleDefaultWorkspace()}>
                  {isCurrentDefault ? "取消默认" : "设为默认"}
                </button>
              )}
              {data && !data.session.workspace_id && (
                <button
                  type="button"
                  className="space-bind-btn"
                  onClick={() =>
                    edit({
                      title: "绑定当前会话",
                      fields: [
                        {
                          key: "workspace_id",
                          label: "机构档案",
                          options: spaces.map((s) => [s.id, s.name]),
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
          </div>
          <div className="nav-label">历史会话</div>
          <div className="session-controls">
            <input
              type="search"
              className="session-search"
              aria-label="搜索历史会话"
              placeholder="搜索会话标题…"
              value={sessionQuery}
              onChange={(e) => setSessionQuery(e.target.value)}
            />
            {wid && (
              <label className="session-filter-toggle">
                <input
                  type="checkbox"
                  checked={onlyCurrentSpace}
                  onChange={(e) => setOnlyCurrentSpace(e.target.checked)}
                />
                仅看当前档案
              </label>
            )}
          </div>
          <div className="session-list">
            {visibleSessions.map((s) => {
              const spaceLabel = s.workspace_id
                ? spaceNameMap.get(s.workspace_id) || "已绑定档案"
                : "未绑定"
              return (
                <div
                  key={s.id}
                  className={
                    "session-row" + (s.id === active.current ? " selected" : "")
                  }
                >
                  <button
                    type="button"
                    className="session-main"
                    title={s.title}
                    onClick={() => switchTo(s.id)}
                  >
                    <span className="session-title">{s.title}</span>
                    <small className="session-space">{spaceLabel}</small>
                  </button>
                  <div className="session-ops">
                    <button
                      type="button"
                      className="session-op"
                      title="重命名会话"
                      aria-label={"重命名会话：" + s.title}
                      onClick={() =>
                        edit({
                          title: "重命名会话",
                          fields: [
                            {
                              key: "title",
                              label: "会话标题（最多 80 字）",
                              value: s.title,
                              required: true,
                            },
                          ],
                          save: async (v) => {
                            await api("sessions/" + s.id, "PATCH", {
                              title: v.title,
                            })
                            await lists()
                            if (active.current === s.id) {
                              await refresh(s.id)
                            }
                          },
                        })
                      }
                    >
                      <Pencil size={12} />
                    </button>
                    <button
                      type="button"
                      className="session-op danger"
                      title="删除会话"
                      aria-label={"删除会话：" + s.title}
                      onClick={() => setDeleteTarget(s)}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              )
            })}
            {!visibleSessions.length && (
              <p className="session-empty">
                {sessions.length ? "无匹配历史会话" : "暂无历史会话"}
              </p>
            )}
          </div>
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
                        <div className="reply-head">
                          <div className="reply-id">
                            <Activity size={14} />
                            研判助手
                          </div>
                          {t.answer.trim() && (
                            <button
                              type="button"
                              className="copy-btn"
                              onClick={() =>
                                void copyContent("turn:" + t.id, t.answer)
                              }
                            >
                              {copiedKey === "turn:" + t.id ? (
                                <>
                                  <Check size={12} />
                                  已复制
                                </>
                              ) : (
                                <>
                                  <Copy size={12} />
                                  复制答复
                                </>
                              )}
                            </button>
                          )}
                        </div>
                        <SafeMarkdown text={t.answer} className="prose-answer" />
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
                  placeholder="描述资金路径，或补充一条事实…（Ctrl+Enter 发送）"
                  value={question}
                  onChange={(e) => input(e.target.value)}
                  onKeyDown={(e) => {
                    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                      e.preventDefault()
                      void send()
                    }
                  }}
                />
                <div className="composer-bar">
                  <div className="composer-meta">
                    <label className="composer-date">
                      <span className="composer-field-label">业务发生日</span>
                      <input
                        type="date"
                        aria-label="业务发生日"
                        value={date}
                        onChange={(e) => day(e.target.value)}
                      />
                    </label>
                    {status?.mode === "external" && (
                      <label className="composer-consent">
                        <input
                          type="checkbox"
                          checked={disclose !== ""}
                          onChange={(e) =>
                            void confirmDisclosure(e.target.checked)
                          }
                        />
                        <span>
                          {wid
                            ? "本会话及所选档案已脱敏，可发往外部模型"
                            : "本会话后续材料已脱敏，可发往外部模型"}
                        </span>
                      </label>
                    )}
                  </div>
                  <div className="composer-actions">
                    {busy && (
                      <Button type="button" size="sm" variant="outline" onClick={stop}>
                        停止
                      </Button>
                    )}
                    <Button
                      aria-label="发送问题"
                      title={
                        status?.mode === "external" && !disclose
                          ? "请先勾选脱敏确认后再发送"
                          : "发送问题（Ctrl+Enter）"
                      }
                      disabled={
                        !question.trim() ||
                        (status?.mode === "external" && !disclose)
                      }
                    >
                      <ArrowUp size={16} />
                    </Button>
                  </div>
                </div>
              </form>
            </section>
            <aside className="rail studio-rail">
              <div className="rail-header">
                <h2>评审栏</h2>
                {turns.length > 1 && (
                  <CustomSelect
                    ariaLabel="评审轮次"
                    value={chosen?.id || ""}
                    onValueChange={(nextId) => selectTurn(nextId)}
                    options={turns.map((t, i) => ({
                      value: t.id,
                      label: `第 ${i + 1} 轮 · ${t.question.slice(0, 14)}${t.question.length > 14 ? "…" : ""}`,
                    }))}
                  />
                )}
              </div>
              <section>
                <div className="rail-sec-head">
                  <h3>我方风险与责任议题</h3>
                  {!!cards?.assessment_issues.length && (
                    <span className="count">{cards.assessment_issues.length}</span>
                  )}
                </div>
                {!cards?.assessment_issues.length && (
                  <p className="subtle rail-empty">
                    {chosen?.state === "reviewing"
                      ? "正在核验法域、方向与门控…"
                      : "暂无议题"}
                  </p>
                )}
                {cards?.assessment_issues.slice(0, 3).map((i, n) => renderIssue(i, n))}
                {(cards?.assessment_issues.length || 0) > 3 && (
                  <details className="rail-minor">
                    <summary>其余 {(cards?.assessment_issues.length || 0) - 3} 项次要议题</summary>
                    {cards?.assessment_issues.slice(3).map((i, offset) => renderIssue(i, offset + 3))}
                  </details>
                )}
                {chosen?.state === "complete" && cards && (
                  <Button
                    variant="outline"
                    className="promote-btn"
                    onClick={() => {
                      if (!data?.session.workspace_id) {
                        fail("请先在左栏绑定当前会话至机构档案")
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
              </section>
              <details>
                <summary>
                  对客方案提示（商户自担） ·{" "}
                  {cards?.client_advisories.length || 0}
                </summary>
                {(cards?.client_advisories.length || 0) > 0 && (
                  <div className="advisory-actions">
                    <button
                      type="button"
                      className="copy-btn"
                      onClick={() =>
                        void copyContent(
                          "advisory:" + (chosen?.id || ""),
                          formatClientAdvisories(cards!.client_advisories),
                        )
                      }
                    >
                      {copiedKey === "advisory:" + (chosen?.id || "") ? (
                        <>
                          <Check size={12} />
                          已复制
                        </>
                      ) : (
                        <>
                          <Copy size={12} />
                          复制对客提示
                        </>
                      )}
                    </button>
                  </div>
                )}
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
                {!proposals.length && (
                  <p className="subtle rail-empty">暂无待审提议</p>
                )}
                {proposals.map((p) => (
                  <article key={p.id} className="proposal-card">
                    {JSON.parse(p.package_json).objects.map(
                      (o: { ref: string; kind: string; fields: Row }) => (
                        <p key={o.ref}>{formatProposalObject(o.fields)}</p>
                      ),
                    )}
                    <div className="proposal-actions">
                      <Button
                        size="sm"
                        onClick={() => action("proposals/" + p.id + "/confirm")}
                      >
                        确认入账
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => action("proposals/" + p.id + "/ignore")}
                      >
                        忽略
                      </Button>
                    </div>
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
                ) : <p className="empty">请先新建或选择机构档案。</p>}
                {!wid ? <p className="empty">请先新建或选择机构档案。</p> : page === "法规库"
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
      {deleteTarget && (
        <Modal title="确认删除会话" close={() => setDeleteTarget(null)}>
          <div className="studio-form">
            <p>
              确定删除历史会话「{deleteTarget.title}」？该操作仅清理未转入评估且未入账的快问记录，删除后不可恢复。
            </p>
            <div className="form-actions">
              <Button variant="outline" onClick={() => setDeleteTarget(null)}>
                取消
              </Button>
              <Button variant="destructive" onClick={() => void confirmDeleteSession()}>
                确认删除
              </Button>
            </div>
          </div>
        </Modal>
      )}
      {decision && (
        <Modal title="记录商业风险决定" close={() => chooseDecision(null)}>
          <div className="studio-form">
            <label>
              接受残余风险的依据
              <textarea
                rows={4}
                value={reason}
                onChange={(e) => reasonText(e.target.value)}
              />
            </label>
            <div className="form-actions">
              <Button variant="outline" onClick={() => chooseDecision(null)}>
                取消
              </Button>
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
            </div>
          </div>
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
