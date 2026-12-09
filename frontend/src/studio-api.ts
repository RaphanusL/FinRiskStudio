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
  if (!response.ok) throw Error((await response.json()).detail || "请求失败")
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
export type Workspace = { id: string; name: string; is_default?: number }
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
export type Cards = {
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
}
export type Session = {
  id: string
  title: string
  workspace_id: string | null
  session_mode?: SessionMode
  sandbox_overlay_json?: string | null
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
        hypothetical_jurisdictions: Array.isArray(parsed.hypothetical_jurisdictions)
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
  complete: "核验完成",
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
  unknown: "待核",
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
  approve_internal_policy_exception: "批准内部政策例外",
  defer_or_reject_business: "暂缓或拒绝业务",
  entities: "机构主体",
  licenses: "牌照",
  accounts: "账户",
  facts: "事实",
  flows: "路径",
  corridors: "走廊",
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
  bank_settlement: "合作银行结算账户",
  va_segregated: "合作银行隔离专户 / VA",
  HK_MSO: "香港 MSO",
  SG_MPI: "新加坡 MPI",
  SG_SPI: "新加坡 SPI",
  CN_PSP: "境内支付牌照",
  CN_1039_WZF: "外综服 / 1039 备案",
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
  hard_block: "硬阻塞：触及法定禁止或刚性制裁，不可通过商业审批或内部政策豁免",
  verify_before_launch: "上线前补证：关键法域、许可、主体或通道事实尚不充分，须补齐核验证据后方可放行",
  commercial_mitigation: "商业缓释：属可评估的商业资损或履约风险，可经授信、备线或合同安排审批缓释",
  routine_check: "办理核对：非阻塞常规操作复核项，可在正常办理流程中同步核对",
}

export const jurisdictions: Record<string, string> = {
  INTL: "国际标准",
  CN: "中国大陆",
  HK: "中国香港",
  SG: "新加坡",
  US: "美国",
  EU: "欧盟",
  UK: "英国",
}
