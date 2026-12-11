import { useEffect, useMemo, useRef, useState } from "react"
import {
  AlertTriangle,
  Building2,
  CalendarClock,
  Check,
  ChevronLeft,
  ChevronRight,
  Landmark,
  Plus,
  ShieldCheck,
  Sparkles,
} from "lucide-react"
import { Button } from "./components/ui/button"
import {
  AccountFieldsCard,
  EntityFieldsCard,
  LicenseFieldsCard,
  type EntityChoiceItem,
} from "./ProfileFormCards"
import {
  defaultLicenseForEntity,
  MOTHER_LICENSE_BY_CODE,
  normalizeControlRelation,
} from "./regulatory-presets"
import {
  api,
  errText,
  formatMaybeUnknown,
  jurisdictions,
  words,
  type OnboardingPreset,
  type ProfileAccountDraft,
  type ProfileDiffPreview,
  type ProfileDraftPayload,
  type ProfileEntityDraft,
  type ProfileLicenseDraft,
  type Status,
  type Workspace,
} from "./studio-api"

const STEPS = [
  "1. 集团主体与职责",
  "2. 持牌资质与跨境增项",
  "3. 合作账户与清算通道",
  "4. 核对并启用",
] as const

function makeRef(prefix: string): string {
  return `@${prefix}_${Math.random().toString(36).slice(2, 8)}`
}

function emptyEntity(index: number): ProfileEntityDraft {
  return {
    ref: makeRef("ent"),
    name: index === 0 ? "香港持牌子公司" : "",
    entity_kind: "licensed_psp",
    jurisdiction: index === 0 ? "HK" : "CN",
    entity_role: index === 0 ? "licensed_operating" : "group_tech_ops",
    parent_entity_id: null,
    control_relation: "independent",
    ownership_origin: "unknown",
    extraterritorial_flags: [],
    ops_substance_status: index === 0 ? "unknown" : "cross_border_outsourced",
    outsourcing_sla_status: "unknown",
    pcg_status: "unknown",
    is_active: true,
  }
}

function emptyAccount(entityRef: string): ProfileAccountDraft {
  return {
    ref: makeRef("acc"),
    name: "",
    account_kind: "va_segregated",
    legal_holder_entity_id: entityRef || null,
    instruction_controller_entity_id: entityRef || null,
    legal_ownership_status: "unknown",
    setoff_waived_status: "unknown",
    channel_status: "primary_active",
    correspondent_bank: "unknown",
    clearing_network: null,
    local_licensed_partner: null,
    negative_redlines: [],
    review_due_date: null,
    is_active: true,
  }
}

function entityKey(e: ProfileEntityDraft, idx: number): string {
  return e.id || e.ref || `@ent_${idx}`
}

