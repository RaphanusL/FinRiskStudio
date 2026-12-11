import { useState } from "react"
import { AlertTriangle, ShieldAlert, Trash2 } from "lucide-react"
import { DatePicker } from "./components/ui/date-picker"
import {
  CHANNEL_STATUS_OPTIONS,
  ENTITY_ROLE_OPTIONS,
  type ChannelStatus,
  type ControlRelation,
  type EntityRole,
  type OpsSubstanceStatus,
  type OutsourcingSlaStatus,
  type PcgStatus,
  type ProfileAccountDraft,
  type ProfileEntityDraft,
  type ProfileLicenseDraft,
} from "./studio-api"
import {
  ACCOUNT_KIND_OPTIONS,
  applyBankOboPosture,
  applyRoleDefaults,
  BANK_OBO_RESTRICTION_TAG,
  BANK_OBO_VERIFIED_NOTE,
  checkLicenseEntityWarning,
  CLEARING_NETWORK_OPTIONS,
  CN_FX_SCOPE_OPTIONS,
  CORRESPONDENT_PRESETS,
  ENTITY_ROLE_GUIDES,
  extractAccountCurrencies,
  EXTRATERRITORIAL_FLAG_PRESETS,
  getAllowedControlRelations,
  getBankOboPosture,
  getGroupedLicensesForJurisdiction,
  JUR_CHOICES,
  MOTHER_LICENSE_BY_CODE,
  MOTHER_LICENSE_SPECS,
  normalizeControlRelation,
  OWNERSHIP_ORIGIN_OPTIONS,
  parseClearingNetworks,
  parseCnPspScope,
  parseStandardLicenseScopes,
  REDLINE_PRESETS,
  serializeCnPspScope,
  SETTLEMENT_CURRENCIES,
  toggleClearingNetwork,
  toggleCurrencyInAccountName,
  type BankOboPosture,
  type CnPspAddonState,
} from "./regulatory-presets"

export type EntityChoiceItem = {
  key: string
  name: string
  role: EntityRole
  jurisdiction: string | null
}

