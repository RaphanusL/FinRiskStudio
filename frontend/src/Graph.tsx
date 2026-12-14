import { useEffect, useMemo, useRef, useState } from "react"
import {
  ReactFlow,
  Handle,
  Position,
  MarkerType,
  Controls,
  Background,
  ReactFlowProvider,
  EdgeLabelRenderer,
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
  liveWidth,
  liveHeight,
} from "./graph-layout"
import type { CaseId, Layer } from "./data"
import { Button } from "./components/ui/button"

const slots: Record<Layer, number> = { 资金: 25, 货流: 50, 控制: 75 }
const allFaces = [Position.Top, Position.Bottom, Position.Left, Position.Right]
const partyTypes = { party: PartyNode }
const linkTypes = { route: RouteEdge }

function PartyNode({
  data,
}: NodeProps<
  Node<{
    name: string
    code: string
    isLive?: boolean
    horizontal?: boolean
    hypothetical?: boolean
    variant?: "default" | "external_affiliate"
    badge?: string
    badgeTone?: "ok" | "warn" | "neutral"
  }>
>) {
  const isLive = Boolean(data.isLive)
  const horizontal = data.horizontal ?? baseline
  const faces = isLive
    ? allFaces
    : horizontal
      ? [Position.Left, Position.Right]
      : [Position.Top, Position.Bottom]
  const nodeClass =
    "party" +
    (isLive ? " live-party" : "") +
    (data.hypothetical ? " hypothetical" : "") +
    (data.variant === "external_affiliate" ? " external-affiliate" : "") +
    (data.badge ? " has-status-badge" : "")
  return (
    <div
      className={nodeClass}
      data-hypothetical={data.hypothetical ? "true" : "false"}
      style={
        isLive
          ? { width: liveWidth, minHeight: liveHeight }
          : { width, minHeight: height }
      }
      title={`${data.code} · ${data.name}${data.badge ? ` · ${data.badge}` : ""}${data.hypothetical ? "（对话提及/未入档节点）" : ""}`}
    >
      {faces.flatMap((face) =>
        layers.flatMap((layer) =>
          (["source", "target"] as const).map((type) => {
            const isVerticalFace =
              face === Position.Left || face === Position.Right
            return (
              <Handle
                key={face + layer + type}
                id={face + layer + type}
                type={type}
                position={face}
                isConnectable={false}
                style={{
                  ...(isVerticalFace
                    ? { top: (isLive ? slots[layer] : baseline ? 50 : slots[layer]) + "%" }
                    : { left: slots[layer] + "%" }),
                  opacity: 0,
                }}
              />
            )
          }),
        ),
      )}
      <small title={data.code}>{data.code}</small>
      <strong title={data.name}>{data.name}</strong>
      {data.badge && (
        <span
          className={"party-status-badge " + (data.badgeTone || "neutral")}
          title={data.badge}
        >
          {data.badge}
        </span>
      )}
    </div>
  )
}

type RouteEdgeData = {
  edgeLabel?: string
  layerColor?: string
  returnArc?: "right" | "bottom" | null
}

