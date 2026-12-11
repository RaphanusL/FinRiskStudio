import { useState } from "react"
import { AlertTriangle, CalendarClock, ShieldAlert } from "lucide-react"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import {
  api,
  errText,
  formatMaybeUnknown,
  type ProfileDiffPreview,
  type ProfileDraftPayload,
} from "./studio-api"

const CHANGE_TYPE_LABELS: Record<string, string> = {
  added: "新增",
  updated: "变更",
  deactivated: "停用",
  reactivated: "恢复启用",
}

export function ProfileDiffModal({
  wid,
  draft,
  preview,
  defaultBasis = "",
  sourceProposalId,
  onCommitted,
  close,
}: {
  wid: string
  draft: ProfileDraftPayload
  preview: ProfileDiffPreview
  defaultBasis?: string
  sourceProposalId?: string | null
  onCommitted: (result: { display_label: string; snapshot_id: string }) => Promise<void>
  close: () => void
}) {
  const [basis, setBasis] = useState(defaultBasis)
  const affectedCountY = preview.impact_summary.affected_assessments.length
  const affectedCountX = preview.impact_summary.affected_corridors.length
  const [createReviewActions, setCreateReviewActions] = useState(
    affectedCountY > 0,
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    const cleaned = basis.trim()
    if (!cleaned) {
      setError("请填写变更依据")
      return
    }
    setBusy(true)
    setError("")
    try {
      const res = await api<{ display_label: string; snapshot_id: string }>(
        `workspaces/${wid}/profile-snapshot/commit`,
        "POST",
        {
          ...draft,
          change_basis: cleaned,
          create_review_actions: affectedCountY > 0 && createReviewActions,
          ...(sourceProposalId ? { source_proposal_id: sourceProposalId } : {}),
        },
      )
      await onCommitted(res)
      close()
    } catch (err) {
      setError(errText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      title="资质与通道变更复核"
      close={() => {
        if (!busy) close()
      }}
    >
      <form className="studio-form diff-modal-form" onSubmit={submit}>
        <section className="diff-section" aria-label="变更内容对比">
          <h3>变更内容对比</h3>
          {preview.diffs.length === 0 ? (
            <p className="subtle">未检测到字段级实质变更，提交后将生成新的核对生效快照。</p>
          ) : (
            <div className="diff-table-wrap" tabIndex={0} role="region" aria-label="变更内容对比表">
              <table className="diff-table">
                <thead>
                  <tr>
                    <th>对象</th>
                    <th>变更项</th>
                    <th>修改前</th>
                    <th>修改后</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.diffs.map((d, idx) => (
                    <tr key={`${d.object_type}-${d.object_id || idx}-${d.field}-${idx}`}>
                      <td>
                        <span className={"diff-tag " + d.change_type}>
                          {CHANGE_TYPE_LABELS[d.change_type] || d.change_type}
                        </span>{" "}
                        {d.object_name}
                      </td>
                      <td>{d.field_label || d.field}</td>
                      <td className="diff-before">
                        {d.change_type === "added" ? "—" : formatMaybeUnknown(d.before)}
                      </td>
                      <td className="diff-after">
                        {formatMaybeUnknown(d.after)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {(preview.shared_dependency_warnings.length > 0 ||
          preview.expiry_reminders.length > 0) && (
          <section className="diff-alerts">
            {preview.shared_dependency_warnings.map((w, i) => (
              <div key={"dep-" + i} className="profile-alert-row warn">
                <AlertTriangle size={14} />
                <div>
                  <strong>共用底层清算行或合作机构</strong>
                  <span>{w.message}</span>
                </div>
              </div>
            ))}
            {preview.expiry_reminders.map((r, i) => (
              <div key={"exp-" + i} className="profile-alert-row info">
                <CalendarClock size={14} />
                <div>
                  <strong>证照续期与协议年审提醒</strong>
                  <span>{r.message}</span>
                </div>
              </div>
            ))}
          </section>
        )}

        <section className="diff-section" aria-label="关联业务与历史评估">
          <h3>关联业务与历史评估</h3>
          <div
            className={
              "impact-summary-box" +
              (affectedCountX > 0 || affectedCountY > 0 ? " has-impact" : "")
            }
          >
            <ShieldAlert size={15} />
            <strong>
              本次变更涉及 {affectedCountX} 条存量业务路径、{affectedCountY} 份已定稿评估
            </strong>
          </div>
          {affectedCountX > 0 && (
            <ul className="impact-detail-list">
              {preview.impact_summary.affected_corridors.map((c) => (
                <li key={c.id}>
                  <strong>存量业务路径：{c.name}</strong>
                  <span>{c.reason}</span>
                </li>
              ))}
            </ul>
          )}
          {affectedCountY > 0 && (
            <>
              <ul className="impact-detail-list">
                {preview.impact_summary.affected_assessments.map((a) => (
                  <li key={a.id}>
                    <strong>
                      已定稿评估（{a.assessment_date}）：{a.title || a.id.slice(0, 8)}
                    </strong>
                    <span>{a.reason}</span>
                  </li>
                ))}
              </ul>
              <label className="inline-checkbox-row">
                <input
                  type="checkbox"
                  checked={createReviewActions}
                  onChange={(e) => setCreateReviewActions(e.target.checked)}
                />
                <span>同步为受影响评估生成复核待办</span>
              </label>
            </>
          )}
        </section>

        <label className="basis-field">
          <span>
            变更依据 <em aria-hidden="true">*</em>
          </span>
          <textarea
            name="change_basis"
            rows={3}
            required
            placeholder="例如：依据合作银行最新开户协议确认抵销权放弃条款，或依据监管批复更新证照续期日"
            value={basis}
            onChange={(e) => {
              setBasis(e.target.value)
              if (error) setError("")
            }}
          />
        </label>

        {error && (
          <p role="alert" className="gov-alert">
            {error}
          </p>
        )}

        <div className="form-actions">
          <Button type="button" variant="outline" disabled={busy} onClick={close}>
            取消
          </Button>
          <Button type="submit" disabled={busy}>
            {busy ? "正在生成生效快照…" : "确认生效并生成快照"}
          </Button>
        </div>
      </form>
    </Modal>
  )
}