export function EntityFieldsCard({
  entity,
  indexLabel,
  otherEntities,
  showGroupFields,
  canRemove,
  onRemove,
  onChange,
}: {
  entity: ProfileEntityDraft
  indexLabel?: string
  otherEntities: { key: string; name: string }[]
  showGroupFields: boolean
  canRemove?: boolean
  onRemove?: () => void
  onChange: (patch: Partial<ProfileEntityDraft>) => void
}) {
  const [flagDraft, setFlagDraft] = useState("")
  const roleGuide = ENTITY_ROLE_GUIDES[entity.entity_role]
  const hasParent = Boolean(entity.parent_entity_id)
  const allowedRelations = getAllowedControlRelations(
    hasParent,
    entity.entity_role,
  )
  const effectiveControl = normalizeControlRelation(
    hasParent,
    entity.entity_role,
    entity.control_relation,
  )

  const knownOrigins = new Set(OWNERSHIP_ORIGIN_OPTIONS.map((o) => o.value))
  const rawOrigin = entity.ownership_origin || "unknown"
  const isCustomOrigin = !knownOrigins.has(rawOrigin)

  return (
    <article className="wizard-entity-card reg-guided-card">
      {indexLabel && (
        <div className="wizard-card-top">
          <div className="reg-card-heading">
            <strong>{indexLabel}</strong>
            <span className={"reg-role-pill " + roleGuide.tone}>
              {roleGuide.badge}
            </span>
          </div>
          {canRemove && onRemove && (
            <button
              type="button"
              className="wizard-remove-btn"
              aria-label={`移除 ${entity.name || indexLabel}`}
              onClick={onRemove}
            >
              <Trash2 size={13} />
              移除
            </button>
          )}
        </div>
      )}

      <div className="wizard-field-grid cols-3">
        <label>
          <span>主体简称 / 脱敏代号 *</span>
          <input
            type="text"
            required
            placeholder="如：SCT_HK（香港持牌子公司）"
            value={entity.name}
            onChange={(e) => onChange({ name: e.target.value })}
          />
        </label>
        <label>
          <span>注册法域 *</span>
          <select
            value={entity.jurisdiction || ""}
            onChange={(e) =>
              onChange({ jurisdiction: e.target.value || null })
            }
          >
            <option value="">待核实</option>
            {JUR_CHOICES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>集团内职责定位 *</span>
          <select
            value={entity.entity_role}
            onChange={(e) => {
              const nextRole = e.target.value as EntityRole
              const rolePatch = applyRoleDefaults(entity, nextRole)
              const nextRelation = normalizeControlRelation(
                hasParent,
                nextRole,
                (rolePatch.control_relation as ControlRelation) ||
                  entity.control_relation,
              )
              onChange({
                ...rolePatch,
                control_relation: nextRelation,
              })
            }}
          >
            {ENTITY_ROLE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className={"reg-guide-strip " + roleGuide.tone}>
        <span>{roleGuide.ruleText}</span>
      </div>

      {showGroupFields && (
        <div className="wizard-group-extra">
          <div className="wizard-group-extra-title">
            股权上下级、实际运营团队与风险隔离（不确定的先留「待核实」）
          </div>
          <div className="wizard-field-grid cols-3">
            <label>
              <span>上级关联主体</span>
              <select
                value={entity.parent_entity_id || ""}
                onChange={(e) => {
                  const nextParent = e.target.value || null
                  const nextRel = normalizeControlRelation(
                    Boolean(nextParent),
                    entity.entity_role,
                    entity.control_relation,
                  )
                  onChange({
                    parent_entity_id: nextParent,
                    control_relation: nextRel,
                  })
                }}
              >
                <option value="">无 / 顶层或平行主体</option>
                {otherEntities.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.name}
                  </option>
                ))}
              </select>
            </label>

            <label>
              <span>
                {hasParent ? "相对于所选上级的关系" : "集团内股权与控制定位"}
              </span>
              <select
                value={effectiveControl}
                onChange={(e) =>
                  onChange({
                    control_relation: e.target.value as ControlRelation,
                  })
                }
              >
                {allowedRelations.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>

            <label>
              <span>最终实控方所属地区</span>
              <div className={isCustomOrigin ? "compact-pair-select" : undefined}>
                <select
                  value={isCustomOrigin ? "__custom__" : rawOrigin}
                  onChange={(e) => {
                    const v = e.target.value
                    onChange({
                      ownership_origin: v === "__custom__" ? "OTHER" : v,
                    })
                  }}
                >
                  {OWNERSHIP_ORIGIN_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                  <option value="__custom__">其他属地（指定代码）</option>
                </select>
                {isCustomOrigin && (
                  <input
                    type="text"
                    aria-label="自定义最终控股属地代码"
                    placeholder="如 JP / AE"
                    value={rawOrigin === "OTHER" ? "" : rawOrigin}
                    onChange={(e) =>
                      onChange({
                        ownership_origin: e.target.value.trim() || "OTHER",
                      })
                    }
                  />
                )}
              </div>
              <small className="reg-field-hint">
                指最终自然人或控股股东所在法域（UBO），决定是否触发美欧英长臂管辖。
              </small>
            </label>

            <label>
              <span>注册地实际团队与决策情况</span>
              <select
                value={entity.ops_substance_status}
                onChange={(e) =>
                  onChange({
                    ops_substance_status: e.target.value as OpsSubstanceStatus,
                  })
                }
              >
                <option value="unknown">待核实</option>
                <option value="local_substantive">
                  本地有专职团队（注册地有实际人员与核心决策）
                </option>
                <option value="cross_border_outsourced">
                  由异地团队代管（由集团境内或异地团队实际运营）
                </option>
              </select>
              <small className="reg-field-hint">
                核对注册地是否有专职人员办公决策，还是由境内/异地团队代管（即监管常查的“运营实质”）。
              </small>
            </label>

            <label>
              <span>主体间外包服务协议</span>
              <select
                value={entity.outsourcing_sla_status}
                onChange={(e) =>
                  onChange({
                    outsourcing_sla_status: e.target
                      .value as OutsourcingSlaStatus,
                  })
                }
              >
                <option value="unknown">待核实</option>
                <option value="verified">已签署书面协议并明确权责边界</option>
                <option value="missing">未签署（存在无协议跨主体支持风险）</option>
                <option value="not_applicable">不适用（无跨主体外包职能）</option>
              </select>
              <small className="reg-field-hint">
                集团内非持牌主体为持牌主体提供研发或运营支持时，是否已签书面外包协议（简称 SLA）。
              </small>
            </label>

            <label>
              <span>母公司担保或授信连带</span>
              <select
                value={entity.pcg_status}
                onChange={(e) =>
                  onChange({
                    pcg_status: e.target.value as PcgStatus,
                  })
                }
              >
                <option value="unknown">待核实</option>
                <option value="no_parent_guarantee">
                  无担保连带（独立承担法律与资金责任）
                </option>
                <option value="parent_guarantee_or_credit">
                  存在母公司担保或授信连带（风险会跨主体传导）
                </option>
              </select>
              <small className="reg-field-hint">
                母公司是否为其开户、通道授信或业务履约提供担保兜底（简称 PCG），防止单一主体风险传染全集团。
              </small>
            </label>
          </div>

          <div className="wizard-tags-block">
            <span className="wizard-tags-label">
              是否触发美/欧/英域外管辖条件（如实勾选，没有可不选）：
            </span>
            <div className="wizard-tags-row">
              {EXTRATERRITORIAL_FLAG_PRESETS.map(({ tag, hint }) => {
                const active = entity.extraterritorial_flags.includes(tag)
                return (
                  <button
                    key={tag}
                    type="button"
                    title={hint}
                    className={"tag-chip" + (active ? " active" : "")}
                    aria-pressed={active}
                    onClick={() =>
                      onChange({
                        extraterritorial_flags: active
                          ? entity.extraterritorial_flags.filter((f) => f !== tag)
                          : [...entity.extraterritorial_flags, tag],
                      })
                    }
                  >
                    {active ? "✓ " : "+ "}
                    {tag}
                  </button>
                )
              })}
              {entity.extraterritorial_flags
                .filter(
                  (f) => !EXTRATERRITORIAL_FLAG_PRESETS.some((p) => p.tag === f),
                )
                .map((flag) => (
                  <button
                    key={flag}
                    type="button"
                    className="tag-chip active"
                    onClick={() =>
                      onChange({
                        extraterritorial_flags:
                          entity.extraterritorial_flags.filter((f) => f !== flag),
                      })
                    }
                  >
                    {flag} ×
                  </button>
                ))}
              <input
                type="text"
                className="tag-inline-input"
                placeholder="补充其他连接点回车"
                value={flagDraft}
                onChange={(e) => setFlagDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                    e.preventDefault()
                    const v = flagDraft.trim()
                    if (v && !entity.extraterritorial_flags.includes(v)) {
                      onChange({
                        extraterritorial_flags: [
                          ...entity.extraterritorial_flags,
                          v,
                        ],
                      })
                    }
                    setFlagDraft("")
                  }
                }}
              />
            </div>
          </div>
        </div>
      )}
    </article>
  )
}

