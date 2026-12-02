import dagre from "@dagrejs/dagre"
import type { Party, Link } from "./graph-data"
import type { Layer } from "./data"
export const baseline = false
export const width = 116,
  height = 54
export const defaultLayers = (id: string): Layer[] => [
  id === "B04" ? "控制" : "资金",
]
export function positions(nodes: Party[], links: Link[]) {
  const g = new dagre.graphlib.Graph()
    .setGraph({
      rankdir: "TB",
      ranksep: 60,
      nodesep: 22,
      marginx: 10,
      marginy: 15,
    })
    .setDefaultEdgeLabel(() => ({}))
  nodes.forEach((n) => g.setNode(n.id, { width, height }))
  const seen = new Set<string>()
  links.forEach((e) => {
    const pair = [e.from, e.to].sort().join("/")
    if (!seen.has(pair)) {
      g.setEdge(e.from, e.to)
      seen.add(pair)
    }
  })
  dagre.layout(g)
  return Object.fromEntries(
    nodes.map((n) => {
      const p = g.node(n.id)
      return [n.id, { x: p.x - width / 2, y: p.y - height / 2 }]
    }),
  )
}
