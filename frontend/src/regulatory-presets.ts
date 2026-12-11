import type {
  ControlRelation,
  EntityRole,
  ProfileEntityDraft,
  ProfileLicenseDraft,
} from "./studio-api"

export const JUR_CHOICES: [string, string][] = [
  ["HK", "中国香港 (HK)"],
  ["SG", "新加坡 (SG)"],
  ["CN", "中国大陆 (CN)"],
  ["GB", "英国 (GB)"],
  ["EU", "欧盟 / 欧洲经济区 (EU)"],
  ["US", "美国 (US)"],
  ["AE", "阿联酋 (AE)"],
  ["KY", "开曼群岛 (KY)"],
  ["VG", "英属维尔京群岛 (VG)"],
]

export const ENTITY_ROLE_GUIDES: Record<
  EntityRole,
  {
    badge: string
    tone: "ok" | "warn" | "neutral"
    ruleText: string
  }
> = {
  licensed_operating: {
    badge: "持牌签约与清结算主责法人",
    tone: "ok",
    ruleText:
      "法定定位：独立对外签署支付服务协议、受托经手或指令划转客户资金，并按属地法独立承担反洗钱尽调（CDD）、可疑交易报告（STR）与备付金隔离主责；牌照权限不可借予集团内无牌关联方（禁套牌 Piggybacking）。",
  },
  group_tech_ops: {
    badge: "纯研发/运营支持 · 严禁碰钱或直签商户",
    tone: "warn",
    ruleText:
      "法定红线（《非银行支付机构监督管理条例》第 2 条及持牌外包边界）：仅按书面外包服务协议（SLA，约定服务内容与责任边界）向持牌主体提供技术或运营支持，严禁以自身名义直签支付主协议、严禁开立或控制客户资金账户。",
  },
  holding_company: {
    badge: "股权控股平台 · 不直接对外展业",
    tone: "neutral",
    ruleText:
      "法定定位：仅承担股权持有与集团治理职能，不得以控股母公司名义代签商户支付总协议或经手业务资金；须重点核查最终实控人属地，以及是否存在母公司担保或授信连带（PCG）引发跨主体风险传染。",
  },
  external_affiliate_ref: {
    badge: "外部关联方 · 独立第三方隔离",
    tone: "warn",
    ruleText:
      "法定边界（关联导流与数据保护要求）：按独立第三方业务方隔离管理，严禁共用持牌主体资金池；涉及跨主体调取商户订单或报关数据时，须取得商户明示书面授权与双边服务协议。",
  },
}

export function applyRoleDefaults(
  current: ProfileEntityDraft,
  nextRole: EntityRole,
): Partial<ProfileEntityDraft> {
  const patch: Partial<ProfileEntityDraft> = { entity_role: nextRole }
  if (nextRole === "group_tech_ops") {
    if (current.ops_substance_status === "unknown") {
      patch.ops_substance_status = "cross_border_outsourced"
    }
    if (current.outsourcing_sla_status === "not_applicable") {
      patch.outsourcing_sla_status = "unknown"
    }
  } else if (nextRole === "holding_company") {
    if (current.outsourcing_sla_status === "unknown") {
      patch.outsourcing_sla_status = "not_applicable"
    }
  } else if (nextRole === "external_affiliate_ref") {
    patch.control_relation = "external_related"
    if (current.outsourcing_sla_status === "unknown") {
      patch.outsourcing_sla_status = "not_applicable"
    }
  }
  return patch
}

export function getAllowedControlRelations(
  hasParent: boolean,
  role: EntityRole,
): { value: ControlRelation; label: string }[] {
  if (role === "external_affiliate_ref") {
    return [
      { value: "external_related", label: "外部关联方（独立第三方隔离）" },
      { value: "common_control", label: "同受同一实控人控制（独立商业主体）" },
    ]
  }
  if (!hasParent) {
    return [
      { value: "independent", label: "独立法人（无上级集团控制链）" },
      { value: "holding_parent", label: "集团顶层控股母公司" },
      { value: "common_control", label: "同受同一实控人控制（平行关联主体）" },
      { value: "external_related", label: "外部关联方" },
    ]
  }
  return [
    { value: "controlled_subsidiary", label: "控股子公司（受所选上级主体控制）" },
    {
      value: "intermediate_holding",
      label: "中间控股主体（受所选上级控制并向下持股）",
    },
    { value: "common_control", label: "同受同一控制方控制" },
    { value: "external_related", label: "外部关联方" },
  ]
}

