import { useEffect, useMemo, useRef, useState } from "react"
import {
  Workflow,
  SquarePen,
  Activity,
  ArrowUp,
  Copy,
  Check,
  Pencil,
  Trash2,
  SlidersHorizontal,
  GitBranch,
  Layers,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  AlertTriangle,
  CalendarClock,
  ShieldAlert,
  Building2,
  Maximize2,
  Minimize2,
  Plus,
} from "lucide-react"
import { Button } from "./components/ui/button"
import { Modal } from "./components/ui/dialog"
import { CustomSelect } from "./components/ui/select"
import { DatePicker } from "./components/ui/date-picker"
import { EditDialog, items, type Editor } from "./Governance"
import { Assessments } from "./Assessments"
import { Archive, Library } from "./WorkspaceData"
import { PrivateKnowledge } from "./PrivateKnowledge"
import { RegWatch } from "./RegWatch"
import { ModelDialog } from "./ModelDialog"
import { SafeMarkdown } from "./SafeMarkdown"
import { Graph } from "./Graph"
import { OnboardingWizard } from "./OnboardingWizard"
import { ProfileDiffModal } from "./ProfileDiffModal"
import type { GraphDetail, Link, Party } from "./graph-data"
import {
  api,
  computeProfileReminders,
  errText,
  gateSubtitles,
  gateTitles,
  liabilityPhrases,
  parseJsonArray,
  recordsToDraft,
  words,
  DEFAULT_SANDBOX_OVERLAY,
  parseSandboxOverlay,
  type AppliedPolicy,
  type ProfileDiffPreview,
  type ProfileDraftPayload,
  type ProposalRoute,
  type Session,
  type SessionMode,
  type SandboxOverlay,
  type OptionCard,
  type TurnTopology,
  type Workspace,
  type RuntimeIdentity,
  type Status,
  type Snapshot,
  type Row,
  type Turn,
  type Cards,
} from "./studio-api"

const PRESET_JURISDICTIONS = ["SG", "EU", "US", "CN", "GB", "AE"] as const

type ExampleScenario = {
  id: string
  title: string
  mode: SessionMode
  summary: string
  prompt: string
}

const EXAMPLE_SCENARIOS: ExampleScenario[] = [
  {
    id: "trade-review",
    title: "常规货物贸易跨境收结汇核验",
    mode: "review",
    summary: "一般贸易 0110 出口货款经境外持牌主体代收后直付境内出口商同名银行账户。",
    prompt:
      "某境内出口贸易商以一般贸易（0110）方式向欧盟买方出口家用电器，具备完整买卖合同、商业发票、报关单与海运提单，由香港 MSO 主体代收买方电汇货款后，直接向境内出口商同名商业银行外汇账户划付货款并由出口商自行结汇。请核验我方承做边界、常规核对要点及主要风险。",
  },
  {
    id: "market-procurement-1039",
    title: "1039 市场采购委托报关收汇主体错配核验",
    mode: "review",
    summary: "市场经营户委托第三方报关出口、以个体户自身名义在银行收汇（汇发〔2023〕28号例外核查）。",
    prompt:
      "义乌市场采购贸易（1039）个体工商户委托备案外贸公司代理报关出口日用百货至中东买方，报关单经营单位为代理报关行，买方将美元货款汇入我方香港 MSO 收款户后，拟直付该市场经营户在境内合作银行开立的同名外汇结算账户。请核验主体不一致是否触碰买单出口红线、我方准入前提及必查材料。",
  },
  {
    id: "mso-sandbox",
    title: "单一香港 MSO 资质下的跨境合作架构比选",
    mode: "design_sandbox",
    summary: "在现有单牌照边界内，对比合作银行隔离专户与外部持牌机构分段协作路径。",
    prompt:
      "我方目前仅持有香港 MSO 牌照，拟服务跨境电商卖家承接欧洲与东南亚终端买方电汇货款并回款至中国大陆境内供货商。在不新申请未覆盖法域牌照的前提下，请基于合作银行隔离专户 / VA、外部持牌机构分段协作及贸易合同衔接，对比可落地的合规资金编排架构。",
  },
  {
    id: "high-risk-sandbox",
    title: "高敏感品类跨境收款通道准入与风险隔离设计",
    mode: "design_sandbox",
    summary: "针对二手机械设备出口场景，设计兼顾银行通道准入与资金风险隔离的合规方案。",
    prompt:
      "拟承接二手机械设备出口跨境收款业务，买方位于东南亚及中东地区，单笔金额较高且合作银行对二手设备及转口贸易审查严格。请设计兼顾银行通道准入、在途资金隔离与拒付/冻户风险缓释的合规架构方案，并列出必须规避的合规红线。",
  },
]

const REVIEW_ELEMENT_CHIPS: {
  id: string
  label: string
  detect: RegExp
  snippet: string
}[] = [
  {
    id: "trade_mode",
    label: "贸易监管方式",
    detect: /0110|1039|9610|9710|9810|一般贸易|市场采购|转口|跨境电商|离岸/,
    snippet: "【贸易方式：0110 一般贸易 / 1039 市场采购】",
  },
  {
    id: "fund_settlement",
    label: "资金链与结汇落点",
    detect: /代收|电汇|同名|结汇|外汇账户|外汇户|隔离专户|VA|原币|划付/,
    snippet:
      "【资金链与结汇端：买方电汇 → 我方持牌收款户 → 境内出口商同名商业银行外汇户自行结汇】",
  },
  {
    id: "goods_route",
    label: "物理货流与品类",
    detect: /直发|海运|空运|转运|过境|提单|报关单|家电|机械|电子|贵金属|百货/,
    snippet: "【物理货流与品类：境内港口直发买方目的港（非经港卸货转运），普货品类且单证齐全】",
  },
  {
    id: "decision_action",
    label: "本次拟决定动作",
    detect: /核验|准入|立项|放款|承做|止付|退汇|宣传|解付|开通/,
    snippet: "【拟定动作：核验我方承做边界、单笔核对要点及在途资金风险】",
  },
]

function flowKindToLayer(flowKind: string): Link["layer"] {
  if (flowKind === "fund_flow") return "资金"
  if (flowKind === "goods_flow") return "货流"
  return "控制"
}

function cleanClientTopoName(raw: string): {
  cleanName: string
  extractedTradeTag: string
} {
  let text = (raw || "").trim()
  let extractedTradeTag = ""
  const commaMatch = text.match(/^([^，,()（）]+)[，,]\s*(.+)$/)
  if (commaMatch) {
    const [, head, tail] = commaMatch
    if (/0110|1039|9610|9710|9810|一般贸易|市场采购|跨境电商|转口/.test(tail)) {
      extractedTradeTag = tail.trim()
      text = head.trim()
    }
  }
  text = text
    .replace(
      /[（(][^()（）]{0,24}(?:自行结汇|银行端结汇|原币入账|待核实)[^()（）]{0,12}[）)]/g,
      "",
    )
    .replace(
      /[（(]?\s*同名(?:商业)?(?:银行)?外汇(?:结算)?(?:账户|户)\s*[）)]?/g,
      "（同名银行外汇户）",
    )
    .replace(/（+([^（）]+)）+/g, "（$1）")
    .trim()
  return { cleanName: text, extractedTradeTag }
}

const PURE_REGION_TO_BUYER: Record<string, string> = {
  欧盟: "欧盟买方",
  欧洲: "欧洲买方",
  东南亚: "东南亚买方",
  中东: "中东买方",
  美国: "美国买方",
  英国: "英国买方",
  德国: "德国买方",
}

function buildTopologyFixture(
  topology: TurnTopology | null | undefined,
  contextLabel: string,
  idPrefix: string,
): { nodes: Party[]; links: Link[] } {
  const rawNodes = topology?.nodes || []
  const rawEdges = topology?.edges || []

  // Self-heal legacy / noisy topologies (e.g. "欧盟，0110 一般贸易" or split "境内出口商" vs "境内出口商同名商业银行外汇账户")
  const idRemap = new Map<string, string>()
  const extractedEdgeTagByNode = new Map<string, string>()
  const dedupedNodes: {
    id: string
    name: string
    role: string
    jurisdiction?: string | null
    is_hypothetical: boolean
  }[] = []

  for (const n of rawNodes) {
    const { cleanName, extractedTradeTag } = cleanClientTopoName(n.name)
    if (extractedTradeTag) {
      extractedEdgeTagByNode.set(n.id, extractedTradeTag)
    }
    if (!cleanName || /^(?:0110|1039|一般贸易|市场采购)$/.test(cleanName)) {
      continue
    }
    const regionBuyer = PURE_REGION_TO_BUYER[cleanName]
    const existing = dedupedNodes.find((cand) => {
      if (cand.name.toLowerCase() === cleanName.toLowerCase()) return true
      if (
        regionBuyer &&
        (cand.name.includes("买方") || (cand.role || "").includes("买方")) &&
        (!n.jurisdiction || !cand.jurisdiction || n.jurisdiction === cand.jurisdiction)
      ) {
        return true
      }
      if (
        (cleanName.includes("买方") || (n.role || "").includes("买方")) &&
        PURE_REGION_TO_BUYER[cand.name]
      ) {
        return true
      }
      // Merge "境内出口商" with "境内出口商（同名银行外汇户）"
      const isSellerA = /出口商|出口贸易商|供货商|供货方/.test(cleanName) && !/MSO|MPI|支付机构/i.test(cleanName)
      const isSellerB = /出口商|出口贸易商|供货商|供货方/.test(cand.name) && !/MSO|MPI|支付机构/i.test(cand.name)
      if (isSellerA && isSellerB) {
        const baseA = cleanName.replace(/（[^（）]*）|\([^()]*\)|同名.*|银行.*|外汇.*/g, "").trim()
        const baseB = cand.name.replace(/（[^（）]*）|\([^()]*\)|同名.*|银行.*|外汇.*/g, "").trim()
        if (baseA && baseB && (baseA === baseB || baseA.includes(baseB) || baseB.includes(baseA))) {
          return true
        }
      }
      return false
    })

    if (existing) {
      idRemap.set(n.id, existing.id)
      if (!n.is_hypothetical) existing.is_hypothetical = false
      if (cleanName.length > existing.name.length && cleanName.includes("（")) {
        existing.name = cleanName
      }
      continue
    }

    const finalName = regionBuyer || cleanName
    idRemap.set(n.id, n.id)
    dedupedNodes.push({
      id: n.id,
      name: finalName,
      role: n.role || (regionBuyer ? "境外买方/付款方" : ""),
      jurisdiction: n.jurisdiction,
      is_hypothetical: Boolean(n.is_hypothetical),
    })
  }

  const nodes: Party[] = dedupedNodes.map((n) => ({
    id: n.id,
    name: n.name,
    code: [
      n.is_hypothetical ? "对话提及" : "已建档",
      n.jurisdiction,
      n.role || "参与主体",
    ]
      .filter(Boolean)
      .join(" · "),
    hypothetical: Boolean(n.is_hypothetical),
    detail: {
      title: n.name,
      records: [
        [
          "节点来源",
          n.is_hypothetical
            ? "对话提及或拟接入主体（未写入正式档案）"
            : "已建档机构主体 / 账户",
        ],
        ["业务角色", n.role || "待核实"],
        ["所属法域", n.jurisdiction || "待核实"],
        ["所属视图", contextLabel],
      ],
    },
  }))

  const nodeById = new Map(dedupedNodes.map((n) => [n.id, n]))
  const seenEdgeKeys = new Set<string>()
  const links: Link[] = []

  rawEdges.forEach((e, idx) => {
    const srcId = idRemap.get(e.source)
    const dstId = idRemap.get(e.target)
    if (!srcId || !dstId || srcId === dstId) return
    const srcNode = nodeById.get(srcId)
    const dstNode = nodeById.get(dstId)
    if (!srcNode || !dstNode) return
    const layer = flowKindToLayer(e.flow_kind)
    const dedupKey = `${srcId}->${dstId}:${layer}`
    if (seenEdgeKeys.has(dedupKey)) return
    seenEdgeKeys.add(dedupKey)

    const flowLabel = words[e.flow_kind] || e.flow_kind
    const tradeHint =
      extractedEdgeTagByNode.get(e.target) ||
      extractedEdgeTagByNode.get(e.source) ||
      ""
    let action = (e.label || "").trim()
    if (!action || action === "资金划付" || action === "跨境资金流") {
      if (srcNode.name.includes("买方") || srcNode.role.includes("买方")) {
        action = "买方电汇货款"
      } else if (/同名|出口商|供货|商户/.test(dstNode.name)) {
        action = "代收直付同名外汇户"
      } else {
        action = "跨境资金划付"
      }
    } else if (action === "货物流向" && tradeHint) {
      action = `${tradeHint}直发`
    }
    const routeLabel = `${srcNode.name} → ${dstNode.name}`
    const isHyp = Boolean(
      e.is_hypothetical || srcNode.is_hypothetical || dstNode.is_hypothetical,
    )
    links.push({
      id: e.id || `${idPrefix}-edge-${idx}`,
      from: srcId,
      to: dstId,
      layer,
      routeLabel,
      actionLabel: action,
      title: `${routeLabel}（${action}）`,
      evidence: `${flowLabel} · ${action} · ${isHyp ? "实时拆解/拟议路径（未入账）" : "已建档路径"}`,
      hypothetical: isHyp,
    })
  })
  return { nodes, links }
}

