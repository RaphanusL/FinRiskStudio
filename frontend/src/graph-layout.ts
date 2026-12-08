import dagre from "@dagrejs/dagre"
import type { Party, Link } from "./graph-data"
import type { Layer } from "./data"
export const baseline = false
export const width = 188,
  height = 74
export const defaultLayers = (id: string): Layer[] => [
  id === "B04" ? "控制" : "资金",
]
export function positions(
  nodes: Party[],
  links: Link[],
  rankdir: "TB" | "LR" = "TB",
) {
  const connectedIds = new Set<string>()
  for (const e of links) {
    connectedIds.add(e.from)
    connectedIds.add(e.to)
  }
  const connected = nodes.filter((n) => connectedIds.has(n.id))
  const isolated = nodes.filter((n) => !connectedIds.has(n.id))
  const result: Record<string, { x: number; y: number }> = {}

  let nextY = 20
  if (connected.length > 0) {
    const g = new dagre.graphlib.Graph()
      .setGraph({
        rankdir,
        ranksep: rankdir === "LR" ? 64 : 68,
        nodesep: rankdir === "LR" ? 36 : 32,
        marginx: 20,
        marginy: 20,
      })
      .setDefaultEdgeLabel(() => ({}))
    connected.forEach((n) => g.setNode(n.id, { width, height }))
    const seen = new Set<string>()
    links.forEach((e) => {
      if (!connectedIds.has(e.from) || !connectedIds.has(e.to)) return
      const pair = [e.from, e.to].sort().join("/")
      if (!seen.has(pair)) {
        g.setEdge(e.from, e.to)
        seen.add(pair)
      }
    })
    dagre.layout(g)
    let maxBottom = 0
    for (const n of connected) {
      const p = g.node(n.id)
      const x = p.x - width / 2
      const y = p.y - height / 2
      result[n.id] = { x, y }
      if (y + height > maxBottom) maxBottom = y + height
    }
    nextY = maxBottom + 56
  }

  if (isolated.length > 0) {
    const cols = Math.min(4, Math.max(2, Math.ceil(Math.sqrt(isolated.length))))
    const gapX = 28
    const gapY = 24
    isolated.forEach((n, idx) => {
      const col = idx % cols
      const row = Math.floor(idx / cols)
      result[n.id] = {
        x: 20 + col * (width + gapX),
        y: nextY + row * (height + gapY),
      }
    })
  }

  return result
}
