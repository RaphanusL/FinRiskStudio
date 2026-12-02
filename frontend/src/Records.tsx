import { useState, type ReactNode } from "react"
import {
  ArrowDownToLine,
  Check,
  CircleHelp,
  Database,
  FileLock2,
  PencilLine,
  ShieldX,
} from "lucide-react"
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from "./components/ui/table"
import { Hint } from "./components/ui/tooltip"
import { Button } from "./components/ui/button"
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./components/ui/tabs"
import {
  cases,
  day,
  kinds,
  refs,
  type CaseId,
  type Kind,
  type Proposal,
} from "./data"
export function Grid({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          {head.map((h) => (
            <TableHead key={h}>{h}</TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r, i) => (
          <TableRow key={i}>
            {r.map((c, j) => (
              <TableCell key={j}>{c}</TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
export function Pill({
  children,
  tone = "slate",
}: {
  children: ReactNode
  tone?: string
}) {
  return <span className={"pill " + tone}>{children}</span>
}
export type Snapshot = {
  id: number
  scenario: CaseId
  title: string
  date: string
  scope: string
  conclusion: string
}
export const initialSnaps: Snapshot[] = [
  {
    id: 1,
    scenario: "B02",
    title: "工业配件收汇方案",
    date: "2026-11-30",
    scope: "待确认订单性质与支付主体",
    conclusion: "仅记录 T+2 目标。核对银行协议额度。",
  },
  {
    id: 2,
    scenario: "B02",
    title: "工业配件收汇方案",
    date: day,
    scope: "线下一般贸易；核对两条货运路线",
    conclusion:
      "境内登记范围需复核。保留 5 万美元书面上限与 8 万美元口头陈述；经港传感件另行核查。",
  },
]
export type Ledger = Record<CaseId, Proposal[]>
export type Notes = Record<string, string>
function InlineNote({
  id,
  value,
  onSave,
}: {
  id: string
  value: string
  onSave: (s: string) => void
}) {
  const [edit, setEdit] = useState(false),
    [text, set] = useState(value)
  if (edit)
    return (
      <form
        className="inline-edit"
        onSubmit={(e) => {
          e.preventDefault()
          if (text.trim()) {
            onSave(text.trim())
            setEdit(false)
          }
        }}
      >
        <input
          autoFocus
          aria-label={id + "的证据备注"}
          value={text}
          onChange={(e) => set(e.target.value)}
          maxLength={200}
          required
        />
        <Hint label="保存备注">
          <button aria-label="保存备注">
            <Check size={14} />
          </button>
        </Hint>
        <button type="button" onClick={() => setEdit(false)}>
          取消
        </button>
      </form>
    )
  return (
    <button
      className="edit-note"
      onClick={() => {
        set(value)
        setEdit(true)
      }}
    >
      {value || "补充证据"}
      <PencilLine size={12} />
    </button>
  )
}
const tabs = [
  "法人与牌照",
  "账户与资金路径",
  "事实与极简控制账本",
  "公开法理与私有备注",
]
export function Records({
  ledger,
  notes,
  setNotes,
  openRef,
}: {
  ledger: Ledger
  notes: Notes
  setNotes: (n: Notes) => void
  openRef: (id: string) => void
}) {
  const [tab, set] = useState(tabs[0])
  const note = (key: string) => (
    <InlineNote
      id={key}
      value={notes[key] ?? ""}
      onSave={(s) => setNotes({ ...notes, [key]: s })}
    />
  )
  const observed = ledger.B02.find((p) => p.id === "P-021")!,
    oral = ledger.B02.find((p) => p.id === "P-022")!
  const evidenceState = (p: Proposal) =>
    p.status === "confirmed"
      ? "已确认"
      : p.status === "ignored"
        ? "已忽略"
        : "待确认"
  return (
    <div className="document">
      <div className="page-heading">
        <div>
          <p className="eyebrow">工作空间 / 档案</p>
          <h1>业务、控制与知识档案</h1>
        </div>
        <Pill>合成档案</Pill>
      </div>
      <Tabs value={tab} onValueChange={set}>
        <TabsList className="doc-tabs">
          {tabs.map((t) => (
            <TabsTrigger key={t} value={t}>
              {t}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value={tab} asChild>
          <section className="sheet">
            <div className="sheet-title">
              <h2>{tab}</h2>
            </div>
            {tab === tabs[0] && (
              <Grid
                head={[
                  "法人 / 编号",
                  "机构身份",
                  "已知权限",
                  "材料状态",
                  "证据备注",
                ]}
                rows={[
                  [
                    "境内支付主体 · CN-PSP",
                    "境内支付机构",
                    "跨境电商登记",
                    "一般贸易待复核",
                    note("CN-PSP"),
                  ],
                  [
                    "香港汇款主体 · HK-MSO",
                    "香港持牌主体",
                    "货币服务经营者",
                    "有效（案例预置）",
                    note("HK-MSO"),
                  ],
                  [
                    "境内技术主体 · CN-Tech",
                    "技术服务商",
                    "技术服务",
                    "无支付牌照",
                    note("CN-Tech"),
                  ],
                ]}
              />
            )}
            {tab === tabs[1] && (
              <Grid
                head={[
                  "走廊",
                  "账户 / 开户行",
                  "上游清算行",
                  "业务状态",
                  "证据备注",
                ]}
                rows={[
                  [
                    "COR-A · 美元主路",
                    "香港甲银行",
                    "Bank-U",
                    <Pill tone="amber">共同依赖</Pill>,
                    note("COR-A"),
                  ],
                  [
                    "COR-B · 美元备路",
                    "香港乙银行",
                    "Bank-U",
                    <Pill tone="amber">尚无热测</Pill>,
                    note("COR-B"),
                  ],
                  [
                    "COR-C · 欧元",
                    "未知",
                    "未知",
                    <Pill tone="amber">资料缺失待核</Pill>,
                    note("COR-C"),
                  ],
                ]}
              />
            )}
            {tab === tabs[2] && (
              <>
                <Grid
                  head={[
                    "事实 / 控制",
                    "类别",
                    "记录值 / 实施态",
                    "证据 / 验证结论",
                    "证据备注",
                  ]}
                  rows={[
                    [
                      "回款时效",
                      <Pill>计划</Pill>,
                      "T+2",
                      "方案排期",
                      note("planned"),
                    ],
                    ...(observed.status === "ignored"
                      ? []
                      : [
                          [
                            "回款时效",
                            <Pill tone="teal">实测</Pill>,
                            observed.after,
                            "运营记录 · " + evidenceState(observed),
                            note("observed"),
                          ],
                        ]),
                    [
                      "单笔额度 · CG-02",
                      <Pill tone="amber">冲突 · 协议</Pill>,
                      "5 万美元",
                      "正式协议",
                      note("limit-agreement"),
                    ],
                    ...(oral.status === "ignored"
                      ? []
                      : [
                          [
                            "单笔额度 · CG-02",
                            <Pill tone="amber">冲突 · 口头</Pill>,
                            oral.after,
                            "客户经理访谈 · " + evidenceState(oral),
                            note("limit-oral"),
                          ],
                        ]),
                    [
                      "CTRL-UBO-01",
                      <Pill>共享控制</Pill>,
                      "运行中",
                      <Pill tone="red">核验证据过期</Pill>,
                      note("CTRL-UBO-01"),
                    ],
                  ]}
                />
                <h3 className="subhead">本次确认入账</h3>
                {Object.values(ledger)
                  .flat()
                  .some((p) => p.status === "confirmed") ? (
                  <Grid
                    head={["编号", "类型", "字段", "确认值", "来源"]}
                    rows={Object.values(ledger)
                      .flat()
                      .filter((p) => p.status === "confirmed")
                      .map((p) => [p.id, p.kind, p.field, p.after, p.evidence])}
                  />
                ) : (
                  <p className="table-empty">本次尚无确认入账的变更。</p>
                )}
              </>
            )}
            {tab === tabs[3] && (
              <Grid
                head={["公开法理", "来源", "公开资料核验日", "机构私有备注"]}
                rows={["Cap. 60G", "Cap. 615"].map((k) => [
                  <button className="text-link" onClick={() => openRef(k)}>
                    {k} · {refs[k].title}
                  </button>,
                  <a href={refs[k].url} target="_blank" rel="noreferrer">
                    香港电子版法例 ↗
                  </a>,
                  refs[k].date,
                  note(k),
                ])}
              />
            )}
          </section>
        </TabsContent>
      </Tabs>
    </div>
  )
}
export type Decision = {
  kind: Kind
  subject: string
  reason: string
  operator: string
}
export const initialDecisions: Decision[] = [
  {
    kind: "defer_or_reject_business",
    subject: "珠宝商绿色通道",
    reason: "尽调缺口待复核，暂缓放量",
    operator: "合规负责人（演示）",
  },
  {
    kind: "reassess_with_new_facts",
    subject: "美元备用通道",
    reason: "甲乙行共享代理行",
    operator: "资金负责人（演示）",
  },
  {
    kind: "correct_ai_error",
    subject: "一般贸易准入",
    reason: "修正走廊登记范围",
    operator: "合规负责人（演示）",
  },
  {
    kind: "accept_lawful_residual_risk",
    subject: "内部日报延迟",
    reason: "限单个报表，于次日补报",
    operator: "运营负责人（演示）",
  },
  {
    kind: "approve_internal_policy_exception",
    subject: "内部值班排班",
    reason: "临时代班 1 天",
    operator: "运营负责人（演示）",
  },
]
const actions = [
  ["重开 4 个受益人结案样本", "合规", "COR-A / B"],
  ["索取同品类生产热测回执", "资金", "COR-B"],
  ["核实欧元开户账户与清算行", "运营", "COR-C"],
]
export function History({
  snaps,
  done,
  setDone,
  decisions,
  setDecisions,
  storage,
}: {
  snaps: Snapshot[]
  done: string[]
  setDone: (d: string[]) => void
  decisions: Decision[]
  setDecisions: (d: Decision[]) => void
  storage: () => void
}) {
  const [left, setLeft] = useState(snaps[0].id),
    [right, setRight] = useState(snaps[snaps.length - 1].id)
  const [filter, setFilter] = useState("全部"),
    [issue, setIssue] = useState("法定受益人尽调缺口"),
    [reason, setReason] = useState(""),
    [status, setStatus] = useState("")
  const blocked = issue === "法定受益人尽调缺口"
  const s1 = snaps.find((s) => s.id === left) ?? snaps[0],
    s2 = snaps.find((s) => s.id === right) ?? snaps.at(-1)!
  function decision(kind: Kind) {
    if (
      blocked &&
      (kind === "accept_lawful_residual_risk" ||
        kind === "approve_internal_policy_exception")
    )
      return
    if (!reason.trim()) {
      setStatus("请先填写决定理由。")
      return
    }
    setDecisions([
      {
        kind,
        subject: issue,
        reason: reason.trim(),
        operator: "当前评审人（演示）",
      },
      ...decisions,
    ])
    setStatus("已记录决定")
    setReason("")
  }
  function exportMd() {
    const text = [
      "# " + s2.title,
      "",
      "版本 v" + s2.id + " · " + s2.date,
      "",
      "## 核查范围",
      "",
      s2.scope,
      "",
      "## 研判结论",
      "",
      s2.conclusion,
    ].join("\n")
    const u = URL.createObjectURL(
      new Blob([text], { type: "text/markdown;charset=utf-8" }),
    )
    const a = document.createElement("a")
    a.href = u
    a.download = "FinRisk-" + s2.scenario + "-v" + s2.id + ".md"
    a.click()
    setTimeout(() => URL.revokeObjectURL(u), 1000)
  }
  return (
    <div className="document">
      <div className="page-heading">
        <div>
          <p className="eyebrow">工作空间 / 留痕</p>
          <h1>历史与待办</h1>
        </div>
        <Button variant="outline" size="sm" onClick={storage}>
          <Database />
          存储工具
        </Button>
      </div>
      <section className="sheet">
        <div className="sheet-title">
          <h2>
            <FileLock2 />
            定稿快照
          </h2>
          <Button variant="outline" size="sm" onClick={exportMd}>
            <ArrowDownToLine />
            导出右侧版本
          </Button>
        </div>
        <div className="snap-grid">
          {[s1, s2].map((s, i) => (
            <div className="snapshot" key={i}>
              <div>
                <select
                  aria-label={i ? "对比版本" : "基准版本"}
                  value={s.id}
                  onChange={(e) => (i ? setRight : setLeft)(+e.target.value)}
                >
                  {snaps.map((n) => (
                    <option key={n.id} value={n.id}>
                      v{n.id} · {cases[n.scenario].corridor}
                    </option>
                  ))}
                </select>
                <Pill>只读定稿</Pill>
              </div>
              <small>{s.date}</small>
              <h3>{s.scope}</h3>
              <p>{s.conclusion}</p>
            </div>
          ))}
        </div>
      </section>
      <section className="sheet">
        <div className="sheet-title">
          <h2>待核事项与整改</h2>
          <span className="subtle">{actions.length - done.length} 项待办</span>
        </div>
        <Grid
          head={["事项", "负责人", "关联走廊", "处理状态"]}
          rows={actions.map(([task, owner, scope]) => [
            task,
            owner,
            scope,
            <label className="check-action">
              <input
                type="checkbox"
                checked={done.includes(task)}
                onChange={(e) =>
                  setDone(
                    e.target.checked
                      ? [...done, task]
                      : done.filter((t) => t !== task),
                  )
                }
              />
              {done.includes(task) ? "已完成" : "待处理"}
            </label>,
          ])}
        />
      </section>
      <section className="sheet">
        <div className="sheet-title">
          <h2>正式决策留痕</h2>
          <select
            aria-label="决策类型筛选"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option>全部</option>
            {Object.entries(kinds).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
        <Grid
          head={["决策语义", "议题", "理由", "决定人"]}
          rows={decisions
            .filter((d) => filter === "全部" || d.kind === filter)
            .map((d) => [kinds[d.kind], d.subject, d.reason, d.operator])}
        />
        <div className="decide">
          <div className="decide-input">
            <label>
              当前议题
              <select
                value={issue}
                onChange={(e) => {
                  setIssue(e.target.value)
                  setStatus("")
                }}
              >
                <option>法定受益人尽调缺口</option>
                <option>内部日报延迟</option>
              </select>
            </label>
            <label>
              决定理由
              <input
                placeholder="填写本次决定依据"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={160}
              />
            </label>
          </div>
          {blocked && (
            <p className="block-msg">
              <ShieldX size={15} />
              法定尽调义务未履行，禁止风险接受和内部政策豁免。
            </p>
          )}
          <div className="decision-buttons">
            {(Object.keys(kinds) as Kind[]).map((k) => {
              const disabled = blocked && (k === "accept_lawful_residual_risk" ||
                k === "approve_internal_policy_exception")
              const action = <Button key={k} size="sm" variant="outline" disabled={disabled}
                onClick={() => decision(k)}>{kinds[k]}</Button>
              return disabled ? (
                <Hint key={k} label="法定尽调缺口须先补证，无法用内部决定豁免。">
                  <span tabIndex={0} className="disabled-action" aria-label={kinds[k] + "，不可用"}>{action}</span>
                </Hint>
              ) : action
            })}
          </div>
          {status && (
            <p role="status">
              <CircleHelp size={12} />
              {status}
            </p>
          )}
        </div>
      </section>
    </div>
  )
}
