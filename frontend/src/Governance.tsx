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
                  {f.type !== "multiple" && <option value="">请选择</option>}
                  {f.options.map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
              ) : f.type === "textarea" ? (
                <textarea rows={4} {...props} />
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

const labels: Record<string, string> = {
  licenses: "已建档牌照",
  name: "名称",
  entity_kind: "主体类型",
  jurisdiction: "属地",
  entity_id: "持牌主体",
  license_kind: "牌照类型",
  scope_desc: "适用范围",
  valid_from: "生效日",
  valid_to: "到期日",
  account_kind: "账户用途",
  issuer_entity_id: "开户银行/机构",
  legal_holder_entity_id: "法律户名持有人（归属主体）",
  instruction_controller_entity_id: "划付指令控制主体",
  upstream_correspondent_entity_id: "上游美元/外币清算代理行",
  legal_ownership_status: "法律户名归属核验状态",
  setoff_waived_status: "银行抵销权放弃条款状态",
  owner_entity_id: "负责主体",
  description: "证据说明",
  sensitivity: "密级",
  provenance: "材料来源",
  implementation_status: "实施状态",
  entity_ids: "关联主体",
  corridor_ids: "关联走廊",
  status: "状态",
  verified_at: "核验时间",
  verified_note: "核验说明",
  verification_conclusion: "当前结论",
  review_due_date: "复核日",
  test_method: "测试方法",
  tested_at: "测试日",
  sample_size: "样本数",
  scope_covered: "测试范围",
  conclusion: "结论",
  findings_note: "测试发现",
  evidence_id: "支持证据",
  control_id: "控制",
  corridor_id: "走廊",
  reason: "原因",
  field_name: "字段",
  value_json: "值",
  flow_kind: "路径类型",
  from_entity_id: "起点主体",
  via_account_id: "经由账户",
  to_entity_id: "终点主体",
}
const fieldsByTable: Record<string, string[]> = {
  entities: ["name", "entity_kind", "jurisdiction"],
  licenses: [
    "entity_id",
    "license_kind",
    "scope_desc",
    "valid_from",
    "valid_to",
  ],
  accounts: [
    "name",
    "account_kind",
    "legal_holder_entity_id",
    "instruction_controller_entity_id",
    "issuer_entity_id",
    "upstream_correspondent_entity_id",
    "legal_ownership_status",
    "setoff_waived_status",
  ],
  corridors: ["name", "owner_entity_id"],
  evidences: ["description", "sensitivity", "provenance"],
  controls: [
    "name",
    "scope_desc",
    "implementation_status",
    "entity_ids",
    "corridor_ids",
  ],
}
const visible: Record<string, string[]> = {
  ...fieldsByTable,
  entities: ["name", "entity_kind", "jurisdiction", "licenses"],
  evidences: [
    "description",
    "sensitivity",
    "provenance",
    "status",
    "verified_note",
    "verified_at",
  ],
  controls: [
    "name",
    "scope_desc",
    "implementation_status",
    "verification_conclusion",
    "review_due_date",
  ],
  control_tests: [
    "control_id",
    "tested_at",
    "test_method",
    "sample_size",
    "scope_covered",
    "conclusion",
    "findings_note",
    "evidence_id",
  ],
  control_impacts: ["control_id", "corridor_id", "conclusion"],
  upstream_gaps: ["corridor_id", "reason"],
  facts: ["field_name", "value_json"],
  flows: ["flow_kind", "from_entity_id", "via_account_id", "to_entity_id", "corridor_id"],
}
const enums: Record<string, Option[]> = {
  sensitivity: choices("public", "internal", "confidential", "restricted_str"),
  provenance: choices("local_only", "manually_redacted", "synthetic"),
  implementation_status: choices(
    "not_built",
    "designed",
    "implemented_unverified",
    "operational",
  ),
  test_method: choices(
    "sampling",
    "reperformance",
    "walkthrough",
    "inquiry_only",
  ),
  conclusion: choices(
    "verified_effective_in_scope",
    "deficient",
    "inconclusive",
  ),
}
export function Register({
  wid,
  records,
  refresh,
}: {
  wid: string
  records: Records
  refresh: () => Promise<void>
}) {
  const [table, select] = useState("entities"),
    [editor, edit] = useState<Editor | null>(null)
  const base = "workspaces/" + wid + "/"
  const options: Record<string, Option[]> = {
    ...enums,
    entity_ids: items(records.entities),
    corridor_ids: items(records.corridors),
    evidence_id: items(records.evidences),
  }
  function modify(row?: Row) {
    const fields = fieldsByTable[table].map((key) => {
      const multi = key.endsWith("_ids"),
        fk = key.endsWith("entity_id")
      const links = (records.control_links || []).filter(
        (l) => l.control_id === row?.id,
      )
      return {
        key,
        label: labels[key],
        type: multi
          ? "multiple"
          : key.startsWith("valid_")
            ? "date"
            : undefined,
        options: fk ? items(records.entities) : options[key],
        required:
          ["name", "description", "entity_id", "license_kind"].includes(key) ||
          (table === "controls" && key === "scope_desc"),
        value: multi
          ? links
              .map((l) => l[key.slice(0, -1)])
              .filter(Boolean)
              .join("\n")
          : row?.[key] ||
            (
              {
                sensitivity: "internal",
                provenance: "local_only",
                implementation_status: "not_built",
              } as Row
            )[key],
      }
    })
    edit({
      title: (row ? "编辑" : "新增") + words[table],
      fields,
      save: async (v) => {
        const body: Record<string, unknown> = {}
        for (const f of fields) {
          if (f.type === "multiple") body[f.key] = lines(v[f.key])
          else if (v[f.key]) body[f.key] = v[f.key]
          else if (row?.[f.key])
            body[f.key] = [
              "entity_kind",
              "account_kind",
              "legal_ownership_status",
              "setoff_waived_status",
            ].includes(f.key)
              ? "unknown"
              : null
        }
        await api(
          base + table + (row ? "/" + row.id : ""),
          row ? "PATCH" : "POST",
          body,
        )
        await refresh()
      },
    })
  }
  function sample(r: Row) {
    const fields = [
      "tested_at",
      "test_method",
      "sample_size",
      "scope_covered",
      "conclusion",
      "evidence_id",
      "findings_note",
      "review_due_date",
    ].map((key) => ({
      key,
      label: labels[key],
      options: options[key],
      type:
        key === "sample_size"
          ? "number"
          : ["tested_at", "review_due_date"].includes(key)
            ? "date"
            : "text",
      required: !["sample_size", "evidence_id", "review_due_date"].includes(
        key,
      ),
      value: key === "scope_covered" ? r.scope_desc : "",
    }))
    edit({
      title: "录入控制抽样",
      fields,
      save: async (v) => {
        await api(base + "controls/" + r.id + "/tests", "POST", {
          ...v,
          evidence_id: v.evidence_id || null,
          sample_size: v.sample_size ? Number(v.sample_size) : null,
          review_due_date: v.review_due_date || null,
        })
        await refresh()
      },
    })
  }
  function evidence(r: Row, op: string, title: string) {
    edit({
      title,
      fields:
        op === "verify"
          ? [
              {
                key: "verified_note",
                label: "核验说明",
                required: true,
                type: "textarea",
              },
            ]
          : [],
      submit: title,
      save: async (v) => {
        await api(base + "evidences/" + r.id + "/" + op, "POST", v)
        await refresh()
      },
    })
  }
  const names = Object.fromEntries(
    ["entities", "accounts", "corridors", "controls", "evidences"].flatMap(
      (t) => items(records[t]),
    ),
  )
  const cols = visible[table]
  const totalCols = cols.length + (fieldsByTable[table] ? 1 : 0)
  return (
    <section className="registry">
      <div className="gov-tabs">
        {Object.keys(visible).map((t) => {
          const count = records[t]?.length || 0
          return (
            <button
              key={t}
              aria-pressed={t === table}
              onClick={() => select(t)}
            >
              <span>{words[t]}</span>
              {count > 0 && <span className="tab-count">{count}</span>}
            </button>
          )
        })}
      </div>
      <div className="gov-heading">
        <h2>{words[table]}</h2>
        {fieldsByTable[table] && (
          <Button onClick={() => modify()}>新增{words[table]}</Button>
        )}
      </div>
      <div className="gov-table sheet">
        <table>
          <thead>
            <tr>
              {cols.map((k) => (
                <th key={k}>{labels[k]}</th>
              ))}
              {fieldsByTable[table] && <th>操作</th>}
            </tr>
          </thead>
          <tbody>
            {!records[table]?.length && (
              <tr>
                <td colSpan={totalCols} className="table-empty-cell">
                  暂无{words[table]}记录
                </td>
              </tr>
            )}
            {(records[table] || []).map((r, i) => (
              <tr key={r.id || i}>
                {cols.map((k) => (
                  <td key={k}>
                    {k === "licenses"
                      ? (records.licenses || [])
                          .filter((l) => l.entity_id === r.id)
                          .map((l) => l.license_kind)
                          .join("、") || "—"
                      : k === "verified_at" && r[k]
                        ? r[k].replace("T", " ").slice(0, 19)
                        : names[r[k]] ||
                          words[r[k]] ||
                          r[k] ||
                          (String(r[k]) === "0" ? "0" : "—")}
                  </td>
                ))}
                {fieldsByTable[table] && (
                  <td>
                    <div className="gov-actions">
                      <button onClick={() => modify(r)}>编辑</button>
                      {table === "controls" && (
                        <button onClick={() => sample(r)}>录入抽样</button>
                      )}
                      {table === "evidences" &&
                        [
                          ["verify", "核验"],
                          ["expire", "标为到期"],
                          ["withdraw", "撤回证据"],
                        ].map(([op, title]) => (
                          <button
                            key={op}
                            onClick={() => evidence(r, op, title)}
                          >
                            {title}
                          </button>
                        ))}
                    </div>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
    </section>
  )
}
