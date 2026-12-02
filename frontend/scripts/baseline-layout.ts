// Comparison fixture: Dagre LR and one shared handle per side, all layers shown.
import dagre from "@dagrejs/dagre"
import type { Party, Link } from "../src/graph-data"
import { layers } from "../src/graph-data"
export const baseline = true
export const width = 116,
  height = 54
export const defaultLayers = (_id: string) => [...layers]
export function positions(nodes: Party[], links: Link[]) {
  const g = new dagre.graphlib.Graph()
    .setGraph({
      rankdir: "LR",
      ranksep: 60,
      nodesep: 22,
      marginx: 10,
      marginy: 15,
    })
    .setDefaultEdgeLabel(() => ({}))
  nodes.forEach((n) => g.setNode(n.id, { width, height }))
  links.forEach((e) => g.setEdge(e.from, e.to))
  dagre.layout(g)
  return Object.fromEntries(
    nodes.map((n) => {
      const p = g.node(n.id)
      return [n.id, { x: p.x - width / 2, y: p.y - height / 2 }]
    }),
  )
}