export function OnboardingWizard({
  workspace,
  modelStatus,
  onOpenModelDialog,
  onCompleted,
}: {
  workspace: Workspace
  modelStatus: Status | null
  onOpenModelDialog: () => void
  onCompleted: (result: {
    display_label: string
    snapshot_id: string
  }) => Promise<void>
}) {
  const [step, setStep] = useState(0)
  const [presets, setPresets] = useState<OnboardingPreset[]>([])
  const [rawText, setRawText] = useState("")
  const [parseBusy, setParseBusy] = useState(false)
  const [parseNotice, setParseNotice] = useState("")
  const [error, setError] = useState("")

  const [entities, setEntities] = useState<ProfileEntityDraft[]>(() => [
    emptyEntity(0),
  ])
  const [licenses, setLicenses] = useState<ProfileLicenseDraft[]>(() => [
    defaultLicenseForEntity(emptyEntity(0), "@ent_init"),
  ])
  const [accounts, setAccounts] = useState<ProfileAccountDraft[]>([])
  const [unlicensedElsewhere, setUnlicensedElsewhere] = useState(true)
  const [forceShowGroup, setForceShowGroup] = useState(false)

  const [preview, setPreview] = useState<ProfileDiffPreview | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [changeBasis, setChangeBasis] = useState("机构档案初始配置核对启用")
  const [confirmedCheck, setConfirmedCheck] = useState(false)
  const [commitBusy, setCommitBusy] = useState(false)

  const stepHeadingRef = useRef<HTMLHeadingElement>(null)

  // Keep initial default license bound to first entity ref on first mount
  useEffect(() => {
    setLicenses((prev) => {
      if (prev.length === 1 && prev[0].entity_id === "@ent_init" && entities[0]) {
        return [{ ...prev[0], entity_id: entityKey(entities[0], 0) }]
      }
      return prev
    })
  }, [entities])

  useEffect(() => {
    let alive = true
    api<{ presets: OnboardingPreset[] }>("onboarding/presets")
      .then((res) => {
        if (alive) setPresets(res.presets || [])
      })
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [workspace.id])

  useEffect(() => {
    stepHeadingRef.current?.focus()
  }, [step])

  const showGroupFields =
    forceShowGroup ||
    entities.length >= 2 ||
    entities.some(
      (e) =>
        e.entity_role !== "licensed_operating" ||
        (e.ownership_origin && e.ownership_origin !== "unknown") ||
        e.extraterritorial_flags.length > 0,
    )

  function applyDraftToForm(draft: ProfileDraftPayload, label: string) {
    const nextEntities = (draft.entities || []).map((e, i) => {
      const hasParent = Boolean(e.parent_entity_id)
      return {
        ...e,
        ref: e.ref || e.id || makeRef(`ent${i}`),
        control_relation: normalizeControlRelation(
          hasParent,
          e.entity_role,
          e.control_relation,
        ),
        extraterritorial_flags: Array.isArray(e.extraterritorial_flags)
          ? e.extraterritorial_flags
          : [],
        is_active: e.is_active !== false,
      }
    })
    setEntities(nextEntities.length ? nextEntities : [emptyEntity(0)])
    setLicenses(
      (draft.licenses || []).map((l, i) => ({
        ...l,
        ref: l.ref || l.id || makeRef(`lic${i}`),
        is_active: l.is_active !== false,
      })),
    )
    setAccounts(
      (draft.accounts || []).map((a, i) => ({
        ...a,
        ref: a.ref || a.id || makeRef(`acc${i}`),
        negative_redlines: Array.isArray(a.negative_redlines)
          ? a.negative_redlines
          : [],
        is_active: a.is_active !== false,
      })),
    )
    setUnlicensedElsewhere(draft.unlicensed_elsewhere_declared !== false)
    setParseNotice(`已填充草稿：${label}（仅填入表单，核对确认后才会生效）`)
    setError("")
    setPreview(null)
  }

  async function handleParseDraft() {
    if (!rawText.trim()) return
    setParseBusy(true)
    setError("")
    setParseNotice("")
    try {
      const res = await api<{ draft: ProfileDraftPayload; source: string }>(
        `workspaces/${workspace.id}/onboarding/parse-draft`,
        "POST",
        {
          text: rawText.trim(),
          provenance: "manually_redacted",
          use_model: Boolean(modelStatus?.configured),
        },
      )
      applyDraftToForm(
        res.draft,
        res.source === "model" ? "模型辅助提取草稿" : "规则辅助解析草稿",
      )
    } catch (e) {
      setError(errText(e))
    } finally {
      setParseBusy(false)
    }
  }

  function buildPayload(): ProfileDraftPayload {
    const validEntities = entities
      .filter((e) => e.name.trim())
      .map((e, idx) => {
        const parentId = showGroupFields ? e.parent_entity_id || null : null
        return {
          ...e,
          ref: entityKey(e, idx),
          name: e.name.trim(),
          entity_kind:
            e.entity_role === "licensed_operating"
              ? "licensed_psp"
              : e.entity_role === "external_affiliate_ref"
                ? "partner_institution"
                : e.entity_role === "holding_company"
                  ? "holding_entity"
                  : "operating_entity",
          jurisdiction: e.jurisdiction?.trim() || null,
          parent_entity_id: parentId,
          control_relation: showGroupFields
            ? normalizeControlRelation(
                Boolean(parentId),
                e.entity_role,
                e.control_relation,
              )
            : "independent",
          ownership_origin: e.ownership_origin?.trim() || "unknown",
          extraterritorial_flags: e.extraterritorial_flags || [],
          ops_substance_status: e.ops_substance_status || "unknown",
          outsourcing_sla_status: e.outsourcing_sla_status || "unknown",
          pcg_status: e.pcg_status || "unknown",
        }
      })
    const validEntityKeys = new Set(validEntities.map((e) => e.ref!))
    const fallbackEnt =
      validEntities.find((e) => e.entity_role === "licensed_operating")?.ref ||
      validEntities[0]?.ref ||
      ""

    const validLicenses = licenses
      .filter((l) => l.license_kind.trim() && (l.entity_id || fallbackEnt))
      .map((l) => ({
        ...l,
        entity_id: validEntityKeys.has(l.entity_id) ? l.entity_id : fallbackEnt,
        license_kind: l.license_kind.trim(),
        scope_desc: l.scope_desc?.trim() || null,
        valid_from: l.valid_from || null,
        valid_to: l.valid_to || null,
        renewal_due_date: l.renewal_due_date || null,
        volume_cap_note: l.volume_cap_note?.trim() || null,
      }))

    const validAccounts = accounts
      .filter((a) => a.name.trim())
      .map((a) => {
        const holder =
          a.legal_holder_entity_id && validEntityKeys.has(a.legal_holder_entity_id)
            ? a.legal_holder_entity_id
            : a.legal_holder_entity_id === null
              ? null
              : fallbackEnt || null
        const controller =
          a.instruction_controller_entity_id &&
          validEntityKeys.has(a.instruction_controller_entity_id)
            ? a.instruction_controller_entity_id
            : a.instruction_controller_entity_id === null
              ? null
              : holder
        return {
          ...a,
          name: a.name.trim(),
          legal_holder_entity_id: holder,
          instruction_controller_entity_id: controller,
          correspondent_bank: a.correspondent_bank?.trim() || "unknown",
          clearing_network: a.clearing_network?.trim() || null,
          local_licensed_partner: a.local_licensed_partner?.trim() || null,
          review_due_date: a.review_due_date || null,
        }
      })

    return {
      mode: "full",
      unlicensed_elsewhere_declared: unlicensedElsewhere,
      entities: validEntities,
      licenses: validLicenses,
      accounts: validAccounts,
    }
  }

  async function goToStep(next: number) {
    setError("")
    if (next > 0 && !entities.some((e) => e.name.trim())) {
      setError("请至少填写一家机构主体简称")
      return
    }
    setStep(next)
    if (next === 3) {
      setPreviewBusy(true)
      try {
        const payload = buildPayload()
        const res = await api<ProfileDiffPreview>(
          `workspaces/${workspace.id}/profile-snapshot/preview-diff`,
          "POST",
          payload,
        )
        setPreview(res)
      } catch (e) {
        setError(errText(e))
      } finally {
        setPreviewBusy(false)
      }
    }
  }

  async function handleCommit() {
    if (!confirmedCheck) {
      setError("请先勾选确认已完成配置核对")
      return
    }
    if (!changeBasis.trim()) {
      setError("变更依据不能为空")
      return
    }
    setCommitBusy(true)
    setError("")
    try {
      const payload = buildPayload()
      const res = await api<{ display_label: string; snapshot_id: string }>(
        `workspaces/${workspace.id}/profile-snapshot/commit`,
        "POST",
        {
          ...payload,
          change_basis: changeBasis.trim(),
          create_review_actions: false,
        },
      )
      await onCompleted(res)
    } catch (e) {
      setError(errText(e))
    } finally {
      setCommitBusy(false)
    }
  }

  function updateEntity(idx: number, patch: Partial<ProfileEntityDraft>) {
    setEntities((prev) =>
      prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    )
  }

  function removeEntity(idx: number) {
    if (entities.length <= 1) return
    const removedKey = entityKey(entities[idx], idx)
    setEntities((prev) =>
      prev
        .filter((_, i) => i !== idx)
        .map((e) =>
          e.parent_entity_id === removedKey
            ? {
                ...e,
                parent_entity_id: null,
                control_relation: normalizeControlRelation(
                  false,
                  e.entity_role,
                  e.control_relation,
                ),
              }
            : e,
        ),
    )
    setLicenses((prev) => prev.filter((l) => l.entity_id !== removedKey))
    setAccounts((prev) =>
      prev.map((a) => ({
        ...a,
        legal_holder_entity_id:
          a.legal_holder_entity_id === removedKey
            ? null
            : a.legal_holder_entity_id,
        instruction_controller_entity_id:
          a.instruction_controller_entity_id === removedKey
            ? null
            : a.instruction_controller_entity_id,
      })),
    )
  }

  function updateLicense(idx: number, patch: Partial<ProfileLicenseDraft>) {
    setLicenses((prev) =>
      prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    )
  }

  function updateAccount(idx: number, patch: Partial<ProfileAccountDraft>) {
    setAccounts((prev) =>
      prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    )
  }

  const entityChoices: EntityChoiceItem[] = useMemo(
    () =>
      entities
        .map((e, idx) => ({
          key: entityKey(e, idx),
          name: e.name.trim(),
          role: e.entity_role,
          jurisdiction: e.jurisdiction,
        }))
        .filter((e) => Boolean(e.name)),
    [entities],
  )

  const fullEntityMap = useMemo(() => {
    const map = new Map<string, ProfileEntityDraft>()
    entities.forEach((e, idx) => {
      map.set(entityKey(e, idx), e)
    })
    return map
  }, [entities])

  const entityNameByKey = new Map(entityChoices.map((e) => [e.key, e.name]))

  return (
    <div className="document wizard-page">
      <header className="wizard-head">
        <div>
          <span className="wizard-kicker">当前档案 · {workspace.name}</span>
          <h1>机构档案初始配置</h1>
          <p className="archive-subtitle">
            按支付机构「法人角色隔离 → 属地金融母牌照（含内嵌跨境增项）→ 合作银行通道准入」三层固化配置；未明确项保持「待核实」。
          </p>
        </div>
        {modelStatus && !modelStatus.configured && (
          <div className="wizard-model-tip" role="status">
            <span>尚未配置模型连接，可先用预设草稿完成档案配置</span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={onOpenModelDialog}
            >
              配置模型连接
            </Button>
          </div>
        )}
      </header>

      <details className="wizard-draft-fold">
        <summary>
          <Sparkles size={14} />
          <span>粘贴机构与通道概况，生成配置草稿</span>
          <small>
            支持自由粘贴脱敏概况或一键套用中性预设草稿（仅填充表单，不自动写库）
          </small>
        </summary>
        <div className="wizard-draft-body">
          <div className="wizard-preset-row" aria-label="中性预设草稿">
            {presets.map((preset) => (
              <button
                key={preset.preset_id}
                type="button"
                className="wizard-preset-btn"
                title={preset.description}
                onClick={() => applyDraftToForm(preset.draft, preset.title)}
              >
                <strong>{preset.title}</strong>
                <span>{preset.description}</span>
              </button>
            ))}
          </div>
          <div className="wizard-paste-row">
            <textarea
              rows={3}
              aria-label="粘贴机构与通道概况"
              placeholder="例如：我方在香港设有持牌子公司并持有香港 MSO 牌照，在合作银行 A 开立港币/美元隔离专户，底层清算行待核实；境内由技术支持主体提供研发与运营支持。"
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
            />
            <Button
              type="button"
              size="sm"
              disabled={parseBusy || !rawText.trim()}
              onClick={() => void handleParseDraft()}
            >
              {parseBusy ? "生成中…" : "生成草稿"}
            </Button>
          </div>
          {parseNotice && (
            <p role="status" className="quick-profile-notice">
              <Check size={13} />
              {parseNotice}
            </p>
          )}
        </div>
      </details>

      <nav className="wizard-stepper" aria-label="机构档案初始配置步骤">
        <ol>
          {STEPS.map((label, idx) => (
            <li
              key={label}
              className={
                idx === step ? "active" : idx < step ? "done" : "todo"
              }
              aria-current={idx === step ? "step" : undefined}
            >
              <button type="button" onClick={() => void goToStep(idx)}>
                {label}
              </button>
            </li>
          ))}
        </ol>
      </nav>

      {error && (
        <p role="alert" className="gov-alert">
          {error}
        </p>
      )}

      {step === 0 && (
        <section className="wizard-step-panel" aria-label="1. 集团主体与职责">
          <div className="wizard-sec-head">
            <div>
              <h2 ref={stepHeadingRef} tabIndex={-1}>
                <Building2 size={16} />
                1. 集团主体与职责
              </h2>
              <p className="wizard-step-lead">
                按法人逐家录入并严格区分「持牌展业法人」与「集团技术/控股/外部关联方」；控制关系自动随所选上级主体联动防错。
              </p>
            </div>
            <div className="wizard-sec-actions">
              {!showGroupFields && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setForceShowGroup(true)}
                >
                  补充实控背景与域外管辖连接
                </Button>
              )}
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() =>
                  setEntities((prev) => [...prev, emptyEntity(prev.length)])
                }
              >
                <Plus size={14} />
                新增主体
              </Button>
            </div>
          </div>

          <div className="wizard-card-list">
            {entities.map((ent, idx) => {
              const myKey = entityKey(ent, idx)
              const otherEntities = entities
                .map((o, i) => ({
                  key: entityKey(o, i),
                  name: o.name.trim() || `主体 #${i + 1}`,
                }))
                .filter((o) => o.key !== myKey)
              return (
                <EntityFieldsCard
                  key={myKey}
                  entity={ent}
                  indexLabel={`主体 #${idx + 1}`}
                  otherEntities={otherEntities}
                  showGroupFields={showGroupFields}
                  canRemove={entities.length > 1}
                  onRemove={() => removeEntity(idx)}
                  onChange={(patch) => updateEntity(idx, patch)}
                />
              )
            })}
          </div>
        </section>
      )}

      {step === 1 && (
        <section
          className="wizard-step-panel"
          aria-label="2. 持牌与登记资质"
        >
          <div className="wizard-sec-head">
            <div>
              <h2 ref={stepHeadingRef} tabIndex={-1}>
                <ShieldCheck size={16} />
                2. 持牌与登记资质
              </h2>
              <p className="wizard-step-lead">
                仅登记支付机构金融母牌照（不含 1039/外综服等商户侧贸易备案）；境内《支付业务许可证》项下直接内嵌配置外汇名录与跨境人民币备案。
              </p>
            </div>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                const preferred =
                  entityChoices.find((e) => e.role === "licensed_operating") ||
                  entityChoices[0]
                const targetKey = preferred?.key || ""
                const targetEnt = fullEntityMap.get(targetKey)
                setLicenses((prev) => [
                  ...prev,
                  defaultLicenseForEntity(targetEnt, targetKey),
                ])
              }}
            >
              <Plus size={14} />
              添加金融母牌照
            </Button>
          </div>

          {licenses.length === 0 ? (
            <p className="empty gov-empty-box">
              暂未登记持牌资质；若我方暂无金融牌照，可直接点击下一步并保留下方未持牌边界声明。
            </p>
          ) : (
            <div className="wizard-card-list">
              {licenses.map((lic, idx) => (
                <LicenseFieldsCard
                  key={lic.ref || lic.id || idx}
                  license={lic}
                  indexLabel={`金融母牌照 #${idx + 1}`}
                  entityChoices={entityChoices}
                  fullEntities={fullEntityMap}
                  onRemove={() =>
                    setLicenses((prev) => prev.filter((_, i) => i !== idx))
                  }
                  onChange={(patch) => updateLicense(idx, patch)}
                />
              ))}
            </div>
          )}

          <label className="boundary-checkbox-box">
            <input
              type="checkbox"
              checked={unlicensedElsewhere}
              onChange={(e) => setUnlicensedElsewhere(e.target.checked)}
            />
            <div>
              <strong>未登记法域默认按未持牌处理</strong>
              <span>
                勾选后，研判过程中未在上表登记金融母牌照的法域一律按无当地支付牌照约束推演，严防自动外推未核实资质。
              </span>
            </div>
          </label>
        </section>
      )}

      {step === 2 && (
        <section
          className="wizard-step-panel"
          aria-label="3. 合作账户与清算通道"
        >
          <div className="wizard-sec-head">
            <div>
              <h2 ref={stepHeadingRef} tabIndex={-1}>
                <Landmark size={16} />
                3. 合作账户与清算通道
              </h2>
              <p className="wizard-step-lead">
                明确账户资金隔离性质、开户与指令控制主体、银行是否同意代收代付（POBO/ROBO）及清算网络。
              </p>
            </div>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() =>
                setAccounts((prev) => [
                  ...prev,
                  emptyAccount(
                    entityChoices.find((e) => e.role === "licensed_operating")
                      ?.key ||
                      entityChoices[0]?.key ||
                      "",
                  ),
                ])
              }
            >
              <Plus size={14} />
              添加账户或通道
            </Button>
          </div>

          {accounts.length === 0 ? (
            <p className="empty gov-empty-box">
              暂未添加合作账户与清算通道，点击右上角添加；也可先跳过并在后续「机构档案 → 修改配置」中补充。
            </p>
          ) : (
            <div className="wizard-card-list">
              {accounts.map((acc, idx) => (
                <AccountFieldsCard
                  key={acc.ref || acc.id || idx}
                  account={acc}
                  indexLabel={`合作账户 / 通道 #${idx + 1}`}
                  entityChoices={entityChoices}
                  fullEntities={fullEntityMap}
                  onRemove={() =>
                    setAccounts((prev) => prev.filter((_, i) => i !== idx))
                  }
                  onChange={(patch) => updateAccount(idx, patch)}
                />
              ))}
            </div>
          )}
        </section>
      )}

      {step === 3 && (
        <section className="wizard-step-panel" aria-label="机构配置核对清单">
          <div className="wizard-sec-head">
            <h2 ref={stepHeadingRef} tabIndex={-1}>
              机构配置核对清单
            </h2>
            <span className="wizard-boundary-pill">
              {unlicensedElsewhere
                ? "未登记法域默认按未持牌处理"
                : "未勾选未登记法域按未持牌声明"}
            </span>
          </div>

          {previewBusy ? (
            <p className="subtle">正在生成核对清单与底层依赖检查…</p>
          ) : (
            <>
              {preview &&
                (preview.shared_dependency_warnings.length > 0 ||
                  preview.expiry_reminders.length > 0) && (
                  <div className="diff-alerts">
                    {preview.shared_dependency_warnings.map((w, i) => (
                      <div key={"w-" + i} className="profile-alert-row warn">
                        <AlertTriangle size={14} />
                        <div>
                          <strong>共用底层清算行或合作机构</strong>
                          <span>{w.message}</span>
                        </div>
                      </div>
                    ))}
                    {preview.expiry_reminders.map((r, i) => (
                      <div key={"r-" + i} className="profile-alert-row info">
                        <CalendarClock size={14} />
                        <div>
                          <strong>证照续期与协议年审提醒</strong>
                          <span>{r.message}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

              <div className="checklist-grid">
                <div className="checklist-card">
                  <h3>
                    集团主体（{entities.filter((e) => e.name.trim()).length}）
                  </h3>
                  <ul>
                    {entities
                      .filter((e) => e.name.trim())
                      .map((e, i) => (
                        <li key={i}>
                          <strong>{e.name}</strong>
                          <span>
                            {jurisdictions[e.jurisdiction || ""] ||
                              e.jurisdiction ||
                              "待核实"}
                            {" · "}
                            {words[e.entity_role] || e.entity_role}
                            {showGroupFields && (
                              <>
                                {" · 控制："}
                                {words[e.control_relation] || e.control_relation}
                                {" · 担保："}
                                {formatMaybeUnknown(e.pcg_status)}
                              </>
                            )}
                          </span>
                        </li>
                      ))}
                  </ul>
                </div>

                <div className="checklist-card">
                  <h3>
                    金融母牌照与增项（
                    {licenses.filter((l) => l.license_kind.trim()).length}）
                  </h3>
                  {licenses.filter((l) => l.license_kind.trim()).length === 0 ? (
                    <p className="subtle">未登记金融牌照（按未持牌边界处理）</p>
                  ) : (
                    <ul>
                      {licenses
                        .filter((l) => l.license_kind.trim())
                        .map((l, i) => {
                          const spec = MOTHER_LICENSE_BY_CODE.get(
                            l.license_kind,
                          )
                          return (
                            <li key={i}>
                              <strong>
                                {spec?.shortLabel ||
                                  words[l.license_kind] ||
                                  l.license_kind}
                              </strong>
                              <span>
                                {entityNameByKey.get(l.entity_id) || "待核实"}
                                {" · "}
                                {l.scope_desc || "许可范围待核实"}
                                {l.renewal_due_date
                                  ? ` · 续期：${l.renewal_due_date}`
                                  : ""}
                              </span>
                            </li>
                          )
                        })}
                    </ul>
                  )}
                </div>

                <div className="checklist-card">
                  <h3>
                    合作账户与清算通道（
                    {accounts.filter((a) => a.name.trim()).length}）
                  </h3>
                  {accounts.filter((a) => a.name.trim()).length === 0 ? (
                    <p className="subtle">暂未登记合作账户与清算通道</p>
                  ) : (
                    <ul>
                      {accounts
                        .filter((a) => a.name.trim())
                        .map((a, i) => (
                          <li key={i}>
                            <strong>
                              {a.name}（
                              {words[a.channel_status] || a.channel_status}）
                            </strong>
                            <span>
                              {words[a.account_kind] || a.account_kind}
                              {a.clearing_network
                                ? ` · ${a.clearing_network}`
                                : ""}
                              {" · 中转行："}
                              {formatMaybeUnknown(a.correspondent_bank)}
                              {" · 抵销权："}
                              {formatMaybeUnknown(a.setoff_waived_status)}
                            </span>
                          </li>
                        ))}
                    </ul>
                  )}
                </div>
              </div>

              <label className="basis-field wizard-basis">
                <span>
                  变更依据 <em aria-hidden="true">*</em>
                </span>
                <input
                  type="text"
                  required
                  value={changeBasis}
                  onChange={(e) => setChangeBasis(e.target.value)}
                />
              </label>

              <label className="inline-checkbox-row wizard-confirm-check">
                <input
                  type="checkbox"
                  checked={confirmedCheck}
                  onChange={(e) => {
                    setConfirmedCheck(e.target.checked)
                    if (error) setError("")
                  }}
                />
                <span>
                  已核对上述主体、母牌照（含跨境增项）与合作银行通道配置（未明确项将保留为「待核实」），确认启用首版机构档案快照
                </span>
              </label>
            </>
          )}
        </section>
      )}

      <footer className="wizard-footer">
        <div>
          {step > 0 && (
            <Button
              type="button"
              variant="outline"
              disabled={commitBusy}
              onClick={() => void goToStep(step - 1)}
            >
              <ChevronLeft size={15} />
              上一步
            </Button>
          )}
        </div>
        <div className="wizard-footer-right">
          {step < STEPS.length - 1 ? (
            <Button type="button" onClick={() => void goToStep(step + 1)}>
              下一步
              <ChevronRight size={15} />
            </Button>
          ) : (
            <Button
              type="button"
              disabled={commitBusy || previewBusy}
              onClick={() => void handleCommit()}
            >
              <Check size={15} />
              {commitBusy ? "正在启用…" : "确认并启用"}
            </Button>
          )}
        </div>
      </footer>
    </div>
  )
}
