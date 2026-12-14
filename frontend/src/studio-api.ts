export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch("/api/" + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) {
    let detail = "请求失败"
    try {
      const parsed = await response.json()
      if (parsed?.detail) {
        detail =
          typeof parsed.detail === "string"
            ? parsed.detail
            : JSON.stringify(parsed.detail)
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw Error(detail)
  }
  return response.json()
}

export function errText(err: unknown): string {
  return (err instanceof Error ? err.message : String(err)).replace(
    /^Error:\s*/,
    "",
  )
}

export type RuntimeIdentity = {
  app: string
  version: string
  instance: "test" | "production"
  isolated_data_dir: boolean
  data_dir_name: string
  db_name: string
  knowledge_packs: string[]
}

export type Workspace = {
  id: string
  name: string
  is_default?: number
  onboarding_completed?: number
  active_snapshot_id?: string | null
  active_snapshot_label?: string | null
  unlicensed_elsewhere_declared?: number
}

export type Status = {
  configured: boolean
  mode: string
  endpoint: string
  model: string
  masked_key: string
  revision?: string
  disclosure_scope?: string
}

export type Issue = {
  original_summary?: string
  summary: string
  issue_category?: string
  risk_domain: string
  liability_bearer: string
  gate_effect: string
  owner_role: string
  evidence_refs?: string[]
}

export type Stage1Facts = {
  fund_chain?: string
  goods_and_trade?: string
  verified_premises?: string
  open_variables?: string
}

export type TurnTopology = {
  nodes: PreviewTopologyNode[]
  edges: PreviewTopologyEdge[]
}

export type SessionMode = "review" | "design_sandbox"

export type SandboxOverlay = {
  allow_partner_psp: boolean
  allow_bank_va_trust: boolean
  allow_trade_contract_restructure: boolean
  allow_hypothetical_licenses: boolean
  hypothetical_jurisdictions: string[]
  custom_constraints: string
}

export const DEFAULT_SANDBOX_OVERLAY: SandboxOverlay = {
  allow_partner_psp: true,
  allow_bank_va_trust: true,
  allow_trade_contract_restructure: true,
  allow_hypothetical_licenses: false,
  hypothetical_jurisdictions: [],
  custom_constraints: "",
}

export type PreviewTopologyNode = {
  id: string
  name: string
  role: string
  jurisdiction?: string | null
  is_hypothetical: boolean
}

export type PreviewTopologyEdge = {
  id: string
  source: string
  target: string
  flow_kind: string
  label: string
  is_hypothetical: boolean
}

export type OptionCard = {
  option_id: "OPT-A" | "OPT-B" | "OPT-C"
  title: string
  recommended: boolean
  pattern_ids: string[]
  legal_posture:
    | "feasible_with_conditions"
    | "requires_partner_or_license"
    | "high_friction"
  channel_viability: "viable" | "conditional_admission" | "high_derisking"
  psp_risk_summary: string
  key_prerequisites: string[]
  preview_topology: {
    nodes: PreviewTopologyNode[]
    edges: PreviewTopologyEdge[]
  }
  staged_proposals: unknown[]
}

export type AppliedPolicy = {
  id: string
  title: string
  source_tier?: string
}

export type ProposalRoute =
  | "profile_unknown_fill"
  | "planned_todo"
  | "internal_policy"
  | "active_corridor"

export type Cards = {
  effective_verdict?: EffectiveVerdict
  verification_status?: VerificationStatus
  original_answer?: string
  assessment_issues: Issue[]
  client_advisories: {
    summary: string
    merchant_impact: string
    suggested_client_adjustment: string
  }[]
  deep_verified: boolean
  review_notes: string[]
  candidate_options?: OptionCard[]
  turn_mode?: SessionMode
  stage1_summary?: string
  stage1_facts?: Stage1Facts
  final_answer?: string
  turn_topology?: TurnTopology
  profile_snapshot_id?: string | null
  applied_policies?: AppliedPolicy[]
  waived_policy_ids?: string[]
  has_hypothesis_conditions?: boolean
  hypothesis_prerequisites?: string[]
  confidentiality_mode?: "normal" | "str_confidential"
  merchant_tips_notice?: string
}

export type Turn = {
  id: string
  question: string
  answer: string
  state: string
  review_json: string | null
  turn_mode?: SessionMode
  sandbox_snapshot_json?: string | null
  candidate_options_json?: string | null
  selected_option_id?: string | null
  profile_snapshot_id?: string | null
  applied_policies_json?: string | null
  waived_policy_ids_json?: string | null
  has_hypothesis_conditions?: number
  hypothesis_prerequisites_json?: string | null
  confidentiality_mode?: "normal" | "str_confidential"
}

export type Session = {
  corridor_id: string | null
  working_brief: WorkingBriefItem[]
  id: string
  title: string
  workspace_id: string | null
  session_mode?: SessionMode
  sandbox_overlay_json?: string | null
}

export type WorkingBriefItem = {
  id: string
  label: string
  content: string
  status: "confirmed" | "claimed" | "assumed" | "open"
}
export const briefLabels: Record<WorkingBriefItem["status"], string> = {
  confirmed: "已确认", claimed: "当事人陈述", assumed: "推演假设", open: "待核",
}

export type EffectiveVerdict = {
  gate_effect: "hard_block" | "verify_before_launch" | "commercial_mitigation" | "routine_check"
  label: string
  overridden_from_prose: boolean
  override_reason: string
  prerequisites: string[]
}
export type VerificationStatus = "verified_clean" | "verified_with_conditions" | "verified_with_alerts"
export const verificationLabels: Record<VerificationStatus, string> = {
  verified_clean: "复核通过",
  verified_with_conditions: "复核完成 · 含前置条件",
  verified_with_alerts: "复核完成 · 含阻断或警示",
}
export type DecisionStatus = "no_decisions" | "partially_decided" | "fully_decided"
export const decisionLabels: Record<DecisionStatus, string> = {
  no_decisions: "已归档 · 尚未录入决策",
  partially_decided: "部分议题已决策",
  fully_decided: "已决策定稿",
}
export type AssessmentSummary = {
  id: string
  status: "draft" | "finalized"
  session_id: string | null
  corridor_id: string | null
  title: string | null
  assessment_date: string
  finalized_at: string | null
  prev_assessment_id: string | null
  profile_snapshot_id: string | null
  profile_snapshot_label: string | null
  contains_policy_waiver: number
  profile_updated_since_finalized: number
  decision_status: DecisionStatus
  effective_verdict: EffectiveVerdict
}

export type AssessmentDetail = Omit<AssessmentSummary, "title" | "finalized_at"> & {
  verified: boolean
  issues: Row[]
  actions: Row[]
  decisions: Row[]
  candidate_decisions: Record<string, string>
  merchant_doc_requests: string[]
  frozen_entities?: Record<string, string>
}

export type BusinessFlow = {
  id: string
  corridor_id: string
  corridor_name: string
  flow_kind: string
  attributes_json: string
  from_entity_id: string | null
  from_entity_name: string | null
  to_entity_id: string | null
  to_entity_name: string | null
  via_account_id: string | null
  via_account_name: string | null
  via_account_active: number | null
  issuer_entity_id: string | null
  legal_holder_entity_id: string | null
  instruction_controller_entity_id: string | null
  upstream_correspondent_entity_id: string | null
  upstream_correspondent_name: string | null
  upstream_gap: "missing_via_account" | "missing_upstream_correspondent" | null
}
export type ControlReview = {
  id: string
  workspace_id: string
  name: string
  scope_desc: string
  implementation_status: string
  verification_conclusion: string
  evidence_id: string | null
  evidence_status: string | null
  last_verified_at: string | null
  review_due_date: string | null
  latest_test: {
    id: string
    control_id: string
    tested_at: string
    test_method: string
    sample_size: number | null
    scope_covered: string
    conclusion: string
    evidence_id: string | null
    findings_note: string
    recorded_at: string
    workspace_id: string
  } | null
  deficient: boolean
  evidence_expired: boolean
  review_overdue: boolean
  needs_retest: boolean
  remediation_closed: boolean
}
export const inboxLabels = {
  pending_proposals: "待审提议",
  planned_todos: "计划前提",
  regwatch_impacts: "变更排查",
  remediation_actions: "整改待办",
  control_retests_and_expiries: "控制复测与到期",
}
export type InboxKind = keyof typeof inboxLabels
export type InboxCounts = Record<InboxKind | "total", number>
export type InboxItem = {
  id: string
  summary: string
  corridor_id: string | null
  corridor_ids: string[]
  source_url: string
  close_condition: string
  overdue: boolean
  owner_role?: string | null
  due_date?: string | null
} & (
  | { kind: "pending_proposals"; source_type: "fact_proposal"; session_id: string
      proposal_route: ProposalRoute; source_message_id: string | null; status: "pending"; created_at: string }
  | { kind: "planned_todos"; source_type: "fact"; session_id: string | null; proposal_id: string | null
      note?: string | null; state_layer: string; epistemic_status: string; recorded_at: string }
  | { kind: "regwatch_impacts"; source_type: "change_event"; impacts: Row[]; status: string
      change_type: string; published_on: string | null; effective_on: string | null; target_corridor_id: string | null }
  | { kind: "remediation_actions"; source_type: "action"; assessment_id: string | null; event_id: string | null
      issue_id: string | null; control_id: string | null; description: string; status: "open" | "in_progress" }
  | ({ kind: "control_retests_and_expiries" } & (
      | ({ source_type: "control" } & ControlReview)
      | { source_type: "private_knowledge"; entity_id: string | null }
      | { source_type: "license"; entity_id: string; renewal_due_date: string | null; valid_to: string | null }
      | { source_type: "account" }
    ))
)
export type InboxResponse = { items: InboxItem[]; counts: InboxCounts }
export type FourLineSummary = {
  current_stage: string
  recent_changes: string[]
  evidence_and_owners: { counts: InboxCounts; nearest_due_date: string | null; owner_roles: string[] }
  judgment_breakers: string[]
}
export type BusinessSummary = {
  id: string
  name: string
  owner_entity_id: string | null
  owner_entity_name: string | null
  flows: BusinessFlow[]
  last_activity_at: string | null
  four_line_summary: FourLineSummary
}
export type BusinessDetail = BusinessSummary & {
  sessions: (Pick<Session, "id" | "title" | "corridor_id" | "working_brief" | "session_mode"> & {
    created_at: string; last_activity_at: string; hypothesis_prerequisites: string[]
  })[]
  assessments: AssessmentSummary[]
  pending_items: InboxItem[]
  controls: (ControlReview & { applicable_scope: "corridor" | "entity" | "workspace" })[]
}

// Packet 4A/4B org profile types
export type EntityRole =
  | "licensed_operating"
  | "group_tech_ops"
  | "holding_company"
  | "external_affiliate_ref"

export type ControlRelation =
  | "independent"
  | "holding_parent"
  | "intermediate_holding"
  | "controlled_subsidiary"
  | "common_control"
  | "external_related"

export type OpsSubstanceStatus =
  | "local_substantive"
  | "cross_border_outsourced"
  | "unknown"

export type OutsourcingSlaStatus =
  | "verified"
  | "missing"
  | "unknown"
  | "not_applicable"

export type PcgStatus =
  | "no_parent_guarantee"
  | "parent_guarantee_or_credit"
  | "unknown"

export type ChannelStatus =
  | "primary_active"
  | "verified_standby"
  | "signed_unverified"

export type CapabilityKey =
  | "sanctions_screening"
  | "shipping_doc_screening"
  | "cross_merchant_linkage"
  | "post_tx_category_drift"
  | "str_reporting"

export type CapabilityStatus =
  | "live_unverified"
  | "manual_review"
  | "not_equipped"

export type ProfileEntityDraft = {
  id?: string | null
  ref?: string | null
  name: string
  entity_kind: string
  jurisdiction: string | null
  entity_role: EntityRole
  parent_entity_id: string | null
  control_relation: ControlRelation
  ownership_origin: string | null
  extraterritorial_flags: string[]
  ops_substance_status: OpsSubstanceStatus
  outsourcing_sla_status: OutsourcingSlaStatus
  pcg_status: PcgStatus
  is_active: boolean
}

export type ProfileLicenseDraft = {
  id?: string | null
  ref?: string | null
  entity_id: string
  license_kind: string
  scope_desc: string | null
  valid_from: string | null
  valid_to: string | null
  renewal_due_date: string | null
  volume_cap_note: string | null
  is_active: boolean
}

export type ProfileAccountDraft = {
  id?: string | null
  ref?: string | null
  name: string
  account_kind: string
  issuer_entity_id?: string | null
  legal_holder_entity_id: string | null
  instruction_controller_entity_id: string | null
  upstream_correspondent_entity_id?: string | null
  legal_ownership_status: string
  setoff_waived_status: string
  channel_status: ChannelStatus
  correspondent_bank: string | null
  clearing_network: string | null
  local_licensed_partner: string | null
  negative_redlines: string[]
  review_due_date: string | null
  is_active: boolean
}

export type ProfileDraftPayload = {
  mode: "full" | "patch"
  unlicensed_elsewhere_declared: boolean
  entities: ProfileEntityDraft[]
  licenses: ProfileLicenseDraft[]
  accounts: ProfileAccountDraft[]
}

export type ProfileDiffItem = {
  object_type: string
  object_id: string | null
  object_name: string
  change_type: "added" | "updated" | "deactivated" | "reactivated"
  field: string
  field_label: string
  before: unknown
  after: unknown
}

export type SharedDependencyWarning = {
  code: string
  label: string
  dependency_kind: string
  dependency_name: string
  account_ids: string[]
  account_names: string[]
  message: string
}

export type ExpiryReminder = {
  label: string
  object_type: "license" | "account"
  object_id: string
  object_name: string
  date_field: string
  due_date: string
  days_remaining: number
  expired: boolean
  message: string
}

export type ProfileImpactSummary = {
  has_restrictive_changes: boolean
  affected_entity_ids: string[]
  affected_license_ids: string[]
  affected_account_ids: string[]
  affected_corridors: {
    id: string
    name: string
    owner_entity_id: string | null
    reason: string
  }[]
  affected_assessments: {
    id: string
    assessment_date: string
    title: string
    primary_issue_id: string | null
    reason: string
  }[]
}

export type ProfileDiffPreview = {
  workspace_id: string
  diffs: ProfileDiffItem[]
  shared_dependency_warnings: SharedDependencyWarning[]
  expiry_reminders: ExpiryReminder[]
  impact_summary: ProfileImpactSummary
}

export type ProfileSnapshotSummary = {
  snapshot_id: string
  workspace_id: string
  revision_no: number
  effective_date: string
  display_label: string
  snapshot_sha256: string
  change_basis: string
  created_at: string
}

export type ProfileSnapshotDetail = ProfileSnapshotSummary & {
  snapshot_json: string
  diff_json: string
}

export type OnboardingPreset = {
  preset_id: string
  title: string
  description: string
  draft: ProfileDraftPayload
}

export type RiskControls = {
  workspace_id: string
  control_capabilities: Record<CapabilityKey, CapabilityStatus>
  allow_prefunding: "allowed" | "prohibited" | "unknown"
  max_float_days_limit: number | null
  daily_ledger_reconciliation: "verified" | "unverified" | "unknown"
  escalation_threshold_note: string | null
  standard_contract_role: "pure_clearing_agent" | "payee_agent" | "unknown"
  updated_at: string | null
}

export function parseJsonArray<T = string>(raw?: string | null): T[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

export function parseSandboxOverlay(raw?: string | null): SandboxOverlay {
  if (!raw) return { ...DEFAULT_SANDBOX_OVERLAY, hypothetical_jurisdictions: [] }
  try {
    const parsed = JSON.parse(raw)
    if (parsed && typeof parsed === "object") {
      return {
        allow_partner_psp:
          typeof parsed.allow_partner_psp === "boolean"
            ? parsed.allow_partner_psp
            : true,
        allow_bank_va_trust:
          typeof parsed.allow_bank_va_trust === "boolean"
            ? parsed.allow_bank_va_trust
            : true,
        allow_trade_contract_restructure:
          typeof parsed.allow_trade_contract_restructure === "boolean"
            ? parsed.allow_trade_contract_restructure
            : true,
        allow_hypothetical_licenses: Boolean(parsed.allow_hypothetical_licenses),
        hypothetical_jurisdictions: Array.isArray(
          parsed.hypothetical_jurisdictions,
        )
          ? parsed.hypothetical_jurisdictions.map(String).filter(Boolean)
          : [],
        custom_constraints:
          typeof parsed.custom_constraints === "string"
            ? parsed.custom_constraints
            : "",
      }
    }
  } catch {
    // Fallback to default overlay
  }
  return { ...DEFAULT_SANDBOX_OVERLAY, hypothetical_jurisdictions: [] }
}

export type Row = Record<string, string>

export type Snapshot = {
  session: Session
  turns: Turn[]
  proposals: Row[]
  decisions: { turn_id: string; issue_index: number; rationale: string }[]
}

export function recordsToDraft(
  records: Record<string, Row[]>,
  workspace?: Workspace | null,
): ProfileDraftPayload {
  return {
    mode: "full",
    unlicensed_elsewhere_declared:
      workspace?.unlicensed_elsewhere_declared !== undefined
        ? Number(workspace.unlicensed_elsewhere_declared) === 1
        : true,
    entities: (records.entities || []).map((e) => ({
      id: e.id,
      name: e.name || "",
      entity_kind: e.entity_kind || "unknown",
      jurisdiction: e.jurisdiction || null,
      entity_role: (e.entity_role as EntityRole) || "licensed_operating",
      parent_entity_id: e.parent_entity_id || null,
      control_relation:
        (e.control_relation as ControlRelation) || "independent",
      ownership_origin: e.ownership_origin || "unknown",
      extraterritorial_flags: parseJsonArray<string>(
        e.extraterritorial_flags_json,
      ),
      ops_substance_status:
        (e.ops_substance_status as OpsSubstanceStatus) || "unknown",
      outsourcing_sla_status:
        (e.outsourcing_sla_status as OutsourcingSlaStatus) || "unknown",
      pcg_status: (e.pcg_status as PcgStatus) || "unknown",
      is_active: Number(e.is_active ?? 1) === 1,
    })),
    licenses: (records.licenses || []).map((l) => ({
      id: l.id,
      entity_id: l.entity_id || "",
      license_kind: l.license_kind || "",
      scope_desc: l.scope_desc || null,
      valid_from: l.valid_from || null,
      valid_to: l.valid_to || null,
      renewal_due_date: l.renewal_due_date || null,
      volume_cap_note: l.volume_cap_note || null,
      is_active: Number(l.is_active ?? 1) === 1,
    })),
    accounts: (records.accounts || []).map((a) => ({
      id: a.id,
      name: a.name || "",
      account_kind: a.account_kind || "unknown",
      issuer_entity_id: a.issuer_entity_id || null,
      legal_holder_entity_id: a.legal_holder_entity_id || null,
      instruction_controller_entity_id:
        a.instruction_controller_entity_id || null,
      upstream_correspondent_entity_id:
        a.upstream_correspondent_entity_id || null,
      legal_ownership_status: a.legal_ownership_status || "unknown",
      setoff_waived_status: a.setoff_waived_status || "unknown",
      channel_status: (a.channel_status as ChannelStatus) || "primary_active",
      correspondent_bank: a.correspondent_bank || null,
      clearing_network: a.clearing_network || null,
      local_licensed_partner: a.local_licensed_partner || null,
      negative_redlines: parseJsonArray<string>(a.negative_redlines_json),
      review_due_date: a.review_due_date || null,
      is_active: Number(a.is_active ?? 1) === 1,
    })),
  }
}

const UNKNOWN_DEP = new Set([
  "",
  "unknown",
  "待核",
  "待核实",
  "未知",
  "n/a",
  "tbd",
])

export function computeProfileReminders(records: Record<string, Row[]>): {
  sharedDependencyWarnings: SharedDependencyWarning[]
  expiryReminders: ExpiryReminder[]
  sharedAccountIds: Set<string>
  expiringLicenseIds: Set<string>
  expiringAccountIds: Set<string>
} {
  const activeAccounts = (records.accounts || []).filter(
    (a) => Number(a.is_active ?? 1) === 1,
  )
  const activeLicenses = (records.licenses || []).filter(
    (l) => Number(l.is_active ?? 1) === 1,
  )
  const sharedDependencyWarnings: SharedDependencyWarning[] = []
  const sharedAccountIds = new Set<string>()

  for (const field of ["correspondent_bank", "local_licensed_partner"] as const) {
    const groups = new Map<string, { display: string; accs: Row[] }>()
    for (const acc of activeAccounts) {
      const raw = (acc[field] || "").trim()
      if (!raw || UNKNOWN_DEP.has(raw.toLowerCase())) continue
      const key = raw.toLowerCase()
      const existing = groups.get(key)
      if (existing) existing.accs.push(acc)
      else groups.set(key, { display: raw, accs: [acc] })
    }
    for (const { display, accs } of groups.values()) {
      if (accs.length >= 2) {
        for (const a of accs) sharedAccountIds.add(a.id)
        sharedDependencyWarnings.push({
          code: "shared_underlying_dependency",
          label: "共用底层清算行或合作机构",
          dependency_kind: field,
          dependency_name: display,
          account_ids: accs.map((a) => a.id),
          account_names: accs.map((a) => a.name),
          message: `共用底层清算行或合作机构：${display}（涉及通道：${accs.map((a) => a.name).join("、")}）`,
        })
      }
    }
  }

  const expiryReminders: ExpiryReminder[] = []
  const expiringLicenseIds = new Set<string>()
  const expiringAccountIds = new Set<string>()
  const todayMs = new Date().setHours(0, 0, 0, 0)
  const dayMs = 86400000

  for (const lic of activeLicenses) {
    for (const field of ["renewal_due_date", "valid_to"] as const) {
      const raw = (lic[field] || "").slice(0, 10)
      if (!raw) continue
      const dt = new Date(raw + "T00:00:00").getTime()
      if (Number.isNaN(dt)) continue
      const delta = Math.round((dt - todayMs) / dayMs)
      if (delta <= 30) {
        expiringLicenseIds.add(lic.id)
        expiryReminders.push({
          label: "证照续期与协议年审提醒",
          object_type: "license",
          object_id: lic.id,
          object_name: lic.license_kind,
          date_field: field,
          due_date: raw,
          days_remaining: delta,
          expired: delta < 0,
          message: `牌照「${words[lic.license_kind] || lic.license_kind}」${field === "renewal_due_date" ? "证照续期日" : "到期日"}为 ${raw}${delta < 0 ? `（已超期 ${Math.abs(delta)} 天）` : `（距今仅剩 ${delta} 天）`}`,
        })
      }
    }
  }

  for (const acc of activeAccounts) {
    const raw = (acc.review_due_date || "").slice(0, 10)
    if (!raw) continue
    const dt = new Date(raw + "T00:00:00").getTime()
    if (Number.isNaN(dt)) continue
    const delta = Math.round((dt - todayMs) / dayMs)
    if (delta <= 30) {
      expiringAccountIds.add(acc.id)
      expiryReminders.push({
        label: "证照续期与协议年审提醒",
        object_type: "account",
        object_id: acc.id,
        object_name: acc.name,
        date_field: "review_due_date",
        due_date: raw,
        days_remaining: delta,
        expired: delta < 0,
        message: `通道「${acc.name}」协议年审日为 ${raw}${delta < 0 ? `（已超期 ${Math.abs(delta)} 天）` : `（距今仅剩 ${delta} 天）`}`,
      })
    }
  }

  return {
    sharedDependencyWarnings,
    expiryReminders,
    sharedAccountIds,
    expiringLicenseIds,
    expiringAccountIds,
  }
}

export function formatMaybeUnknown(val: unknown): string {
  if (val === null || val === undefined || val === "") return "待核实"
  if (typeof val === "boolean") return val ? "是" : "否"
  if (Array.isArray(val)) {
    return val.length ? val.map((v) => words[String(v)] || String(v)).join("、") : "待核实"
  }
  const str = String(val).trim()
  if (!str || str === "unknown" || str === "待核") return "待核实"
  return words[str] || jurisdictions[str] || str
}

export const CAPABILITY_ITEMS: { key: CapabilityKey; label: string }[] = [
  { key: "sanctions_screening", label: "制裁与名单筛查" },
  { key: "shipping_doc_screening", label: "航运与物流单证筛查" },
  { key: "cross_merchant_linkage", label: "跨商户关联穿透" },
  { key: "post_tx_category_drift", label: "交易后品类漂移监测" },
  { key: "str_reporting", label: "大额与可疑报告能力" },
]

export const CAPABILITY_STATUS_OPTIONS: {
  value: CapabilityStatus
  label: string
}[] = [
  { value: "live_unverified", label: "已上线待验证" },
  { value: "manual_review", label: "人工审核" },
  { value: "not_equipped", label: "尚未具备" },
]

export const ENTITY_ROLE_OPTIONS: { value: EntityRole; label: string }[] = [
  { value: "licensed_operating", label: "持牌展业主体" },
  { value: "group_tech_ops", label: "集团技术与运营支持主体" },
  { value: "holding_company", label: "控股或持股主体" },
  { value: "external_affiliate_ref", label: "外部关联业务方" },
]

export const CONTROL_RELATION_OPTIONS: {
  value: ControlRelation
  label: string
}[] = [
  { value: "independent", label: "独立法人" },
  { value: "holding_parent", label: "控股母公司" },
  { value: "intermediate_holding", label: "中间控股主体" },
  { value: "controlled_subsidiary", label: "控股子公司" },
  { value: "common_control", label: "同受同一控制方控制" },
  { value: "external_related", label: "外部关联方" },
]

export const CHANNEL_STATUS_OPTIONS: {
  value: ChannelStatus
  label: string
}[] = [
  { value: "primary_active", label: "可用（主用通道）" },
  { value: "verified_standby", label: "可用（备用通道）" },
  { value: "signed_unverified", label: "已签约待验证" },
]

export const words: Record<string, string> = {
  licensing_and_statutory: "牌照与法定义务",
  aml_sanctions_tbml: "反洗钱、制裁与贸易洗钱",
  correspondent_and_rail: "代理行与支付通道",
  credit_sla_and_loss: "信用、时效与资损",
  control_ops_and_governance: "运营控制与治理",
  our_licensed_entity: "我方持牌主体",
  our_non_licensed_entity: "我方非持牌主体",
  correspondent_or_partner_bank: "代理行或合作银行",
  merchant_spillover_to_psp: "商户风险传导至我方",
  hard_block: "硬阻塞",
  verify_before_launch: "上线前补证",
  commercial_mitigation: "商业缓释",
  routine_check: "办理核对",
  mlro_compliance: "合规负责人",
  rail_treasury: "通道资金",
  credit_risk: "信用风险",
  ops_audit: "运营审计",
  tax_dpo_legal: "税务与法务",
  business_owner: "业务负责人",
  streaming: "拆解事实与路径中",
  reviewing: "独立判断核验中",
  cancelled: "已中断",
  failed: "核验未完成",
  complete: "复核结束",
  control_tests: "抽样历史",
  control_impacts: "控制影响",
  upstream_gaps: "上游依赖缺口",
  public: "公开",
  internal: "内部",
  confidential: "机密",
  restricted_str: "受限",
  local_only: "仅限本地",
  manually_redacted: "人工脱敏",
  synthetic: "合成材料",
  not_built: "未建设",
  designed: "已设计",
  implemented_unverified: "已实施待核验",
  operational: "运行中",
  sampling: "抽样",
  reperformance: "重新执行",
  walkthrough: "穿行测试",
  inquiry_only: "仅询问",
  verified_effective_in_scope: "范围内有效",
  deficient: "存在缺陷",
  inconclusive: "结论不足",
  unverified: "未核验",
  verified: "已核验",
  expired: "已到期",
  withdrawn: "已撤回",
  evidence_expired: "证据已失效",
  missing_via_account: "缺少经由账户",
  missing_upstream_correspondent: "缺少上游代理行",
  unknown: "待核实",
  draft: "草稿",
  finalized: "已定稿",
  in_force: "现行有效",
  consultation: "征求意见",
  upcoming: "待生效",
  pending: "待生效",
  pending_effective: "已公布待生效",
  superseded: "已废止",
  open: "待处理",
  in_progress: "处理中",
  closed: "证据结项",
  correct_ai_error: "纠正 AI 判断",
  reassess_with_new_facts: "依据新事实重评",
  accept_lawful_residual_risk: "接受合法残余风险",
  approve_internal_policy_exception: "批准内部制度例外",
  defer_or_reject_business: "暂缓或拒绝承做",
  entities: "机构主体",
  licenses: "牌照",
  accounts: "账户",
  facts: "事实",
  flows: "路径",
  corridors: "存量业务路径",
  controls: "控制",
  evidences: "证据",
  fund_flow: "资金流",
  goods_flow: "货物流",
  contract_relation: "合同关系",
  payment_instruction: "支付指令",
  data_transfer: "数据跨境",
  control_authority: "控制与授权",
  dependency_rail: "依赖通道",
  feasible_with_conditions: "附条件可行",
  requires_partner_or_license: "需外部持牌或新牌照",
  high_friction: "高合规摩擦",
  viable: "通道常规可行",
  conditional_admission: "需银行专项准入",
  high_derisking: "高拒收冻户风险",
  review: "方案审单",
  design_sandbox: "架构沙盒",
  licensed_psp: "持牌支付机构",
  operating_entity: "运营主体",
  trade_filing_entity: "贸易备案主体",
  partner_institution: "外部合作机构",
  bank_settlement: "合作银行普通对公结算账户",
  va_segregated: "合作银行客户资金隔离专户 / VA",
  safeguarding_trust: "合作银行信托 / 法定备付金专户",
  HK_MSO: "香港海关 MSO 牌照",
  HK_SVF: "香港金管局 SVF 牌照",
  SG_MPI: "新加坡 MAS MPI 牌照",
  SG_SPI: "新加坡 MAS SPI 牌照",
  CN_PSP: "境内《支付业务许可证》",
  UK_EMI: "英国 FCA EMI 牌照",
  EU_PI: "欧盟 PSD2 PI/EMI 牌照",
  US_MSB: "美国 FinCEN MSB / 州 MTL",
  CN_1039_WZF: "历史贸易备案（非支付牌照）",
  CN: "中国大陆 (CN)",
  HK: "中国香港 (HK)",
  SG: "新加坡 (SG)",
  US: "美国 (US)",
  EU_GB: "欧盟 / 英国 (EU/GB)",
  KY_VIE: "开曼 / BVI 离岸持股架构",
  licensed_operating: "持牌展业主体",
  group_tech_ops: "集团技术与运营支持主体",
  holding_company: "控股或持股主体",
  external_affiliate_ref: "外部关联业务方",
  independent: "独立法人",
  holding_parent: "控股母公司",
  intermediate_holding: "中间控股主体",
  controlled_subsidiary: "控股子公司",
  common_control: "同受同一控制方控制",
  external_related: "外部关联方",
  local_substantive: "本地有专职团队",
  cross_border_outsourced: "由集团异地团队代管",
  missing: "未签署",
  not_applicable: "不适用",
  no_parent_guarantee: "无母公司担保连带",
  parent_guarantee_or_credit: "存在母公司担保或授信连带",
  primary_active: "可用（主用通道）",
  verified_standby: "可用（备用通道）",
  signed_unverified: "已签约待验证",
  live_unverified: "已上线待验证",
  manual_review: "人工审核",
  not_equipped: "尚未具备",
  allowed: "允许垫资",
  prohibited: "禁止垫资",
  pure_clearing_agent: "纯清算受托方",
  payee_agent: "收款代理方",
  segregated: "已约定专户隔离",
  commingled: "存在混同风险",
  waived: "银行已书面放弃抵销权",
  not_waived: "银行保留抵销权",
}

export const gateSubtitles: Record<string, string> = {
  hard_block: "禁止推进",
  verify_before_launch: "补齐前提后可做",
  commercial_mitigation: "需落实风控条款",
  routine_check: "常规核对",
}

export const liabilityPhrases: Record<string, string> = {
  our_licensed_entity: "由我方持牌主体负责",
  our_non_licensed_entity: "由我方非持牌主体负责",
  correspondent_or_partner_bank: "由合作银行侧确认",
  merchant_spillover_to_psp: "由商户配合、我方复核",
}

export const gateTitles: Record<string, string> = {
  hard_block:
    "硬阻塞：触及法定禁止或刚性制裁，不可通过商业审批或内部政策豁免",
  verify_before_launch:
    "上线前补证：关键法域、许可、主体或通道事实尚不充分，须补齐核验证据后方可放行",
  commercial_mitigation:
    "商业缓释：属可评估的商业资损或履约风险，可经授信、备线或合同安排审批缓释",
  routine_check:
    "办理核对：非阻塞常规操作复核项，可在正常办理流程中同步核对",
}

export const jurisdictions: Record<string, string> = {
  INTL: "国际标准",
  CN: "中国大陆",
  HK: "中国香港",
  SG: "新加坡",
  US: "美国",
  EU: "欧盟",
  UK: "英国",
  GB: "英国",
  AE: "阿联酋",
  KY: "开曼群岛",
  VG: "英属维尔京群岛",
}
