import { useEffect, useState } from "react"
import { Button } from "./components/ui/button"
import { Modal } from "./components/ui/dialog"
import { api, decisionLabels, errText, gateTitles, words, type AssessmentDetail, type AssessmentSummary, type Row } from "./studio-api"
import {
  choices,
  EditDialog,
  items,
  lines,
  type Editor,
  type Records,
} from "./Governance"

type Difference = {
  key: string
  before: Row | string[] | null
  after: Row | string[] | null
}
const decisions = choices(
  "correct_ai_error",
  "reassess_with_new_facts",
  "accept_lawful_residual_risk",
  "approve_internal_policy_exception",
  "defer_or_reject_business",
)
const gates = choices(
  "routine_check",
  "commercial_mitigation",
  "verify_before_launch",
  "hard_block",
)
const roles = choices(
  "mlro_compliance",
  "rail_treasury",
  "credit_risk",
  "ops_audit",
  "tax_dpo_legal",
  "business_owner",
)
const fieldNames: Row = {
  summary: "摘要",
  gate_effect: "门控",
  statutory_block: "法定硬阻塞",
  entity_id: "承受主体",
  decisions: "决策",
  merchant_doc_requests: "索证清单",
}

export function transitionEditor(
  id: string, status: string, records: Records, refresh: () => void,
): Editor {
  return {
    title: status === "cancelled" ? "取消待办" : words[status],
    fields:
      status === "in_progress"
        ? []
        : [
            ...(status === "closed"
              ? [
                  {
                    key: "closing_evidence_id",
                    label: "已核验证据",
                    required: true,
                    options: items(
                      records.evidences?.filter(
                        (x) => x.status === "verified",
                      ),
                    ),
                  },
                ]
              : []),
            {
              key: "resolution_note",
              label: status === "closed" ? "结项说明" : "取消原因",
              required: true,
              type: "textarea",
            },
          ],
    save: async (v) => {
      await api("actions/" + id, "PATCH", { ...v, status })
      refresh()
    },
  }
}

function assessmentLabel(a: Pick<AssessmentSummary, "status" | "decision_status">) {
  if (a.status === "finalized") return decisionLabels[a.decision_status]
  if (a.decision_status === "no_decisions") return "草稿 · 尚未录入决策"
  return a.decision_status === "fully_decided" ? "草稿 · 已录入全部决策" : "草稿 · 部分议题已决策"
}