export function normalizeControlRelation(
  hasParent: boolean,
  role: EntityRole,
  current: ControlRelation,
): ControlRelation {
  const allowed = getAllowedControlRelations(hasParent, role)
  if (allowed.some((o) => o.value === current)) return current
  if (role === "external_affiliate_ref") return "external_related"
  if (hasParent) {
    return role === "holding_company"
      ? "intermediate_holding"
      : "controlled_subsidiary"
  }
  return role === "holding_company" ? "holding_parent" : "independent"
}

export const OWNERSHIP_ORIGIN_OPTIONS: { value: string; label: string }[] = [
  { value: "unknown", label: "待核实" },
  { value: "CN", label: "中国大陆实控背景 (CN)" },
  { value: "HK", label: "中国香港实控背景 (HK)" },
  { value: "SG", label: "新加坡实控背景 (SG)" },
  {
    value: "US",
    label: "美国实控或美资控股背景 (US · 触发 OFAC US Person 延伸管辖核查)",
  },
  { value: "EU_GB", label: "欧盟 / 英国实控背景 (EU/GB)" },
  {
    value: "KY_VIE",
    label: "开曼 / BVI 红筹或离岸持股架构（最终自然人属地待穿透）",
  },
]

export const EXTRATERRITORIAL_FLAG_PRESETS: {
  tag: string
  hint: string
}[] = [
  {
    tag: "美资控股或实控人涉 US Person",
    hint: "触发 OFAC FAQ 11 美资控股境外子公司延伸适用性核查",
  },
  {
    tag: "美籍董事或审批高管参与",
    hint: "涉受限业务须评估 US Person 回避（Recusal）与系统权限隔离",
  },
  {
    tag: "涉美元代理行清算连接（CHIPS/Fedwire）",
    hint: "美元清算链触发美国一级制裁司法管辖",
  },
  {
    tag: "涉美国原产受控物项或技术再出口（EAR）",
    hint: "非美主体亦受美国出口管制再出口规则约束",
  },
  {
    tag: "涉欧盟或英国分支及清算连接",
    hint: "触发欧盟/英国制裁及 GDPR 跨境数据留存上限核查",
  },
]

export type MotherLicenseSpec = {
  code: string
  jurisdiction: string
  label: string
  shortLabel: string
  authority: string
  scopeOptions: string[]
  defaultScopes: string[]
  capPresets: string[]
  defaultCap: string | null
  statutoryBoundary: string
}

