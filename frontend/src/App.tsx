import { useEffect, useRef, useState, type ReactNode } from "react"
import {
  Activity,
  ArrowRight,
  ArrowUp,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Clock3,
  FileText,
  GitCompareArrows,
  History as HistoryIcon,
  Layers3,
  MessagesSquare,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  Route,
  ShieldCheck,
  SquarePen,
  Workflow,
  X,
} from "lucide-react"
import { Modal } from "./components/ui/dialog"
import { Hint } from "./components/ui/tooltip"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "./components/ui/collapsible"
import { Button } from "./components/ui/button"
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./components/ui/tabs"
import { cases, refs, day, type CaseId, type Proposal } from "./data"
import { Graph } from "./Graph"
import type { GraphDetail } from "./graph-data"
import {
  Records,
  History,
  Pill,
  initialSnaps,
  initialDecisions,
  type Ledger,
  type Notes,
  type Snapshot,
  type Decision,
} from "./Records"

type Page = "工作台" | "档案" | "历史与待办"
type DialogContent = { title: string; body: ReactNode }
type Message = { question: string; answer: string }
const ids = Object.keys(cases) as CaseId[]
const baseLedger = () =>
  Object.fromEntries(
    ids.map((id) => [id, cases[id].proposals.map((p) => ({ ...p }))]),
  ) as Ledger
