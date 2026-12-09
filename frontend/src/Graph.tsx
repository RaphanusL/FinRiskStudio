import { useEffect, useMemo, useRef, useState } from "react"
import {
  ReactFlow,
  Handle,
  Position,
  MarkerType,
  Controls,
  Background,
  ReactFlowProvider,
  useReactFlow,
  useNodesState,
  BaseEdge,
  getBezierPath,
  type EdgeProps,
  type NodeProps,
  type Node,
  type Edge,
} from "@xyflow/react"
import { Expand, Minimize2, Network, RotateCcw } from "lucide-react"
import {
  graphData,
  colors,
  layers,
  type GraphDetail,
  type Link,
  type Party,
} from "./graph-data"
import {
  baseline,
  defaultLayers,
  positions,
  width,
  height,
} from "./graph-layout"
import type { CaseId, Layer } from "./data"
import { Button } from "./components/ui/button"

const slots: Record<Layer, number> = { 资金: 25, 货流: 50, 控制: 75 }
const partyTypes = { party: PartyNode }
const linkTypes = { route: RouteEdge }
function PartyNode({
  data,
}: NodeProps<
  Node<{
    name: string
    code: string
    horizontal?: boolean
    hypothetical?: boolean
  }>
>) {
  const horizontal = data.horizontal ?? baseline
  const faces = horizontal
    ? [Position.Left, Position.Right]
    : [Position.Top, Position.Bottom]
  return (
    <div
      className={"party" + (data.hypothetical ? " hypothetical" : "")}
      data-hypothetical={data.hypothetical ? "true" : "false"}
      style={{ width, height }}
      title={`${data.code} · ${data.name}${data.hypothetical ? "（拟接入/假设节点）" : ""}`}
    >
      {faces.flatMap((face) =>
        layers.flatMap((layer) =>
          (["source", "target"] as const).map((type) => (
            <Handle
              key={face + layer + type}
              id={face + layer + type}
              type={type}
              position={face}
              isConnectable={false}
              style={{
                ...(horizontal
                  ? { top: (baseline ? 50 : slots[layer]) + "%" }
                  : { left: slots[layer] + "%" }),
                opacity: 0,
              }}
            />
          )),
        ),
      )}
      <small title={data.code}>{data.code}</small>
      <strong title={data.name}>{data.name}</strong>
    </div>
  )
}
function RouteEdge(props: EdgeProps) {
  const [d] = getBezierPath(props)
  return (
    <BaseEdge
      id={props.id}
      path={d}
      markerEnd={props.markerEnd}
      style={props.style}
      interactionWidth={12}
    />
  )
}
type Points = Record<string, { x: number; y: number }>
function readPrefs(id: string): Points {
  try {
    return JSON.parse(sessionStorage.getItem("ui_layout_prefs:" + id) ?? "{}")
  } catch {
    return {}
  }
}
export function Graph(props: {
  fixture?: {nodes: Party[], links: Link[]}
  id: string
  expanded: boolean
  toggle: () => void
  detail: (d: GraphDetail) => void
  persistLayout?: boolean
}) {
  return (
    <ReactFlowProvider>
      <Canvas key={props.id} {...props} />
    </ReactFlowProvider>
  )
}
function Canvas({
  id,
  fixture: live,
  expanded,
  toggle,
  detail,
  persistLayout = true,
}: {
  fixture?: {nodes: Party[], links: Link[]}
  id: string
  expanded: boolean
  toggle: () => void
  detail: (d: GraphDetail) => void
  persistLayout?: boolean
}) {
  const horizontal = Boolean(live) || baseline
  const fixture = live ?? graphData[id as CaseId],
    layout = useMemo(
      () => positions(fixture.nodes, fixture.links, horizontal ? "LR" : "TB"),
      [fixture, horizontal],
    )
  const prefs = useRef(persistLayout ? readPrefs(id) : {})
  const [active, setActive] = useState<Layer[]>(() => live ? layers : defaultLayers(id))
  const scenarioNodes = useMemo(
    () =>
      fixture.nodes.map((n) => ({
        id: n.id,
        type: "party",
        data: {
          name: n.name,
          code: n.code,
          horizontal,
          hypothetical: Boolean(n.hypothetical),
        },
        position: prefs.current[n.id] ?? layout[n.id],
        ariaLabel: n.name,
      })),
    [fixture, layout, horizontal],
  )
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(scenarioNodes)
  const { fitView } = useReactFlow()
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const host = box.current
    if (!host) return
    let raf = 0
    const scheduleFit = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(() => {
        void fitView({ padding: 0.14, maxZoom: 1.15 })
      })
    }
    const observer = new ResizeObserver(scheduleFit)
    observer.observe(host)
    scheduleFit()
    return () => {
      observer.disconnect()
      cancelAnimationFrame(raf)
    }
  }, [fitView, nodes.length, expanded])
  const links = fixture.links.filter((e) => active.includes(e.layer))
  const edges: Edge[] = links.flatMap((e) => {
    const src = nodes.find((n) => n.id === e.from),
      dst = nodes.find((n) => n.id === e.to)
    if (!src || !dst) return []
    const forward = horizontal
      ? src.position.x <= dst.position.x
      : src.position.y <= dst.position.y
    const sourceFace = horizontal
      ? forward
        ? Position.Right
        : Position.Left
      : forward
        ? Position.Bottom
        : Position.Top
    const destFace = horizontal
      ? forward
        ? Position.Left
        : Position.Right
      : forward
        ? Position.Top
        : Position.Bottom
    return [{
      id: e.id,
      source: e.from,
      target: e.to,
      type: "route",
      sourceHandle: sourceFace + e.layer + "source",
      targetHandle: destFace + e.layer + "target",
      ariaLabel: e.title,
      style: {
        stroke: colors[e.layer],
        strokeWidth: 2,
        strokeDasharray: e.hypothetical
          ? "6 4"
          : e.layer === "控制"
            ? "4 3"
            : e.layer === "货流"
              ? "8 3"
              : undefined,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: colors[e.layer],
        width: 12,
        height: 12,
      },
    }]
  })
  function edgeInfo(l: Link) {
    const from = fixture.nodes.find((n) => n.id === l.from)!,
      to = fixture.nodes.find((n) => n.id === l.to)!
    detail({
      title: l.title,
      records: [
        ["关系类型", l.layer],
        ["流向", from.name + " → " + to.name],
        ["路径证据", l.evidence],
        ...to.detail.records,
      ],
    })
  }
  return (
    <div className="graph-panel">
      <div className="rail-section-title">
        <h3>路径拓扑</h3>
        <Button variant="outline" size="sm" onClick={toggle}>
          {expanded ? <Minimize2 /> : <Expand />}
          {live
            ? expanded
              ? "还原高度"
              : "放大画布"
            : expanded
              ? "收回"
              : "展开半屏"}
        </Button>
      </div>
      <div className="layer-row" aria-label="流向图层">
        {layers.map((l) => (
          <button
            key={l}
            aria-pressed={active.includes(l)}
            onClick={() =>
              setActive((a) =>
                a.includes(l) ? a.filter((x) => x !== l) : [...a, l],
              )
            }
          >
            <i style={{ background: colors[l] }} />
            {l}
          </button>
        ))}
      </div>
      <div ref={box} className="graph-box" data-testid="graph">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={partyTypes}
          edgeTypes={linkTypes}
          fitView
          fitViewOptions={{ padding: 0.13, maxZoom: 1.2 }}
          minZoom={0.2}
          maxZoom={2}
          nodesConnectable={false}
          edgesReconnectable={false}
          deleteKeyCode={null}
          onNodesChange={onNodesChange}
          onNodeClick={(_, n) =>
            detail(fixture.nodes.find((p) => p.id === n.id)!.detail)
          }
          onEdgeClick={(_, e) =>
            edgeInfo(fixture.links.find((l) => l.id === e.id)!)
          }
          onNodeDragStop={(_, n) => {
            prefs.current = { ...prefs.current, [n.id]: n.position }
            if (persistLayout) {
              sessionStorage.setItem(
                "ui_layout_prefs:" + id,
                JSON.stringify(prefs.current),
              )
            }
          }}
        >
          <Background gap={17} size={1} color="#cbd4cf" />
          <Controls showInteractive={false} position="bottom-left" />
        </ReactFlow>
      </div>
      <div className="graph-caption">
        <span>拖动仅调整显示布局</span>
        <button
          onClick={() => {
            if (persistLayout) {
              sessionStorage.removeItem("ui_layout_prefs:" + id)
            }
            prefs.current = {}
            setNodes(
              scenarioNodes.map((n) => ({ ...n, position: layout[n.id] })),
            )
            requestAnimationFrame(() => {
              void fitView({ padding: 0.13, maxZoom: 1.2 })
            })
          }}
        >
          <RotateCcw size={12} />
          复位
        </button>
      </div>
      <div className="rail-section-title">
        <h3>路径关系</h3>
        <span className="count">{links.length}</span>
      </div>
      <div className="link-list">
        {links.map((l) => (
          <button key={l.id} onClick={() => edgeInfo(l)}>
            <i style={{ background: colors[l.layer] }} />
            <span>{l.title}</span>
            <small>{l.layer}</small>
          </button>
        ))}
        {!links.length && (
          <p className="empty">
            <Network size={16} />
            当前图层没有路径关系
          </p>
        )}
      </div>
    </div>
  )
}