export const MOTHER_LICENSE_SPECS: MotherLicenseSpec[] = [
  {
    code: "HK_MSO",
    jurisdiction: "HK",
    label: "香港金钱服务经营者牌照（香港海关 MSO，Cap. 615）",
    shortLabel: "香港海关 MSO 牌照",
    authority: "香港海关",
    scopeOptions: [
      "跨境汇款服务（汇入/汇出/安排香港以外收款）",
      "货币兑换服务",
    ],
    defaultScopes: [
      "跨境汇款服务（汇入/汇出/安排香港以外收款）",
      "货币兑换服务",
    ],
    capPresets: [
      "无法定固定单笔上限（按合作银行书面核定额度执行）",
      "内部设定单笔大额合规升级复核阈值",
    ],
    defaultCap: "无法定固定单笔上限（按合作银行书面核定额度执行）",
    statutoryBoundary:
      "法定边界（第 615 章 / 第 584 章 / 第 163 章）：仅限持牌法人自身签约收付，严禁集团内无牌主体套牌；不含客户多用途余额留存再支用（属金管局 SVF 牌照范畴）及自有资金提前垫资放款（属放债人牌照 MLO 范畴）。",
  },
  {
    code: "HK_SVF",
    jurisdiction: "HK",
    label: "香港储值支付工具牌照（香港金管局 SVF，Cap. 584）",
    shortLabel: "香港金管局 SVF 牌照",
    authority: "香港金融管理局",
    scopeOptions: [
      "多用途储值支付工具发行与客户余额留存",
      "附属跨境汇款与金钱服务（附属于主营 SVF 业务）",
    ],
    defaultScopes: [
      "多用途储值支付工具发行与客户余额留存",
      "附属跨境汇款与金钱服务（附属于主营 SVF 业务）",
    ],
    capPresets: ["按香港金管局核准储值浮存金信托隔离方案与限额执行"],
    defaultCap: "按香港金管局核准储值浮存金信托隔离方案与限额执行",
    statutoryBoundary:
      "法定边界（第 584 章及海关牌照指引第 3.1 节）：储值浮存金须与发行人自有资金实施法定信托或专户隔离；豁免另领 MSO 牌照的前提是相关金钱服务必须附属于其主营 SVF 业务。",
  },
  {
    code: "CN_PSP",
    jurisdiction: "CN",
    label: "《支付业务许可证》（中国人民银行，《非银行支付机构监督管理条例》）",
    shortLabel: "境内《支付业务许可证》",
    authority: "中国人民银行（跨境业务受国家外汇局 / 人民银行双轨监管）",
    scopeOptions: [
      "储值账户运营Ⅰ类",
      "储值账户运营Ⅱ类",
      "支付交易处理Ⅰ类",
      "支付交易处理Ⅱ类",
    ],
    defaultScopes: ["支付交易处理Ⅰ类"],
    capPresets: [
      "外汇名录单笔上限等值 5 万美元（与合作银行核定限额取孰低）",
      "已获外汇局专项批复提高单笔限额（以批复与合作银行核定孰低为准）",
      "仅限境内人民币业务（未登记跨境外汇名录）",
    ],
    defaultCap: null,
    statutoryBoundary:
      "法定边界（《非银行支付机构监督管理条例》及汇发〔2019〕13号第 5、24、25、35 条）：母牌照仅授予境内人民币支付资质，开展跨境外汇须在下方面板勾选「外汇业务名录登记」具体核准子项，开展跨境人民币须通过境内合作银行完成人行备案（银发〔2022〕139号）；除退款外严禁轧差净额结算，严禁在境外开立外汇备付金账户；2026-11 拓展 1039/外综服仍属征求意见稿，不作现行授权。",
  },
  {
    code: "SG_MPI",
    jurisdiction: "SG",
    label: "新加坡大型支付机构牌照（MAS MPI，《支付服务法》PSA）",
    shortLabel: "新加坡 MAS MPI 牌照",
    authority: "新加坡金融管理局 (MAS)",
    scopeOptions: [
      "跨境汇款服务 (Cross-border Money Transfer)",
      "境内汇款服务 (Domestic Money Transfer)",
      "账户发行服务 (Account Issuance)",
      "商户收单服务 (Merchant Acquisition)",
      "电子货币发行 (E-money Issuance)",
    ],
    defaultScopes: [
      "跨境汇款服务 (Cross-border Money Transfer)",
      "账户发行服务 (Account Issuance)",
    ],
    capPresets: [
      "不受 SPI 月均 300 万新元总量上限约束（须履行 MPI 备付金保障）",
    ],
    defaultCap:
      "不受 SPI 月均 300 万新元总量上限约束（须履行 MPI 备付金保障）",
    statutoryBoundary:
      "法定边界（新加坡 PSA 第 23 条）：MPI 在途与客户留存资金须通过认可银行信托专户、法定隔离账户或银行担保函履行 Safeguarding 法定保障。",
  },
  {
    code: "SG_SPI",
    jurisdiction: "SG",
    label: "新加坡标准支付机构牌照（MAS SPI，《支付服务法》PSA）",
    shortLabel: "新加坡 MAS SPI 牌照",
    authority: "新加坡金融管理局 (MAS)",
    scopeOptions: [
      "跨境汇款服务 (Cross-border Money Transfer)",
      "境内汇款服务 (Domestic Money Transfer)",
      "账户发行服务 (Account Issuance)",
      "商户收单服务 (Merchant Acquisition)",
      "电子货币发行 (E-money Issuance)",
    ],
    defaultScopes: ["跨境汇款服务 (Cross-border Money Transfer)"],
    capPresets: [
      "法定月均支付流水上限：单一服务 300 万新元 / 两项及以上合计 600 万新元",
    ],
    defaultCap:
      "法定月均支付流水上限：单一服务 300 万新元 / 两项及以上合计 600 万新元",
    statutoryBoundary:
      "法定红线（新加坡 PSA）：SPI 受单一支付服务月均 300 万新元、两项及以上月均 600 万新元及电子货币日均 500 万新元刚性上限约束，临近阈值须提前申请升级 MPI。",
  },
  {
    code: "UK_EMI",
    jurisdiction: "GB",
    label: "英国电子货币机构牌照（FCA EMI，EMRs 2011）",
    shortLabel: "英国 FCA EMI 牌照",
    authority: "英国金融行为监管局 (FCA)",
    scopeOptions: [
      "电子货币发行与赎回",
      "跨境支付与汇款交易执行",
      "支付账户开立与商户收单",
    ],
    defaultScopes: ["电子货币发行与赎回", "跨境支付与汇款交易执行"],
    capPresets: ["须落实认可银行 Safeguarding 隔离专户与无抵销权确认函"],
    defaultCap: "须落实认可银行 Safeguarding 隔离专户与无抵销权确认函",
    statutoryBoundary:
      "法定边界（FCA EMRs 2011）：客户相关资金须在收款次营业日结束前划入 Safeguarding 法定隔离账户，不得与机构自有运营资金混同。",
  },
  {
    code: "EU_PI",
    jurisdiction: "EU",
    label: "欧盟支付机构 / 电子货币机构牌照（PSD2 PI / EMI）",
    shortLabel: "欧盟 PSD2 PI/EMI 牌照",
    authority: "欧盟成员国金融监管当局",
    scopeOptions: [
      "跨境支付交易执行与汇款服务",
      "支付账户运营与资金收付",
      "商户收单服务",
      "电子货币发行（仅限持 EMI 资质）",
    ],
    defaultScopes: ["跨境支付交易执行与汇款服务", "支付账户运营与资金收付"],
    capPresets: ["仅限持牌母国及已完成 EEA 通行证（Passporting）通知国展业"],
    defaultCap: "仅限持牌母国及已完成 EEA 通行证（Passporting）通知国展业",
    statutoryBoundary:
      "法定边界（PSD2 / EMD2）：仅限在持牌母国及已完成 EEA Passporting 备案的成员国向当地商户主动招揽展业。",
  },
  {
    code: "US_MSB",
    jurisdiction: "US",
    label: "美国联邦 FinCEN MSB 登记（及州汇款牌照 MTL 准入）",
    shortLabel: "美国 FinCEN MSB / 州 MTL",
    authority: "美国 FinCEN 及各州金融监管部门",
    scopeOptions: [
      "联邦 FinCEN MSB 登记 + 已持目标展业州汇款牌照（MTL）",
      "联邦 FinCEN MSB 登记 + 依托美国持牌商业银行 FBO 通道合规合作",
      "仅完成联邦 FinCEN MSB 登记（各州 MTL 覆盖与银行豁免待核实）",
    ],
    defaultScopes: [
      "仅完成联邦 FinCEN MSB 登记（各州 MTL 覆盖与银行豁免待核实）",
    ],
    capPresets: [
      "禁止在未持州 MTL 且无持牌银行合规通道的美国州份直签或触碰客资",
    ],
    defaultCap:
      "禁止在未持州 MTL 且无持牌银行合规通道的美国州份直签或触碰客资",
    statutoryBoundary:
      "法定红线（美国 BSA 及各州汇款法）：联邦 FinCEN MSB 登记绝不等同于各州汇款牌照（MTL）；未获州牌且无合规持牌银行赞助直营资金收付触及联邦及州刑事重罪。",
  },
]

