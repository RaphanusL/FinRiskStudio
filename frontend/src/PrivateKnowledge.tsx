import { useEffect, useState } from "react"
import { Button } from "./components/ui/button"
import { EditDialog, items, type Editor, type Field, type Records } from "./Governance"
import { api, errText, words, type Row } from "./studio-api"

export const tiers: Record<string, string> = {
  org_house_view: "机构内部口径",
  external_counsel: "外部律师意见",
  bank_policy: "银行政策",
  historical_experience: "历史经验",
}
export type Knowledge = {
  id: string
  source_tier: string
  title: string
  body: string
  applicability_conditions: string
  jurisdiction: string
  entity_id: string | null
  corridor_id: string | null
  effective_from: string | null
  effective_to: string | null
  review_due_date: string
  sensitivity: string
  provenance: string
  source_event_id: string | null
  superseded_by_id: string | null
  review_overdue: boolean
}
export function knowledgeFields(records: Records, row: Partial<Knowledge> = {}): Field[] {
  const activeEntities = (records.entities || []).filter((e) => Number(e.is_active ?? 1) === 1)
  const fields: Field[] = [
    { key: "source_tier", label: "类别", options: row.id ? [[row.source_tier!, tiers[row.source_tier!]]] : Object.entries(tiers), required: true },
    { key: "title", label: "标题", required: true },
    { key: "body", label: "口径正文", type: "textarea", required: true },
    { key: "applicability_conditions", label: "适用前提与事实边界", type: "textarea", required: true },
    { key: "review_due_date", label: "复核日", type: "date", required: true },
    { key: "jurisdiction", label: "适用法域", required: true },
    { key: "entity_id", label: "关联主体", options: items(activeEntities) },
    { key: "corridor_id", label: "关联存量业务路径", options: items(records.corridors) },
    { key: "effective_from", label: "生效日", type: "date" },
    { key: "effective_to", label: "失效日", type: "date" },
    { key: "sensitivity", label: "密级", options: [
      ["default", "按类别默认（律师意见机密，其余内部）"],
      ...["public", "internal", "confidential", "restricted_str"].map((k): [string, string] => [k, words[k]]),
    ], value: "default", required: true },
    { key: "provenance", label: "材料来源", options: ["local_only", "manually_redacted", "synthetic"].map((k) => [k, words[k]]), value: "local_only", required: true },
  ]
  return fields.map((f) => ({ ...f, value: String(row[f.key as keyof Knowledge] || f.value || "") }))
}
export function knowledgeBody(values: Row) {
  const body: Record<string, string | null> = Object.fromEntries(
    Object.entries(values).map(([k, v]) => [k, v.trim() || null]),
  )
  if (values.sensitivity === "default") body.sensitivity = null
  return body
}

export function PrivateKnowledge({
  wid,
  records,
  heading = "机构内部审单口径",
  onChange,
}: {
  wid: string
  records: Records
  heading?: string
  onChange?: () => Promise<void>
}) {
  const path = "workspaces/" + wid + "/private-knowledge"
  const [rows, list] = useState<Knowledge[] | null>(null),
    [editor, edit] = useState<Editor | null>(null),
    [version, refresh] = useState(0),
    [error, fail] = useState("")
  useEffect(() => {
    let current = true
    api<Knowledge[]>(path).then((result) => {
      if (current) { list(result); fail("") }
    }).catch((e) => { if (current) fail(errText(e)) })
    return () => { current = false }
  }, [path, version])
  const names = Object.fromEntries([...items(records.entities), ...items(records.corridors)])
  function modify(row?: Knowledge, supersede = false) {
    edit({
      title: supersede ? "迭代新版本" : row ? "编辑私有口径" : "新增私有口径",
      fields: knowledgeFields(records, row),
      save: async (v) => {
        await api(path + (row ? "/" + row.id : "") + (supersede ? "/supersede" : ""),
          row && !supersede ? "PATCH" : "POST", knowledgeBody(v))
        refresh((n) => n + 1)
        void onChange?.()
      },
    })
  }
  return (
    <section>
      <div className="gov-heading">
        <h2>{heading}{rows ? " · " + rows.length : ""}</h2>
        <Button onClick={() => modify()}>新增内部口径</Button>
      </div>
      {error && <p role="alert" className="gov-alert">{error}</p>}
      {rows?.length ? <div className="gov-table policy-table"><table>
        <thead><tr>{["标题与类别", "适用前提", "密级", "复核日", "操作"].map((s) => <th key={s}>{s}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.id}>
          <td><details><summary>{r.title}</summary>
            <p className="source-text">{r.body}</p>
            <small>材料来源 · {words[r.provenance]}</small>
            {(r.effective_from || r.effective_to) && <small>效期 · {r.effective_from || "未指定"} 至 {r.effective_to || "未指定"}</small>}
            {r.source_event_id && <small>来自已核验变更</small>}
            {r.superseded_by_id && <small>后续版本 · {rows.find((next) => next.id === r.superseded_by_id)?.title}</small>}
          </details><small>{tiers[r.source_tier]}</small></td>
          <td>{r.applicability_conditions}<small>{[r.jurisdiction, names[r.entity_id || ""], names[r.corridor_id || ""]].filter(Boolean).join(" · ")}</small></td>
          <td>{words[r.sensitivity]}</td>
          <td>{r.review_due_date}
            {r.superseded_by_id ? <small className="policy-badge">已替代</small> :
              r.review_overdue && <small className="policy-badge overdue">超期需复核</small>}
          </td>
          <td>{!r.superseded_by_id && <div className="gov-actions">
            <button onClick={() => modify(r)}>编辑</button>
            <button onClick={() => modify(r, true)}>迭代新版本</button>
          </div>}</td>
        </tr>)}</tbody>
      </table></div> : !error && <p className="empty">{rows ? "暂无机构私有口径" : "正在读取口径…"}</p>}
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
    </section>
  )
}
