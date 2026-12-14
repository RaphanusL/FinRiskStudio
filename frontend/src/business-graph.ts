import type { Link, Party } from "./graph-data"
import { words, type Row, type TurnTopology, type OptionCard } from "./studio-api"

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

export function buildTopologyFixture(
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

export function buildPreviewFixture(option: OptionCard): { nodes: Party[]; links: Link[] } {
  return buildTopologyFixture(
    option.preview_topology,
    `${option.option_id} · ${option.title}`,
    option.option_id,
  )
}

export function buildWorkspaceFixture(records: Record<string, Row[]>, corridorId: string | null) {
  const flows = (records.flows || []).filter((f) => f.corridor_id === corridorId)
  const linked = new Set(flows.flatMap((f) => [f.from_entity_id, f.via_account_id, f.to_entity_id]))
  const entities = (records.entities || []).filter((r) => linked.has(r.id))
  const accounts = (records.accounts || []).filter((r) => linked.has(r.id))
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
  for (const f of flows) {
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
        evidence: `${flowLabel} · 已登记路径`,
        hypothetical: false,
      })
    }
  }
  return { nodes, links }
}