export function LicenseFieldsCard({
  license,
  indexLabel,
  entityChoices,
  fullEntities,
  showTermDates,
  onRemove,
  onChange,
}: {
  license: ProfileLicenseDraft
  indexLabel?: string
  entityChoices: EntityChoiceItem[]
  fullEntities: Map<string, ProfileEntityDraft>
  showTermDates?: boolean
  onRemove?: () => void
  onChange: (patch: Partial<ProfileLicenseDraft>) => void
}) {
  const holderEntity = fullEntities.get(license.entity_id)
  const { recommended, others } = getGroupedLicensesForJurisdiction(
    holderEntity?.jurisdiction,
  )
  const spec = MOTHER_LICENSE_BY_CODE.get(license.license_kind)
  const isCustomLicense =
    Boolean(license.license_kind) && !MOTHER_LICENSE_BY_CODE.has(license.license_kind)
  const mismatchWarn = checkLicenseEntityWarning(
    license.license_kind,
    holderEntity,
  )

  const operatingChoices = entityChoices.filter(
    (e) => e.role === "licensed_operating",
  )
  const nonOperatingChoices = entityChoices.filter(
    (e) => e.role !== "licensed_operating",
  )

  // CN_PSP structured add-ons
  const cnState: CnPspAddonState | null =
    license.license_kind === "CN_PSP"
      ? parseCnPspScope(license.scope_desc)
      : null

  function updateCnState(next: CnPspAddonState) {
    const patch: Partial<ProfileLicenseDraft> = {
      scope_desc: serializeCnPspScope(next),
    }
    if (
      next.fxStatus === "registered" &&
      (!license.volume_cap_note ||
        license.volume_cap_note.includes("仅限境内人民币"))
    ) {
      patch.volume_cap_note =
        "外汇名录单笔上限等值 5 万美元（与合作银行核定限额取孰低）"
    } else if (next.fxStatus === "unregistered") {
      patch.volume_cap_note = "仅限境内人民币业务（未登记跨境外汇名录）"
    }
    onChange(patch)
  }

  // Standard (HK_MSO / SG_MPI / SG_SPI / HK_SVF / UK_EMI / EU_PI / US_MSB) scopes
  const stdScopes =
    spec && spec.code !== "CN_PSP"
      ? parseStandardLicenseScopes(spec, license.scope_desc)
      : null

  function toggleStandardScope(item: string) {
    if (!spec || !stdScopes) return
    const exists = stdScopes.selected.includes(item)
    const nextSel = exists
      ? stdScopes.selected.filter((s) => s !== item)
      : [...stdScopes.selected, item]
    const allParts = [
      ...nextSel,
      ...(stdScopes.extraNote ? [stdScopes.extraNote] : []),
    ]
    onChange({ scope_desc: allParts.join("、") || null })
  }

  return (
    <article className="wizard-entity-card reg-guided-card">
      {indexLabel && (
        <div className="wizard-card-top">
          <div className="reg-card-heading">
            <strong>{indexLabel}</strong>
            {spec && (
              <span className="reg-authority-pill">
                发牌/主管：{spec.authority}
              </span>
            )}
          </div>
          {onRemove && (
            <button
              type="button"
              className="wizard-remove-btn"
              onClick={onRemove}
            >
              <Trash2 size={13} />
              移除
            </button>
          )}
        </div>
      )}

      <div className="wizard-field-grid cols-3">
        <label>
          <span>持牌法人主体 *</span>
          <select
            value={license.entity_id}
            onChange={(e) => {
              const nextEntKey = e.target.value
              const nextEnt = fullEntities.get(nextEntKey)
              const grouped = getGroupedLicensesForJurisdiction(
                nextEnt?.jurisdiction,
              )
              const currentSpec = MOTHER_LICENSE_BY_CODE.get(
                license.license_kind,
              )
              if (
                nextEnt?.jurisdiction &&
                currentSpec &&
                currentSpec.jurisdiction !== nextEnt.jurisdiction.toUpperCase() &&
                grouped.recommended[0]
              ) {
                const targetSpec = grouped.recommended[0]
                if (targetSpec.code === "CN_PSP") {
                  onChange({
                    entity_id: nextEntKey,
                    license_kind: "CN_PSP",
                    scope_desc: serializeCnPspScope({
                      baseTypes: ["支付交易处理Ⅰ类"],
                      fxStatus: "unknown",
                      fxScopes: [],
                      rmbStatus: "unknown",
                    }),
                    volume_cap_note: null,
                  })
                  return
                }
                onChange({
                  entity_id: nextEntKey,
                  license_kind: targetSpec.code,
                  scope_desc: targetSpec.defaultScopes.join("、"),
                  volume_cap_note: targetSpec.defaultCap,
                })
                return
              }
              onChange({ entity_id: nextEntKey })
            }}
          >
            {operatingChoices.length > 0 && (
              <optgroup label="持牌展业主体（推荐绑定）">
                {operatingChoices.map((ec) => (
                  <option key={ec.key} value={ec.key}>
                    {ec.name}
                    {ec.jurisdiction ? ` (${ec.jurisdiction})` : ""}
                  </option>
                ))}
              </optgroup>
            )}
            {nonOperatingChoices.length > 0 && (
              <optgroup label="非展业/技术/控股主体（注意套牌边界）">
                {nonOperatingChoices.map((ec) => (
                  <option key={ec.key} value={ec.key}>
                    {ec.name}
                    {ec.jurisdiction ? ` (${ec.jurisdiction})` : ""}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        </label>

        <label>
          <span>金融母牌照类别 *（按主体属地匹配）</span>
          <div className={isCustomLicense ? "compact-pair-select" : undefined}>
            <select
              value={isCustomLicense ? "__custom__" : license.license_kind}
              onChange={(e) => {
                const code = e.target.value
                if (code === "__custom__") {
                  onChange({ license_kind: "LOCAL_LICENSE" })
                  return
                }
                const nextSpec = MOTHER_LICENSE_BY_CODE.get(code)
                if (!nextSpec) {
                  onChange({ license_kind: code })
                  return
                }
                if (nextSpec.code === "CN_PSP") {
                  onChange({
                    license_kind: "CN_PSP",
                    scope_desc: serializeCnPspScope({
                      baseTypes: ["支付交易处理Ⅰ类"],
                      fxStatus: "unknown",
                      fxScopes: [],
                      rmbStatus: "unknown",
                    }),
                    volume_cap_note: null,
                  })
                  return
                }
                onChange({
                  license_kind: nextSpec.code,
                  scope_desc: nextSpec.defaultScopes.join("、"),
                  volume_cap_note: nextSpec.defaultCap,
                })
              }}
            >
              <optgroup
                label={
                  holderEntity?.jurisdiction
                    ? `本主体属地（${holderEntity.jurisdiction}）金融母牌照`
                    : "法定金融支付母牌照"
                }
              >
                {recommended.map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.label}
                  </option>
                ))}
              </optgroup>
              {others.length > 0 && (
                <optgroup label="其他法域金融母牌照（跨法域分支持牌时选用）">
                  {others.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.label}
                    </option>
                  ))}
                </optgroup>
              )}
              <option value="__custom__">其他法域金融牌照（手动填写）</option>
            </select>
            {isCustomLicense && (
              <input
                type="text"
                aria-label="自定义金融牌照名称"
                placeholder="如 AE_DFSA_MSB"
                value={
                  license.license_kind === "LOCAL_LICENSE"
                    ? ""
                    : license.license_kind
                }
                onChange={(e) =>
                  onChange({
                    license_kind: e.target.value.trim() || "LOCAL_LICENSE",
                  })
                }
              />
            )}
          </div>
        </label>

        <label>
          <span>证照续期 / 年检到期日</span>
          <DatePicker
            ariaLabel="证照续期 / 年检到期日"
            value={license.renewal_due_date || ""}
            onChange={(next) => onChange({ renewal_due_date: next || null })}
          />
        </label>
      </div>

      {showTermDates && (
        <div className="wizard-field-grid cols-3">
          <label>
            <span>生效日期（选填）</span>
            <DatePicker
              ariaLabel="生效日期（选填）"
              value={license.valid_from || ""}
              onChange={(next) => onChange({ valid_from: next || null })}
            />
          </label>
          <label>
            <span>证照到期日（选填）</span>
            <DatePicker
              ariaLabel="证照到期日（选填）"
              value={license.valid_to || ""}
              onChange={(next) => onChange({ valid_to: next || null })}
            />
          </label>
        </div>
      )}

      {mismatchWarn && (
        <div className="reg-warning-banner" role="status">
          <AlertTriangle size={14} />
          <span>{mismatchWarn}</span>
        </div>
      )}

      {cnState ? (
        <div className="reg-subpanel" aria-label="境内支付业务许可证内嵌跨境准入配置">
          <div className="reg-subpanel-title">
            境内母牌照法定分类与跨境准入增项（外汇名录及跨境人民币备案依附于本母牌照）
          </div>

          <div className="reg-subpanel-row">
            <span className="reg-subpanel-label">
              ①《条例》核准基础业务分类：
            </span>
            <div className="wizard-tags-row">
              {MOTHER_LICENSE_BY_CODE.get("CN_PSP")!.scopeOptions.map((item) => {
                const active = cnState.baseTypes.includes(item)
                return (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={active}
                    className={"tag-chip" + (active ? " active" : "")}
                    onClick={() => {
                      const nextBases = active
                        ? cnState.baseTypes.filter((x) => x !== item)
                        : [...cnState.baseTypes, item]
                      updateCnState({ ...cnState, baseTypes: nextBases })
                    }}
                  >
                    {active ? "✓ " : "+ "}
                    {item}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="reg-subpanel-row">
            <span className="reg-subpanel-label">
              ② 国家外汇局「支付机构外汇业务名录」登记（汇发〔2019〕13号）：
            </span>
            <div className="wizard-tags-row">
              {(
                [
                  ["unknown", "待核实"],
                  ["unregistered", "未登记（仅限境内人民币业务）"],
                  ["registered", "已完成外汇名录登记"],
                ] as const
              ).map(([val, text]) => (
                <button
                  key={val}
                  type="button"
                  aria-pressed={cnState.fxStatus === val}
                  className={
                    "tag-chip" + (cnState.fxStatus === val ? " active" : "")
                  }
                  onClick={() =>
                    updateCnState({
                      ...cnState,
                      fxStatus: val,
                      fxScopes:
                        val === "registered" && cnState.fxScopes.length === 0
                          ? ["货物贸易-跨境电商"]
                          : cnState.fxScopes,
                    })
                  }
                >
                  {text}
                </button>
              ))}
            </div>
            {cnState.fxStatus === "registered" && (
              <div className="reg-nested-scopes">
                <small>已登记核准外汇子项（严禁超子项承接未登记贸易方式）：</small>
                <div className="wizard-tags-row">
                  {CN_FX_SCOPE_OPTIONS.map((fxItem) => {
                    const active = cnState.fxScopes.includes(fxItem)
                    return (
                      <button
                        key={fxItem}
                        type="button"
                        aria-pressed={active}
                        className={"tag-chip" + (active ? " active" : "")}
                        onClick={() => {
                          const nextFx = active
                            ? cnState.fxScopes.filter((x) => x !== fxItem)
                            : [...cnState.fxScopes, fxItem]
                          updateCnState({ ...cnState, fxScopes: nextFx })
                        }}
                      >
                        {active ? "✓ " : "+ "}
                        {fxItem}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}
          </div>

          <div className="reg-subpanel-row">
            <span className="reg-subpanel-label">
              ③ 跨境人民币结算业务备案（人民银行，银发〔2022〕139号）：
            </span>
            <div className="wizard-tags-row">
              {(
                [
                  ["unknown", "待核实"],
                  ["unfiled", "未开展跨境人民币备案"],
                  ["filed_via_bank", "已通过境内合作银行完成人行备案"],
                ] as const
              ).map(([val, text]) => (
                <button
                  key={val}
                  type="button"
                  aria-pressed={cnState.rmbStatus === val}
                  className={
                    "tag-chip" + (cnState.rmbStatus === val ? " active" : "")
                  }
                  onClick={() => updateCnState({ ...cnState, rmbStatus: val })}
                >
                  {text}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : spec && stdScopes ? (
        <div className="reg-subpanel" aria-label="牌照核准受规管业务范围">
          <div className="reg-subpanel-row">
            <span className="reg-subpanel-label">
              牌照载明受规管业务范围（点击勾选核准子项，避免留空引发研判反复追问）：
            </span>
            <div className="wizard-tags-row">
              {spec.scopeOptions.map((item) => {
                const active = stdScopes.selected.includes(item)
                return (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={active}
                    className={"tag-chip" + (active ? " active" : "")}
                    onClick={() => toggleStandardScope(item)}
                  >
                    {active ? "✓ " : "+ "}
                    {item}
                  </button>
                )
              })}
            </div>
          </div>
        </div>
      ) : null}

      <div className="wizard-field-grid cols-3">
        <label className="span-2">
          <span>已固化许可范围摘要（自动由上方选项生成，可补充牌照批注）</span>
          <input
            type="text"
            placeholder="请选择上方核准业务范围子项"
            value={license.scope_desc || ""}
            onChange={(e) => onChange({ scope_desc: e.target.value || null })}
          />
        </label>
        <label>
          <span>法定限额与内部升级阈值</span>
          <input
            type="text"
            placeholder="选填或点击下方限额基准"
            value={license.volume_cap_note || ""}
            onChange={(e) =>
              onChange({ volume_cap_note: e.target.value || null })
            }
          />
        </label>
      </div>

      {spec && spec.capPresets.length > 0 && (
        <div className="wizard-tags-row">
          <span className="wizard-tags-label">法定限额基准快捷套用：</span>
          {spec.capPresets.map((preset) => {
            const active = license.volume_cap_note === preset
            return (
              <button
                key={preset}
                type="button"
                className={"tag-chip" + (active ? " active" : "")}
                onClick={() =>
                  onChange({ volume_cap_note: active ? null : preset })
                }
              >
                {active ? "✓ " : "+ "}
                {preset}
              </button>
            )
          })}
        </div>
      )}

      {spec && (
        <div className="reg-guide-strip neutral">
          <span>{spec.statutoryBoundary}</span>
        </div>
      )}
    </article>
  )
}

export function AccountFieldsCard({
  account,
  indexLabel,
  entityChoices,
  fullEntities,
  onRemove,
  onChange,
}: {
  account: ProfileAccountDraft
  indexLabel?: string
  entityChoices: EntityChoiceItem[]
  fullEntities: Map<string, ProfileEntityDraft>
  onRemove?: () => void
  onChange: (patch: Partial<ProfileAccountDraft>) => void
}) {
  const [redlineDraft, setRedlineDraft] = useState("")
  const selectedCurrencies = extractAccountCurrencies(account.name)
  const selectedNetworks = parseClearingNetworks(account.clearing_network)
  const hasUsClearingNexus = selectedNetworks.includes("CHIPS/Fedwire")
  const oboPosture = getBankOboPosture(account.negative_redlines)

  const holderEnt = account.legal_holder_entity_id
    ? fullEntities.get(account.legal_holder_entity_id)
    : undefined
  const controllerEnt = account.instruction_controller_entity_id
    ? fullEntities.get(account.instruction_controller_entity_id)
    : undefined
  const nonLicensedTouchFunds =
    holderEnt?.entity_role === "group_tech_ops" ||
    controllerEnt?.entity_role === "group_tech_ops"

  const rawCorr = account.correspondent_bank || "unknown"
  const isPresetCorr = CORRESPONDENT_PRESETS.some((p) => p.value === rawCorr)

  return (
    <article className="wizard-entity-card reg-guided-card">
      {indexLabel && (
        <div className="wizard-card-top">
          <div className="reg-card-heading">
            <strong>{indexLabel}</strong>
            {oboPosture === "obo_approved" && (
              <span className="reg-role-pill ok">已准入第三方代收代付</span>
            )}
            {oboPosture === "self_only_restricted" && (
              <span className="reg-role-pill warn">仅自营对公·禁跑第三方代收</span>
            )}
          </div>
          {onRemove && (
            <button
              type="button"
              className="wizard-remove-btn"
              onClick={onRemove}
            >
              <Trash2 size={13} />
              移除
            </button>
          )}
        </div>
      )}

      <div className="wizard-field-grid cols-3">
        <label className="span-2">
          <span>合作银行 / 通道账户名称 *（点击右侧币种自动规范标注）</span>
          <input
            type="text"
            required
            placeholder="如：OCBC 香港客户隔离户（USD/HKD）"
            value={account.name}
            onChange={(e) => onChange({ name: e.target.value })}
          />
          <div className="wizard-tags-row inline-currency-row">
            <span className="wizard-tags-label">支持币种：</span>
            {SETTLEMENT_CURRENCIES.map((cur) => {
              const active = selectedCurrencies.includes(cur)
              return (
                <button
                  key={cur}
                  type="button"
                  aria-pressed={active}
                  className={"tag-chip compact" + (active ? " active" : "")}
                  onClick={() =>
                    onChange({
                      name: toggleCurrencyInAccountName(account.name, cur),
                    })
                  }
                >
                  {active ? "✓ " : "+ "}
                  {cur}
                </button>
              )
            })}
          </div>
        </label>

        <label>
          <span>通道可用状态</span>
          <select
            value={account.channel_status}
            onChange={(e) =>
              onChange({ channel_status: e.target.value as ChannelStatus })
            }
          >
            {CHANNEL_STATUS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>

        <label>
          <span>账户资金隔离性质</span>
          <select
            value={account.account_kind}
            onChange={(e) => onChange({ account_kind: e.target.value })}
          >
            {ACCOUNT_KIND_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>

        <label>
          <span>法定开户户名主体（账户归属人）</span>
          <select
            value={account.legal_holder_entity_id || ""}
            onChange={(e) => {
              const nextHolder = e.target.value || null
              const sameBefore =
                !account.instruction_controller_entity_id ||
                account.instruction_controller_entity_id ===
                  account.legal_holder_entity_id
              onChange({
                legal_holder_entity_id: nextHolder,
                ...(sameBefore
                  ? { instruction_controller_entity_id: nextHolder }
                  : {}),
              })
            }}
          >
            <option value="">待核实 / 外部合作行托管主户</option>
            {entityChoices.map((ec) => (
              <option key={ec.key} value={ec.key}>
                {ec.name}
                {ec.jurisdiction ? ` (${ec.jurisdiction})` : ""}
              </option>
            ))}
          </select>
        </label>

        <label>
          <span>划付指令控制方（谁有权下达出款指令）</span>
          <select
            value={account.instruction_controller_entity_id || ""}
            onChange={(e) =>
              onChange({
                instruction_controller_entity_id: e.target.value || null,
              })
            }
          >
            <option value="">待核实 / 由开户行受托核验划付</option>
            {entityChoices.map((ec) => (
              <option key={ec.key} value={ec.key}>
                {ec.name}
                {ec.key === account.legal_holder_entity_id
                  ? "（与开户主体一致）"
                  : ""}
              </option>
            ))}
          </select>
        </label>
      </div>

      {nonLicensedTouchFunds && (
        <div className="reg-warning-banner" role="alert">
          <ShieldAlert size={14} />
          <span>
            合规红线冲突：已将「集团技术与运营支持主体」选为开户人或划款指令控制方。非持牌技术外包主体严禁开立或控制客户结算资金账户，请核正为持牌展业法人。
          </span>
        </div>
      )}

      <div className="wizard-field-grid cols-3">
        <label>
          <span>银行是否准入第三方代收代付（POBO/ROBO）</span>
          <select
            value={oboPosture}
            onChange={(e) =>
              onChange({
                negative_redlines: applyBankOboPosture(
                  account.negative_redlines,
                  e.target.value as BankOboPosture,
                ),
              })
            }
          >
            <option value="unknown">待核实（需查银行开户及承做函）</option>
            <option value="obo_approved">
              已获银行书面同意代收代付
            </option>
            <option value="self_only_restricted">
              仅普通自营对公户（未获准承接第三方客资代收付）
            </option>
          </select>
          <small className="reg-field-hint">
            确认银行是否知情并书面允许该账户替商户代收代付；普通自营户跑第三方客资易触发冻户。
          </small>
        </label>

        <label>
          <span>中间清算行（中转代理行）</span>
          <div className={!isPresetCorr ? "compact-pair-select" : undefined}>
            <select
              value={isPresetCorr ? rawCorr : "__custom__"}
              onChange={(e) => {
                const v = e.target.value
                onChange({
                  correspondent_bank:
                    v === "__custom__" ? "指定清算代理行" : v,
                })
              }}
            >
              {CORRESPONDENT_PRESETS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
              <option value="__custom__">已明确具体清算行（填写代号）</option>
            </select>
            {!isPresetCorr && (
              <input
                type="text"
                aria-label="具体底层清算行名称或脱敏代号"
                placeholder="如 USD Clearing Bank A"
                value={rawCorr === "指定清算代理行" ? "" : rawCorr}
                onChange={(e) =>
                  onChange({
                    correspondent_bank: e.target.value.trim() || "unknown",
                  })
                }
              />
            )}
          </div>
        </label>

        <label>
          <span>协议年审 / 通道复核日</span>
          <DatePicker
            ariaLabel="协议年审 / 通道复核日"
            value={account.review_due_date || ""}
            onChange={(next) => onChange({ review_due_date: next || null })}
          />
        </label>

        <label>
          <span>客户资金权属隔离约定</span>
          <select
            value={account.legal_ownership_status}
            onChange={(e) =>
              onChange({ legal_ownership_status: e.target.value })
            }
          >
            <option value="unknown">待核实（尚未核查开户协议）</option>
            <option value="segregated">
              已约定专户隔离/信托（不混入机构自有资产）
            </option>
            <option value="commingled">
              存在自有与客户资金混同风险
            </option>
          </select>
        </label>

        <label>
          <span>银行放弃抵销权确认</span>
          <select
            value={account.setoff_waived_status}
            onChange={(e) =>
              onChange({ setoff_waived_status: e.target.value })
            }
          >
            <option value="unknown">待核实（尚未确认银行是否可扣划抵债）</option>
            <option value="waived">银行已书面放弃对客资账户抵销权</option>
            <option value="not_waived">
              银行保留一般抵销权（禁宣传破产隔离保障）
            </option>
          </select>
          <small className="reg-field-hint">
            确认银行是否书面承诺不得扣划客资专户来抵扣我方自身欠款或授信债务（No Set-off）。
          </small>
        </label>

        <label>
          <span>当地持牌合作机构（分段结算合作方）</span>
          <input
            type="text"
            placeholder="直连本行则留空"
            value={account.local_licensed_partner || ""}
            onChange={(e) =>
              onChange({
                local_licensed_partner: e.target.value || null,
              })
            }
          />
        </label>
      </div>

      <div className="wizard-tags-block">
        <span className="wizard-tags-label">
          清算网络（点击多选；勾选 CHIPS/Fedwire 自动标记美元一级制裁连接点）：
        </span>
        <div className="wizard-tags-row">
          {CLEARING_NETWORK_OPTIONS.map((net) => {
            const active = selectedNetworks.includes(net.code)
            return (
              <button
                key={net.code}
                type="button"
                aria-pressed={active}
                className={
                  "tag-chip" +
                  (active ? " active" : "") +
                  (net.usNexus && active ? " us-nexus" : "")
                }
                onClick={() =>
                  onChange({
                    clearing_network: toggleClearingNetwork(
                      account.clearing_network,
                      net.code,
                    ),
                  })
                }
              >
                {active ? "✓ " : "+ "}
                {net.label}
              </button>
            )
          })}
        </div>
        {hasUsClearingNexus && (
          <small className="reg-inline-hint warn">
            已勾选美元清算网络（CHIPS/Fedwire）：该通道受美国 OFAC 一级制裁管辖，即使前端合同改用其他计价币种亦须核清实际美元清算链。
          </small>
        )}
      </div>

      <div className="wizard-tags-block">
        <span className="wizard-tags-label">
          上游银行禁入负面清单与银行核定限额备注（与牌照限额双轨取孰低）：
        </span>
        <div className="wizard-tags-row">
          {REDLINE_PRESETS.map((tag) => {
            const active = account.negative_redlines.includes(tag)
            return (
              <button
                key={tag}
                type="button"
                aria-pressed={active}
                className={"tag-chip" + (active ? " active" : "")}
                onClick={() =>
                  onChange({
                    negative_redlines: active
                      ? account.negative_redlines.filter((x) => x !== tag)
                      : [...account.negative_redlines, tag],
                  })
                }
              >
                {active ? "✓ " : "+ "}
                {tag}
              </button>
            )
          })}
          {account.negative_redlines
            .filter(
              (t) =>
                !REDLINE_PRESETS.includes(t) &&
                t !== BANK_OBO_RESTRICTION_TAG &&
                t !== BANK_OBO_VERIFIED_NOTE,
            )
            .map((tag) => (
              <button
                key={tag}
                type="button"
                className="tag-chip active"
                onClick={() =>
                  onChange({
                    negative_redlines: account.negative_redlines.filter(
                      (x) => x !== tag,
                    ),
                  })
                }
              >
                {tag} ×
              </button>
            ))}
          <input
            type="text"
            className="tag-inline-input wide"
            placeholder="补充银行限额/禁入项回车（如：银行核定单笔上限 5 万美元）"
            value={redlineDraft}
            onChange={(e) => setRedlineDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.nativeEvent.isComposing) {
                e.preventDefault()
                const v = redlineDraft.trim()
                if (v && !account.negative_redlines.includes(v)) {
                  onChange({
                    negative_redlines: [...account.negative_redlines, v],
                  })
                }
                setRedlineDraft("")
              }
            }}
          />
        </div>
      </div>

      <div className="reg-guide-strip neutral">
        <span>
          资金保障披露红线：在「法律权属隔离」与「银行放弃抵销权函」未同时核验通过前，对客协议与营销文案严禁宣称“银行资金保障”或“破产隔离”。
        </span>
      </div>
    </article>
  )
}
