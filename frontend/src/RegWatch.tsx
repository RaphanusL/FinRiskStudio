import { useEffect, useState } from "react"
import { Button } from "./components/ui/button"
import { choices, EditDialog, items, type Editor, type Field, type Option, type Records } from "./Governance"
import { knowledgeBody, knowledgeFields, tiers, type Knowledge } from "./PrivateKnowledge"
import { api, errText, words, type Row } from "./studio-api"

const kinds: Record<string, string> = {
  regulatory_or_sanctions_notice: "法规或制裁通知",
  correspondent_or_rail_policy: "代理行或通道政策",
  license_or_contract_change: "牌照或合同变更",
  control_or_evidence_event: "控制或证据变化",
}
const classes: Record<string, string> = {
  direct: "直接影响", indirect: "间接传导", needs_verification: "资料缺失待核",
}
const statuses: Record<string, string> = {
  draft: "待核验", verified_open: "已核验排查中", closed: "已关闭",
  pending_review: "待复核", confirmed_impact: "已确认影响", false_positive_dismissed: "已排除",
}
const reasons: Record<string, string> = {
  owner_entity_id: "业务负责主体匹配", from_entity_id: "路径起点主体匹配",
  to_entity_id: "路径终点主体匹配", issuer_entity_id: "经由账户开户机构匹配",
  legal_holder_entity_id: "账户持有人匹配", instruction_controller_entity_id: "指令控制主体匹配",
  upstream_correspondent_entity_id: "经由上游代理行", via_account_id: "路径经由目标账户",
  shared_upstream_correspondent: "共用上游清算行", entity_jurisdiction: "关联主体属地匹配",
  upstream_jurisdiction: "上游代理行属地匹配", missing_jurisdiction: "关联主体属地待核",
  missing_flow: "缺少支付路径", missing_via_account: "缺少经由账户",
  missing_upstream_correspondent: "缺少上游代理行", target_corridor: "目标业务匹配",
  missing_target_upstream_correspondent: "目标账户的上游代理行未登记，无法排除共用清算行",
  control_corridor: "控制直接覆盖业务", control_entity: "控制经关联主体传导",
  missing_control_coverage: "缺少控制覆盖", unmapped_control: "控制尚未映射至业务",
  unmapped_evidence: "证据尚未映射至控制",
}
const targets = [
  ["target_entity_id", "目标主体", "entities"], ["target_account_id", "目标账户", "accounts"],
  ["target_corridor_id", "目标业务", "corridors"], ["target_control_id", "目标控制", "controls"],
  ["target_evidence_id", "目标证据", "evidences"],
] as const
const roles = choices("mlro_compliance", "rail_treasury", "credit_risk", "ops_audit", "tax_dpo_legal", "business_owner")
type Impact = {
  id: string; corridor_id: string | null; flow_id: string | null; control_id: string | null
  impact_class: string; reason_code: string; review_status: string; dismiss_rationale: string | null
  linked_action_id: string | null; linked_decision_id: string | null; action_status: string | null
  action_description: string | null; action_resolution_note: string | null; decision_rationale: string | null
  action_evidence_status: string | null
  eligible_actions: Row[]; eligible_decisions: Row[]; prior_actions: Row[]
}
type EventDetail = {
  id: string
  change_type: string
  status: string
  source: string
  summary: string
  published_on: string | null
  effective_on: string | null
  raw_source_text: string
  target_jurisdiction: string | null
  closed_at: string | null
  closure_note: string | null
  impacts: Impact[]
  knowledge_items: Pick<Knowledge, "id" | "title">[]
} & Record<(typeof targets)[number][0], string | null>
type Props = { wid: string; records: Records; initial: string; onChange: () => Promise<void>; onBack: () => void }

