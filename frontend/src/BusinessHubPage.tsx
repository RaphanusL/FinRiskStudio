import { useEffect, useMemo, useState } from "react"
import { Plus } from "lucide-react"
import { Assessments } from "./Assessments"
import { Graph } from "./Graph"
import { buildWorkspaceFixture } from "./business-graph"
import type { GraphDetail } from "./graph-data"
import { Button } from "./components/ui/button"
import { Modal } from "./components/ui/dialog"
import {
  activeItems, choices, EditDialog, newBusiness, newControl, sampleControl, verifyEvidence,
  type Editor, type Records,
} from "./Governance"
import {
  api, errText, inboxLabels, words, type AssessmentSummary, type BusinessDetail,
  type BusinessFlow, type BusinessSummary, type FourLineSummary, type InboxKind,
} from "./studio-api"

const sections = ["路径与拓扑", "评估与决策", "适用控制与抽样", "会话与未决事项"] as const
export type BusinessSelection = {
  cid: string | null
  tab?: typeof sections[number]
  aid?: string
}
type Props = {
  wid: string
  records: Records
  refresh: () => Promise<void>
  selection?: BusinessSelection
  select: (next: BusinessSelection) => void
  openSession: (sid: string | undefined, cid: string) => void
  openInbox: (cid: string, kind?: InboxKind, id?: string) => void
}

function BusinessSummaryLines({ summary, open }: { summary: FourLineSummary; open: () => void }) {
  const { counts, nearest_due_date, owner_roles } = summary.evidence_and_owners
  return (
    <dl className="business-lines">
      <div><dt>现在能推进到哪一步</dt><dd>{summary.current_stage}</dd></div>
      <div><dt>上次以来变了什么</dt><dd>{summary.recent_changes.join("；") || "暂无新变化"}</dd></div>
      <div>
        <dt>看什么证据，谁处理</dt>
        <dd>
          <button className="inline-action" onClick={open}>查看待办与复核（{counts.total}）</button>
          {nearest_due_date && " · 最近截止日 " + nearest_due_date}
          {owner_roles.length > 0 && " · " + owner_roles.map((r) => words[r] || r).join("、")}
        </dd>
      </div>
      <div><dt>什么会改变判断</dt><dd>{summary.judgment_breakers.join("；") || "暂无已知事项"}</dd></div>
    </dl>
  )
}

type SectionProps = Pick<Props, "wid" | "records" | "refresh"> & {
  business: BusinessDetail
  edit: (editor: Editor) => void
}

