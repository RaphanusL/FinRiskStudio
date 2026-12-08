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
  risk_domain: string
  liability_bearer: string
  gate_effect: string
  owner_role: string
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
}
export type Turn = {
  id: string
  question: string
  answer: string
  state: string
  review_json: string | null
}
export type Session = { id: string; title: string; workspace_id: string | null }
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
  streaming: "快答中",
  reviewing: "深度复核中",
  cancelled: "已中断",
  failed: "复核未完成",
  complete: "已复核",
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
