import { briefLabels, type WorkingBriefItem } from "./studio-api"
import type { Editor } from "./Governance"

export function WorkingBrief({ entries, disabled, edit, save }: {
  entries: WorkingBriefItem[]
  disabled: boolean
  edit: (editor: Editor) => void
  save: (next: WorkingBriefItem[]) => Promise<void>
}) {
  function change(item?: WorkingBriefItem) {
    edit({
      title: item ? "编辑前提" : "新增前提",
      fields: [
        { key: "label", label: "前提名称", required: true, value: item?.label, maxLength: 40 },
        { key: "content", label: "内容", type: "textarea", required: true, value: item?.content, maxLength: 200 },
        { key: "status", label: "前提状态", options: Object.entries(briefLabels), required: true, value: item?.status || "open" },
      ],
      save: (v) => {
        const next: WorkingBriefItem = {
          id: item?.id || crypto.randomUUID(), label: v.label.trim(), content: v.content.trim(),
          status: v.status as WorkingBriefItem["status"],
        }
        return save(item ? entries.map((e) => e.id === item.id ? next : e) : [...entries, next])
      },
    })
  }
  return (
    <details className="working-brief">
      <summary>本单前提便签 <span>{entries.length}/10</span></summary>
      {entries.map((item) => (
        <div key={item.id}>
          <strong>{item.label}</strong> · {briefLabels[item.status]}
          <p>{item.content}</p>
          <div className="gov-actions">
            <button disabled={disabled} onClick={() => change(item)}>编辑前提</button>
            <button disabled={disabled} onClick={() => edit({
              title: "删除前提", description: "后续研判将不再带入「" + item.label + "」。", fields: [],
              submit: "确认删除", save: () => save(entries.filter((e) => e.id !== item.id)),
            })}>删除前提</button>
          </div>
        </div>
      ))}
      <button className="inline-action" disabled={disabled || entries.length >= 10} onClick={() => change()}>新增前提</button>
    </details>
  )
}