function buildPreviewFixture(option: OptionCard): { nodes: Party[]; links: Link[] } {
  return buildTopologyFixture(
    option.preview_topology,
    `${option.option_id} · ${option.title}`,
    option.option_id,
  )
}

function buildWorkspaceFixture(records: Record<string, Row[]>): {
  nodes: Party[]
  links: Link[]
} {
  const entities = records.entities || []
  const accounts = records.accounts || []
  const licenses = records.licenses || []
  const nodes: Party[] = [...entities, ...accounts].map((r) => {
    const rawKind = r.entity_kind || r.account_kind || ""
    const kindLabel =
      rawKind === "unknown" ? "类型待核" : words[rawKind] || rawKind || "主体"
    return {
      id: r.id,
      name: r.name,
      code: kindLabel,
      hypothetical: false,
      detail: {
        title: r.name,
        records: [
          ["类型", kindLabel],
          ["属地", r.jurisdiction || "待核实"],
          [
            "牌照",
            licenses
              .filter((l) => l.entity_id === r.id)
              .map((l) => l.license_kind)
              .join("、") || "待核实",
          ],
        ],
      },
    }
  })
  const nameMap = new Map(nodes.map((n) => [n.id, n.name]))
  const links: Link[] = []
  for (const f of records.flows || []) {
    const route = [f.from_entity_id, f.via_account_id, f.to_entity_id].filter(
      (id) => nameMap.has(id),
    )
    const flowLabel = words[f.flow_kind] || f.flow_kind
    const layer = flowKindToLayer(f.flow_kind)
    for (let i = 1; i < route.length; i++) {
      const fromName = nameMap.get(route[i - 1]) || route[i - 1]
      const toName = nameMap.get(route[i]) || route[i]
      links.push({
        id: f.id + i,
        from: route[i - 1],
        to: route[i],
        layer,
        title:
          f.flow_kind === "fund_flow" || f.flow_kind === "goods_flow"
            ? `${fromName} → ${toName}`
            : `${fromName} → ${toName}（${flowLabel}）`,
        evidence: `${flowLabel} · 已确认路径`,
        hypothetical: false,
      })
    }
  }
  return { nodes, links }
}

function formatClientAdvisories(advisories: Cards["client_advisories"]): string {
  return advisories
    .map(
      (a, idx) =>
        `${idx + 1}. ${a.summary}\n影响：${a.merchant_impact}\n建议动作：${a.suggested_client_adjustment}`,
    )
    .join("\n\n")
}

async function writeClipboard(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return
    } catch {
      // Fallback below for restricted clipboard contexts.
    }
  }
  const el = document.createElement("textarea")
  el.value = text
  el.setAttribute("readonly", "")
  el.style.position = "fixed"
  el.style.opacity = "0"
  document.body.appendChild(el)
  el.select()
  document.execCommand("copy")
  document.body.removeChild(el)
}

function defaultWorkspaceId(list: Workspace[]): string {
  return list.find((w) => Number(w.is_default) === 1)?.id || list[0]?.id || ""
}

const PROPOSAL_ROUTE_LABELS: Record<
  ProposalRoute,
  { pill: string; button: string }
> = {
  profile_unknown_fill: {
    pill: "补全待核实属性",
    button: "核对并更新机构档案",
  },
  planned_todo: {
    pill: "拟拓展前置事项",
    button: "转为待办事项",
  },
  internal_policy: {
    pill: "审单规则沉淀",
    button: "归入内部口径",
  },
  active_corridor: {
    pill: "存量业务路径",
    button: "归入存量业务路径",
  },
}

function mergeUnknownFillProposal(
  proposal: Row,
  records: Record<string, Row[]>,
  workspace?: Workspace | null,
): ProfileDraftPayload {
  const base = recordsToDraft(records, workspace)
  const pkg = JSON.parse(proposal.package_json || "{}")
  const objs: { kind: string; fields: Record<string, unknown> }[] =
    pkg.objects || []
  for (const obj of objs) {
    if (obj.kind !== "fact") continue
    const f = obj.fields || {}
    const fname = String(f.field_name || "")
    const val = f.value
    if (f.entity_id) {
      const target = base.entities.find((e) => e.id === String(f.entity_id))
      if (target) {
        if (fname === "extraterritorial_flags") {
          target.extraterritorial_flags = Array.isArray(val)
            ? val.map(String)
            : String(val || "")
                .split(/[,，、]/)
                .map((s) => s.trim())
                .filter(Boolean)
        } else if (fname === "ownership_origin") {
          target.ownership_origin = String(val || "unknown")
        } else if (fname === "ops_substance_status") {
          target.ops_substance_status = String(val || "unknown") as typeof target.ops_substance_status
        } else if (fname === "outsourcing_sla_status") {
          target.outsourcing_sla_status = String(val || "unknown") as typeof target.outsourcing_sla_status
        } else if (fname === "pcg_status") {
          target.pcg_status = String(val || "unknown") as typeof target.pcg_status
        }
      }
    } else if (f.account_id) {
      const target = base.accounts.find((a) => a.id === String(f.account_id))
      if (target) {
        if (fname === "setoff_waived_status") {
          target.setoff_waived_status = String(val || "unknown")
        } else if (fname === "legal_ownership_status") {
          target.legal_ownership_status = String(val || "unknown")
        } else if (fname === "correspondent_bank") {
          target.correspondent_bank = String(val || "unknown")
        } else if (fname === "clearing_network") {
          target.clearing_network = String(val || "") || null
        } else if (fname === "local_licensed_partner") {
          target.local_licensed_partner = String(val || "") || null
        } else if (fname === "review_due_date") {
          target.review_due_date = String(val || "") || null
        }
      }
    }
  }
  return base
}

function makeSessionTitle(raw: string): string {
  const text = raw.replace(/\s+/g, " ").trim()
  if (text.length <= 28) return text
  const slice = text.slice(0, 28)
  const punct = slice.search(/[，。？！；、,.?!;](?=[^，。？！；、,.?!;]*$)/)
  if (punct >= 14) return slice.slice(0, punct) + "…"
  return slice + "…"
}

function formatProposalObject(fields: Row): string {
  const label =
    fields.name ||
    fields.license_kind ||
    fields.field_name ||
    fields.description ||
    (fields.flow_kind ? words[fields.flow_kind] || fields.flow_kind : "")
  if (fields.value === undefined) return label
  const val =
    typeof fields.value === "string"
      ? fields.value
      : JSON.stringify(fields.value)
  return label ? `${label}：${val}` : val
}