export const MOTHER_LICENSE_BY_CODE = new Map(
  MOTHER_LICENSE_SPECS.map((s) => [s.code, s]),
)

export function getGroupedLicensesForJurisdiction(
  entityJur: string | null | undefined,
): {
  recommended: MotherLicenseSpec[]
  others: MotherLicenseSpec[]
} {
  const jur = (entityJur || "").trim().toUpperCase()
  const normJur = jur === "UK" ? "GB" : jur
  if (!normJur) {
    return { recommended: MOTHER_LICENSE_SPECS, others: [] }
  }
  const recommended = MOTHER_LICENSE_SPECS.filter(
    (s) => s.jurisdiction === normJur,
  )
  const others = MOTHER_LICENSE_SPECS.filter((s) => s.jurisdiction !== normJur)
  return recommended.length > 0
    ? { recommended, others }
    : { recommended: MOTHER_LICENSE_SPECS, others: [] }
}

export function defaultLicenseForEntity(
  entity: ProfileEntityDraft | undefined,
  entityKey: string,
): ProfileLicenseDraft {
  const { recommended } = getGroupedLicensesForJurisdiction(
    entity?.jurisdiction,
  )
  const spec = recommended[0] || MOTHER_LICENSE_SPECS[0]
  if (spec.code === "CN_PSP") {
    const parsed: CnPspAddonState = {
      baseTypes: ["支付交易处理Ⅰ类"],
      fxStatus: "unknown",
      fxScopes: [],
      rmbStatus: "unknown",
    }
    return {
      ref: `@lic_${Math.random().toString(36).slice(2, 8)}`,
      entity_id: entityKey,
      license_kind: "CN_PSP",
      scope_desc: serializeCnPspScope(parsed),
      valid_from: null,
      valid_to: null,
      renewal_due_date: null,
      volume_cap_note: null,
      is_active: true,
    }
  }
  return {
    ref: `@lic_${Math.random().toString(36).slice(2, 8)}`,
    entity_id: entityKey,
    license_kind: spec.code,
    scope_desc: spec.defaultScopes.join("、"),
    valid_from: null,
    valid_to: null,
    renewal_due_date: null,
    volume_cap_note: spec.defaultCap,
    is_active: true,
  }
}

