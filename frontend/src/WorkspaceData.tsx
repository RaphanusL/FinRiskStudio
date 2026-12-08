import { useEffect, useState } from "react"
import { ChevronRight, ExternalLink } from "lucide-react"
import { Graph } from "./Graph"
import type { GraphDetail, Party, Link } from "./graph-data"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import { api, errText, jurisdictions, words, type Row } from "./studio-api"
import { Register } from "./Governance"

export function Archive({
  records,
  wid,
  refresh,
}: {
  records: Record<string, Row[]>
  refresh: () => Promise<void>
  wid: string
}) {
  const [detail, show] = useState<GraphDetail | null>(null),
    [wide, expand] = useState(false)
  const entities = records.entities || [],
    accounts = records.accounts || [],
    licenses = records.licenses || []
  const nodes: Party[] = [...entities, ...accounts].map((r) => ({
    id: r.id,
    name: r.name,
    code:
      (r.entity_kind || r.account_kind) === "unknown"
        ? "类型待核"
        : r.entity_kind || r.account_kind || "主体",
    detail: {
      title: r.name,
      records: [
        ["类型", (r.entity_kind || r.account_kind) === "unknown" ? "类型待核" : r.entity_kind || r.account_kind || "主体"],
        ["属地", r.jurisdiction || "待核"],
        [
          "牌照",
          licenses
            .filter((l) => l.entity_id === r.id)
            .map((l) => l.license_kind)
            .join("、") || "待核",
        ],
      ],
    },
  }))
  const nodeNameMap = new Map(nodes.map((n) => [n.id, n.name]))
  const links: Link[] = []
  for (const f of records.flows || []) {
    const route = [f.from_entity_id, f.via_account_id, f.to_entity_id].filter(
      (id) => nodes.some((n) => n.id === id),
    )
    const flowLabel = words[f.flow_kind] || f.flow_kind
    const layer: Link["layer"] =
      f.flow_kind === "fund_flow"
        ? "资金"
        : f.flow_kind === "goods_flow"
          ? "货流"
          : "控制"
    for (let i = 1; i < route.length; i++) {
      const fromName = nodeNameMap.get(route[i - 1]) || route[i - 1]
      const toName = nodeNameMap.get(route[i]) || route[i]
      const title =
        f.flow_kind === "fund_flow" || f.flow_kind === "goods_flow"
          ? `${fromName} → ${toName}`
          : `${fromName} → ${toName}（${flowLabel}）`
      links.push({
        id: f.id + i,
        from: route[i - 1],
        to: route[i],
        layer,
        title,
        evidence: `${flowLabel} · 已确认路径`,
      })
    }
  }
  return (
    <div className="document">
      <h1>机构档案</h1>
      {wid ? (
        <Register wid={wid} records={records} refresh={refresh} />
      ) : (
        <p className="empty">请先新建或选择机构档案。</p>
      )}
      {nodes.length > 0 && (
        <div className={wide ? "studio-graph tall" : "studio-graph"}>
          <Graph
            key={
              wid +
              nodes.map((n) => n.id).join() +
              links.map((l) => l.id).join()
            }
            id={wid}
            fixture={{ nodes, links }}
            expanded={wide}
            toggle={() => expand(!wide)}
            detail={show}
          />
        </div>
      )}
      {detail && (
        <Modal title={detail.title} close={() => show(null)}>
          <dl className="detail-list">
            {detail.records.map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        </Modal>
      )}
    </div>
  )
}

type Article = {
  id: string
  title: string
  jurisdiction: string
  legal_status: string
  effective_from: string
  original_verified_date: string
  content: string
  transition_notes: string
  source_url?: string
  exceptions: string[]
}

export function Library() {
  const [q, query] = useState("跨境支付"),
    [date, day] = useState(""),
    [data, set] = useState<{ current: Article[]; notices: Article[] }>({
      current: [],
      notices: [],
    }),
    [open, select] = useState<Article | null>(null),
    [error, fail] = useState("")

  async function search(nextQ = q, nextDate = date) {
    try {
      set(
        await api(
          "knowledge?q=" +
            encodeURIComponent(nextQ) +
            (nextDate ? "&as_of=" + nextDate : ""),
        ),
      )
      fail("")
    } catch (e) {
      fail(errText(e))
    }
  }

  useEffect(() => {
    void search()
  }, [])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") select(null)
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [open])

  return (
    <>
      <form
        className="studio-search"
        onSubmit={(e) => {
          e.preventDefault()
          void search()
        }}
      >
        <input
          className="search-keyword"
          aria-label="法规关键词"
          placeholder="搜索法规标题、条文关键词…"
          value={q}
          onChange={(e) => query(e.target.value)}
        />
        <label className="search-date">
          <span>适用基准日</span>
          <input
            aria-label="适用日期"
            type="date"
            value={date}
            onChange={(e) => day(e.target.value)}
          />
        </label>
        <Button>检索</Button>
        {(q || date) && (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              query("")
              day("")
              void search("", "")
            }}
          >
            清空
          </Button>
        )}
      </form>
      {error && <p role="alert" className="gov-alert">{error}</p>}
      {(["current", "notices"] as const).map((k) => (
        <section className="sheet" key={k}>
          <div className="sheet-title">
            <h2>{k === "current" ? "现行依据" : "待生效与咨询文件"}</h2>
            <span className="count">{data[k].length}</span>
          </div>
          {data[k].map((a) => (
            <button
              type="button"
              className="article"
              key={a.id}
              onClick={() => select(a)}
            >
              <span className="article-title">{a.title}</span>
              <span className="article-meta">
                <span className="article-jur">
                  {jurisdictions[a.jurisdiction] || a.jurisdiction}
                </span>
                <span className={"article-status " + a.legal_status}>
                  {words[a.legal_status] || a.legal_status}
                </span>
                <ChevronRight size={14} className="article-arrow" />
              </span>
            </button>
          ))}
          {!data[k].length && <p className="empty">无匹配条目</p>}
        </section>
      ))}
      {open && (
        <>
          <div
            className="law-backdrop"
            aria-hidden="true"
            onClick={() => select(null)}
          />
          <aside
            role="dialog"
            aria-modal="true"
            aria-label="法条详情"
            className="law-drawer"
          >
            <div className="law-drawer-head">
              <h2>{open.title}</h2>
              <Button
                variant="outline"
                size="sm"
                onClick={() => select(null)}
              >
                收起法条
              </Button>
            </div>
            <div className="law-meta">
              <span className="article-jur">
                {jurisdictions[open.jurisdiction] || open.jurisdiction}
              </span>
              <span className={"article-status " + open.legal_status}>
                {words[open.legal_status] || open.legal_status}
              </span>
              <span className="law-dates">
                生效日：{open.effective_from || "待核"} · 来源核验：
                {open.original_verified_date || "待核"}
              </span>
            </div>
            <div className="law-section">
              <h3>条文要点</h3>
              <p className="source-text">{open.content}</p>
            </div>
            {!!open.exceptions.length && (
              <div className="law-section">
                <h3>例外情形</h3>
                <ul className="law-list">
                  {open.exceptions.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              </div>
            )}
            {open.transition_notes && (
              <div className="law-section">
                <h3>过渡期与执行说明</h3>
                <p className="source-text">{open.transition_notes}</p>
              </div>
            )}
            {open.source_url && (
              <div className="law-source-link">
                <a href={open.source_url} target="_blank" rel="noreferrer">
                  查看官方原文
                  <ExternalLink size={13} />
                </a>
              </div>
            )}
          </aside>
        </>
      )}
    </>
  )
}