function Brand() {
  return (
    <span aria-hidden="true" className="brand-icon">
      <Workflow size={22} />
    </span>
  )
}
function Citations({ s, open }: { s: string; open: (id: string) => void }) {
  return (
    <p>
      {s.split(/(\[[^\]]+\])/).map((t, i) =>
        t.startsWith("[") && refs[t.slice(1, -1)] ? (
          <button className="cite" onClick={() => open(t.slice(1, -1))} key={i}>
            <BookOpen size={10} />
            {t.slice(1, -1)}
          </button>
        ) : (
          t
        ),
      )}
    </p>
  )
}
function Turn({
  question,
  lines,
  open,
}: {
  question: string
  lines: string[]
  open: (id: string) => void
}) {
  return (
    <div className="turn">
      <div className="question">
        <span className="user-label">我</span>
        <p>{question}</p>
      </div>
      <div className="reply">
        <div className="reply-id">
          <span className="ai-mark">
            <Activity size={14} />
          </span>
          研判助手
        </div>
        {lines.map((l, i) => (
          <Citations s={l} key={i} open={open} />
        ))}
      </div>
    </div>
  )
}
function Diffs({
  list,
  update,
  finalize,
  summary,
  cite,
  openRef,
  clearRef,
}: {
  list: Proposal[]
  update: (p: Proposal) => void
  finalize: () => void
  summary: string[]
  cite: string
  openRef: (s: string) => void
  clearRef: () => void
}) {
  const [editing, setEdit] = useState(""),
    [value, setValue] = useState("")
  const pending = list.filter((p) => p.status === "pending")
  return (
    <div className="rail-content">
      {cite && (
        <article className="ref-panel" key={cite}>
          <div className="rail-section-title">
            <h3>引用依据</h3>
            <Hint label="收起引用">
              <button className="icon-btn" aria-label="收起引用" onClick={clearRef}>
                <X size={14} />
              </button>
            </Hint>
          </div>
          <b>
            {cite} · {refs[cite].title}
          </b>
          <p>{refs[cite].body}</p>
          <small>
            {refs[cite].source} · 核验 {refs[cite].date}
          </small>
          {refs[cite].url && (
            <a href={refs[cite].url} target="_blank" rel="noreferrer">
              官方原文 ↗
            </a>
          )}
        </article>
      )}
      <Collapsible className="facts-fold">
        <CollapsibleTrigger>
          <FileText size={15} />
          走廊关键事实
          <ChevronDown size={15} />
        </CollapsibleTrigger>
        <CollapsibleContent>
          <ul>
            {summary.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </CollapsibleContent>
      </Collapsible>
      <div className="rail-section-title">
        <h3>待确认变更</h3>
        <span className="count">{pending.length}</span>
      </div>
      {list.map((p) =>
        p.status === "pending" ? (
          <article className="diff-card" key={p.id}>
            <div className="diff-meta">
              <span>
                <GitCompareArrows size={13} />
                {p.kind === "Fact" ? "事实变更" : "控制变更"}
              </span>
              <Pill tone={p.tone}>{p.mark}</Pill>
            </div>
            <h4>{p.field}</h4>
            <div className="diff-line">
              <span>已有</span>
              <div>{p.before}</div>
            </div>
            {editing === p.id ? (
              <label className="diff-line">
                <span>拟记</span>
                <input
                  aria-label="修改拟记值"
                  autoFocus
                  value={value}
                  maxLength={150}
                  onChange={(e) => setValue(e.target.value)}
                />
              </label>
            ) : (
              <div className="diff-line proposed">
                <span>拟记</span>
                <strong>{p.after}</strong>
              </div>
            )}
            <p className="source">
              <FileText size={12} />
              {p.evidence}
            </p>
            <div className="diff-actions">
              <Button
                size="sm"
                disabled={editing === p.id && !value.trim()}
                onClick={() => {
                  update({
                    ...p,
                    after: editing === p.id ? value.trim() : p.after,
                    status: "confirmed",
                  })
                  setEdit("")
                }}
              >
                <Check />
                {editing === p.id ? "保存并入账" : "确认入账"}
              </Button>
              <button
                onClick={() => {
                  if (editing === p.id) {
                    setEdit("")
                  } else {
                    setEdit(p.id)
                    setValue(p.after)
                  }
                }}
              >
                {editing === p.id ? "取消编辑" : "编辑"}
              </button>
              <button
                onClick={() => {
                  update({ ...p, status: "ignored" })
                  setEdit("")
                }}
              >
                忽略
              </button>
            </div>
          </article>
        ) : (
          <div className="processed" key={p.id}>
            <ClipboardCheck size={15} />
            <span>{p.field}</span>
            <Pill tone={p.status === "confirmed" ? "teal" : "slate"}>
              {p.status === "confirmed" ? "已入账" : "已忽略"}
            </Pill>
          </div>
        ),
      )}
      <button className="draft-btn" onClick={finalize}>
        <FileText size={16} />
        研判草稿
        <ArrowRight size={15} />
      </button>
      {!cite && (
        <div className="sources-foot">
          <small>本案引用</small>
          {(summary[0]?.includes("控制")
            ? ["C-041", "Cap. 615"]
            : summary[0]?.includes("共同")
              ? ["F-031", "F-032"]
              : ["F-021", "Cap. 60G"]
          ).map((k) => (
            <button key={k} onClick={() => openRef(k)}>
              {k}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
function StorageTool({
  current,
  onRestore,
}: {
  current: string
  onRestore: (text: string) => void
}) {
  const [copy, setCopy] = useState(""),
    [state, setState] = useState("")
  return (
    <div className="modal-body">
      <p>本页仅演练原型内存状态的备份与恢复。重载页面会清除演练业务记录。</p>
      <dl>
        <dt>当前合成业务状态</dt>
        <dd>{new TextEncoder().encode(current).length.toLocaleString()} B</dd>
      </dl>
      <div className="form-actions">
        <Button
          onClick={() => {
            setCopy(current)
            setState("已生成内存备份")
          }}
        >
          生成演示备份
        </Button>
        <Button
          variant="outline"
          disabled={!copy}
          onClick={() => {
            const roundTrip = JSON.stringify(JSON.parse(copy))
            if (roundTrip === copy) {
              onRestore(copy)
              setState("逐字段恢复校验通过")
            }
          }}
        >
          恢复并校验
        </Button>
      </div>
      <p role="status">{state}</p>
    </div>
  )
}
export function App() {
  const [page, setPage] = useState<Page>("工作台"),
    [id, setId] = useState<CaseId>("B02"),
    [quick, setQuick] = useState(false),
    [left, setLeft] = useState(true),
    [rail, setRail] = useState(true),
    [tab, setTab] = useState("facts"),
    [expanded, setExpanded] = useState(false),
    [cite, setCite] = useState("")
  const [ledger, setLedger] = useState<Ledger>(baseLedger),
    [notes, setNotes] = useState<Notes>({}),
    [done, setDone] = useState<string[]>([]),
    [snaps, setSnaps] = useState<Snapshot[]>(initialSnaps),
    [decisions, setDecisions] = useState<Decision[]>(initialDecisions)
  const [dialog, setDialog] = useState<DialogContent | null>(null),
    [storeOpen, setStoreOpen] = useState(false),
    [draftOpen, setDraftOpen] = useState(false),
    [model, setModel] = useState("本机模型"),
    [input, setInput] = useState(""),
    [extra, setExtra] = useState<Record<string, Message[]>>({}),
    [toast, setToast] = useState({ message: "", visible: false })
  const scroll = useRef<HTMLDivElement>(null)
  const c = cases[id],
    key = quick ? "quick" : id
  const toastTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(toastTimer.current), [])
  function notify(message: string) {
    clearTimeout(toastTimer.current)
    setToast({ message, visible: true })
    toastTimer.current = setTimeout(() => setToast({ message, visible: false }), 2800)
  }
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = 0
  }, [id, quick])
  function choose(x: CaseId) {
    setPage("工作台")
    setId(x)
    setQuick(false)
    setRail(true)
    setExpanded(false)
    setCite("")
    setInput("")
    setTab("facts")
  }
  function startQuick() {
    setQuick(true)
    setPage("工作台")
    setRail(false)
    setExpanded(false)
    setCite("")
    setInput("")
  }
  function openRef(s: string) {
    if (page === "工作台") {
      setCite(s)
      setRail(true)
      setTab("facts")
    } else {
      const r = refs[s]
      setDialog({
        title: s + " · " + r.title,
        body: (
          <div className="modal-body">
            <p>{r.body}</p>
            <p>
              {r.source} · 核验 {r.date}
            </p>
            {r.url && (
              <a href={r.url} target="_blank" rel="noreferrer">
                查看官方原文 ↗
              </a>
            )}
          </div>
        ),
      })
    }
  }
  function openDetail(d: GraphDetail) {
    setDialog({
      title: d.title,
      body: (
        <dl className="detail-list">
          {d.records.map(([k, v], i) => (
            <div key={i}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      ),
    })
  }
  function update(p: Proposal) {
    setLedger((prev) => ({
      ...prev,
      [id]: prev[id].map((old) => (old.id === p.id ? p : old)),
    }))
    notify(
      p.status === "confirmed"
        ? "已确认，可在事实与控制账本查看"
        : "已忽略此项变更",
    )
  }
  function send() {
    const question = input.trim()
    if (!question) return
    const response = quick
      ? "这是无走廊的静态快问演练。若要核对该笔业务，请先说明付款人、实际收款账户和货物路线，并标明哪些信息已有书面凭据。"
      : id === "B02"
        ? "演练回复：先核对一般贸易承接范围及 5 万美元书面额度。运营记录的 6 天可在本轮待审变更中确认。"
        : id === "B03"
          ? "演练回复：甲、乙行共用 Bank-U。请按在途逐笔核对退出安排，再凭同品类生产热测确认备路。"
          : "演练回复：先重开样本并真实记录核验日。法定尽调缺口不得用内部例外放行。"
    setExtra((old) => ({
      ...old,
      [key]: [...(old[key] ?? []), { question, answer: response }],
    }))
    setInput("")
    requestAnimationFrame(() => {
      if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight
    })
  }
  const business = JSON.stringify({ ledger, notes, done, snaps, decisions })
  const confirmed = ledger[id].filter((p) => p.status === "confirmed")
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <Brand />
          <strong>
            FinRisk <span>Studio</span>
          </strong>
        </div>
        <nav aria-label="主导航">
          {(["工作台", "档案", "历史与待办"] as Page[]).map((p, i) => {
            const Icon = [MessagesSquare, Layers3, Clock3][i]
            return (
              <button
                key={p}
                aria-current={page === p ? "page" : undefined}
                onClick={() => setPage(p)}
              >
                <Icon size={16} />
                {p}
              </button>
            )
          })}
        </nav>
        <div className="sandbox">
          <i />
          合成演练空间
        </div>
      </header>
      <div className="body">
        <aside className={"sidebar " + (!left ? "collapsed" : "")}>
          {left ? (
            <>
              <div className="space-name">
                <span>工作空间</span>
                <Hint label="收起左栏">
                  <button
                    className="icon-btn"
                    aria-label="收起左栏"
                    onClick={() => setLeft(false)}
                  >
                    <PanelLeftClose size={16} />
                  </button>
                </Hint>
              </div>
              <button
                className={"quick " + (quick && page === "工作台" ? "on" : "")}
                onClick={startQuick}
              >
                <SquarePen size={16} />
                一句话快问
                <Plus size={14} />
              </button>
              <div className="nav-label">业务走廊</div>
              {ids.map((x) => (
                <button
                  key={x}
                  className={
                    "corridor " + (x === id && !quick ? "selected" : "")
                  }
                  onClick={() => choose(x)}
                >
                  <Route size={15} />
                  <span>{cases[x].corridor}</span>
                  <small>{x}</small>
                </button>
              ))}
              <div className="nav-label sessions">历史会话</div>
              {ids.map((x) => (
                <button key={x} className="session" onClick={() => choose(x)}>
                  <HistoryIcon size={13} />
                  <span>{cases[x].session}</span>
                </button>
              ))}
              <div className="side-foot">
                <ShieldCheck size={15} />
                <span>本地静态原型</span>
              </div>
            </>
          ) : (
            <Hint label="展开左栏">
              <button
                className="icon-btn"
                aria-label="展开左栏"
                onClick={() => setLeft(true)}
              >
                <PanelLeftOpen size={16} />
              </button>
            </Hint>
          )}
        </aside>
        {page === "工作台" ? (
          <main
            className={
              "workspace " +
              (rail ? "" : "no-rail") +
              (expanded && rail ? " wide-rail" : "")
            }
          >
            <div className="conversation">
              <div className="thread-head">
                <div className="crumb">
                  专业工作台
                  <ChevronRight size={12} />
                  {quick ? "快问" : c.corridor}
                </div>
                <div className="title-line">
                  <h1>{quick ? "一句话快问" : c.title}</h1>
                  <Hint label={rail ? "收起右轨" : "展开右轨"}>
                    <button
                      className="icon-btn"
                      aria-label={rail ? "收起右轨" : "展开右轨"}
                      onClick={() => {
                        setRail(!rail)
                        setExpanded(false)
                      }}
                    >
                      {rail ? (
                        <PanelRightClose size={17} />
                      ) : (
                        <PanelRightOpen size={17} />
                      )}
                    </button>
                  </Hint>
                </div>
                <div className="meta">
                  <span>{quick ? "未挂载走廊" : id + " · " + c.corridor}</span>
                  <span>基准日 {day}</span>
                  <Hint label={model === "本机模型" ? "当前模拟本机处理，点击切换端点" : "当前模拟外部 API，仅允许脱敏材料"}>
                    <button
                      className={model === "本机模型" ? "endpoint" : "endpoint endpoint-external"}
                      onClick={() =>
                        setModel(
                          model === "本机模型" ? "外部API·仅脱敏" : "本机模型",
                        )
                      }
                    >
                      <i />
                      {model}
                      <ChevronDown size={11} />
                    </button>
                  </Hint>
                </div>
              </div>
              <div ref={scroll} className="transcript">
                {!quick ? (
                  <>
                    <Turn
                      question={c.initial}
                      lines={c.answer}
                      open={openRef}
                    />
                    <Turn question={c.follow} lines={c.update} open={openRef} />
                  </>
                ) : (
                  !extra[key]?.length && (
                    <div className="quick-empty">
                      <SquarePen size={23} />
                      <h2>从一个业务问题开始</h2>
                      <p>本次快问没有挂载走廊或机构档案。</p>
                    </div>
                  )
                )}
                {(extra[key] ?? []).map((m, i) => (
                  <Turn
                    key={i}
                    question={m.question}
                    lines={[m.answer]}
                    open={openRef}
                  />
                ))}
              </div>
              <form
                className="composer"
                onSubmit={(e) => {
                  e.preventDefault()
                  send()
                }}
              >
                <textarea
                  rows={2}
                  aria-label="输入演练问题"
                  placeholder={
                    quick ? "输入一个演练问题…" : "继续追问，或补充一条事实…"
                  }
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  maxLength={1200}
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.shiftKey &&
                      !e.nativeEvent.isComposing
                    ) {
                      e.preventDefault()
                      send()
                    }
                  }}
                />
                <div>
                  <span>
                    <i />
                    合成演练 · 预置回复
                  </span>
                  <Button
                    size="icon-sm"
                    aria-label="发送问题"
                    disabled={!input.trim()}
                  >
                    <ArrowUp />
                  </Button>
                </div>
              </form>
            </div>
            {rail && (
              <aside className="rail">
                <div className="rail-top">
                  <span>
                    <Layers3 size={15} />
                    研判侧栏
                  </span>
                  <Hint label="关闭研判侧栏">
                    <button
                      className="icon-btn"
                      aria-label="关闭研判侧栏"
                      onClick={() => {
                        setRail(false)
                        setExpanded(false)
                      }}
                    >
                      <ChevronRight size={16} />
                    </button>
                  </Hint>
                </div>
                {quick ? (
                  <p className="empty">快问未挂载走廊。</p>
                ) : (
                  <Tabs
                    value={tab}
                    onValueChange={(v) => {
                      setTab(v)
                      setExpanded(false)
                    }}
                  >
                    <TabsList className="rail-tabs">
                      <TabsTrigger value="facts">
                        <GitCompareArrows size={14} />
                        事实与变更
                      </TabsTrigger>
                      <TabsTrigger value="graph">
                        <Network size={14} />
                        路径拓扑
                      </TabsTrigger>
                    </TabsList>
                    <TabsContent value={tab}>
                      {tab === "facts" ? (
                        <Diffs
                          key={id}
                          list={ledger[id]}
                          update={update}
                          finalize={() => setDraftOpen(true)}
                          summary={c.facts}
                          cite={cite}
                          openRef={openRef}
                          clearRef={() => setCite("")}
                        />
                      ) : (
                        <Graph
                          id={id}
                          expanded={expanded}
                          toggle={() => setExpanded(!expanded)}
                          detail={openDetail}
                        />
                      )}
                    </TabsContent>
                  </Tabs>
                )}
              </aside>
            )}
          </main>
        ) : (
          <main className="pages">
            {page === "档案" ? (
              <Records
                ledger={ledger}
                notes={notes}
                setNotes={setNotes}
                openRef={openRef}
              />
            ) : (
              <History
                snaps={snaps}
                done={done}
                setDone={setDone}
                decisions={decisions}
                setDecisions={setDecisions}
                storage={() => setStoreOpen(true)}
              />
            )}
          </main>
        )}
      </div>
      {dialog && (
        <Modal title={dialog.title} close={() => setDialog(null)}>
          {dialog.body}
        </Modal>
      )}
      {storeOpen && (
        <Modal title="存储统计与备份演练" close={() => setStoreOpen(false)}>
          <StorageTool
            current={business}
            onRestore={(v) => {
              const o = JSON.parse(v)
              setLedger(o.ledger)
              setNotes(o.notes)
              setDone(o.done)
              setSnaps(o.snaps)
              setDecisions(o.decisions)
            }}
          />
        </Modal>
      )}
      {draftOpen && (
        <Modal title="研判草稿" close={() => setDraftOpen(false)}>
          <div className="modal-body">
            <h3>{c.title}</h3>
            <p>{c.update[0].replace(/\[[^\]]+\]/g, "")}</p>
            <dl>
              <dt>本次确认变更</dt>
              <dd>
                {confirmed.map((p) => p.field + " · " + p.after).join("；") ||
                  "暂无"}
              </dd>
            </dl>
            <div className="form-actions">
              <Button
                onClick={() => {
                  setSnaps((old) => [
                    ...old,
                    {
                      id: Math.max(...old.map((s) => s.id)) + 1,
                      scenario: id,
                      title: c.title,
                      date: day,
                      scope: c.corridor,
                      conclusion:
                        c.update[0].replace(/\[[^\]]+\]/g, "") +
                        " " +
                        confirmed
                          .map((p) => p.field + "：" + p.after)
                          .join("；"),
                    },
                  ])
                  setDraftOpen(false)
                  notify("已生成新的只读定稿版本")
                }}
              >
                定稿归档
              </Button>
              <button onClick={() => setDraftOpen(false)}>返回草稿</button>
            </div>
          </div>
        </Modal>
      )}
      <div className="toast" role="status" data-visible={toast.visible} aria-hidden={!toast.visible}>
        <Check size={15} />
        {toast.message}
      </div>
    </div>
  )
}