export function checkLicenseEntityWarning(
  licenseKind: string,
  entity: ProfileEntityDraft | undefined,
): string | null {
  if (!entity) return null
  if (entity.entity_role === "group_tech_ops") {
    return "合规红线冲突：该主体在步骤 1 定位为「集团技术与运营支持主体」（非持牌外包角色），严禁挂靠金融支付牌照或经手客户资金；请切换为实际持牌法人，或返回修正该主体的职责定位。"
  }
  if (entity.entity_role === "external_affiliate_ref") {
    return "合规边界提示：该主体定位为「外部关联业务方」（独立第三方），不应混入我方集团持牌展业资质。"
  }
  const spec = MOTHER_LICENSE_BY_CODE.get(licenseKind)
  const entJur = (entity.jurisdiction || "").toUpperCase()
  const normEntJur = entJur === "UK" ? "GB" : entJur
  if (spec && normEntJur && spec.jurisdiction !== normEntJur) {
    return `属地错配提示：主体「${entity.name || "未命名"}」注册法域为 ${normEntJur}，而所选牌照属 ${spec.jurisdiction} 监管法域；除非属法定获批的境外分支机构直接持牌，否则严禁跨法域关联公司套牌展业。`
  }
  if (entity.entity_role === "holding_company") {
    return "角色核对提示：该主体定位为「控股或持股主体」，若其实际持牌对外签约收付，建议在集团主体中将其职责定位改为「持牌展业主体」。"
  }
  return null
}

// Structured embedded state for China 《支付业务许可证》 + FX Directory + Cross-border RMB filing
export type CnPspAddonState = {
  baseTypes: string[]
  fxStatus: "unknown" | "unregistered" | "registered"
  fxScopes: string[]
  rmbStatus: "unknown" | "unfiled" | "filed_via_bank"
}

export const CN_FX_SCOPE_OPTIONS = [
  "货物贸易-跨境电商",
  "服务贸易（留学/机酒/会展等）",
  "货物贸易专项核准（一般贸易/特定场景）",
] as const

export function parseCnPspScope(rawScope: string | null | undefined): CnPspAddonState {
  const text = (rawScope || "").trim()
  if (!text) {
    return {
      baseTypes: ["支付交易处理Ⅰ类"],
      fxStatus: "unknown",
      fxScopes: [],
      rmbStatus: "unknown",
    }
  }
  const baseCandidates = [
    "储值账户运营Ⅰ类",
    "储值账户运营Ⅱ类",
    "支付交易处理Ⅰ类",
    "支付交易处理Ⅱ类",
  ]
  const baseTypes = baseCandidates.filter((b) => text.includes(b))
  if (baseTypes.length === 0 && /非银行支付|互联网支付|支付交易/.test(text)) {
    baseTypes.push("支付交易处理Ⅰ类")
  }

  let fxStatus: CnPspAddonState["fxStatus"] = "unknown"
  if (/外汇名录登记：未登记|未登记跨境外汇|仅限境内人民币/.test(text)) {
    fxStatus = "unregistered"
  } else if (/外汇名录登记：已登记|外汇名录业务|跨境外汇名录/.test(text)) {
    fxStatus = "registered"
  }

  const fxScopes: string[] = []
  if (text.includes("货物贸易-跨境电商") || text.includes("跨境电商")) {
    fxScopes.push("货物贸易-跨境电商")
  }
  if (text.includes("服务贸易")) {
    fxScopes.push("服务贸易（留学/机酒/会展等）")
  }
  if (text.includes("一般贸易") || text.includes("专项核准")) {
    fxScopes.push("货物贸易专项核准（一般贸易/特定场景）")
  }
  if (fxStatus === "registered" && fxScopes.length === 0) {
    fxScopes.push("货物贸易-跨境电商")
  }

  let rmbStatus: CnPspAddonState["rmbStatus"] = "unknown"
  if (/跨境人民币备案：未备案/.test(text)) {
    rmbStatus = "unfiled"
  } else if (/跨境人民币备案：已通过合作银行备案|已通过境内合作银行|139号/.test(text)) {
    rmbStatus = "filed_via_bank"
  }

  return { baseTypes, fxStatus, fxScopes, rmbStatus }
}