export function Assessments({
  assessments, corridorId, initial, records, onChange, onSelect,
}: {
  assessments: AssessmentSummary[]
  corridorId: string | null
  initial: string
  records: Records
  onChange: () => Promise<void>
  onSelect: (id: string) => void
}) {
  const list = assessments.filter((a) => a.corridor_id === corridorId)
  const id = list.find((a) => a.id === initial)?.id || list[0]?.id || ""
  const [record, show] = useState<AssessmentDetail | null>(null)
  const [editor, edit] = useState<Editor | null>(null),
    [diff, compare] = useState<Difference[] | null>(null)
  const [notice, report] = useState(""),
    [version, bump] = useState(0)
  const refresh = () => {
    bump((v) => v + 1)
    void onChange()
  }
  useEffect(() => {
    let current = true
    show(null)
    if (id)
      api<AssessmentDetail>("assessments/" + id)
        .then((r) => {
          if (current) show(r)
        })
        .catch((e) => {
          if (current) report(errText(e))
        })
    return () => {
      current = false
    }
  }, [id, version])
  const path = "assessments/" + id
  function confirm(
    title: string,
    action: () => Promise<void>,
    description?: string,
  ) {
    edit({ title, description, fields: [], submit: title, save: action })
  }
  function documents(mode: "draft" | "merchant_brief" | "internal_memo") {
    const draft = mode === "draft",
      internal = mode === "internal_memo"
    edit({
      title: draft
        ? "编辑草稿索证清单"
        : internal
          ? "导出内部备忘录"
          : "导出对客简报",
      submit: draft ? "保存" : "下载文本",
      fields: internal
        ? []
        : [
            {
              key: "docs",
              label: "需商户配合提交单证清单（每行一项）",
              type: "textarea",
              value: record?.merchant_doc_requests.join("\n"),
            },
          ],
      save: async (v) => {
        if (draft) {
          await api(path, "PATCH", { merchant_doc_requests: lines(v.docs) })
          refresh()
          return
        }
        const result = await api<{ text: string }>(path + "/export", "POST", {
          audience: mode,
          ...(internal ? {} : { merchant_doc_requests: lines(v.docs) }),
        })
        const a = document.createElement("a"),
          url = URL.createObjectURL(
            new Blob([result.text], { type: "text/plain;charset=utf-8" }),
          )
        a.href = url
        a.download =
          (internal ? "内部备忘录" : "对客简报") + "-" + id.slice(0, 8) + ".txt"
        a.click()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
        report("文本已生成")
      },
    })
  }
  function decide(i: Row) {
    const candidate = record?.candidate_decisions[i.id]
    const hasPolicyWaiver = Number(record?.contains_policy_waiver) === 1
    let allowedDecisions = decisions
    if (i.gate_effect === "hard_block") {
      allowedDecisions = decisions.filter(
        ([k]) =>
          ![
            "accept_lawful_residual_risk",
            "approve_internal_policy_exception",
          ].includes(k),
      )
    } else if (hasPolicyWaiver) {
      allowedDecisions = decisions.filter(
        ([k]) => k !== "accept_lawful_residual_risk",
      )
    }
    edit({
      title: "录入正式决策",
      description: hasPolicyWaiver
        ? "本评估包含内部口径豁免测算，放行须按「批准内部制度例外」审批，或选择「暂缓或拒绝承做」。"
        : undefined,
      fields: [
        {
          key: "decision_kind",
          label: "决策类型",
          options: allowedDecisions,
          required: true,
          value: hasPolicyWaiver
            ? i.gate_effect === "hard_block"
              ? "defer_or_reject_business"
              : "approve_internal_policy_exception"
            : candidate && i.gate_effect === "commercial_mitigation"
              ? "accept_lawful_residual_risk"
              : "",
        },
        {
          key: "rationale",
          label: "决策依据",
          type: "textarea",
          value: candidate,
          required: true,
        },
      ],
      save: async (v) => {
        await api("issues/" + i.id + "/decisions", "POST", v)
        refresh()
      },
    })
  }
  function task(i: Row) {
    edit({
      title: "新建整改待办",
      fields: [
        { key: "description", label: "整改事项", required: true },
        {
          key: "owner_role",
          label: "负责角色",
          options: roles,
          value: i.owner_role,
          required: true,
        },
        { key: "due_date", label: "截止日期", type: "date" },
      ],
      save: async (v) => {
        await api("issues/" + i.id + "/actions", "POST", {
          ...v,
          due_date: v.due_date || null,
        })
        refresh()
      },
    })
  }
  const names = Object.fromEntries(items(records.entities))
  const format = (v: unknown): string =>
    Array.isArray(v)
      ? v.length
        ? v.map(format).join(" · ")
        : "（无）"
      : v == null || v === ""
        ? "（无）"
        : words[String(v)] || names[String(v)] || String(v)
  const draft = record?.status === "draft"
  const frozen = record?.status === "finalized" ? record.frozen_entities : undefined
  function entityName(entityId: string) {
    const current = names[entityId]
    const archived = frozen?.[entityId]
    if (!archived) return current || "待核"
    return (
      <>
        {archived}
        {current && current !== archived && <small style={{ display: "inline" }}>（现名：{current}）</small>}
      </>
    )
  }
  return (
    <>
      <div className="gov-heading">
        <h2>评估记录</h2>
        <Button
          variant="outline"
          onClick={() =>
            confirm(
              "校验并热备份",
              async () => {
                const r = await api<{ filename: string }>("backups", "POST")
                report("备份已校验 · " + r.filename)
              },
              "立即对当前本地数据库执行完整性校验并生成热备份文件，不会中断当前业务或改动已有数据。",
            )
          }
        >
          数据库热备份
        </Button>
      </div>
      {notice && (
        <p role="status" className="gov-notice">
          {notice}
        </p>
      )}
      {!list.length ? (
        <p className="empty gov-empty-box">
          暂无评估记录。可在工作台完成研判后转入正式评估草稿。
        </p>
      ) : (
        <label className="gov-select">
          <span className="gov-select-label">评估版本</span>
          <select
            aria-label="评估记录"
            value={id}
            onChange={(e) => onSelect(e.target.value)}
          >
            {list.map((r) => (
              <option key={r.id} value={r.id}>
                {r.assessment_date} · {r.prev_assessment_id ? "修订版" : "初版"} ·{" "}
                {r.title || r.id.slice(0, 8)} · {assessmentLabel(r)}
              </option>
            ))}
          </select>
        </label>
      )}
      {record && record.id === id && (
        <>
          <div className="verdict-line">
            <strong>{record.effective_verdict.label}</strong>
            <span>{assessmentLabel(record)}</span>
            {!draft && !record.verified && <strong role="alert">快照校验失败</strong>}
          </div>
          {!!record.effective_verdict.prerequisites.length && (
            <p className="subtle">前置条件 · {record.effective_verdict.prerequisites.join("、")}</p>
          )}
          {Number(record.profile_updated_since_finalized) === 1 && (
            <div className="assessment-stale-banner" role="alert">
              定稿后机构档案已变更，请复核对本业务的影响。
            </div>
          )}
          <div className="assessment-meta-strip">
            <span className="assessment-snapshot-ref">
              评估依据 · {record.profile_snapshot_label || "未关联机构快照"}
              {!draft && record.verified && " · 定稿快照校验通过"}
            </span>
            {Number(record.contains_policy_waiver) === 1 && (
              <span className="assessment-waiver-pill">
                含内部口径豁免测算 · 须按「批准内部制度例外」或「暂缓或拒绝承做」录入审批结论
              </span>
            )}
          </div>
          <div className="gov-heading">
            <h2>风险议题</h2>
            <div className="gov-actions">
              {draft ? (
                <>
                  <Button variant="outline" onClick={() => documents("draft")}>
                    编辑索证清单
                  </Button>
                  <Button
                    onClick={() =>
                      confirm(
                        "确认定稿并锁定",
                        async () => {
                          await api(path + "/finalize", "POST")
                          refresh()
                        },
                        "定稿后将锁定当前评估并生成快照。后续调整须派生修订版，未录入的决策将保留为空。",
                      )
                    }
                  >
                    定稿
                  </Button>
                </>
              ) : (
                <>
                  <Button
                    onClick={() =>
                      confirm(
                        "派生修订版",
                        async () => {
                          const r = await api<{ id: string }>(
                            path + "/revise",
                            "POST",
                          )
                          onSelect(r.id)
                          refresh()
                        },
                        "基于当前已定稿版本创建新的草稿修订版，原定稿快照将完整保留并支持版本对比。",
                      )
                    }
                  >
                    派生修订版
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => documents("internal_memo")}
                  >
                    内部备忘录
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => documents("merchant_brief")}
                  >
                    对客简报
                  </Button>
                </>
              )}
              {record.prev_assessment_id && (
                <Button
                  variant="outline"
                  onClick={() =>
                    void api<{ changes: Difference[] }>(path + "/diff")
                      .then((r) => compare(r.changes))
                      .catch((e) => report(errText(e)))
                  }
                >
                  对比上一版
                </Button>
              )}
            </div>
          </div>
          <section className="gov-table">
            <table>
              <thead>
                <tr>
                  {["风险议题", frozen ? "责任与主体" : "责任与主体（现名）", "门控与决策", "操作"].map((n) => (
                    <th key={n}>{n}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {record.issues.map((i) => (
                  <tr key={i.id}>
                    <td>
                      {i.summary || i.issue_category}
                      <small>{words[i.risk_domain]}</small>
                    </td>
                    <td>
                      {entityName(i.entity_id)}
                      <small>
                        {words[i.liability_bearer]} · {words[i.owner_role]}
                      </small>
                    </td>
                    <td>
                      <span
                        className={"gate-badge " + i.gate_effect}
                        title={gateTitles[i.gate_effect]}
                      >
                        {words[i.gate_effect]}
                      </span>
                      {record.decisions
                        .filter((d) => d.issue_id === i.id)
                        .map((d) => (
                          <small key={d.id}>
                            {words[d.decision_kind]} · {d.rationale}{" "}
                            {draft && (
                              <button
                                onClick={() =>
                                  confirm(
                                    "撤回草稿决策",
                                    async () => {
                                      await api("decisions/" + d.id, "DELETE")
                                      refresh()
                                    },
                                    "将移除该条草稿阶段决策，撤回后可重新录入。",
                                  )
                                }
                              >
                                撤回
                              </button>
                            )}
                          </small>
                        ))}
                      {draft &&
                        record.candidate_decisions[i.id] &&
                        !record.decisions.some((d) => d.issue_id === i.id) && (
                          <small>
                            快问预填 · {record.candidate_decisions[i.id]}
                          </small>
                        )}
                    </td>
                    <td>
                      <div className="gov-actions">
                        {draft && (
                          <>
                            <button onClick={() => decide(i)}>录入决策</button>
                            <button
                              onClick={() =>
                                edit({
                                  title: "编辑议题",
                                  fields: [
                                    {
                                      key: "summary",
                                      label: "议题摘要",
                                      value: i.summary,
                                      required: true,
                                    },
                                    {
                                      key: "gate_effect",
                                      label: "门控",
                                      value: i.gate_effect,
                                      options: gates,
                                      required: true,
                                    },
                                    {
                                      key: "entity_id",
                                      label: "承受主体",
                                      options: items(records.entities),
                                      value: i.entity_id,
                                      required: true,
                                    },
                                  ],
                                  save: async (v) => {
                                    await api("issues/" + i.id, "PATCH", v)
                                    refresh()
                                  },
                                })
                              }
                            >
                              编辑议题
                            </button>
                          </>
                        )}
                        <button onClick={() => task(i)}>建待办</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <h2>整改待办</h2>
          {!record.actions.length ? (
            <p className="empty">暂无整改待办</p>
          ) : (
            <div className="gov-table">
              <table>
                <thead>
                  <tr>
                    {["事项", "负责角色", "截止日", "状态", "处理"].map((n) => (
                      <th key={n}>{n}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {record.actions.map((a) => (
                    <tr key={a.id}>
                      <td>{a.description}</td>
                      <td>{words[a.owner_role] || a.owner_role || a.owner}</td>
                      <td>{a.due_date || "—"}</td>
                      <td>
                        {a.status === "cancelled" ? "已取消" : words[a.status]}
                      </td>
                      <td>
                        {["closed", "cancelled"].includes(a.status) ? (
                          a.resolution_note
                        ) : (
                          <div className="gov-actions">
                            {(a.status === "open"
                              ? ["in_progress", "closed", "cancelled"]
                              : ["closed", "cancelled"]
                            ).map((s) => (
                              <button key={s} onClick={() => edit(transitionEditor(a.id, s, records, refresh))}>
                                {s === "cancelled" ? "取消待办" : words[s]}
                              </button>
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
      {diff && (
        <Modal title="与上一版对比" close={() => compare(null)}>
          <div className="gov-diff">
            {!diff.length
              ? "两版内容一致"
              : diff.map((d) => (
                  <section key={d.key}>
                    <h3>
                      {d.key === "merchant_doc_requests"
                        ? "索证清单"
                        : (d.after as Row)?.summary ||
                          (d.before as Row)?.summary ||
                          "议题"}
                    </h3>
                    {Array.isArray(d.after) || Array.isArray(d.before) ? (
                      <p>
                        {format(d.before)} → {format(d.after)}
                      </p>
                    ) : (
                      Object.keys({ ...d.before, ...d.after })
                        .filter(
                          (k) =>
                            JSON.stringify((d.before as Row)?.[k]) !==
                            JSON.stringify((d.after as Row)?.[k]),
                        )
                        .map((k) => (
                          <p key={k}>
                            {fieldNames[k] || k} ·{" "}
                            {format((d.before as Row)?.[k])} →{" "}
                            {format((d.after as Row)?.[k])}
                          </p>
                        ))
                    )}
                  </section>
                ))}
          </div>
        </Modal>
      )}
    </>
  )
}