function RouteEdge(props: EdgeProps<Edge<RouteEdgeData>>) {
  const arcMode = props.data?.returnArc
  let d = ""
  let labelX = 0
  let labelY = 0

  if (arcMode === "right") {
    const baseRight = Math.max(props.sourceX, props.targetX)
    const outX = baseRight + 54
    d = `M ${props.sourceX},${props.sourceY} C ${outX},${props.sourceY} ${outX},${props.targetY} ${props.targetX},${props.targetY}`
    labelX = 0.25 * baseRight + 0.75 * outX
    labelY = (props.sourceY + props.targetY) / 2
  } else if (arcMode === "bottom") {
    const baseBottom = Math.max(props.sourceY, props.targetY)
    const outY = baseBottom + 52
    d = `M ${props.sourceX},${props.sourceY} C ${props.sourceX},${outY} ${props.targetX},${outY} ${props.targetX},${props.targetY}`
    labelX = (props.sourceX + props.targetX) / 2
    labelY = 0.25 * baseBottom + 0.75 * outY
  } else {
    const [bz, lx, ly] = getBezierPath(props)
    d = bz
    labelX = lx
    labelY = ly
  }

  const label = props.data?.edgeLabel
  return (
    <>
      <BaseEdge
        id={props.id}
        path={d}
        markerEnd={props.markerEnd}
        style={props.style}
        interactionWidth={14}
      />
      {label && (
        <EdgeLabelRenderer>
          <div
            className="live-edge-pill nodrag nopan"
            style={{
              transform: `translate(-50%, -50%) translate(${labelX}px,${labelY}px)`,
              borderColor: props.data?.layerColor || "#8b857b",
              color: props.data?.layerColor || "#2a2723",
            }}
            title={label}
          >
            {label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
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
  fixture?: { nodes: Party[]; links: Link[] }
  id: string
  expanded: boolean
  toggle: () => void
  detail: (d: GraphDetail) => void
  persistLayout?: boolean
  title?: string
  hideLayerToggles?: boolean
  hideLinkList?: boolean
  legendNote?: string
  direction?: "TB" | "LR"
}) {
  return (
    <ReactFlowProvider>
      <Canvas
        key={`${props.id}:${props.direction || "auto"}`}
        {...props}
      />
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
  title = "路径拓扑",
  hideLayerToggles = false,
  hideLinkList = false,
  legendNote,
  direction,
}: {
  fixture?: { nodes: Party[]; links: Link[] }
  id: string
  expanded: boolean
  toggle: () => void
  detail: (d: GraphDetail) => void
  persistLayout?: boolean
  title?: string
  hideLayerToggles?: boolean
  hideLinkList?: boolean
  legendNote?: string
  direction?: "TB" | "LR"
}) {
  const isLive = Boolean(live)
  const effectiveDir: "TB" | "LR" = isLive
    ? direction || (expanded ? "LR" : "TB")
    : baseline
      ? "LR"
      : "TB"
  const horizontal = effectiveDir === "LR"
  const fixture = live ?? graphData[id as CaseId]
  const layout = useMemo(
    () =>
      isLive
        ? positions(fixture.nodes, fixture.links, effectiveDir, {
            w: liveWidth,
            h: liveHeight,
            ranksep: effectiveDir === "TB" ? 56 : 74,
            nodesep: effectiveDir === "TB" ? 34 : 38,
          })
        : positions(fixture.nodes, fixture.links, horizontal ? "LR" : "TB"),
    [fixture, isLive, effectiveDir, horizontal],
  )
  const prefs = useRef(persistLayout ? readPrefs(id) : {})
  const [active, setActive] = useState<Layer[]>(() =>
    live ? layers : defaultLayers(id),
  )
  const scenarioNodes = useMemo(
    () =>
      fixture.nodes.map((n) => ({
        id: n.id,
        type: "party",
        data: {
          name: n.name,
          code: n.code,
          isLive,
          horizontal,
          hypothetical: Boolean(n.hypothetical),
          variant: n.variant,
          badge: n.badge,
          badgeTone: n.badgeTone,
        },
        position: prefs.current[n.id] ?? layout[n.id],
        ariaLabel: n.name,
      })),
    [fixture, layout, isLive, horizontal],
  )
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(scenarioNodes)
  useEffect(() => {
    setNodes(scenarioNodes)
  }, [scenarioNodes, setNodes])

  const { fitView, fitBounds } = useReactFlow()
  const box = useRef<HTMLDivElement>(null)
  const links = fixture.links.filter((e) => active.includes(e.layer))
  const hasRightReturnArc = useMemo(
    () =>
      isLive &&
      !horizontal &&
      links.some((e) => {
        const s = nodes.find((n) => n.id === e.from)
        const t = nodes.find((n) => n.id === e.to)
        return Boolean(s && t && s.position.y > t.position.y + 18)
      }),
    [isLive, horizontal, links, nodes],
  )
  const hasBottomReturnArc = useMemo(
    () =>
      isLive &&
      horizontal &&
      links.some((e) => {
        const s = nodes.find((n) => n.id === e.from)
        const t = nodes.find((n) => n.id === e.to)
        return Boolean(s && t && s.position.x > t.position.x + 18)
      }),
    [isLive, horizontal, links, nodes],
  )

  const fitLiveOrBase = () => {
    if (isLive && nodes.length > 0 && (hasRightReturnArc || hasBottomReturnArc)) {
      let minX = Infinity
      let minY = Infinity
      let maxX = -Infinity
      let maxY = -Infinity
      for (const n of nodes) {
        if (n.position.x < minX) minX = n.position.x
        if (n.position.y < minY) minY = n.position.y
        if (n.position.x + liveWidth > maxX) maxX = n.position.x + liveWidth
        if (n.position.y + liveHeight > maxY) maxY = n.position.y + liveHeight
      }
      void fitBounds(
        {
          x: minX,
          y: minY,
          width: maxX - minX + (hasRightReturnArc ? 104 : 0),
          height: maxY - minY + (hasBottomReturnArc ? 72 : 0),
        },
        { padding: 0.1 },
      )
      return
    }
    void fitView({
      padding: isLive ? 0.16 : 0.14,
      maxZoom: isLive ? 1.08 : 1.15,
    })
  }

  useEffect(() => {
    const host = box.current
    if (!host) return
    let raf = 0
    const scheduleFit = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(fitLiveOrBase)
    }
    const observer = new ResizeObserver(scheduleFit)
    observer.observe(host)
    scheduleFit()
    return () => {
      observer.disconnect()
      cancelAnimationFrame(raf)
    }
  }, [
    fitView,
    fitBounds,
    nodes.length,
    expanded,
    isLive,
    effectiveDir,
    hasRightReturnArc,
    hasBottomReturnArc,
  ])
  const edges: Edge<RouteEdgeData>[] = links.flatMap((e) => {
    const src = nodes.find((n) => n.id === e.from),
      dst = nodes.find((n) => n.id === e.to)
    if (!src || !dst) return []

    let sourceFace: Position
    let destFace: Position
    let returnArc: "right" | "bottom" | null = null

    if (isLive && !horizontal && src.position.y > dst.position.y + 18) {
      // Upward return flow (e.g. goods_flow from bottom seller back to top buyer): route cleanly around the right side
      sourceFace = Position.Right
      destFace = Position.Right
      returnArc = "right"
    } else if (isLive && horizontal && src.position.x > dst.position.x + 18) {
      // Backward return flow in LR mode: route cleanly underneath intermediate nodes
      sourceFace = Position.Bottom
      destFace = Position.Bottom
      returnArc = "bottom"
    } else {
      const forward = horizontal
        ? src.position.x <= dst.position.x
        : src.position.y <= dst.position.y
      sourceFace = horizontal
        ? forward
          ? Position.Right
          : Position.Left
        : forward
          ? Position.Bottom
          : Position.Top
      destFace = horizontal
        ? forward
          ? Position.Left
          : Position.Right
        : forward
          ? Position.Top
          : Position.Bottom
    }

    return [
      {
        id: e.id,
        source: e.from,
        target: e.to,
        type: "route",
        sourceHandle: sourceFace + e.layer + "source",
        targetHandle: destFace + e.layer + "target",
        ariaLabel: e.title,
        data: isLive
          ? {
              edgeLabel: e.actionLabel,
              layerColor: colors[e.layer],
              returnArc,
            }
          : undefined,
        style: {
          stroke: colors[e.layer],
          strokeWidth: 2,
          strokeDasharray:
            e.edgeStyle === "solid"
              ? undefined
              : e.edgeStyle === "dashed"
                ? "5 4"
                : e.hypothetical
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
      },
    ]
  })

  function edgeInfo(l: Link) {
    const from = fixture.nodes.find((n) => n.id === l.from)!,
      to = fixture.nodes.find((n) => n.id === l.to)!
    detail({
      title: l.routeLabel || `${from.name} → ${to.name}`,
      records: [
        ["关系类型", l.layer],
        ["流向节点", from.name + " → " + to.name],
        ["业务动作", l.actionLabel || l.title],
        ["路径证据", l.evidence],
        ...to.detail.records,
      ],
    })
  }

  return (
    <div className="graph-panel">
      <div className="rail-section-title">
        <h3>{title}</h3>
        <Button variant="outline" size="sm" onClick={toggle}>
          {expanded ? <Minimize2 /> : <Expand />}
          {live
            ? expanded
              ? "还原视图"
              : "放大画布"
            : expanded
              ? "收回"
              : "展开半屏"}
        </Button>
      </div>
      {!hideLayerToggles && (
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
      )}
      {legendNote && <p className="graph-legend-note">{legendNote}</p>}
      <div ref={box} className="graph-box" data-testid="graph">
        <ReactFlow
          proOptions={{ hideAttribution: true }}
          nodes={nodes}
          edges={edges}
          nodeTypes={partyTypes}
          edgeTypes={linkTypes}
          fitView
          fitViewOptions={{
            padding: isLive ? 0.16 : 0.13,
            maxZoom: isLive ? 1.08 : 1.2,
          }}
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
        <span>拖动仅调整显示布局 · 点击节点或连线查看明细</span>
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
              fitLiveOrBase()
            })
          }}
        >
          <RotateCcw size={12} />
          复位
        </button>
      </div>
      {!hideLinkList && (
        <>
          <div className="rail-section-title">
            <h3>路径关系</h3>
            <span className="count">{links.length}</span>
          </div>
          <div className="link-list">
            {links.map((l) => (
              <button
                key={l.id}
                className={l.routeLabel ? "rich-link-row" : undefined}
                onClick={() => edgeInfo(l)}
              >
                <i style={{ background: colors[l.layer] }} />
                {l.routeLabel ? (
                  <span className="link-row-main">
                    <strong>{l.routeLabel}</strong>
                    {l.actionLabel && <em>{l.actionLabel}</em>}
                  </span>
                ) : (
                  <span>{l.title}</span>
                )}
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
        </>
      )}
    </div>
  )
}