export function serializeCnPspScope(state: CnPspAddonState): string {
  const bases =
    state.baseTypes.length > 0 ? state.baseTypes.join("、") : "基础业务分类待核实"
  const fxPart =
    state.fxStatus === "unregistered"
      ? "外汇名录登记：未登记（仅限境内人民币）"
      : state.fxStatus === "registered"
        ? `外汇名录登记：已登记（${state.fxScopes.length ? state.fxScopes.join("、") : "具体核准子项待核实"}）`
        : "外汇名录登记：待核实"
  const rmbPart =
    state.rmbStatus === "unfiled"
      ? "跨境人民币备案：未备案"
      : state.rmbStatus === "filed_via_bank"
        ? "跨境人民币备案：已通过合作银行备案"
        : "跨境人民币备案：待核实"
  return `${bases}；${fxPart}；${rmbPart}`
}

export function parseStandardLicenseScopes(
  spec: MotherLicenseSpec,
  rawScope: string | null | undefined,
): { selected: string[]; extraNote: string } {
  const text = (rawScope || "").trim()
  if (!text) return { selected: [], extraNote: "" }
  // Backward compatibility for legacy preset string "货币兑换及跨境汇款服务" or "跨境汇款及受规管支付服务"
  const selected: string[] = []
  for (const opt of spec.scopeOptions) {
    const shortKey = opt.split(/[（(]/)[0].trim()
    if (
      text.includes(opt) ||
      (shortKey.length >= 3 && text.includes(shortKey)) ||
      (spec.code === "HK_MSO" &&
        opt.startsWith("跨境汇款") &&
        /跨境汇款|汇款服务/.test(text)) ||
      (spec.code === "HK_MSO" &&
        opt.startsWith("货币兑换") &&
        /货币兑换/.test(text))
    ) {
      selected.push(opt)
    }
  }
  const parts = text
    .split(/[、；;，,]/)
    .map((s) => s.trim())
    .filter(Boolean)
  const leftovers = parts.filter((p) => {
    if (p === "货币兑换及跨境汇款服务" || p === "跨境汇款及受规管支付服务") {
      return false
    }
    return !spec.scopeOptions.some((opt) => {
      const shortKey = opt.split(/[（(]/)[0].trim()
      return p === opt || opt.includes(p) || (shortKey.length >= 3 && p.includes(shortKey))
    })
  })
  return { selected, extraNote: leftovers.join("、") }
}

// Step 3: Bank Account & Clearing Channel presets
export const ACCOUNT_KIND_OPTIONS: { value: string; label: string }[] = [
  {
    value: "va_segregated",
    label: "合作银行客户资金隔离专户 / 主户+VA 分账体系（Safeguarding）",
  },
  {
    value: "safeguarding_trust",
    label: "合作银行信托专户 / 法定备付金集中存管户（Trust / 备付金专户）",
  },
  {
    value: "bank_settlement",
    label: "合作银行普通对公结算账户（一般结算户，禁混同留存客资）",
  },
  { value: "unknown", label: "待核实" },
]

export const SETTLEMENT_CURRENCIES = [
  "USD",
  "EUR",
  "HKD",
  "CNH",
  "CNY",
  "SGD",
  "GBP",
  "AED",
] as const

export function extractAccountCurrencies(name: string): string[] {
  const upper = (name || "").toUpperCase()
  return SETTLEMENT_CURRENCIES.filter((c) =>
    new RegExp(`(?<![A-Z])${c}(?![A-Z])`).test(upper),
  )
}

export function toggleCurrencyInAccountName(
  currentName: string,
  currency: string,
): string {
  const existing = extractAccountCurrencies(currentName)
  const nextList = existing.includes(currency)
    ? existing.filter((c) => c !== currency)
    : [...existing, currency]
  const stripped = (currentName || "")
    .replace(
      /[（(]\s*(?:(?:USD|EUR|HKD|CNH|CNY|SGD|GBP|AED)[\s/,、·-]*)+[）)]\s*$/i,
      "",
    )
    .trim()
  const base = stripped || "合作银行结算户"
  return nextList.length > 0 ? `${base}（${nextList.join("/")}）` : stripped
}

export const CLEARING_NETWORK_OPTIONS: {
  code: string
  label: string
  usNexus?: boolean
}[] = [
  { code: "SWIFT", label: "SWIFT（跨境电汇报文）" },
  {
    code: "CHIPS/Fedwire",
    label: "CHIPS / Fedwire（美元清算·触发美方司法管辖）",
    usNexus: true,
  },
  { code: "CIPS", label: "CIPS（人民币跨境清算）" },
  { code: "HK FPS/CHATS", label: "HK FPS / CHATS（香港本地即时清算）" },
  { code: "SG FAST/MEPS+", label: "SG FAST / MEPS+（新加坡本地清算）" },
  { code: "SEPA", label: "SEPA（欧元区清算）" },
  { code: "UK FPS/CHAPS", label: "UK FPS / CHAPS（英国本地清算）" },
]

export function parseClearingNetworks(raw: string | null | undefined): string[] {
  if (!raw) return []
  return raw
    .split(/[\s,，、;；]+/)
    .map((s) => s.trim())
    .filter(Boolean)
    .reduce<string[]>((acc, tok) => {
      // Re-join known slash pairs like "CHIPS/Fedwire", "HK FPS/CHATS"
      const matched = CLEARING_NETWORK_OPTIONS.find(
        (o) =>
          o.code.toLowerCase() === tok.toLowerCase() ||
          raw.toLowerCase().includes(o.code.toLowerCase()),
      )
      if (matched && !acc.includes(matched.code)) acc.push(matched.code)
      else if (
        !CLEARING_NETWORK_OPTIONS.some((o) =>
          o.code.toLowerCase().split(/[\s/]+/).includes(tok.toLowerCase()),
        ) &&
        !acc.includes(tok)
      ) {
        acc.push(tok)
      }
      return acc
    }, [])
}

export function toggleClearingNetwork(
  raw: string | null | undefined,
  code: string,
): string | null {
  const current = parseClearingNetworks(raw)
  const next = current.includes(code)
    ? current.filter((x) => x !== code)
    : [...current, code]
  return next.length > 0 ? next.join(" · ") : null
}

export const CORRESPONDENT_PRESETS = [
  { value: "unknown", label: "待核实" },
  { value: "开户行本行直清", label: "开户行本行直清（无外部中转代理行）" },
  { value: "美元代理行（具体行名待核）", label: "经外部美元中转行清算（行名待核）" },
] as const

export const BANK_OBO_RESTRICTION_TAG =
  "银行尚未书面准入第三方代收代付（仅普通自营对公收付）"
export const BANK_OBO_VERIFIED_NOTE = "已获合作银行书面准入第三方代收代付"

export type BankOboPosture = "unknown" | "obo_approved" | "self_only_restricted"

export function getBankOboPosture(redlines: string[]): BankOboPosture {
  if (redlines.includes(BANK_OBO_RESTRICTION_TAG)) return "self_only_restricted"
  if (redlines.includes(BANK_OBO_VERIFIED_NOTE)) return "obo_approved"
  return "unknown"
}

export function applyBankOboPosture(
  redlines: string[],
  posture: BankOboPosture,
): string[] {
  const filtered = redlines.filter(
    (r) => r !== BANK_OBO_RESTRICTION_TAG && r !== BANK_OBO_VERIFIED_NOTE,
  )
  if (posture === "self_only_restricted") {
    return [BANK_OBO_RESTRICTION_TAG, ...filtered]
  }
  if (posture === "obo_approved") {
    return [BANK_OBO_VERIFIED_NOTE, ...filtered]
  }
  return filtered
}

export const REDLINE_PRESETS = [
  "禁止俄白涉敏贸易",
  "禁止加密资产/稳定币结算",
  "禁止第三方无贸易背景代付",
  "禁止受制裁法域及船只转口",
  "禁止高敏两用物项未报备结算",
  "禁止大额现金贵金属交收",
]
