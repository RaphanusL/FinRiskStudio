import { Activity, AlertTriangle, Check, Copy } from "lucide-react"
import { SafeMarkdown } from "./SafeMarkdown"
import { parseJsonArray, verificationLabels, words, type Turn, type Cards, type AppliedPolicy } from "./studio-api"

export function TurnAnswer({ t, canReassess, send, inspect, copiedKey, copyContent }: {
  t: Turn
  canReassess: boolean
  send: (override: { text: string; waivedPolicyIds: string[] }) => Promise<void>
  inspect: (turnId: string) => void
  copiedKey: string
  copyContent: (key: string, text: string) => Promise<void>
}) {
  const c: Cards | null = t.review_json
    ? JSON.parse(t.review_json)
    : null
  const turnIsSandbox =
    (t.turn_mode || c?.turn_mode) === "design_sandbox"
  const stage1Text = (c?.stage1_summary || "").trim()
  const finalText = (c?.final_answer || "").trim()
  const hasSeparateStages =
    Boolean(stage1Text) &&
    Boolean(finalText) &&
    stage1Text !== finalText
  const isStage1 = t.state === "streaming"
  const isStage2Loading =
    t.state === "reviewing" && !finalText
  const stage1PreviewLine =
    c?.stage1_facts?.fund_chain ||
    stage1Text.split("\n")[0]?.replace(/[*#`-]/g, "").trim() ||
    "查看事实与路径拆解"
  const verdict = c?.effective_verdict
  const overridden = !!verdict?.overridden_from_prose
  const hypothesisPrereqs = verdict?.prerequisites ?? c?.hypothesis_prerequisites ??
    parseJsonArray<string>(t.hypothesis_prerequisites_json)
  const hasHypothesis = !overridden && (hypothesisPrereqs.length > 0 ||
    Number(t.has_hypothesis_conditions) === 1 || c?.has_hypothesis_conditions)
  const stateLabel = c?.verification_status ? verificationLabels[c.verification_status] : words[t.state]
  const appliedPolicies: AppliedPolicy[] =
    parseJsonArray<AppliedPolicy>(t.applied_policies_json)
      .length > 0
      ? parseJsonArray<AppliedPolicy>(t.applied_policies_json)
      : c?.applied_policies || []
  const existingWaived =
    parseJsonArray<string>(t.waived_policy_ids_json).length > 0
      ? parseJsonArray<string>(t.waived_policy_ids_json)
      : c?.waived_policy_ids || []
  return (
    <div id={"turn-" + t.id} className="turn">
      <div className="question">
        <span className="user-label">我</span>
        <p>{t.question}</p>
      </div>
      <div className="reply">
        <div className="reply-head">
          <div className="reply-id">
            <Activity size={14} />
            研判助手
            {turnIsSandbox && (
              <span className="turn-mode-pill">架构沙盒</span>
            )}
          </div>
          {t.answer.trim() && (
            <button
              type="button"
              className="copy-btn"
              onClick={() =>
                void copyContent("turn:" + t.id, t.answer)
              }
            >
              {copiedKey === "turn:" + t.id ? (
                <>
                  <Check size={12} />
                  已复制
                </>
              ) : (
                <>
                  <Copy size={12} />
                  复制答复
                </>
              )}
            </button>
          )}
        </div>
        {!turnIsSandbox && t.state === "complete" && verdict && (
          <div className="verdict-line">
            <strong>{verdict.label}</strong>
            <span>{stateLabel}</span>
          </div>
        )}
        {(isStage1 || t.state === "reviewing") && (
          <div
            className="stage-stepper"
            role="status"
            aria-live="polite"
          >
            <span
              className={
                "stage-step " +
                (isStage1 ? "active" : "done")
              }
            >
              {isStage1 ? "①" : "✓"} 拆解交易事实与资金路径
            </span>
            <span className="stage-sep" aria-hidden="true">
              →
            </span>
            <span
              className={
                "stage-step " +
                (t.state === "reviewing" ? "active" : "")
              }
            >
              ②{" "}
              {turnIsSandbox
                ? "多方案架构对比推演"
                : "独立法理与通道判断"}
            </span>
          </div>
        )}
        {isStage1 ? (
          <div className="stage1-card streaming">
            <div className="stage1-card-label">
              阶段一 · 事实与路径拆解
            </div>
            <SafeMarkdown
              text={t.answer}
              className="prose-answer stage1-prose"
            />
            <span className="stream-caret" aria-hidden="true" />
          </div>
        ) : isStage2Loading ? (
          <>
            <div className="stage1-card">
              <div className="stage1-card-label">
                已拆解交易事实与资金路径
              </div>
              <SafeMarkdown
                text={stage1Text || t.answer}
                className="prose-answer stage1-prose"
              />
            </div>
            <div
              className="stage2-skeleton"
              aria-busy="true"
              aria-label="正在生成独立判断结论"
            >
              <p className="skeleton-status" role="status">
                {turnIsSandbox
                  ? "正在基于现有牌照基线推演异构合规架构与对比表…"
                  : "正在交叉核验适用法域规则、银行通道准入与资金风险…"}
              </p>
              <div className="skeleton-lines" aria-hidden="true">
                <span className="sk-bar w-88" />
                <span className="sk-bar w-100" />
                <span className="sk-bar w-72" />
              </div>
            </div>
          </>
        ) : (
          <>
            {hasSeparateStages && (
              <details className="stage1-fold">
                <summary>
                  <span className="stage1-fold-tag">
                    事实拆解
                  </span>
                  <span className="stage1-fold-preview">
                    {stage1PreviewLine}
                  </span>
                </summary>
                <div className="stage1-fold-body">
                  <SafeMarkdown
                    text={stage1Text}
                    className="prose-answer stage1-prose"
                  />
                </div>
              </details>
            )}
            {hasHypothesis && (
              <div
                className="hypothesis-banner"
                role="status"
                aria-label="含假设条件提示"
              >
                <div className="hypothesis-banner-head">
                  <AlertTriangle size={14} />
                  <strong>
                    含未落实前提
                  </strong>
                </div>
                {hypothesisPrereqs.length > 0 && (
                  <div className="hypothesis-prereqs">
                    <span>需先行落实的前提条件</span>
                    <ul>
                      {hypothesisPrereqs.map((item, idx) => (
                        <li key={idx}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
            {appliedPolicies.length > 0 && (
              <div
                className="applied-policies-strip"
                aria-label="本轮已适用内部口径"
              >
                {appliedPolicies.map((pol) => (
                  <div key={pol.id} className="applied-policy-item">
                    <span>已适用内部口径：{pol.title}</span>
                    <button
                      type="button"
                      className="waive-policy-btn"
                      disabled={!canReassess}
                      onClick={() =>
                        void send({
                          text: t.question,
                          waivedPolicyIds: Array.from(
                            new Set([...existingWaived, pol.id]),
                          ),
                        })
                      }
                    >
                      本轮不适用
                    </button>
                  </div>
                ))}
              </div>
            )}
            {overridden ? (
              <div className="verdict-body">
                {existingWaived.length > 0 && <p>本轮含内部口径豁免测算，须另行审批。</p>}
                <p>{verdict.override_reason}</p>
                {verdict.prerequisites.length > 0 && <ul>
                  {verdict.prerequisites.map((p, i) => <li key={i}>{p}</li>)}
                </ul>}
                {c?.original_answer && <details>
                  <summary>查看模型初答原文（已因前提未落实降级）</summary>
                  <SafeMarkdown text={c.original_answer} className="prose-answer" />
                </details>}
              </div>
            ) : (
              <SafeMarkdown text={t.answer} className="prose-answer" autoStructure={!turnIsSandbox} />
            )}
          </>
        )}
        <button
          className="review-note"
          onClick={() => inspect(t.id)}
        >
          {t.state !== "complete"
            ? words[t.state]
            : turnIsSandbox
              ? t.selected_option_id
                ? `已选定 ${t.selected_option_id}`
                : "方案比选完成"
              : verdict ? "查看风险议题" : stateLabel}
        </button>
        {c?.review_notes?.map((n) => (
          <p className="correction" key={n}>
            {n}
          </p>
        ))}
      </div>
    </div>
  )
}