export function RegWatch({ wid, records, initial, onChange, onBack }: Props) {
  const base = "workspaces/" + wid + "/change-events"
  const [events, list] = useState<Row[] | null>(null),
    [id, select] = useState(initial === "new" || initial === "history" ? "" : initial),
    [detail, show] = useState<EventDetail | null>(null),
    [version, bump] = useState(0),
    [editor, edit] = useState<Editor | null>(null),
    [loadingKnowledge, setLoadingKnowledge] = useState(false),
    [error, fail] = useState("")
  const refresh = () => {
    bump((v) => v + 1)
    void onChange()
  }
  useEffect(() => {
    if (initial === "new") create()
  }, [initial])
  useEffect(() => {
    let current = true
    api<{ items: Row[] }>(base).then(({ items: entries }) => {
      if (current) {
        list(entries)
        select((prev) => entries.some((r) => r.id === prev) ? prev : entries[0]?.id || "")
      }
    }).catch((e) => { if (current) fail(errText(e)) })
    return () => { current = false }
  }, [base, version])
  useEffect(() => {
    let current = true
    if (id) api<EventDetail>(base + "/" + id).then((r) => {
      if (current) { show(r); fail("") }
    }).catch((e) => { if (current) fail(errText(e)) })
    return () => { current = false }
  }, [base, id, version])
  const event = detail?.id === id ? detail : null
  const path = base + "/" + id
  const names = Object.fromEntries(targets.flatMap(([, , table]) => items(records[table])))
  function create() {
    edit({
      title: "录入变更",
      fields: [
        { key: "change_type", label: "变化类型", options: Object.entries(kinds), required: true },
        { key: "source", label: "来源", required: true },
        { key: "published_on", label: "发布日期", type: "date" },
        { key: "effective_on", label: "生效日期", type: "date" },
        { key: "raw_source_text", label: "来源原文（待核验）", type: "textarea", required: true },
        { key: "summary", label: "变更摘要", type: "textarea", required: true },
        { key: "target_jurisdiction", label: "目标法域" },
        ...targets.map(([key, label, table]) => ({ key, label, options: items(records[table]) })),
      ],
      save: async (v) => {
        if (!v.target_jurisdiction.trim() && !targets.some(([k]) => v[k])) throw Error("请至少选择一个排查目标或填写目标法域")
        const r = await api<Row>(base, "POST", Object.fromEntries(Object.entries(v).filter(([, value]) => value.trim())))
        select(r.id)
        refresh()
      },
    })
  }
  function change(title: string, url: string, fields: Field[], fixed: Row = {}, method = "POST", description?: string) {
    edit({ title, description, fields, submit: title, save: async (v) => {
      await api(url, method, { ...v, ...fixed })
      refresh()
    } })
  }
  function review(impact: Impact, operation: "create" | "action" | "decision" | "dismiss") {
    const url = path + "/impacts/" + impact.id + "/review"
    const confirmed = { review_status: "confirmed_impact" }
    if (operation === "dismiss") change("排除误报", url, [
      { key: "dismiss_rationale", label: "排除理由", type: "textarea", required: true },
    ], { review_status: "false_positive_dismissed" })
    if (operation === "create") change("确认并建待办", url, [
      { key: "description", label: "整改事项", required: true },
      { key: "owner_role", label: "负责角色", options: roles, required: true },
    ], confirmed)
    if (operation === "action") change("关联已有待办", url, [{
      key: "linked_action_id", label: "整改待办", required: true,
      options: impact.eligible_actions.map((a) => [a.id, a.description + " · " + words[a.status]]),
    }], confirmed)
    if (operation === "decision") change("关联关停决策", url, [{
      key: "linked_decision_id", label: "已定稿暂缓或拒绝决策", required: true,
      options: impact.eligible_decisions.map((d) => [d.id, d.rationale]),
    }], confirmed)
  }
  function closeAction(impact: Impact) {
    change("证据结项", "actions/" + impact.linked_action_id, [
      { key: "closing_evidence_id", label: "已核验证据", required: true,
        options: items(records.evidences?.filter((e) => e.status === "verified")) },
      { key: "resolution_note", label: "结项说明", type: "textarea", required: true },
    ], { status: "closed" }, "PATCH")
  }
  async function retain(activeEvent: EventDetail) {
    setLoadingKnowledge(true)
    try {
      const knowledge = await api<Knowledge[]>("workspaces/" + wid + "/private-knowledge")
      const old: Option[] = knowledge.filter((k) => !k.superseded_by_id)
        .map((k) => [k.id, tiers[k.source_tier] + " · " + k.title])
      const defaultTier = activeEvent.change_type === "correspondent_or_rail_policy" ? "bank_policy" : "org_house_view"
      edit({
        title: "沉淀为私有口径", submit: "保存口径",
        fields: [
          ...(old.length ? [{ key: "supersedes_id", label: "替代旧口径（可选）", options: old,
            selectDefaults: (key: string) => {
              const previous = knowledge.find((k) => k.id === key)
              return { source_tier: previous?.source_tier || defaultTier, sensitivity: previous?.sensitivity || "default",
                provenance: "local_only" }
            },
          }] : []),
          ...knowledgeFields(records, {
            source_tier: defaultTier,
            title: activeEvent.summary, jurisdiction: activeEvent.target_jurisdiction || "",
            entity_id: activeEvent.target_entity_id, corridor_id: activeEvent.target_corridor_id,
            effective_from: activeEvent.effective_on,
          }),
        ],
        save: async (v) => {
          const previous = knowledge.find((k) => k.id === v.supersedes_id)
          if (previous && previous.source_tier !== v.source_tier) throw Error("替代口径须沿用原类别")
          await api(path + "/knowledge", "POST", knowledgeBody(v))
          refresh()
        },
      })
    } catch (e) { fail(errText(e)) }
    finally { setLoadingKnowledge(false) }
  }
  function impactEntry(r: Impact) {
    const flow = records.flows?.find((f) => f.id === r.flow_id)
    const dependency = flow && [names[flow.from_entity_id], names[flow.via_account_id], names[flow.to_entity_id]].filter(Boolean).join(" → ")
    const lostEvidence = r.action_status === "closed" && r.action_evidence_status !== "verified"
    const canReview = event?.status === "verified_open" &&
      (r.review_status === "pending_review" || r.action_status === "cancelled" || lostEvidence)
    return <article key={r.id} className="impact-entry">
      <strong>{names[r.corridor_id || ""] || names[r.control_id || ""] || "待定位业务"}</strong>
      {r.control_id && r.corridor_id && <small>控制 · {names[r.control_id]}</small>}
      {dependency && <small>{dependency}</small>}
      <p>{reasons[r.reason_code] || "依赖关系待复核"}</p>
      <span className={"status-pill " + r.review_status}>{statuses[r.review_status]}</span>
      {r.dismiss_rationale && <p>排除理由 · {r.dismiss_rationale}</p>}
      {r.linked_action_id && <p>整改 · {r.action_description}（{r.action_status === "cancelled" ? "已取消" : words[r.action_status || ""]}）</p>}
      {r.action_resolution_note && <small>结项说明 · {r.action_resolution_note}</small>}
      {lostEvidence && <small className="policy-badge overdue">结项证据需复核</small>}
      {r.linked_decision_id && <p>已定稿暂缓或拒绝 · {r.decision_rationale}</p>}
      {!!r.prior_actions?.length && <details>
        <summary>历史整改 · {r.prior_actions.length}</summary>
        {r.prior_actions.map((a) => <p key={a.id}>{a.description} · {a.status === "cancelled" ? "已取消" : words[a.status]}<small>{a.resolution_note}</small></p>)}
      </details>}
      {canReview && <div className="gov-actions">
        <button onClick={() => review(r, "create")}>确认并建待办</button>
        {!!r.eligible_actions?.length && <button onClick={() => review(r, "action")}>关联已有待办</button>}
        {!!r.eligible_decisions?.length && <button onClick={() => review(r, "decision")}>关联关停决策</button>}
        <button onClick={() => review(r, "dismiss")}>排除误报</button>
      </div>}
      {event?.status === "verified_open" && ["open", "in_progress"].includes(r.action_status || "") &&
        <div className="gov-actions"><button onClick={() => closeAction(r)}>证据结项</button>
          <button onClick={() => change("取消待办", "actions/" + r.linked_action_id, [
            { key: "resolution_note", label: "取消原因", type: "textarea", required: true },
          ], { status: "cancelled" }, "PATCH")}>取消待办</button>
        </div>}
    </article>
  }

  return <section>
    <div className="gov-heading"><h2>变更事件{events ? " · " + events.length : ""}</h2>
      <div className="gov-actions"><button onClick={onBack}>返回收件箱</button><Button onClick={create}>录入变更</Button></div>
    </div>
    {error && <p role="alert" className="gov-alert">{error}</p>}
    {!events?.length ? !error && <p className="empty">{events ? "暂无变更事件" : "正在读取事件…"}</p> :
      <label className="gov-select">选择变更事件<select value={id} disabled={loadingKnowledge} onChange={(e) => select(e.target.value)}>
        {events.map((r) => <option key={r.id} value={r.id}>{r.summary} · {statuses[r.status]}</option>)}
      </select></label>}
    {event && <>
      <div className="event-facts">
        <div className="event-facts-head">
          <p>{kinds[event.change_type]} · {event.source}</p>
          <span className={"status-pill " + event.status}>{statuses[event.status]}</span>
        </div>
        <small>发布：{event.published_on || "待确认"}　生效：{event.effective_on || "待确认"}</small>
        <small>排查目标：{[event.target_jurisdiction, ...targets.map(([k]) => names[event[k] || ""])].filter(Boolean).join("、")}</small>
        <details><summary>查看来源原文</summary><p className="source-text">{event.raw_source_text}</p></details>
      </div>
      {event.status === "draft" ? (
        <Button
          onClick={() =>
            change(
              "核验并扫描",
              path + "/verify",
              [],
              {},
              "POST",
              "确认来源已人工核验后，系统将自动扫描当前机构档案下的受影响业务、路径与控制项。",
            )
          }
        >
          核验并扫描
        </Button>
      ) : (
        <>
          <div className="gov-table impact-table"><table><thead><tr>
            {Object.entries(classes).map(([k, label]) => (
              <th key={k} scope="col" className={"impact-col-" + k}>
                {label} · {event.impacts.filter((r) => r.impact_class === k).length}
              </th>
            ))}
          </tr></thead><tbody><tr>{Object.keys(classes).map((k) => {
            const rs = event.impacts.filter((r) => r.impact_class === k)
            return <td key={k}>{rs.length ? rs.map(impactEntry) : <span className="subtle">暂无匹配项</span>}</td>
          })}</tr></tbody></table></div>
          <div className="gov-heading">
            {event.status === "closed" ? <div><strong>已关闭</strong><p>{event.closure_note}</p>
              {event.closed_at && <small><time dateTime={event.closed_at}>{new Date(event.closed_at).toLocaleString("zh-CN", { hour12: false })}</time></small>}</div> :
              <Button onClick={() => change("关闭事件", path + "/close", [
                { key: "closure_note", label: "关闭说明", required: true, type: "textarea" },
              ])}>关闭事件</Button>}
            <Button variant="outline" disabled={loadingKnowledge} onClick={() => void retain(event)}>沉淀为私有口径</Button>
          </div>
          {!!event.knowledge_items?.length && <p role="status" className="gov-notice">已沉淀 · {event.knowledge_items.map((k) => k.title).join("、")}</p>}
        </>
      )}
    </>}
    {editor && <EditDialog editor={editor} close={() => edit(null)} />}
  </section>
}
