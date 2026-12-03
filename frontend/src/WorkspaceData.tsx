import { useEffect, useState } from "react"
import { Graph } from "./Graph"
import type { GraphDetail, Party, Link } from "./graph-data"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import { api, type Row, words } from "./studio-api"
export function Archive({
  records,
  wid,
}: {
  records: Record<string, Row[]>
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
    code: r.entity_kind || r.account_kind || "主体",
    detail: {
      title: r.name,
      records: [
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
  const links: Link[] = []
  for (const f of records.flows || []) {
    const route = [f.from_entity_id, f.via_account_id, f.to_entity_id].filter(
      (id) => nodes.some((n) => n.id === id),
    )
    for (let i = 1; i < route.length; i++)
      links.push({
        id: f.id + i,
        from: route[i - 1],
        to: route[i],
        layer:
          f.flow_kind === "fund_flow"
            ? "资金"
            : f.flow_kind === "goods_flow"
              ? "货流"
              : "控制",
        title: f.flow_kind,
        evidence: "已确认路径",
      })
  }
  return (
    <div className="document">
      <h1>机构档案</h1>
      {nodes.length > 0 && (
        <div className={wide ? "studio-graph wide" : "studio-graph"}>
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
      {Object.entries(records).map(
        ([table, rs]) =>
          rs.length > 0 && (
            <section className="sheet" key={table}>
              <h2>{words[table]}</h2>
              {rs.map((r) => (
                <p key={r.id}>
                  {r.name ||
                    r.field_name ||
                    r.license_kind ||
                    r.description ||
                    r.flow_kind}{" "}
                  {r.value_json || r.scope_desc || r.jurisdiction}
                </p>
              ))}
            </section>
          ),
      )}
      {!Object.values(records).some((rs) => rs.length) && (
        <p className="empty">确认提案后，主体、牌照和路径将在这里显示。</p>
      )}
      {detail && (
        <Modal title={detail.title} close={() => show(null)}>
          {detail.records.map(([k, v]) => (
            <p key={k}>
              {k} · {v}
            </p>
          ))}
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
  async function search() {
    try {
      set(
        await api(
          "knowledge?q=" +
            encodeURIComponent(q) +
            (date ? "&as_of=" + date : ""),
        ),
      )
      fail("")
    } catch (e) {
      fail(String(e))
    }
  }
  useEffect(() => {
    void search()
  }, [])
  return (
    <div className="document">
      <h1>法规库</h1>
      <form
        className="studio-search"
        onSubmit={(e) => {
          e.preventDefault()
          void search()
        }}
      >
        <input
          aria-label="法规关键词"
          value={q}
          onChange={(e) => query(e.target.value)}
        />
        <input
          aria-label="适用日期"
          type="date"
          value={date}
          onChange={(e) => day(e.target.value)}
        />
        <Button>检索</Button>
      </form>
      {error}
      {(["current", "notices"] as const).map((k) => (
        <section className="sheet" key={k}>
          <h2>{k === "current" ? "现行依据" : "待生效与咨询文件"}</h2>
          {data[k].map((a) => (
            <button className="article" key={a.id} onClick={() => select(a)}>
              {a.title}
              <small>
                {a.jurisdiction} · {a.legal_status}
              </small>
            </button>
          ))}
          {!data[k].length && <p className="empty">无匹配条目</p>}
        </section>
      ))}
      {open && (
        <aside role="dialog" aria-label="法条详情" className="law-drawer">
          <Button variant="outline" onClick={() => select(null)}>
            收起法条
          </Button>
          <h2>{open.title}</h2>
          <p>
            {open.jurisdiction} · {open.legal_status}
          </p>
          <p>
            生效 {open.effective_from || "待核"} · 来源核验{" "}
            {open.original_verified_date}
          </p>
          <p>{open.content}</p>
          {open.exceptions.map((e) => (
            <p key={e}>{e}</p>
          ))}
          <p>{open.transition_notes}</p>
          {open.source_url && (
            <a href={open.source_url} target="_blank" rel="noreferrer">
              查看原文
            </a>
          )}
        </aside>
      )}
    </div>
  )
}