export function App() {
  const [page, view] = useState("工作台"),
    [sessions, list] = useState<Session[]>([]),
    [spaces, setSpaces] = useState<Workspace[]>([]),
    [wid, workspace] = useState(""),
    [records, archive] = useState<Record<string, Row[]>>({})
  const [status, configure] = useState<Status | null>(null),
    [identity, setIdentity] = useState<RuntimeIdentity | null>(null),
    [settings, open] = useState(false),
    [data, snapshot] = useState<Snapshot | null>(null),
    [turns, write] = useState<Turn[]>([])
  const [question, input] = useState(""),
    [disclose, consent] = useState<string | null>(""),
    [date, day] = useState(""),
    [busy, working] = useState(false),
    [error, fail] = useState(""),
    [selected, selectTurn] = useState("")
  const [decision, chooseDecision] = useState<{ id: string; i: number } | null>(
      null,
    ),
    [reason, reasonText] = useState("")
  const [editor, edit] = useState<Editor | null>(null),
    [aid, assessment] = useState("")
  const [copiedKey, setCopiedKey] = useState(""),
    [sessionQuery, setSessionQuery] = useState(""),
    [deleteTarget, setDeleteTarget] = useState<Session | null>(null)
  const [orgPopoverOpen, setOrgPopoverOpen] = useState(false),
    [orgSwitcherOpen, setOrgSwitcherOpen] = useState(false),
    [newOrgName, setNewOrgName] = useState(""),
    [creatingOrg, setCreatingOrg] = useState(false),
    [proposalDiff, setProposalDiff] = useState<{
      proposalId: string
      draft: ProfileDraftPayload
      preview: ProfileDiffPreview
    } | null>(null)
  const [sessionMode, setSessionMode] = useState<SessionMode>("review"),
    [overlay, setOverlay] = useState<SandboxOverlay>(() => ({
      ...DEFAULT_SANDBOX_OVERLAY,
      hypothetical_jurisdictions: [],
    })),
    [jurDraft, setJurDraft] = useState(""),
    [railTab, setRailTab] = useState<"review" | "graph">("review"),
    [previewOption, setPreviewOption] = useState<{
      turnId: string
      option: OptionCard
    } | null>(null),
    [railGraphWide, setRailGraphWide] = useState(false),
    [graphDetail, setGraphDetail] = useState<GraphDetail | null>(null),
    [selectingOptionId, setSelectingOptionId] = useState(""),
    [notice, setNotice] = useState(""),
    [composerHeight, setComposerHeight] = useState<number | null>(null),
    [composerExpanded, setComposerExpanded] = useState(false),
    [showComposerGuide, setShowComposerGuide] = useState(true),
    [preferWorkspaceGraph, setPreferWorkspaceGraph] = useState(false)
  const active = useRef(""),
    widRef = useRef(""),
    run = useRef<AbortController | null>(null),
    sequence = useRef(0),
    consentRequest = useRef(0),
    copyTimer = useRef<number | null>(null),
    bottom = useRef<HTMLDivElement>(null),
    composerRef = useRef<HTMLTextAreaElement>(null),
    orgPopoverRef = useRef<HTMLDivElement>(null)
  widRef.current = wid
  async function loadWorkspacesAndSessions(targetWid?: string) {
    const w = await api<Workspace[]>("workspaces")
    setSpaces(w)
    const effectiveWid =
      targetWid !== undefined
        ? targetWid
        : widRef.current && w.some((x) => x.id === widRef.current)
          ? widRef.current
          : defaultWorkspaceId(w)
    if (effectiveWid !== widRef.current) {
      widRef.current = effectiveWid
      workspace(effectiveWid)
    }
    if (!effectiveWid) {
      list([])
      return { sessions: [] as Session[], workspaces: w, workspaceId: "" }
    }
    const s = await api<Session[]>(
      "sessions?workspace_id=" + encodeURIComponent(effectiveWid),
    )
    list(s)
    return { sessions: s, workspaces: w, workspaceId: effectiveWid }
  }
  async function lists(targetWid?: string) {
    return loadWorkspacesAndSessions(targetWid)
  }
  async function copyContent(key: string, text: string) {
    try {
      await writeClipboard(text)
      setCopiedKey(key)
      if (copyTimer.current) window.clearTimeout(copyTimer.current)
      copyTimer.current = window.setTimeout(() => setCopiedKey(""), 1800)
    } catch {
      fail("复制失败，请手动选中文本复制")
    }
  }
  function startComposerResize(e: React.PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const startY = e.clientY
    const startH =
      composerRef.current?.getBoundingClientRect().height ??
      composerHeight ??
      96
    const maxH = Math.max(240, Math.round(window.innerHeight * 0.56))
    const onMove = (ev: PointerEvent) => {
      const next = Math.min(maxH, Math.max(76, Math.round(startH + (startY - ev.clientY))))
      setComposerExpanded(false)
      setComposerHeight(next)
    }
    const onUp = () => {
      window.removeEventListener("pointermove", onMove)
      window.removeEventListener("pointerup", onUp)
      window.removeEventListener("pointercancel", onUp)
    }
    window.addEventListener("pointermove", onMove)
    window.addEventListener("pointerup", onUp)
    window.addEventListener("pointercancel", onUp)
  }

  function resetComposerSize() {
    setComposerHeight(null)
    setComposerExpanded(false)
  }

  function adjustComposerHeight(delta: number) {
    const cur =
      composerHeight ??
      composerRef.current?.getBoundingClientRect().height ??
      96
    const maxH = Math.max(240, Math.round(window.innerHeight * 0.56))
    setComposerExpanded(false)
    setComposerHeight(Math.min(maxH, Math.max(76, Math.round(cur + delta))))
  }

  async function refresh(sid: string) {
    const stamp = sequence.current
    const d = await api<Snapshot>("sessions/" + sid)
    if (active.current !== sid || sequence.current !== stamp) return
    snapshot(d)
    write(d.turns)
    const nextWid = d.session.workspace_id || widRef.current
    if (nextWid && nextWid !== widRef.current) {
      widRef.current = nextWid
      workspace(nextWid)
    }
    setSessionMode(
      d.session.session_mode === "design_sandbox" ? "design_sandbox" : "review",
    )
    setOverlay(parseSandboxOverlay(d.session.sandbox_overlay_json))
    await lists(nextWid)
  }
  function stop() {
    sequence.current++
    consent((value) => value ?? "")
    run.current?.abort()
    run.current = null
    working(false)
    write((ts) =>
      ts.map((t) =>
        ["streaming", "reviewing"].includes(t.state)
          ? { ...t, state: "cancelled" }
          : t,
      ),
    )
  }
  function switchTo(id: string) {
    stop()
    active.current = id
    selectTurn("")
    consent("")
    day("")
    snapshot(null)
    write([])
    input("")
    fail("")
    setNotice("")
    setPreviewOption(null)
    setPreferWorkspaceGraph(false)
    setRailTab("review")
    setSessionMode("review")
    setOverlay({ ...DEFAULT_SANDBOX_OVERLAY, hypothetical_jurisdictions: [] })
    setJurDraft("")
    setOrgPopoverOpen(false)
    view("工作台")
    if (id) void refresh(id).catch((e) => fail(errText(e)))
  }
  async function selectWorkspace(nextWid: string) {
    stop()
    active.current = ""
    selectTurn("")
    consent("")
    day("")
    snapshot(null)
    write([])
    input("")
    fail("")
    setNotice("")
    setPreviewOption(null)
    setPreferWorkspaceGraph(false)
    setRailTab("review")
    setSessionMode("review")
    setOverlay({ ...DEFAULT_SANDBOX_OVERLAY, hypothetical_jurisdictions: [] })
    setOrgPopoverOpen(false)
    setOrgSwitcherOpen(false)
    widRef.current = nextWid
    workspace(nextWid)
    try {
      const { sessions: nextSessions, workspaces: nextSpaces } =
        await lists(nextWid)
      const targetSpace = nextSpaces.find((w) => w.id === nextWid)
      if (targetSpace && Number(targetSpace.onboarding_completed) === 0) {
        view("工作台")
      } else if (nextSessions[0] && page === "工作台") {
        switchTo(nextSessions[0].id)
      }
    } catch (e) {
      fail(errText(e))
    }
  }
  async function createNewWorkspace(e?: React.FormEvent) {
    e?.preventDefault()
    const cleaned = newOrgName.trim()
    if (!cleaned || creatingOrg) return
    setCreatingOrg(true)
    fail("")
    try {
      const created = await api<Workspace>("workspaces", "POST", {
        name: cleaned,
        template: "blank",
      })
      setNewOrgName("")
      setOrgSwitcherOpen(false)
      setOrgPopoverOpen(false)
      await selectWorkspace(created.id)
      view("工作台")
    } catch (err) {
      fail(errText(err))
    } finally {
      setCreatingOrg(false)
    }
  }
  async function updateSandboxConfig(
    nextMode: SessionMode,
    nextOverlay: SandboxOverlay,
  ) {
    setSessionMode(nextMode)
    setOverlay(nextOverlay)
    setNotice("")
    if (active.current) {
      try {
        await api("sessions/" + active.current, "PATCH", {
          session_mode: nextMode,
          sandbox_overlay: nextOverlay,
        })
        await lists()
      } catch (e) {
        fail(errText(e))
      }
    }
  }
  function toggleOverlayFlag(
    key:
      | "allow_partner_psp"
      | "allow_bank_va_trust"
      | "allow_trade_contract_restructure"
      | "allow_hypothetical_licenses",
  ) {
    const next: SandboxOverlay = {
      ...overlay,
      [key]: !overlay[key],
    }
    void updateSandboxConfig(sessionMode, next)
  }
  function toggleJurisdiction(code: string) {
    const upper = code.trim().toUpperCase()
    if (!upper) return
    const exists = overlay.hypothetical_jurisdictions.includes(upper)
    const nextJurs = exists
      ? overlay.hypothetical_jurisdictions.filter((j) => j !== upper)
      : [...overlay.hypothetical_jurisdictions, upper].slice(0, 12)
    void updateSandboxConfig(sessionMode, {
      ...overlay,
      hypothetical_jurisdictions: nextJurs,
    })
  }
  async function selectCandidateOption(turnId: string, option: OptionCard) {
    if (!active.current) return
    setSelectingOptionId(option.option_id)
    fail("")
    try {
      await api(
        `sessions/${active.current}/turns/${turnId}/select-option`,
        "POST",
        { option_id: option.option_id },
      )
      setPreviewOption(null)
      setRailTab("review")
      await refresh(active.current)
      setNotice(
        `已选定 ${option.option_id}（${option.title}），已生成计划态待审提议并自动切回「方案审单」模式。`,
      )
    } catch (e) {
      fail(errText(e))
    } finally {
      setSelectingOptionId("")
    }
  }
  function startQuickAsk() {
    switchTo("")
  }
  useEffect(() => {
    void api<RuntimeIdentity>("runtime-identity")
      .then(setIdentity)
      .catch(() => {})
    void api<Status>("settings/model")
      .then((s) => {
        configure(s)
        open(!s.configured)
      })
      .catch((e) => fail(errText(e)))
    void lists()
      .then(({ sessions: s, workspaces: w, workspaceId }) => {
        const current = w.find((x) => x.id === workspaceId)
        if (current && Number(current.onboarding_completed) !== 0 && s[0]) {
          switchTo(s[0].id)
        }
      })
      .catch((e) => fail(errText(e)))
    return () => {
      run.current?.abort()
      if (copyTimer.current) window.clearTimeout(copyTimer.current)
    }
  }, [])
  useEffect(() => {
    consentRequest.current++
    consent("")
  }, [wid])
  useEffect(() => {
    let valid = true
    archive({})
    if (wid)
      void api<Record<string, Row[]>>("workspaces/" + wid + "/records")
        .then((r) => {
          if (valid) archive(r)
        })
        .catch((e) => fail(errText(e)))
    return () => {
      valid = false
    }
  }, [wid, data])
  useEffect(() => {
    if (!orgPopoverOpen) return
    const onPointerDown = (e: MouseEvent) => {
      if (
        orgPopoverRef.current &&
        !orgPopoverRef.current.contains(e.target as Node)
      ) {
        setOrgPopoverOpen(false)
        setOrgSwitcherOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOrgPopoverOpen(false)
        setOrgSwitcherOpen(false)
      }
    }
    window.addEventListener("mousedown", onPointerDown)
    window.addEventListener("keydown", onKeyDown)
    return () => {
      window.removeEventListener("mousedown", onPointerDown)
      window.removeEventListener("keydown", onKeyDown)
    }
  }, [orgPopoverOpen])
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "nearest" })
  }, [turns.at(-1)?.answer, turns.length])
  async function confirmDisclosure(checked: boolean) {
    const request = ++consentRequest.current
    consent(checked ? null : "")
    if (!checked) return
    const stamp = sequence.current
    try {
      const query = new URLSearchParams({ for_disclosure: "true" })
      if (wid) query.set("workspace_id", wid)
      const latest = await api<Status>("settings/model?" + query)
      if (stamp !== sequence.current || request !== consentRequest.current) return
      if (latest.revision !== status?.revision || latest.endpoint !== status?.endpoint ||
          latest.model !== status?.model || !latest.disclosure_scope) {
        consent("")
        configure(latest)
        fail("模型配置或所挂载的机构档案已变更，请重新确认外发脱敏范围")
        return
      }
      consent(latest.disclosure_scope)
    } catch (e) {
      if (stamp === sequence.current && request === consentRequest.current) {
        consent("")
        fail(errText(e))
      }
    }
  }
  async function send(override?: { text: string; waivedPolicyIds?: string[] }) {
    const text = (override ? override.text : question).trim()
    const waivedPolicyIds = override?.waivedPolicyIds || []
    if (!text || (status?.mode === "external" && !disclose)) return
    if (!status?.configured) {
      open(true)
      return
    }
    stop()
    const controller = new AbortController()
    run.current = controller
    working(true)
    fail("")
    if (!override) input("")
    selectTurn("")
    const current = () =>
      run.current === controller && !controller.signal.aborted
    try {
      let sid = active.current
      if (!sid) {
        const s = await api<Session>("sessions", "POST", {
          title: makeSessionTitle(text),
          workspace_id: wid || null,
          session_mode: sessionMode,
          sandbox_overlay: sessionMode === "design_sandbox" ? overlay : undefined,
        })
        if (!current()) return
        active.current = sid = s.id
        await lists(wid)
      }
      if (!current()) return
      const response = await fetch("/api/sessions/" + sid + "/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          provenance: disclose ? "manually_redacted" : "local_only",
          disclosure_scope: disclose || undefined,
          event_date: date || null,
          ...(waivedPolicyIds.length > 0
            ? { waived_policy_ids: waivedPolicyIds }
            : {}),
        }),
        signal: controller.signal,
      })
      if (response.status === 412 && current()) {
        consent("")
        input((draft) => draft || text)
        const latest = await api<Status>("settings/model")
        if (current()) configure(latest)
      }
      if (!response.ok) throw Error((await response.json()).detail)
      const reader = response
        .body!.pipeThrough(new TextDecoderStream())
        .getReader()
      let buffer = ""
      while (current()) {
        const part = await reader.read()
        if (part.done) break
        buffer += part.value
        let at
        while ((at = buffer.indexOf("\n\n")) >= 0) {
          const frame = buffer.slice(0, at)
          buffer = buffer.slice(at + 2)
          const [name, payload] = frame.split("\n")
          const v = JSON.parse(payload.slice(6))
          if (!current() || v.session_id !== sid) continue
          if (name === "event: turn_started")
            write((ts) => [
              ...ts,
              {
                id: v.turn_id,
                question: text,
                answer: "",
                state: "streaming",
                review_json: null,
                turn_mode: v.turn_mode || sessionMode,
                candidate_options_json: null,
                selected_option_id: null,
              },
            ])
          if (name === "event: stage1_delta")
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id ? { ...t, answer: t.answer + v.text } : t,
              ),
            )
          if (name === "event: stage1_done") {
            setPreferWorkspaceGraph(false)
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id
                  ? {
                      ...t,
                      state: "reviewing",
                      review_json: JSON.stringify({
                        assessment_issues: [],
                        client_advisories: [],
                        review_notes: [],
                        deep_verified: false,
                        turn_mode: v.turn_mode || t.turn_mode,
                        stage1_summary: v.stage1_summary || t.answer,
                        stage1_facts: v.stage1_facts || undefined,
                        turn_topology: v.turn_topology || undefined,
                      }),
                    }
                  : t,
              ),
            )
          }
          if (name === "event: cards_ready" || name === "event: stage2_done")
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id
                  ? {
                      ...t,
                      answer:
                        typeof v.final_answer === "string" &&
                        v.final_answer.trim()
                          ? v.final_answer
                          : t.answer,
                      state:
                        name === "event: stage2_done"
                          ? "complete"
                          : "reviewing",
                      review_json: JSON.stringify(v),
                      candidate_options_json: v.candidate_options
                        ? JSON.stringify(v.candidate_options)
                        : t.candidate_options_json,
                      applied_policies_json: v.applied_policies
                        ? JSON.stringify(v.applied_policies)
                        : t.applied_policies_json,
                      waived_policy_ids_json: v.waived_policy_ids
                        ? JSON.stringify(v.waived_policy_ids)
                        : t.waived_policy_ids_json,
                      has_hypothesis_conditions: v.has_hypothesis_conditions
                        ? 1
                        : 0,
                      hypothesis_prerequisites_json: v.hypothesis_prerequisites
                        ? JSON.stringify(v.hypothesis_prerequisites)
                        : t.hypothesis_prerequisites_json,
                      confidentiality_mode:
                        v.confidentiality_mode || t.confidentiality_mode,
                    }
                  : t,
              ),
            )
          if (name === "event: failed") {
            if (v.disclosure_invalid) consent("")
            fail(v.reason)
          }
        }
      }
      if (current()) await refresh(sid)
    } catch (e) {
      if (current()) fail(errText(e))
    } finally {
      if (current()) {
        working(false)
        run.current = null
      }
    }
  }
  const chosen = turns.find((t) => t.id === selected) || turns.at(-1)
  const cards: Cards | null = chosen?.review_json
    ? JSON.parse(chosen.review_json)
    : null
  const isSandboxTurn =
    (chosen?.turn_mode || cards?.turn_mode) === "design_sandbox"
  const candidateOptions: OptionCard[] = (() => {
    if (chosen?.candidate_options_json) {
      try {
        const parsed = JSON.parse(chosen.candidate_options_json)
        if (Array.isArray(parsed)) return parsed
      } catch {
        // Fallback below
      }
    }
    return Array.isArray(cards?.candidate_options) ? cards.candidate_options : []
  })()
  const activePreview =
    previewOption && chosen && previewOption.turnId === chosen.id
      ? previewOption.option
      : null
  const turnTopology =
    cards?.turn_topology && cards.turn_topology.nodes?.length > 0
      ? cards.turn_topology
      : null
  const turnGraphFixture = turnTopology
    ? buildTopologyFixture(
        turnTopology,
        "当前对话实时路径草图（未写入正式档案）",
        `turn:${chosen?.id || "live"}`,
      )
    : null
  const workspaceGraph = buildWorkspaceFixture(records)
  const renderIssue = (i: Cards["assessment_issues"][number], n: number) => {
    const d = data?.decisions.find(
      (d) => d.turn_id === chosen!.id && d.issue_index === n,
    )
    const actionHint = gateSubtitles[i.gate_effect] || ""
    const ownerPhrase =
      liabilityPhrases[i.liability_bearer] ||
      words[i.liability_bearer] ||
      "由我方复核确认"
    const refs = (i.evidence_refs || []).filter(Boolean)
    return (
      <article key={n} className={"issue-card gate-strip-" + i.gate_effect}>
        <div className="issue-head">
          <span
            className={"gate-badge " + i.gate_effect}
            title={gateTitles[i.gate_effect]}
          >
            {words[i.gate_effect] || i.gate_effect}
          </span>
          {actionHint && <span className="issue-hint">{actionHint}</span>}
        </div>
        <p className="issue-summary">{i.summary}</p>
        <div className="issue-foot">
          <span className="issue-owner">{ownerPhrase}</span>
          {d ? (
            <small className="issue-recorded-pill">已记录决定</small>
          ) : i.gate_effect === "commercial_mitigation" ? (
            <button
              type="button"
              className="issue-link-btn"
              onClick={() => {
                reasonText("")
                chooseDecision({ id: chosen!.id, i: n })
              }}
            >
              记录风控决定
            </button>
          ) : null}
        </div>
        {(refs.length > 0 || d || i.gate_effect !== "routine_check") && (
          <details className="issue-evidence-fold">
            <summary>查看依据</summary>
            <div className="issue-evidence-body">
              {refs.length > 0 ? (
                <ul>
                  {refs.map((ref, idx) => (
                    <li key={idx}>{ref}</li>
                  ))}
                </ul>
              ) : (
                <p className="subtle">依据本轮陈述事实与现行适用口径核验。</p>
              )}
              {d && (
                <p className="issue-recorded">
                  商业风险决定：{d.rationale}
                </p>
              )}
              {i.gate_effect === "hard_block" && (
                <p className="issue-lock-note">
                  属法定硬阻塞，禁止通过内部审批豁免放行。
                </p>
              )}
            </div>
          </details>
        )}
      </article>
    )
  }
  async function action(path: string, body?: unknown) {
    try {
      await api(path, "POST", body)
      await refresh(active.current)
    } catch (e) {
      fail(errText(e))
    }
  }
  const proposals =
    data?.proposals.filter(
      (p) => p.status === "pending" && p.source_message_id === chosen?.id,
    ) || []
  const currentSpace = spaces.find((s) => s.id === wid)
  const isCurrentDefault = Number(currentSpace?.is_default) === 1
  const needsOnboarding = Boolean(
    currentSpace && Number(currentSpace.onboarding_completed) === 0,
  )
  const orgReminders = useMemo(() => computeProfileReminders(records), [records])
  const hasOrgAlert =
    orgReminders.sharedDependencyWarnings.length > 0 ||
    orgReminders.expiryReminders.length > 0
  const activeEntities = (records.entities || []).filter(
    (e) => Number(e.is_active ?? 1) === 1,
  )
  const activeAccounts = (records.accounts || []).filter(
    (a) => Number(a.is_active ?? 1) === 1,
  )
  const trimmedQuery = sessionQuery.trim().toLowerCase()
  const visibleSessions = sessions.filter((s) => {
    if (trimmedQuery && !s.title.toLowerCase().includes(trimmedQuery)) return false
    return true
  })
  const chosenConfidential =
    chosen?.confidentiality_mode === "str_confidential" ||
    cards?.confidentiality_mode === "str_confidential"

  async function handleProposalConfirm(p: Row) {
    const route = (p.proposal_route as ProposalRoute) || "planned_todo"
    fail("")
    try {
      if (route === "profile_unknown_fill") {
        if (!wid) {
          fail("当前会话尚未绑定机构档案")
          return
        }
        const mergedDraft = mergeUnknownFillProposal(p, records, currentSpace)
        const preview = await api<ProfileDiffPreview>(
          `workspaces/${wid}/profile-snapshot/preview-diff`,
          "POST",
          mergedDraft,
        )
        setProposalDiff({
          proposalId: p.id,
          draft: mergedDraft,
          preview,
        })
        return
      }
      if (route === "planned_todo") {
        await api(`proposals/${p.id}/route`, "POST", { action: "to_todo" })
        setNotice("已转为待办事项，未改动机构档案主体与通道配置。")
        await refresh(active.current)
        return
      }
      if (route === "internal_policy") {
        await api(`proposals/${p.id}/route`, "POST", {
          action: "to_internal_policy",
        })
        setNotice("已归入机构内部审单口径。")
        await refresh(active.current)
        return
      }
      await api(`proposals/${p.id}/confirm`, "POST")
      setNotice("已归入存量业务路径。")
      await refresh(active.current)
    } catch (e) {
      fail(errText(e))
    }
  }
  async function setAsDefaultWorkspace() {
    if (!wid) return
    try {
      await api("workspaces/" + wid + "/default", "POST", {
        is_default: true,
      })
      await lists(wid)
      setNotice(`已将「${currentSpace?.name || "当前档案"}」设为默认档案。`)
    } catch (e) {
      fail(errText(e))
    }
  }
  async function confirmDeleteSession() {
    if (!deleteTarget) return
    const target = deleteTarget
    setDeleteTarget(null)
    try {
      await api("sessions/" + target.id, "DELETE")
      await lists(wid)
      if (active.current === target.id) {
        startQuickAsk()
      }
    } catch (e) {
      fail(errText(e))
    }
  }
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-icon">
            <Workflow size={20} />
          </span>
          <strong>
            FinRisk <span>Studio</span>
          </strong>
          <small className="brand-ver">v{identity?.version || "0.4.0"}</small>
        </div>
        <nav aria-label="主导航">
          {[
            ["工作台", "工作台"],
            ["档案", "机构档案"],
            ["法规库", "法规与口径"],
          ].map(([key, label]) => (
            <button
              key={key}
              aria-current={
                page === key || (key === "工作台" && page === "定稿与待办")
                  ? "page"
                  : undefined
              }
              onClick={() => {
                if (page !== key && busy) stop()
                view(key)
              }}
            >
              {label}
            </button>
          ))}
        </nav>
        <div className="topbar-right">
          <div className="org-capsule-wrap" ref={orgPopoverRef}>
            <button
              type="button"
              className={
                "org-capsule" +
                (currentSpace && !isCurrentDefault ? " non-default" : "")
              }
              aria-expanded={orgPopoverOpen}
              aria-label="机构档案标识与摘要"
              onClick={() => setOrgPopoverOpen((v) => !v)}
            >
              <Building2 size={13} aria-hidden="true" />
              <span className="org-capsule-label">
                {currentSpace
                  ? isCurrentDefault
                    ? currentSpace.name
                    : `${currentSpace.name} · 非默认`
                  : "新建机构档案"}
              </span>
              {hasOrgAlert && (
                <i
                  className="org-alert-dot"
                  title="存在共用底层依赖或证照续期/协议年审提醒"
                  aria-hidden="true"
                />
              )}
              <ChevronDown size={12} className="org-capsule-caret" />
            </button>
            {orgPopoverOpen && (
              <div
                className="org-popover"
                role="region"
                aria-label="当前机构档案摘要"
              >
                {currentSpace ? (
                  <>
                    <div className="org-pop-head">
                      <div>
                        <strong>{currentSpace.name}</strong>
                        <span className="org-pop-snap">
                          {currentSpace.active_snapshot_label || "尚未完成初始配置"}
                        </span>
                      </div>
                      {isCurrentDefault && (
                        <span className="org-pop-default-tag">默认</span>
                      )}
                    </div>
                    <div className="org-pop-summary">
                      <div>
                        <small>已启用主体</small>
                        <p>
                          {activeEntities.length > 0
                            ? activeEntities.map((e) => e.name).join("、")
                            : "尚未登记主体"}
                        </p>
                      </div>
                      <div>
                        <small>已启用通道</small>
                        <p>
                          {activeAccounts.length > 0
                            ? activeAccounts
                                .map(
                                  (a) =>
                                    `${a.name}（${words[a.channel_status] || "主用通道"}）`,
                                )
                                .join("；")
                            : "尚未登记通道"}
                        </p>
                      </div>
                    </div>
                    {hasOrgAlert && (
                      <div className="org-pop-alerts">
                        {orgReminders.sharedDependencyWarnings.map((w, i) => (
                          <div key={"pw-" + i} className="org-pop-alert warn">
                            <AlertTriangle size={12} />
                            <span>
                              <strong>共用底层清算行或合作机构：</strong>
                              {w.dependency_name}
                            </span>
                          </div>
                        ))}
                        {orgReminders.expiryReminders.map((r, i) => (
                          <div key={"pr-" + i} className="org-pop-alert info">
                            <CalendarClock size={12} />
                            <span>
                              <strong>证照续期与协议年审提醒：</strong>
                              {r.message}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                    <div className="org-pop-footer">
                      {!isCurrentDefault && (
                        <button
                          type="button"
                          className="org-pop-link"
                          onClick={() => void setAsDefaultWorkspace()}
                        >
                          设为默认档案
                        </button>
                      )}
                      <button
                        type="button"
                        className="org-pop-link"
                        onClick={() => {
                          setOrgPopoverOpen(false)
                          view("档案")
                        }}
                      >
                        前往机构档案
                      </button>
                      <button
                        type="button"
                        className="org-pop-link primary"
                        onClick={() => setOrgSwitcherOpen((v) => !v)}
                      >
                        切换或新建机构档案
                      </button>
                    </div>
                  </>
                ) : (
                  <div className="org-pop-empty">
                    <p>当前尚未建立机构档案，请输入机构简称进入初始配置。</p>
                  </div>
                )}

                {(orgSwitcherOpen || !currentSpace) && (
                  <div className="org-switcher-box">
                    {spaces.length > 0 && (
                      <div className="org-switcher-list">
                        {spaces.map((s) => (
                          <button
                            key={s.id}
                            type="button"
                            className={
                              "org-switcher-item" +
                              (s.id === wid ? " active" : "")
                            }
                            onClick={() => void selectWorkspace(s.id)}
                          >
                            <span>{s.name}</span>
                            <small>
                              {Number(s.is_default) === 1
                                ? "默认"
                                : Number(s.onboarding_completed) === 0
                                  ? "待配置"
                                  : "非默认"}
                            </small>
                          </button>
                        ))}
                      </div>
                    )}
                    <form
                      className="org-create-inline"
                      onSubmit={(e) => void createNewWorkspace(e)}
                    >
                      <input
                        type="text"
                        aria-label="新机构简称"
                        placeholder="输入新机构简称（如 机构乙）"
                        value={newOrgName}
                        onChange={(e) => setNewOrgName(e.target.value)}
                      />
                      <Button
                        type="submit"
                        size="sm"
                        disabled={creatingOrg || !newOrgName.trim()}
                      >
                        <Plus size={13} />
                        新建
                      </Button>
                    </form>
                  </div>
                )}
              </div>
            )}
          </div>
          <button
            className={
              "endpoint studio-endpoint" +
              (status?.mode === "external" ? " endpoint-external" : "")
            }
            title="点击配置或切换问答模型"
            onClick={() => open(true)}
          >
            <i />
            <span>
              {status?.configured
                ? (status.mode === "ollama" ? "本机 · " : "外部 API · ") +
                  status.model
                : "配置模型"}
            </span>
            <SlidersHorizontal size={12} className="endpoint-gear" />
          </button>
        </div>
      </header>
      <div className="body">
        <aside className="sidebar">
          <button className="quick" onClick={() => startQuickAsk()}>
            <SquarePen size={16} />
            + 新建会话
          </button>
          <div className="nav-label">历史会话</div>
          <div className="session-controls">
            <input
              type="search"
              className="session-search"
              aria-label="搜索历史会话"
              placeholder="搜索会话标题…"
              value={sessionQuery}
              onChange={(e) => setSessionQuery(e.target.value)}
            />
          </div>
          <div className="session-list">
            {visibleSessions.map((s) => (
              <div
                key={s.id}
                className={
                  "session-row" + (s.id === active.current ? " selected" : "")
                }
              >
                <button
                  type="button"
                  className="session-main"
                  title={s.title}
                  onClick={() => switchTo(s.id)}
                >
                  <span className="session-title">{s.title}</span>
                </button>
                <div className="session-ops">
                  <button
                    type="button"
                    className="session-op"
                    title="重命名会话"
                    aria-label={"重命名会话：" + s.title}
                    onClick={() =>
                      edit({
                        title: "重命名会话",
                        fields: [
                          {
                            key: "title",
                            label: "会话标题（最多 80 字）",
                            value: s.title,
                            required: true,
                          },
                        ],
                        save: async (v) => {
                          await api("sessions/" + s.id, "PATCH", {
                            title: v.title,
                          })
                          await lists(wid)
                          if (active.current === s.id) {
                            await refresh(s.id)
                          }
                        },
                      })
                    }
                  >
                    <Pencil size={12} />
                  </button>
                  <button
                    type="button"
                    className="session-op danger"
                    title="删除会话"
                    aria-label={"删除会话：" + s.title}
                    onClick={() => setDeleteTarget(s)}
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              </div>
            ))}
            {!visibleSessions.length && (
              <p className="session-empty">
                {sessions.length ? "无匹配历史会话" : "当前机构暂无历史会话"}
              </p>
            )}
          </div>
        </aside>
        {needsOnboarding && page !== "法规库" ? (
          <main className="pages">
            <OnboardingWizard
              workspace={currentSpace!}
              modelStatus={status}
              onOpenModelDialog={() => open(true)}
              onCompleted={async (res) => {
                await lists(currentSpace!.id)
                archive(
                  await api<Record<string, Row[]>>(
                    "workspaces/" + currentSpace!.id + "/records",
                  ),
                )
                setNotice(`机构档案已启用（${res.display_label}）`)
                view("工作台")
              }}
            />
          </main>
        ) : page === "工作台" ? (
          <main className="workspace">
            <section className="conversation">
              <div className="thread-head">
                <div className="thread-head-main">
                  <div className="crumb">
                    机构风控工作台
                    {currentSpace ? ` · ${currentSpace.name}` : ""}
                  </div>
                  <h1>
                    {sessions.find((s) => s.id === active.current)?.title ||
                      (sessionMode === "design_sandbox"
                        ? "多方案架构设计沙盒"
                        : "一句话快问")}
                  </h1>
                </div>
                <div className="thread-head-actions">
                  <div
                    className="mode-toggle"
                    role="group"
                    aria-label="工作台推理模式"
                  >
                    <button
                      type="button"
                      aria-pressed={sessionMode === "review"}
                      disabled={busy}
                      onClick={() => void updateSandboxConfig("review", overlay)}
                    >
                      方案审单
                    </button>
                    <button
                      type="button"
                      aria-pressed={sessionMode === "design_sandbox"}
                      disabled={busy}
                      onClick={() =>
                        void updateSandboxConfig("design_sandbox", overlay)
                      }
                    >
                      架构沙盒
                    </button>
                  </div>
                  <button
                    type="button"
                    className="archive-entry-btn"
                    title="查看正式评估定稿、待办与监管变更冲击排查"
                    onClick={() => {
                      if (busy) stop()
                      view("定稿与待办")
                    }}
                  >
                    <ClipboardList size={14} />
                    <span>定稿与待办</span>
                  </button>
                </div>
              </div>
              {notice && (
                <div className="sandbox-notice" role="status">
                  <CheckCircle2 size={14} />
                  <span>{notice}</span>
                  <button type="button" onClick={() => setNotice("")}>
                    知道了
                  </button>
                </div>
              )}
              <div className="transcript">
                {!turns.length && (
                  <div className="quick-empty">
                    {status &&
                      (!status.configured ||
                        (status.mode === "external" && !status.masked_key)) && (
                        <section
                          className="onboarding-card"
                          aria-label="系统初始化引导"
                        >
                          <div className="onboarding-head">
                            <h2>系统初始化引导</h2>
                            <Button
                              type="button"
                              size="sm"
                              onClick={() => open(true)}
                            >
                              配置模型连接
                            </Button>
                          </div>
                          <p>
                            尚未检测到可用模型连接。模型端点地址与 API
                            凭据仅保存于本地 Git 仓库之外的私有目录（
                            <code>.env.local</code>
                            ），不会提交至代码仓库；若使用本机 Ollama
                            离线服务，研判数据全程不离开本机。
                          </p>
                        </section>
                      )}
                    <div className="quick-empty-head">
                      <SquarePen />
                      <h2>
                        {sessionMode === "design_sandbox"
                          ? "输入业务场景，推演多路径合规架构"
                          : "选择典型场景或直接输入待核业务问题"}
                      </h2>
                    </div>
                    <div
                      className="example-grid"
                      aria-label="典型业务场景示例"
                    >
                      {EXAMPLE_SCENARIOS.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          className="example-card"
                          onClick={() => {
                            void updateSandboxConfig(item.mode, overlay)
                            input(item.prompt)
                            composerRef.current?.focus()
                          }}
                        >
                          <div className="example-card-head">
                            <strong>{item.title}</strong>
                            <span
                              className={
                                "example-mode-tag " + item.mode
                              }
                            >
                              {words[item.mode]}
                            </span>
                          </div>
                          <p>{item.summary}</p>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                {turns.map((t) => {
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
                  const rawHasHypothesis =
                    Number(t.has_hypothesis_conditions) === 1 ||
                    Boolean(c?.has_hypothesis_conditions)
                  const rawHypothesisPrereqs =
                    parseJsonArray<string>(t.hypothesis_prerequisites_json)
                      .length > 0
                      ? parseJsonArray<string>(t.hypothesis_prerequisites_json)
                      : c?.hypothesis_prerequisites || []
                  const isBankSideExclusion =
                    !turnIsSandbox &&
                    /不触发我方境内支付机构|境内收结汇在出口商银行端完成|出口商自行结汇/.test(
                      `${t.question}\n${t.answer}`,
                    ) &&
                    !/(?:假设|引入|接入)[^。！？\n]{0,16}境内(?:持牌)?支付机构/.test(
                      t.question,
                    )
                  const hypothesisPrereqs = rawHypothesisPrereqs
                    .filter(
                      (p) =>
                        !(
                          isBankSideExclusion &&
                          (/CN_PSP|境内非银行支付/.test(p) ||
                            p === "须先补牌或调整路径")
                        ),
                    )
                    .map((p) =>
                      p
                        .replace(/\bCN_PSP\b/g, "境内《支付业务许可证》")
                        .replace(/\bHK_MSO\b/g, "香港海关 MSO 牌照")
                        .replace(/\bSG_MPI\b/g, "新加坡 MAS MPI 牌照")
                        .replace(/\bSG_SPI\b/g, "新加坡 MAS SPI 牌照"),
                    )
                  const hasHypothesis =
                    rawHasHypothesis &&
                    (!isBankSideExclusion ||
                      hypothesisPrereqs.some((p) =>
                        /假设|引入|未登记|新开|增开/.test(p),
                      ))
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
                    <div key={t.id} className="turn">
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
                                    含假设条件（涉及尚未具备的资质或通道）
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
                                      disabled={
                                        busy ||
                                        (status?.mode === "external" && !disclose)
                                      }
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
                            <SafeMarkdown
                              text={t.answer}
                              className="prose-answer"
                              autoStructure={!turnIsSandbox}
                            />
                          </>
                        )}
                        <button
                          className="review-note"
                          onClick={() => {
                            selectTurn(t.id)
                            setRailTab("review")
                          }}
                        >
                          {t.state !== "complete"
                            ? words[t.state]
                            : turnIsSandbox
                              ? t.selected_option_id
                                ? `已选定 ${t.selected_option_id}`
                                : "方案比选完成"
                              : c?.deep_verified
                                ? "核验完成"
                                : c
                                  ? "核验发现提示"
                                  : words[t.state]}
                        </button>
                        {c?.review_notes.map((n) => (
                          <p className="correction" key={n}>
                            {n}
                          </p>
                        ))}
                      </div>
                    </div>
                  )
                })}
                <div ref={bottom} />
              </div>
              <form
                className={
                  "composer studio-composer" +
                  (composerExpanded ? " is-expanded" : "") +
                  (composerHeight !== null && !composerExpanded ? " is-resized" : "")
                }
                onSubmit={(e) => {
                  e.preventDefault()
                  void send()
                }}
              >
                <div
                  className="composer-resizer"
                  role="separator"
                  aria-orientation="horizontal"
                  aria-label="拖动调整输入框高度"
                  title="上下拖动调整输入框高度，双击恢复自适应"
                  tabIndex={0}
                  onPointerDown={startComposerResize}
                  onDoubleClick={resetComposerSize}
                  onKeyDown={(e) => {
                    if (e.key === "ArrowUp") {
                      e.preventDefault()
                      adjustComposerHeight(24)
                    } else if (e.key === "ArrowDown") {
                      e.preventDefault()
                      adjustComposerHeight(-24)
                    } else if (e.key === "Home" || e.key === "Escape") {
                      e.preventDefault()
                      resetComposerSize()
                    }
                  }}
                >
                  <span className="composer-resizer-grip" aria-hidden="true" />
                </div>
                {sessionMode === "design_sandbox" && (
                  <div className="sandbox-bar" aria-label="架构推演边界条件">
                    <div className="sandbox-bar-head">
                      <span className="sandbox-bar-title">架构推演边界条件</span>
                      <button
                        type="button"
                        className="composer-guide-toggle"
                        aria-expanded={showComposerGuide}
                        onClick={() => setShowComposerGuide((v) => !v)}
                      >
                        {showComposerGuide ? (
                          <>
                            <ChevronUp size={12} />
                            <span>收起</span>
                          </>
                        ) : (
                          <>
                            <ChevronDown size={12} />
                            <span>展开条件</span>
                          </>
                        )}
                      </button>
                    </div>
                    {showComposerGuide && (
                      <>
                    <div className="sandbox-toggles">
                      <label className="sandbox-chip">
                        <input
                          type="checkbox"
                          checked={overlay.allow_partner_psp}
                          disabled={busy}
                          onChange={() => toggleOverlayFlag("allow_partner_psp")}
                        />
                        <span>引入外部持牌机构分段协作</span>
                      </label>
                      <label className="sandbox-chip">
                        <input
                          type="checkbox"
                          checked={overlay.allow_bank_va_trust}
                          disabled={busy}
                          onChange={() =>
                            toggleOverlayFlag("allow_bank_va_trust")
                          }
                        />
                        <span>配置合作银行隔离专户 / VA</span>
                      </label>
                      <label className="sandbox-chip">
                        <input
                          type="checkbox"
                          checked={overlay.allow_trade_contract_restructure}
                          disabled={busy}
                          onChange={() =>
                            toggleOverlayFlag(
                              "allow_trade_contract_restructure",
                            )
                          }
                        />
                        <span>调整合同关系与贸易申报结构</span>
                      </label>
                      <label
                        className="sandbox-chip"
                        title="默认关闭，即严格在现有持牌范围内设计合作路径；开启后可比选自建持牌方案"
                      >
                        <input
                          type="checkbox"
                          checked={overlay.allow_hypothetical_licenses}
                          disabled={busy}
                          onChange={() =>
                            toggleOverlayFlag("allow_hypothetical_licenses")
                          }
                        />
                        <span>纳入拟新增牌照假设</span>
                      </label>
                    </div>
                    {overlay.allow_hypothetical_licenses && (
                      <div className="sandbox-jurs" aria-label="目标假设法域">
                        <span className="sandbox-jurs-label">目标法域</span>
                        {PRESET_JURISDICTIONS.map((code) => (
                          <button
                            key={code}
                            type="button"
                            className={
                              "jur-pill" +
                              (overlay.hypothetical_jurisdictions.includes(code)
                                ? " active"
                                : "")
                            }
                            aria-pressed={overlay.hypothetical_jurisdictions.includes(
                              code,
                            )}
                            disabled={busy}
                            onClick={() => toggleJurisdiction(code)}
                          >
                            {code}
                          </button>
                        ))}
                        {overlay.hypothetical_jurisdictions
                          .filter(
                            (c) =>
                              !(PRESET_JURISDICTIONS as readonly string[]).includes(
                                c,
                              ),
                          )
                          .map((code) => (
                            <button
                              key={code}
                              type="button"
                              className="jur-pill active"
                              aria-pressed={true}
                              disabled={busy}
                              onClick={() => toggleJurisdiction(code)}
                            >
                              {code} ×
                            </button>
                          ))}
                        <input
                          type="text"
                          className="jur-input"
                          aria-label="自定义法域代码"
                          placeholder="如 MY/ID"
                          value={jurDraft}
                          disabled={busy}
                          onChange={(e) => setJurDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === ",") {
                              e.preventDefault()
                              const code = jurDraft.replace(",", "").trim()
                              if (code) {
                                toggleJurisdiction(code)
                                setJurDraft("")
                              }
                            }
                          }}
                          onBlur={() => {
                            const code = jurDraft.trim()
                            if (code) {
                              toggleJurisdiction(code)
                              setJurDraft("")
                            }
                          }}
                        />
                      </div>
                    )}
                      </>
                    )}
                  </div>
                )}
                {sessionMode === "review" && (
                  <div
                    className={
                      "composer-elements-bar" +
                      (showComposerGuide ? "" : " is-collapsed")
                    }
                    aria-label="合规预审要素引导"
                  >
                    <div className="composer-elements-head">
                      <span className="composer-elements-label">
                        预审要素引导：
                      </span>
                      {showComposerGuide &&
                        REVIEW_ELEMENT_CHIPS.map((chip) => {
                          const covered = chip.detect.test(question)
                          return (
                            <button
                              key={chip.id}
                              type="button"
                              disabled={busy}
                              className={
                                "element-guide-chip" + (covered ? " covered" : "")
                              }
                              title={
                                covered
                                  ? `已识别「${chip.label}」要素`
                                  : `点击插入「${chip.label}」结构提示`
                              }
                              onClick={() => {
                                const sep =
                                  question.trim() && !question.endsWith("\n")
                                    ? "\n"
                                    : ""
                                input(question + sep + chip.snippet)
                                composerRef.current?.focus()
                              }}
                            >
                              {covered ? "✓ " : "+ "}
                              {chip.label}
                            </button>
                          )
                        })}
                      <button
                        type="button"
                        className="composer-guide-toggle"
                        aria-expanded={showComposerGuide}
                        onClick={() => setShowComposerGuide((v) => !v)}
                      >
                        {showComposerGuide ? (
                          <>
                            <ChevronUp size={12} />
                            <span>收起</span>
                          </>
                        ) : (
                          <>
                            <ChevronDown size={12} />
                            <span>展开要素</span>
                          </>
                        )}
                      </button>
                    </div>
                  </div>
                )}
                <div className="composer-editor-body">
                  <textarea
                    ref={composerRef}
                    rows={4}
                    aria-label="输入问题"
                    style={
                      composerHeight !== null && !composerExpanded
                        ? { height: composerHeight }
                        : undefined
                    }
                    placeholder={
                      sessionMode === "design_sandbox"
                        ? "描述目标市场、品类、买方付款方式与商户诉求，推演多路径合规架构…（Ctrl+Enter 发送）"
                        : "描述资金路径，或补充一条事实（可点击上方芯片补全贸易方式、结汇端、货流与拟定动作，Ctrl+Enter 发送）"
                    }
                    value={question}
                    onChange={(e) => input(e.target.value)}
                    onKeyDown={(e) => {
                      if (
                        !e.nativeEvent.isComposing &&
                        (e.ctrlKey || e.metaKey) &&
                        e.key === "Enter"
                      ) {
                        e.preventDefault()
                        void send()
                      }
                    }}
                  />
                  <div className="composer-bar">
                    <div className="composer-meta">
                      <DatePicker
                        variant="compact"
                        compactLabel="业务发生日"
                        ariaLabel="业务发生日"
                        value={date}
                        onChange={day}
                      />
                      {status?.mode === "external" && (
                        <label className="composer-consent">
                          <input
                            type="checkbox"
                            checked={disclose !== ""}
                            onChange={(e) =>
                              void confirmDisclosure(e.target.checked)
                            }
                          />
                          <span>
                            确认输入已脱敏（不含真实客户名、证件号、账号及保密信息）
                          </span>
                        </label>
                      )}
                    </div>
                    <div className="composer-actions">
                      <button
                        type="button"
                        className="composer-expand-btn"
                        aria-label={composerExpanded ? "收起输入框" : "展开输入框"}
                        aria-pressed={composerExpanded}
                        title={composerExpanded ? "恢复默认高度" : "展开更大编辑区"}
                        onClick={() => setComposerExpanded((prev) => !prev)}
                      >
                        {composerExpanded ? (
                          <Minimize2 size={14} />
                        ) : (
                          <Maximize2 size={14} />
                        )}
                      </button>
                      {busy && (
                        <Button type="button" size="sm" variant="outline" onClick={stop}>
                          停止
                        </Button>
                      )}
                      <Button
                        aria-label="发送问题"
                        title={
                          status?.mode === "external" && !disclose
                            ? "请先勾选脱敏确认后再发送"
                            : "发送问题（Ctrl+Enter）"
                        }
                        disabled={
                          !question.trim() ||
                          (status?.mode === "external" && !disclose)
                        }
                      >
                        <ArrowUp size={16} />
                      </Button>
                    </div>
                  </div>
                </div>
              </form>
            </section>
            <aside className="rail studio-rail">
              <div className="rail-header">
                <div className="rail-title-row">
                  <h2>{isSandboxTurn ? "架构沙盒" : "判断与动作"}</h2>
                  <div
                    className="rail-tabs"
                    role="tablist"
                    aria-label="右栏视图切换"
                  >
                    <button
                      type="button"
                      role="tab"
                      id="rail-tab-review"
                      aria-selected={railTab === "review"}
                      onClick={() => setRailTab("review")}
                    >
                      {isSandboxTurn ? "候选方案" : "判断清单"}
                    </button>
                    <button
                      type="button"
                      role="tab"
                      id="rail-tab-graph"
                      aria-selected={railTab === "graph"}
                      onClick={() => setRailTab("graph")}
                    >
                      路径拓扑
                      {(activePreview || turnGraphFixture) && (
                        <i className="tab-dot" aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </div>
                {turns.length > 1 && (
                  <CustomSelect
                    ariaLabel="评审轮次"
                    value={chosen?.id || ""}
                    onValueChange={(nextId) => {
                      selectTurn(nextId)
                      setPreviewOption(null)
                      setPreferWorkspaceGraph(false)
                    }}
                    options={turns.map((t, i) => ({
                      value: t.id,
                      label: `第 ${i + 1} 轮${t.turn_mode === "design_sandbox" ? " [沙盒]" : ""} · ${t.question.slice(0, 12)}${t.question.length > 12 ? "…" : ""}`,
                    }))}
                  />
                )}
              </div>
              {railTab === "graph" ? (
                <div
                  role="tabpanel"
                  aria-labelledby="rail-tab-graph"
                  className="rail-graph-panel"
                >
                  {activePreview ? (
                    <>
                      <div className="preview-banner" role="status">
                        <div className="preview-banner-text">
                          <strong>
                            沙盒方案草图预览（未写入正式档案）
                          </strong>
                          <span>
                            {activePreview.option_id} · {activePreview.title}
                            （实线＝已建档，虚线＝拟接入）
                          </span>
                        </div>
                        <button
                          type="button"
                          className="preview-back-btn"
                          onClick={() => setPreviewOption(null)}
                        >
                          返回实时拓扑
                        </button>
                      </div>
                      <div
                        className={
                          railGraphWide
                            ? "rail-graph-wrap tall"
                            : "rail-graph-wrap"
                        }
                      >
                        <Graph
                          key={`preview:${chosen!.id}:${activePreview.option_id}`}
                          id={`preview:${chosen!.id}:${activePreview.option_id}`}
                          fixture={buildPreviewFixture(activePreview)}
                          persistLayout={false}
                          expanded={railGraphWide}
                          toggle={() => setRailGraphWide((v) => !v)}
                          detail={setGraphDetail}
                        />
                      </div>
                    </>
                  ) : !preferWorkspaceGraph &&
                    turnGraphFixture &&
                    turnGraphFixture.nodes.length > 0 ? (
                    <>
                      <div className="preview-banner live-turn" role="status">
                        <div className="preview-banner-text">
                          <strong>
                            当前对话实时路径草图（未写入正式档案）
                          </strong>
                          <span>实线＝已建档主体，虚线＝对话提及未入档主体</span>
                        </div>
                        {workspaceGraph.nodes.length > 0 && (
                          <button
                            type="button"
                            className="preview-back-btn"
                            onClick={() => setPreferWorkspaceGraph(true)}
                          >
                            查看机构档案拓扑
                          </button>
                        )}
                      </div>
                      <div
                        className={
                          railGraphWide
                            ? "rail-graph-wrap tall"
                            : "rail-graph-wrap"
                        }
                      >
                        <Graph
                          key={
                            `turn:${chosen?.id || "live"}:` +
                            turnGraphFixture.nodes.map((n) => n.id).join() +
                            turnGraphFixture.links.map((l) => l.id).join()
                          }
                          id={`turn:${chosen?.id || "live"}`}
                          fixture={turnGraphFixture}
                          persistLayout={false}
                          expanded={railGraphWide}
                          toggle={() => setRailGraphWide((v) => !v)}
                          detail={setGraphDetail}
                        />
                      </div>
                    </>
                  ) : workspaceGraph.nodes.length > 0 ? (
                    <>
                      {turnGraphFixture && turnGraphFixture.nodes.length > 0 && (
                        <div className="preview-banner" role="status">
                          <div className="preview-banner-text">
                            <strong>当前为机构档案已入账拓扑</strong>
                          </div>
                          <button
                            type="button"
                            className="preview-back-btn"
                            onClick={() => setPreferWorkspaceGraph(false)}
                          >
                            切回当轮实时路径草图
                          </button>
                        </div>
                      )}
                      <div
                        className={
                          railGraphWide
                            ? "rail-graph-wrap tall"
                            : "rail-graph-wrap"
                        }
                      >
                        <Graph
                          key={
                            wid +
                            workspaceGraph.nodes.map((n) => n.id).join() +
                            workspaceGraph.links.map((l) => l.id).join()
                          }
                          id={wid || "workspace"}
                          fixture={workspaceGraph}
                          expanded={railGraphWide}
                          toggle={() => setRailGraphWide((v) => !v)}
                          detail={setGraphDetail}
                        />
                      </div>
                    </>
                  ) : (
                    <p className="subtle rail-empty">
                      发送交易路径描述后，此处将自动绘制本轮资金与货物流拓扑草图。
                    </p>
                  )}
                </div>
              ) : (
                <div role="tabpanel" aria-labelledby="rail-tab-review">
                  {chosen?.state === "reviewing" &&
                  !(isSandboxTurn
                    ? candidateOptions.length > 0
                    : cards?.assessment_issues.length ||
                      cards?.final_answer) ? (
                    <section
                      className="rail-skeleton-wrap"
                      aria-busy="true"
                      aria-label="正在生成判断与动作清单"
                    >
                      <p className="skeleton-status" role="status">
                        {isSandboxTurn
                          ? "正在生成候选架构方案与落地前提…"
                          : "正在生成判断与可执行动作清单…"}
                      </p>
                      <div className="rail-skeleton-card" aria-hidden="true">
                        <span className="sk-pill" />
                        <span className="sk-bar w-100" />
                        <span className="sk-bar w-72" />
                      </div>
                      <div className="rail-skeleton-card" aria-hidden="true">
                        <span className="sk-pill" />
                        <span className="sk-bar w-88" />
                        <span className="sk-bar w-60" />
                      </div>
                    </section>
                  ) : isSandboxTurn ? (
                    <section>
                      <div className="rail-sec-head">
                        <h3>候选架构方案</h3>
                        {!!candidateOptions.length && (
                          <span className="count">{candidateOptions.length}</span>
                        )}
                      </div>
                      {!candidateOptions.length && (
                        <p className="subtle rail-empty">
                          {chosen?.state === "streaming"
                            ? "阶段一拆解完成后自动生成候选方案…"
                            : "暂无可用候选架构方案"}
                        </p>
                      )}
                      {candidateOptions.slice(0, 3).map((opt) => {
                        const isSelected =
                          chosen?.selected_option_id === opt.option_id
                        const otherSelected =
                          Boolean(chosen?.selected_option_id) && !isSelected
                        return (
                          <article
                            key={opt.option_id}
                            className={
                              "option-card" +
                              (opt.recommended ? " recommended" : "") +
                              (isSelected ? " chosen" : "")
                            }
                            data-option-id={opt.option_id}
                          >
                            <div className="option-head">
                              <span className="option-code">
                                {opt.option_id}
                              </span>
                              {opt.recommended && (
                                <span className="option-rec">推荐</span>
                              )}
                              <strong className="option-title">
                                {opt.title}
                              </strong>
                            </div>
                            <div className="option-badges">
                              <span
                                className={"posture-badge " + opt.legal_posture}
                              >
                                {words[opt.legal_posture] || opt.legal_posture}
                              </span>
                              <span
                                className={
                                  "viability-badge " + opt.channel_viability
                                }
                              >
                                {words[opt.channel_viability] ||
                                  opt.channel_viability}
                              </span>
                            </div>
                            <p className="option-risk">{opt.psp_risk_summary}</p>
                            {!!opt.key_prerequisites.length && (
                              <ul className="option-prereqs">
                                {opt.key_prerequisites.slice(0, 4).map((p, i) => (
                                  <li key={i}>{p}</li>
                                ))}
                              </ul>
                            )}
                            <div className="option-actions">
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                disabled={!opt.preview_topology?.nodes?.length}
                                onClick={() => {
                                  if (!chosen) return
                                  setPreviewOption({
                                    turnId: chosen.id,
                                    option: opt,
                                  })
                                  setRailTab("graph")
                                }}
                              >
                                <GitBranch size={13} />
                                预览路径草图
                              </Button>
                              {isSelected ? (
                                <span className="option-selected-tag">
                                  <Check size={12} />
                                  已选定并生成待审提议
                                </span>
                              ) : (
                                <Button
                                  type="button"
                                  size="sm"
                                  disabled={
                                    otherSelected ||
                                    chosen?.state !== "complete" ||
                                    selectingOptionId !== ""
                                  }
                                  onClick={() =>
                                    chosen &&
                                    void selectCandidateOption(chosen.id, opt)
                                  }
                                >
                                  <Layers size={13} />
                                  {selectingOptionId === opt.option_id
                                    ? "转入中…"
                                    : "选定此方案深入核验"}
                                </Button>
                              )}
                            </div>
                          </article>
                        )
                      })}
                    </section>
                  ) : (
                    <section>
                      <div className="rail-sec-head">
                        <h3>判断与动作清单</h3>
                        {((cards?.assessment_issues.length || 0) +
                          proposals.length) > 0 && (
                          <span className="count">
                            {(cards?.assessment_issues.length || 0) +
                              proposals.length}
                          </span>
                        )}
                      </div>
                      {proposals.map((p) => {
                        const route =
                          (p.proposal_route as ProposalRoute) || "planned_todo"
                        const meta =
                          PROPOSAL_ROUTE_LABELS[route] ||
                          PROPOSAL_ROUTE_LABELS.planned_todo
                        return (
                          <article key={p.id} className="proposal-card highlight">
                            <div className="proposal-head">
                              <span className="proposal-pill">{meta.pill}</span>
                            </div>
                            {JSON.parse(p.package_json).objects.map(
                              (o: { ref: string; kind: string; fields: Row }) => (
                                <p key={o.ref}>
                                  {formatProposalObject(o.fields)}
                                </p>
                              ),
                            )}
                            <div className="proposal-actions">
                              <Button
                                size="sm"
                                onClick={() => void handleProposalConfirm(p)}
                              >
                                {meta.button}
                              </Button>
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() =>
                                  action("proposals/" + p.id + "/ignore")
                                }
                              >
                                忽略
                              </Button>
                            </div>
                          </article>
                        )
                      })}
                      {!cards?.assessment_issues.length && !proposals.length && (
                        <p className="subtle rail-empty">
                          {chosen?.state === "streaming"
                            ? "等待阶段一事实拆解完成…"
                            : "发送业务问题后，此处呈现可执行动作清单。"}
                        </p>
                      )}
                      {cards?.assessment_issues
                        .slice(0, 3)
                        .map((i, n) => renderIssue(i, n))}
                      {(cards?.assessment_issues.length || 0) > 3 && (
                        <details className="rail-minor">
                          <summary>
                            其余 {(cards?.assessment_issues.length || 0) - 3}{" "}
                            项次要核对
                          </summary>
                          {cards?.assessment_issues
                            .slice(3)
                            .map((i, offset) => renderIssue(i, offset + 3))}
                        </details>
                      )}
                      {chosen?.state === "complete" && cards && (
                        <Button
                          variant="outline"
                          className="promote-btn"
                          onClick={() => {
                            if (!data?.session.workspace_id) {
                              fail("请先在顶栏选择或新建机构档案")
                              return
                            }
                            const entities = items(
                              (records.entities || []).filter(
                                (e) => Number(e.is_active ?? 1) === 1,
                              ),
                            )
                            if (
                              cards.assessment_issues.length &&
                              !entities.length
                            ) {
                              fail("请先在机构档案页添加主体")
                              return
                            }
                            edit({
                              title: "转入正式评估定稿",
                              fields: cards.assessment_issues.map((i, n) => ({
                                key: String(n),
                                label: i.summary + " · 承受主体",
                                required: true,
                                options: entities,
                                value:
                                  entities.length === 1 ? entities[0][0] : "",
                              })),
                              save: async (v) => {
                                const r = await api<{ id: string }>(
                                  "turns/" + chosen.id + "/promote",
                                  "POST",
                                  {
                                    entity_ids: cards.assessment_issues.map(
                                      (_, n) => v[String(n)],
                                    ),
                                  },
                                )
                                assessment(r.id)
                                view("定稿与待办")
                              },
                            })
                          }}
                        >
                          转入正式评估定稿
                        </Button>
                      )}
                    </section>
                  )}
                  {chosenConfidential ? (
                    <section
                      className="str-confidential-card"
                      role="alert"
                      aria-label="涉疑事项保密限制"
                    >
                      <div className="str-card-head">
                        <ShieldAlert size={15} />
                        <h3>涉疑事项保密限制</h3>
                      </div>
                      <p>
                        当前讨论涉及可疑交易报告或协助调查事项。依据法定保密与禁止通风报信要求，本轮不生成对客沟通提示，请勿向客户披露核查原因。
                      </p>
                    </section>
                  ) : (
                    (cards?.client_advisories.length || 0) > 0 && (
                      <section className="client-advisory-sec">
                        <div className="rail-sec-head">
                          <h3>对客沟通提示</h3>
                          <button
                            type="button"
                            className="copy-btn"
                            onClick={() =>
                              void copyContent(
                                "advisory:" + (chosen?.id || ""),
                                formatClientAdvisories(cards!.client_advisories),
                              )
                            }
                          >
                            {copiedKey === "advisory:" + (chosen?.id || "") ? (
                              <>
                                <Check size={12} />
                                已复制
                              </>
                            ) : (
                              <>
                                <Copy size={12} />
                                复制对客提示
                              </>
                            )}
                          </button>
                        </div>
                        {cards!.client_advisories.map((a, i) => (
                          <article key={i} className="advisory-card">
                            <b>{a.summary}</b>
                            <p>{a.merchant_impact}</p>
                            <p className="advisory-adj">
                              建议：{a.suggested_client_adjustment}
                            </p>
                          </article>
                        ))}
                      </section>
                    )
                  )}
                </div>
              )}
            </aside>
          </main>
        ) : (
          <main className="pages">
            {page === "档案" ? (
              <Archive
                key={wid}
                wid={wid}
                workspace={currentSpace}
                records={records}
                refresh={async () =>
                  archive(await api("workspaces/" + wid + "/records"))
                }
                onWorkspaceChanged={async () => {
                  await lists(wid)
                }}
              />
            ) : (
              <SectionViews
                key={page + wid + aid}
                title={page === "法规库" ? "法规与口径" : "定稿与待办"}
                labels={
                  page === "定稿与待办"
                    ? ["评估定稿与待办", "变更冲击排查"]
                    : ["公开法规与标准", "机构私有口径"]
                }
              >
                {page === "法规库" ? <Library /> : wid ? (
                <Assessments
                  wid={wid}
                  initial={aid}
                  records={records}
                />
                ) : <p className="empty">请先新建或选择机构档案。</p>}
                {!wid ? <p className="empty">请先新建或选择机构档案。</p> : page === "法规库"
                  ? <PrivateKnowledge wid={wid} records={records} />
                  : <RegWatch wid={wid} records={records} />}
              </SectionViews>
            )}
          </main>
        )}
      </div>
      {error && (
        <div role="alert" className="studio-error">
          {error} <button onClick={() => fail("")}>关闭</button>
        </div>
      )}
      {settings && status && (
        <ModelDialog
          status={status}
          close={() => open(false)}
          saved={(s) => {
            configure(s)
            open(false)
            stop()
            consent("")
          }}
        />
      )}
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
      {proposalDiff && wid && (
        <ProfileDiffModal
          wid={wid}
          draft={proposalDiff.draft}
          preview={proposalDiff.preview}
          defaultBasis="核对并更新机构档案待核实属性"
          sourceProposalId={proposalDiff.proposalId}
          onCommitted={async (res) => {
            setProposalDiff(null)
            setNotice(`已更新机构档案并生成快照：${res.display_label}`)
            await refresh(active.current)
            archive(await api("workspaces/" + wid + "/records"))
          }}
          close={() => setProposalDiff(null)}
        />
      )}
      {graphDetail && (
        <Modal title={graphDetail.title} close={() => setGraphDetail(null)}>
          <dl className="detail-list">
            {graphDetail.records.map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        </Modal>
      )}
      {deleteTarget && (
        <Modal title="确认删除会话" close={() => setDeleteTarget(null)}>
          <div className="studio-form">
            <p>
              确定删除历史会话「{deleteTarget.title}」？该操作仅清理未转入评估且未入账的快问记录，删除后不可恢复。
            </p>
            <div className="form-actions">
              <Button variant="outline" onClick={() => setDeleteTarget(null)}>
                取消
              </Button>
              <Button variant="destructive" onClick={() => void confirmDeleteSession()}>
                确认删除
              </Button>
            </div>
          </div>
        </Modal>
      )}
      {decision && (
        <Modal title="记录商业风险决定" close={() => chooseDecision(null)}>
          <div className="studio-form">
            <label>
              接受残余风险的依据
              <textarea
                rows={4}
                value={reason}
                onChange={(e) => reasonText(e.target.value)}
              />
            </label>
            <div className="form-actions">
              <Button variant="outline" onClick={() => chooseDecision(null)}>
                取消
              </Button>
              <Button
                disabled={!reason.trim()}
                onClick={() => {
                  void action(
                    "turns/" + decision.id + "/issues/" + decision.i + "/decision",
                    { rationale: reason },
                  )
                  chooseDecision(null)
                }}
              >
                保存决定
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}

function SectionViews({ title, labels, children }: {
  title: string
  labels: [string, string]
  children: [React.ReactNode, React.ReactNode]
}) {
  const [tab, select] = useState(0)
  return (
    <div className="document governance">
      <h1>{title}</h1>
      <div className="gov-tabs" role="group" aria-label={title + "视图"}>
        {labels.map((label, i) => (
          <button key={label} aria-pressed={i === tab} onClick={() => select(i)}>{label}</button>
        ))}
      </div>
      {children[tab]}
    </div>
  )
}
