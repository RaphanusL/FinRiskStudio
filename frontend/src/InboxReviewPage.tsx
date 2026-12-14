import { useEffect, useState } from "react"
import { Plus } from "lucide-react"
import { Button } from "./components/ui/button"
import { transitionEditor } from "./Assessments"
import { EditDialog, items, sampleControl, type Editor, type Records } from "./Governance"
import { RegWatch } from "./RegWatch"
import { api, inboxLabels, words, type InboxItem, type InboxKind, type InboxResponse } from "./studio-api"

export type InboxSelection = { cid: string; kind?: InboxKind; id?: string }
type Props = {
  wid: string
  records: Records
  inbox: InboxResponse | null
  initial?: InboxSelection
  refresh: () => Promise<void>
  openSession: (sid: string) => void
  openBusiness: (cid: string, controls: boolean) => void
  openAssessment: (aid: string) => void
  openArchive: (knowledge: boolean) => void
}
const kinds = Object.keys(inboxLabels) as InboxKind[]

export function InboxReviewPage({
  wid, records, inbox, initial, refresh, openSession, openBusiness, openAssessment, openArchive,
}: Props) {
  const [cid, filter] = useState(initial?.cid || "")
  const [kind, classify] = useState<InboxKind | undefined>(initial?.kind)
  const [target, focus] = useState(initial?.id)
  const [event, review] = useState("")
  const [editor, edit] = useState<Editor | null>(null)
  const names = Object.fromEntries(items(records.corridors))
  const scoped = (inbox?.items || []).filter((i) =>
    cid === "none" ? !i.corridor_ids.length : !cid || i.corridor_ids.includes(cid))
  const visible = scoped.filter((i) => !kind || i.kind === kind)
  useEffect(() => {
    if (target && !event) document.getElementById("inbox-" + target)?.scrollIntoView({ block: "center" })
  }, [target, event, inbox])

  function proposal(item: InboxItem, todo: boolean) {
    const title = todo ? "转为待办" : "忽略提议"
    edit({
      title, description: item.summary + (todo ? "。转入待办后仍须核实前提。" : ""), fields: [], submit: title,
      save: async () => {
        await api("proposals/" + item.id + (todo ? "/route" : "/ignore"), "POST",
          todo ? { action: "to_todo" } : undefined)
        await refresh()
      },
    })
  }
  function businessLinks(item: InboxItem) {
    const ids = item.corridor_ids
    return ids.map((id) => <button key={id} onClick={() => openBusiness(id, item.source_type === "control")}>
      查看业务{ids.length > 1 ? " · " + (names[id] || "待核") : ""}
    </button>)
  }
  function actions(item: InboxItem) {
    switch (item.source_type) {
      case "fact_proposal": return <>
        <button onClick={() => openSession(item.session_id)}>工作台原会话</button>
        {item.proposal_route === "planned_todo" && <button onClick={() => proposal(item, true)}>转为待办</button>}
        <button onClick={() => proposal(item, false)}>忽略</button>
      </>
      case "fact": return <>
        {item.session_id && <button onClick={() => openSession(item.session_id!)}>原会话</button>}
        {businessLinks(item)}
        {!item.session_id && !item.corridor_ids.length && <span>无关联会话或业务</span>}
      </>
      case "change_event": return <button onClick={() => review(item.id)}>排查变更</button>
      case "action": return <>
        {(item.status === "open" ? ["in_progress", "closed", "cancelled"] : ["closed", "cancelled"])
          .map((status) => <button key={status}
            onClick={() => edit(transitionEditor(item.id, status, records, refresh))}>
            {status === "cancelled" ? "取消待办" : status === "in_progress" ? "标记处理中" : "证据结项"}
          </button>)}
        {item.assessment_id && <button onClick={() => openAssessment(item.assessment_id!)}>查看原评估</button>}
        {item.event_id && <button onClick={() => review(item.event_id!)}>查看原变更</button>}
      </>
      case "control": return <>
        <button onClick={() => edit(sampleControl(wid, item, records, refresh))}>录入复测抽样</button>
        {businessLinks(item)}
      </>
      case "private_knowledge": return <button onClick={() => openArchive(true)}>前往复核口径</button>
      case "account":
      case "license": return <button onClick={() => openArchive(false)}>前往差异复核</button>
    }
  }

  return (
    <main className="pages lifecycle-page">
      <div className="document governance inbox-page">
        {event ? <RegWatch key={event} wid={wid} records={records} initial={event}
          onChange={refresh} onBack={() => review("")} /> : (
          <>
            <div className="gov-heading">
              <h1>待办与复核</h1>
              <div className="inbox-tools">
                <select aria-label="按业务筛选" value={cid} onChange={(e) => { filter(e.target.value); focus(undefined) }}>
                  <option value="">全部业务</option>
                  {Object.entries(names).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                  <option value="none">未归属业务</option>
                </select>
                <button className="inline-action" onClick={() => review("history")}>变更记录</button>
                <Button onClick={() => review("new")}><Plus size={15} />登记外部/通道变更</Button>
              </div>
            </div>
            {!inbox ? <p role="status">正在读取待办…</p> : (
              <>
                <div role="group" aria-label="按事项筛选" className="section-tabs">
                  <button aria-pressed={!kind} onClick={() => { classify(undefined); focus(undefined) }}>
                    全部 <span>{scoped.length}</span>
                  </button>
                  {kinds.map((key) => <button key={key} aria-pressed={key === kind}
                    onClick={() => { classify(key); focus(undefined) }}>
                    {inboxLabels[key]} <span>{cid ? scoped.filter((i) => i.kind === key).length : inbox.counts[key]}</span>
                  </button>)}
                </div>
                <div className="gov-table">
                  <table>
                    <colgroup>{[13, 13, 21, 13, 24, 16].map((width, index) => <col key={index} style={{ width: width + "%" }} />)}</colgroup>
                    <thead><tr>{["事项类型", "归属业务", "事项摘要", "负责角色 / 截止日", "关闭条件", "操作"].map((h) => <th key={h}>{h}</th>)}</tr></thead>
                    <tbody>
                      {!visible.length && <tr><td colSpan={6} className="table-empty-cell">当前筛选下没有待处理事项</td></tr>}
                      {visible.map((item) => (
                        <tr key={item.kind + item.id} id={"inbox-" + item.id} aria-current={item.id === target || undefined}>
                          <td>{inboxLabels[item.kind]}
                            {item.kind === "planned_todos" && <small>非正式整改</small>}
                            {item.source_type === "action" && <small>{words[item.status]}</small>}
                            {item.source_type === "license" && <small>牌照续期</small>}
                            {item.source_type === "account" && <small>通道年审</small>}
                            {item.source_type === "private_knowledge" && <small>机构口径</small>}
                          </td>
                          <td>{item.corridor_ids.map((id) => names[id] || "待核").join("、") || "未归属业务"}</td>
                          <td className={item.source_type === "control" && item.remediation_closed ? "attention" : ""}>
                            {item.source_type === "license" ? words[item.summary] || item.summary : item.summary}
                            {item.source_type === "fact" && item.note && <small>{item.note}</small>}
                            {item.source_type === "control" && item.remediation_closed && !item.summary.includes("仍须复测") &&
                              <small className="attention">关联整改已结项，仍须复测</small>}
                          </td>
                          <td>{item.owner_role ? words[item.owner_role] || item.owner_role : "—"}
                            <small className={item.overdue ? "overdue" : ""}>{item.due_date || "—"}{item.overdue && " · 已超期"}</small>
                          </td>
                          <td>{item.close_condition}</td>
                          <td><div className="gov-actions">{actions(item)}</div></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </>
        )}
      </div>
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
    </main>
  )
}
