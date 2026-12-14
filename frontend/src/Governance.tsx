import { useState } from "react"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import { DatePicker } from "./components/ui/date-picker"
import { api, errText, words, type Row } from "./studio-api"

export type Records = Record<string, Row[]>
export type Option = [string, string]
export type Field = {
  key: string
  label: string
  type?: string
  options?: Option[]
  required?: boolean
  value?: string
  emptyLabel?: string
  maxLength?: number
  selectDefaults?: (selected: string) => Row
}
export type Editor = {
  title: string
  description?: string
  fields: Field[]
  save: (values: Row) => Promise<void>
  submit?: string
}
export const lines = (text: string) =>
  text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean)
export const choices = (...ids: string[]): Option[] =>
  ids.map((id) => [id, words[id] || id])
export const items = (rows: Row[] = []): Option[] =>
  rows.map((r) => [r.id, r.name || r.description || r.id])
export function EditDialog({
  editor,
  close,
}: {
  editor: Editor
  close: () => void
}) {
  const [values, set] = useState<Row>(
    Object.fromEntries(editor.fields.map((f) => [f.key, f.value || ""])),
  )
  const [busy, wait] = useState(false),
    [error, fail] = useState("")
  return (
    <Modal
      title={editor.title}
      close={() => {
        if (!busy) close()
      }}
    >
      <form
        className="studio-form gov-form"
        onSubmit={async (e) => {
          e.preventDefault()
          if (busy) return
          const missing = editor.fields.find(
            (f) => f.required && !String(values[f.key] ?? "").trim(),
          )
          if (missing) {
            fail(`请填写「${missing.label}」`)
            return
          }
          wait(true)
          try {
            await editor.save(values)
            close()
          } catch (err) {
            fail(errText(err))
          } finally {
            wait(false)
          }
        }}
      >
        {editor.description && (
          <p className="gov-dialog-desc">{editor.description}</p>
        )}
        {editor.fields.map((f) => {
          const props = {
            "aria-label": f.label,
            value: values[f.key],
            required: f.required,
            onChange: (
              e: React.ChangeEvent<
                HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement
              >,
            ) => set({ ...values, [f.key]: e.target.value }),
          }
          return (
            <label key={f.key}>
              {f.label}
              {f.options ? (
                <select
                  {...props}
                  multiple={f.type === "multiple"}
                  value={
                    f.type === "multiple" ? lines(values[f.key]) : values[f.key]
                  }
                  onChange={(e) =>
                    set({
                      ...values,
                      ...f.selectDefaults?.(e.target.value),
                      [f.key]:
                        f.type === "multiple"
                          ? Array.from(
                              e.target.selectedOptions,
                              (o) => o.value,
                            ).join("\n")
                          : e.target.value,
                    })
                  }
                >
                  {f.type !== "multiple" && <option value="">{f.emptyLabel || "请选择"}</option>}
                  {f.options.map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
              ) : f.type === "textarea" ? (
                <textarea rows={4} maxLength={f.maxLength} {...props} />
              ) : f.type === "date" ? (
                <DatePicker
                  ariaLabel={f.label}
                  value={values[f.key] || ""}
                  required={f.required}
                  onChange={(next) => set({ ...values, [f.key]: next })}
                />
              ) : (
                <input
                  type={f.type || "text"}
                  maxLength={f.maxLength}
                  min={f.type === "number" ? 0 : undefined}
                  {...props}
                />
              )}
            </label>
          )
        })}
        {error && (
          <p role="alert" className="gov-alert">
            {error}
          </p>
        )}
        <div className="form-actions">
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={close}
          >
            取消
          </Button>
          <Button disabled={busy}>
            {busy ? "处理中…" : editor.submit || "保存"}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

type Refresh = () => Promise<void>
export const activeItems = (rows: Row[] = []) =>
  items(rows.filter((r) => Number(r.is_active) === 1))

export function newBusiness(wid: string, records: Records, created: (id: string) => Promise<void>): Editor {
  return {
    title: "新建业务",
    fields: [
      { key: "name", label: "业务名称", required: true },
      { key: "owner_entity_id", label: "负责主体", options: activeItems(records.entities) },
    ],
    save: async ({ name, owner_entity_id }) => {
      const result = await api<{ id: string }>(`workspaces/${wid}/corridors`, "POST", {
        name: name.trim(), owner_entity_id: owner_entity_id || null,
      })
      await created(result.id)
    },
  }
}

export function newControl(wid: string, cid: string, records: Records, refresh: Refresh): Editor {
  return {
    title: "新增控制",
    description: "默认适用于本业务。另选关联主体会同时覆盖与该主体相关的业务。两项留空则适用于全机构。",
    fields: [
      { key: "name", label: "控制名称", required: true },
      { key: "scope_desc", label: "适用范围", required: true },
      { key: "implementation_status", label: "实施状态", value: "not_built",
        options: choices("not_built", "designed", "implemented_unverified", "operational"), required: true },
      { key: "corridor_ids", label: "关联业务", type: "multiple", value: cid, options: items(records.corridors) },
      { key: "entity_ids", label: "关联主体", type: "multiple", options: activeItems(records.entities) },
    ],
    save: async (v) => {
      await api(`workspaces/${wid}/controls`, "POST", {
        ...v, corridor_ids: lines(v.corridor_ids), entity_ids: lines(v.entity_ids),
      })
      await refresh()
    },
  }
}

export function sampleControl(
  wid: string, control: { id: string; name: string; scope_desc: string }, records: Records, refresh: Refresh,
): Editor {
  return {
    title: "录入控制抽样",
    description: control.name + " · 判定范围内有效须有已核验证据。",
    fields: [
      { key: "tested_at", label: "测试日", type: "date", required: true },
      { key: "test_method", label: "测试方法", required: true,
        options: choices("sampling", "reperformance", "walkthrough", "inquiry_only") },
      { key: "sample_size", label: "样本数", type: "number" },
      { key: "scope_covered", label: "测试范围", required: true, value: control.scope_desc },
      { key: "conclusion", label: "结论", required: true,
        options: choices("verified_effective_in_scope", "deficient", "inconclusive") },
      { key: "evidence_id", label: "支持证据", options: items(records.evidences?.filter((e) => e.status === "verified")) },
      { key: "findings_note", label: "测试发现", type: "textarea", required: true },
      { key: "review_due_date", label: "复核日", type: "date" },
    ],
    save: async (v) => {
      await api(`workspaces/${wid}/controls/${control.id}/tests`, "POST", {
        ...v, evidence_id: v.evidence_id || null, sample_size: v.sample_size ? Number(v.sample_size) : null,
        review_due_date: v.review_due_date || null,
      })
      await refresh()
    },
  }
}

export function verifyEvidence(wid: string, records: Records, refresh: Refresh, id?: string): Editor {
  return {
    title: "核验证据",
    description: !records.evidences?.length ? "请先在机构档案与知识的风控基线中新增证据底稿。" : undefined,
    fields: [
      { key: "id", label: "证据底稿", options: items(records.evidences), value: id, required: true },
      { key: "verified_note", label: "核验说明", required: true, type: "textarea" },
    ],
    save: async ({ id, verified_note }) => {
      await api(`workspaces/${wid}/evidences/${id}/verify`, "POST", { verified_note })
      await refresh()
    },
  }
}

export function EvidenceRegister({ wid, records, refresh }: { wid: string; records: Records; refresh: Refresh }) {
  const [editor, edit] = useState<Editor | null>(null)
  const base = `workspaces/${wid}/evidences`
  const evidence = records.evidences || []
  function add() {
    edit({
      title: "新增证据",
      fields: [
        { key: "description", label: "证据说明", type: "textarea", required: true },
        { key: "sensitivity", label: "密级", value: "internal", required: true,
          options: choices("public", "internal", "confidential", "restricted_str") },
        { key: "provenance", label: "材料来源", value: "local_only", required: true,
          options: choices("local_only", "manually_redacted", "synthetic") },
      ],
      save: async (v) => {
        await api(base, "POST", v)
        await refresh()
      },
    })
  }
  function change(row: Row, op: string, title: string) {
    edit({
      title, fields: [], submit: title,
      description: `「${row.description}」将失效，关联控制需复核。`,
      save: async () => {
        await api(`${base}/${row.id}/${op}`, "POST")
        await refresh()
      },
    })
  }
  return (
    <section aria-label="证据底稿库">
      <div className="gov-heading">
        <h2>证据底稿库</h2>
        <Button onClick={add}>新增证据</Button>
      </div>
      <div className="gov-table">
        <table>
          <thead><tr>{["证据说明", "密级与来源", "状态", "核验说明与时间", "操作"].map((label) => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>
            {!evidence.length && <tr><td colSpan={5} className="table-empty-cell">暂无证据底稿</td></tr>}
            {evidence.map((r) => (
              <tr key={r.id}>
                <td>{r.description}</td>
                <td>{words[r.sensitivity]}<small>{words[r.provenance]}</small></td>
                <td>{words[r.status]}</td>
                <td>{r.verified_note || "—"}<small>{r.verified_at?.replace("T", " ").slice(0, 19)}</small></td>
                <td><div className="gov-actions">
                  <button onClick={() => edit(verifyEvidence(wid, records, refresh, r.id))}>核验</button>
                  <button onClick={() => change(r, "expire", "标为到期")}>标为到期</button>
                  <button onClick={() => change(r, "withdraw", "撤回证据")}>撤回证据</button>
                </div></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
    </section>
  )
}