function BusinessPaths({ business, records, wid, edit, refresh }: SectionProps) {
  const [wide, expand] = useState(false)
  const [detail, show] = useState<GraphDetail | null>(null)
  const fixture = useMemo(() => buildWorkspaceFixture(records, business.id), [records, business.id])
  const base = `workspaces/${wid}/flows`
  function modify(flow?: BusinessFlow) {
    const parties = activeItems(records.entities)
    const accounts = activeItems(records.accounts)
    const activeParty = (id?: string | null) => parties.find(([key]) => key === id)?.[0] || ""
    edit({
      title: flow ? "编辑路径" : "新增路径",
      description: flow?.via_account_active === 0 ? "原经由账户已停用，请重新选择。" : undefined,
      fields: [
        { key: "flow_kind", label: "流向类型", required: true, value: flow?.flow_kind || "fund_flow",
          options: choices("fund_flow", "goods_flow", "contract_relation", "payment_instruction",
            "data_transfer", "control_authority", "dependency_rail") },
        { key: "from_entity_id", label: "起始主体", options: parties, value: activeParty(flow?.from_entity_id), required: true },
        { key: "via_account_id", label: "经由账户", options: accounts, emptyLabel: "未登记",
          value: flow?.via_account_active ? flow.via_account_id || "" : "" },
        { key: "to_entity_id", label: "目标主体", options: parties, value: activeParty(flow?.to_entity_id), required: true },
      ],
      save: async (v) => {
        await api(flow ? base + "/" + flow.id : base, flow ? "PATCH" : "POST", {
          ...v, corridor_id: business.id, via_account_id: v.via_account_id || null,
        })
        await refresh()
      },
    })
  }
  function remove(flow: BusinessFlow) {
    edit({
      title: "删除路径", submit: "确认删除", fields: [],
      description: `将从「${business.name}」删除${words[flow.flow_kind]}（${flow.from_entity_name || "待核"} → ${flow.to_entity_name || "待核"}）。删除后无法恢复，已被引用的路径不能删除。`,
      save: async () => {
        await api(base + "/" + flow.id, "DELETE")
        await refresh()
      },
    })
  }
  return (
    <>
      <div className="gov-heading"><h2>现行路径 · {business.flows.length}</h2>
        <Button onClick={() => modify()}><Plus size={15} />新增路径</Button>
      </div>
      <div className="gov-table">
        <table>
          <thead><tr>{["流向类型", "起始主体", "经由账户", "目标主体", "上游清算行与缺口", "操作"].map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>
            {!business.flows.length && <tr><td colSpan={6} className="table-empty-cell">尚未登记路径</td></tr>}
            {business.flows.map((flow) => <tr key={flow.id}>
              <td>{words[flow.flow_kind]}</td>
              <td>{flow.from_entity_name || "待核"}</td>
              <td>{flow.via_account_name || "—"}{flow.via_account_active === 0 && <small className="attention">已停用</small>}</td>
              <td>{flow.to_entity_name || "待核"}</td>
              <td>{flow.upstream_correspondent_name || (flow.upstream_gap
                ? <span className="attention">{words[flow.upstream_gap]}</span> : "—")}</td>
              <td><div className="gov-actions">
                <button onClick={() => modify(flow)}>编辑路径</button>
                <button onClick={() => remove(flow)}>删除</button>
              </div></td>
            </tr>)}
          </tbody>
        </table>
      </div>
      {fixture.nodes.length > 0 && (
        <div className={"studio-graph business-graph" + (wide ? " tall" : "")}>
          <Graph direction="LR" persistLayout={false} id={business.id} fixture={fixture} expanded={wide} toggle={() => expand(!wide)} detail={show} />
        </div>
      )}
      {detail && <Modal title={detail.title} close={() => show(null)}>
        <dl className="detail-list">{detail.records.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      </Modal>}
    </>
  )
}

const scope = { corridor: "本业务", entity: "关联主体", workspace: "全机构" }
function BusinessControls({ business, wid, records, refresh, edit }: SectionProps) {
  const priority = (c: BusinessDetail["controls"][number]) => Number(c.deficient || c.evidence_expired)
  const controls = [...business.controls].sort((a, b) => priority(b) - priority(a))
  return (
    <>
      <div className="gov-heading">
        <h2>适用控制 · {controls.length}</h2>
        <div className="gov-actions">
          <Button variant="outline" onClick={() => edit(verifyEvidence(wid, records, refresh))}>核验证据</Button>
          <Button onClick={() => edit(newControl(wid, business.id, records, refresh))}><Plus size={15} />新增控制</Button>
        </div>
      </div>
      {controls.some(priority) && <p className="attention" role="alert">实测结论优先于机构自报概况</p>}
      <div className="gov-table">
        <table>
          <thead><tr>{["控制与适用范围", "实施状态", "最新实测结论", "最近测试 / 复核日", "操作"].map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>
            {!controls.length && <tr><td colSpan={5} className="table-empty-cell">暂无适用控制</td></tr>}
            {controls.map((c) => <tr key={c.id}>
              <td>{c.name}<small>{scope[c.applicable_scope]} · {c.scope_desc}</small></td>
              <td>{words[c.implementation_status]}</td>
              <td>
                <span className={c.needs_retest ? "attention" : ""}>
                  {words[c.verification_conclusion]}
                  {c.evidence_expired && c.verification_conclusion !== "evidence_expired" && " · 证据已失效"}
                </span>
                {c.latest_test && <small>{words[c.latest_test.test_method]} · {c.latest_test.findings_note}</small>}
                {c.needs_retest && c.remediation_closed && <small className="attention">关联整改已结项，仍须复测</small>}
              </td>
              <td>{c.latest_test?.tested_at || "—"}<small className={c.review_overdue ? "overdue" : ""}>
                {c.review_due_date || "—"}{c.review_overdue && " · 已超期"}</small></td>
              <td><div className="gov-actions">
                <button onClick={() => edit(sampleControl(wid, c, records, refresh))}>录入抽样/复测</button>
              </div></td>
            </tr>)}
          </tbody>
        </table>
      </div>
    </>
  )
}

function History({ business, openSession, openInbox }: Pick<Props, "openSession" | "openInbox"> & { business: BusinessDetail }) {
  return (
    <>
      <h2>关联会话 · {business.sessions.length}</h2>
      {business.sessions.map((s) => (
        <div key={s.id} className="business-row">
          <button className="inline-action" onClick={() => openSession(s.id, business.id)}>{s.title}</button>
          <small>{words[s.session_mode || "review"]} · {s.last_activity_at.slice(0, 10)}</small>
        </div>
      ))}
      <h2>未决事项 · {business.pending_items.length}</h2>
      {business.pending_items.map((item) => (
        <div key={item.kind + item.id} className="business-row">
          <div>{inboxLabels[item.kind]} · {item.summary}<small>{item.close_condition}</small></div>
          <button className="inline-action" onClick={() => openInbox(business.id, item.kind, item.id)}>处理</button>
        </div>
      ))}
    </>
  )
}

export function BusinessHubPage({ wid, records, refresh, selection, select, openSession, openInbox }: Props) {
  const [list, setList] = useState<BusinessSummary[] | null>(null)
  const [unbound, setUnbound] = useState<AssessmentSummary[]>([])
  const [detail, setDetail] = useState<BusinessDetail | null>(null)
  const [editor, edit] = useState<Editor | null>(null)
  const [error, fail] = useState("")
  const cid = selection ? selection.cid : list?.[0]?.id || null
  const tab = selection?.tab || sections[0]
  const business = detail?.id === cid ? detail : null
  const base = `workspaces/${wid}/`

  useEffect(() => {
    let current = true
    Promise.all([
      api<{ items: BusinessSummary[] }>(base + "businesses"),
      api<AssessmentSummary[]>(base + "assessments"),
    ]).then(([businesses, assessments]) => {
      if (!current) return
      setList(businesses.items)
      setUnbound(assessments.filter((a) => a.corridor_id === null))
    }).catch((e) => { if (current) fail(errText(e)) })
    return () => { current = false }
  }, [base, records])
  useEffect(() => {
    if (!cid) return
    let current = true
    api<BusinessDetail>(base + "businesses/" + cid)
      .then((result) => { if (current) setDetail(result) })
      .catch((e) => { if (current) fail(errText(e)) })
    return () => { current = false }
  }, [base, cid, records])

  const versions = (
    <Assessments key={cid || "unbound"} corridorId={cid} initial={selection?.aid || ""}
      records={records} assessments={business?.assessments || unbound} onChange={refresh}
      onSelect={(aid) => select({ cid, aid, tab: "评估与决策" })} />
  )
  return (
    <main className="business-hub">
      <aside className="business-list" aria-label="业务列表">
        <Button variant="outline" onClick={() => edit(newBusiness(wid, records, async (id) => {
          select({ cid: id })
          await refresh()
        }))}><Plus size={15} />新建业务</Button>
        <div className="business-options">
          {list?.map((b) => {
            const count = b.four_line_summary.evidence_and_owners.counts.total
            return <button key={b.id} aria-pressed={cid === b.id} onClick={() => select({ cid: b.id })}>
              <strong>{b.name}</strong>
              <small>{b.four_line_summary.current_stage}</small>
              {count > 0 && <small className="attention">{count} 项待办</small>}
            </button>
          })}
          {list && !list.length && <p className="empty">暂无业务</p>}
        </div>
        <button className="unbound" aria-pressed={!cid} onClick={() => select({ cid: null })}>
          未归属业务 / 快问评估（{unbound.length}）
        </button>
      </aside>
      <section key={cid} className="business-main governance">
        {error && <p className="gov-alert" role="alert">{error}</p>}
        {!list || (cid && !business) ? !error && <p role="status">正在读取业务…</p> : business ? (
          <>
            <div className="gov-heading">
              <div><h1>{business.name}</h1><span className="subtle">负责主体 · {business.owner_entity_name || "待核"}</span></div>
              <Button onClick={() => openSession(business.sessions[0]?.id, business.id)}>在工作台继续研判</Button>
            </div>
            <BusinessSummaryLines summary={business.four_line_summary} open={() => openInbox(business.id)} />
            <div className="section-tabs" role="tablist" aria-label="业务详情">
              {sections.map((name) => <button key={name} role="tab" aria-selected={tab === name}
                onClick={() => select({ cid, tab: name, aid: selection?.aid })}>{name}</button>)}
            </div>
            {tab === "路径与拓扑" && <BusinessPaths {...{ business, wid, records, edit, refresh }} />}
            {tab === "评估与决策" && versions}
            {tab === "适用控制与抽样" && <BusinessControls {...{ business, wid, records, edit, refresh }} />}
            {tab === "会话与未决事项" && <History {...{ business, openSession, openInbox }} />}
          </>
        ) : <><h1>未归属业务 / 快问评估</h1>{versions}</>}
      </section>
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
    </main>
  )
}
