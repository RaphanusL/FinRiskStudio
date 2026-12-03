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
export type Status = {
  configured: boolean
  mode: string
  endpoint: string
  model: string
  masked_key: string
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
  entities: "机构主体",
  licenses: "牌照",
  accounts: "账户",
  facts: "事实",
  flows: "路径",
  corridors: "走廊",
  controls: "控制",
  evidences: "证据",
}
