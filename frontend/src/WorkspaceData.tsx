import { useEffect, useState } from "react"
import {
  Building2,
  Check,
  ChevronRight,
  ExternalLink,
  Landmark,
  Plus,
  ShieldCheck,
  Sparkles,
} from "lucide-react"
import { Graph } from "./Graph"
import type { GraphDetail, Party, Link } from "./graph-data"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import { api, errText, jurisdictions, words, type Row } from "./studio-api"
import { EditDialog, Register, type Editor } from "./Governance"

type ExtractedPackage = {
  objects: { ref: string; kind: string; fields: Record<string, unknown> }[]
}

const LICENSE_PRESETS = [
  {
    code: "HK_MSO",
    label: "香港 MSO",
    jurisdiction: "HK",
    entityName: "香港持牌主体（MSO）",
    scope: "货币兑换及跨境汇款服务",
  },
  {
    code: "SG_MPI",
    label: "新加坡 MPI",
    jurisdiction: "SG",
    entityName: "新加坡持牌主体（MPI）",
    scope: "跨境汇款及大型支付机构受规管服务",
  },
  {
    code: "SG_SPI",
    label: "新加坡 SPI",
    jurisdiction: "SG",
    entityName: "新加坡持牌主体（SPI）",
    scope: "标准支付机构受规管服务",
  },
  {
    code: "CN_PSP",
    label: "境内支付牌照",
    jurisdiction: "CN",
    entityName: "境内持牌支付主体",
    scope: "境内非银行支付及跨境外汇名录业务",
  },
  {
    code: "CN_1039_WZF",
    label: "外综服 / 1039 备案",
    jurisdiction: "CN",
    entityName: "境内贸易备案主体",
    scope: "外综服或 1039 市场采购贸易备案",
  },
] as const

function describePackageObject(obj: {
  kind: string
  fields: Record<string, unknown>
}): string {
  const f = obj.fields
  if (obj.kind === "entity") {
    const jur = f.jurisdiction
      ? `（${jurisdictions[String(f.jurisdiction)] || String(f.jurisdiction)}）`
      : ""
    return `机构主体：${String(f.name || "")}${jur}`
  }
  if (obj.kind === "license") {
    const lk = String(f.license_kind || "")
    return `牌照/备案：${words[lk] || lk}${f.scope_desc ? ` · ${String(f.scope_desc)}` : ""}`
  }
  if (obj.kind === "account") {
    const ak = String(f.account_kind || "")
    return `合作银行账户：${String(f.name || "")}${ak && ak !== "unknown" ? `（${words[ak] || ak}）` : ""}`
  }
  if (obj.kind === "fact") {
    const val = Array.isArray(f.value)
      ? f.value.join(" / ")
      : typeof f.value === "string"
        ? f.value
        : JSON.stringify(f.value)
    const label =
      f.field_name === "settlement_currencies"
        ? "主要结算币种"
        : String(f.field_name || "补充信息")
    return `${label}：${val}`
  }
  return `${words[obj.kind] || obj.kind}：${String(f.name || "")}`
}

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
    [wide, expand] = useState(false),
    [editor, setEditor] = useState<Editor | null>(null),
    [quickText, setQuickText] = useState(""),
    [quickBusy, setQuickBusy] = useState(false),
    [quickError, setQuickError] = useState(""),
    [quickNotice, setQuickNotice] = useState(""),
    [extractedPkg, setExtractedPkg] = useState<ExtractedPackage | null>(null),
    [applyingPreset, setApplyingPreset] = useState("")
  const entities = records.entities || [],
    accounts = records.accounts || [],
    licenses = records.licenses || []
  const entityNameMap = new Map(entities.map((e) => [e.id, e.name]))
  const existingLicenseKinds = new Set(licenses.map((l) => l.license_kind))

  const nodes: Party[] = [...entities, ...accounts].map((r) => {
    const rawKind = r.entity_kind || r.account_kind || ""
    const kindLabel =
      rawKind === "unknown" ? "类型待核" : words[rawKind] || rawKind || "主体"
    return {
      id: r.id,
      name: r.name,
      code: kindLabel,
      detail: {
        title: r.name,
        records: [
          ["类型", kindLabel],
          ["注册地", jurisdictions[r.jurisdiction] || r.jurisdiction || "待核"],
          [
            "持有牌照",
            licenses
              .filter((l) => l.entity_id === r.id)
              .map((l) => words[l.license_kind] || l.license_kind)
              .join("、") || "待核",
          ],
        ],
      },
    }
  })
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

  async function runQuickExtract() {
    if (!wid || !quickText.trim()) return
    setQuickBusy(true)
    setQuickError("")
    setQuickNotice("")
    try {
      const res = await api<{ package: ExtractedPackage }>(
        `workspaces/${wid}/quick-extract`,
        "POST",
        { text: quickText.trim() },
      )
      setExtractedPkg(res.package)
    } catch (e) {
      setQuickError(errText(e))
    } finally {
      setQuickBusy(false)
    }
  }

  async function confirmExtractedPackage() {
    if (!wid || !extractedPkg) return
    setQuickBusy(true)
    setQuickError("")
    try {
      await api(`workspaces/${wid}/apply-package`, "POST", {
        package: extractedPkg,
      })
      setExtractedPkg(null)
      setQuickText("")
      setQuickNotice("已确认并写入机构基础画像。")
      await refresh()
    } catch (e) {
      setQuickError(errText(e))
    } finally {
      setQuickBusy(false)
    }
  }

  async function addPresetLicense(
    preset: (typeof LICENSE_PRESETS)[number],
  ) {
    if (!wid || applyingPreset) return
    setApplyingPreset(preset.code)
    setQuickError("")
    try {
      let targetEntity = entities.find(
        (e) => e.jurisdiction === preset.jurisdiction,
      )
      if (!targetEntity) {
        const created = await api<{ id: string }>(
          `workspaces/${wid}/entities`,
          "POST",
          {
            name: preset.entityName,
            entity_kind:
              preset.code === "CN_1039_WZF"
                ? "trade_filing_entity"
                : "licensed_psp",
            jurisdiction: preset.jurisdiction,
          },
        )
        targetEntity = { id: created.id } as Row
      }
      await api(`workspaces/${wid}/licenses`, "POST", {
        entity_id: targetEntity.id,
        license_kind: preset.code,
        scope_desc: preset.scope,
      })
      await refresh()
    } catch (e) {
      setQuickError(errText(e))
    } finally {
      setApplyingPreset("")
    }
  }

  async function markNoLicense() {
    if (!wid || applyingPreset) return
    setApplyingPreset("NONE")
    setQuickError("")
    try {
      if (!entities.length) {
        await api(`workspaces/${wid}/entities`, "POST", {
          name: "机构运营主体（暂无金融牌照）",
          entity_kind: "operating_entity",
          jurisdiction: "HK",
        })
        await refresh()
      }
      setQuickNotice("已标记为暂无金融牌照，后续沙盒推演将优先采用外部持牌合作与银行隔离路径。")
    } catch (e) {
      setQuickError(errText(e))
    } finally {
      setApplyingPreset("")
    }
  }

  function openAddEntity() {
    setEditor({
      title: "添加机构主体",
      description: "仅填写主体名称、注册地与业务角色，审计明细可在底部按需补充。",
      fields: [
        { key: "name", label: "主体名称", required: true },
        {
          key: "jurisdiction",
          label: "注册法域",
          required: true,
          value: "HK",
          options: [
            ["HK", "中国香港"],
            ["SG", "新加坡"],
            ["CN", "中国大陆"],
            ["EU", "欧盟"],
            ["GB", "英国"],
            ["US", "美国"],
          ],
        },
        {
          key: "entity_kind",
          label: "机构类型",
          required: true,
          value: "licensed_psp",
          options: [
            ["licensed_psp", "持牌支付机构"],
            ["operating_entity", "运营主体"],
            ["trade_filing_entity", "外综服 / 贸易备案主体"],
            ["partner_institution", "外部合作持牌机构"],
          ],
        },
      ],
      save: async (v) => {
        await api(`workspaces/${wid}/entities`, "POST", v)
        await refresh()
      },
    })
  }

  function openAddBank() {
    const primaryEntityId = entities[0]?.id || ""
    setEditor({
      title: "添加主要合作银行",
      description: "填写合作银行名称、支持币种与基本用途；抵销权条款与上游代理行默认留待核，按需再填。",
      fields: [
        { key: "bank_name", label: "合作银行名称", required: true },
        {
          key: "currencies",
          label: "支持结算币种（如 USD / HKD / EUR）",
          value: "USD / HKD",
        },
        {
          key: "account_kind",
          label: "账户基本用途",
          required: true,
          value: "bank_settlement",
          options: [
            ["bank_settlement", "常规结算账户"],
            ["va_segregated", "合作银行隔离专户 / VA"],
          ],
        },
      ],
      save: async (v) => {
        const ccy = (v.currencies || "").trim()
        const accName = ccy
          ? `${v.bank_name.trim()}（${ccy}）`
          : v.bank_name.trim()
        await api(`workspaces/${wid}/accounts`, "POST", {
          name: accName,
          account_kind: v.account_kind || "bank_settlement",
          legal_holder_entity_id: primaryEntityId || null,
          instruction_controller_entity_id: primaryEntityId || null,
          legal_ownership_status: "unknown",
          setoff_waived_status: "unknown",
        })
        await refresh()
      },
    })
  }

  const auditItemCount =
    (records.controls?.length || 0) +
    (records.evidences?.length || 0) +
    (records.corridors?.length || 0) +
    (records.facts?.length || 0)

  return (
    <div className="document archive-page">
      <div className="archive-head">
        <div>
          <h1>机构档案</h1>
          <p className="archive-subtitle">
            首次配置仅需 3 项基础画像，系统即可按我方真实资质与通道推演风控结论。
          </p>
        </div>
      </div>
      {!wid ? (
        <p className="empty">请先在左栏新建或选择机构档案。</p>
      ) : (
        <>
          <section className="quick-profile-bar" aria-label="一句话描述自动建档">
            <div className="quick-profile-head">
              <Sparkles size={15} />
              <strong>一句话描述自动建档</strong>
            </div>
            <form
              className="quick-profile-form"
              onSubmit={(e) => {
                e.preventDefault()
                void runQuickExtract()
              }}
            >
              <input
                type="text"
                aria-label="一句话描述机构画像"
                placeholder="例如：我司仅持有香港 MSO 牌照，在香港某银行开有美元和港币对公账户"
                value={quickText}
                onChange={(e) => setQuickText(e.target.value)}
              />
              <Button type="submit" size="sm" disabled={quickBusy || !quickText.trim()}>
                {quickBusy ? "提取中…" : "生成建档卡片"}
              </Button>
            </form>
            {quickError && (
              <p role="alert" className="gov-alert">
                {quickError}
              </p>
            )}
            {quickNotice && (
              <p role="status" className="quick-profile-notice">
                <Check size={13} />
                {quickNotice}
              </p>
            )}
            {extractedPkg && (
              <div className="quick-extract-card" role="region" aria-label="待确认建档项">
                <div className="quick-extract-title">
                  <span>待确认入档项</span>
                  <small>确认后写入本机构基础画像</small>
                </div>
                <ul>
                  {extractedPkg.objects.map((o) => (
                    <li key={o.ref}>{describePackageObject(o)}</li>
                  ))}
                </ul>
                <div className="proposal-actions">
                  <Button
                    type="button"
                    size="sm"
                    disabled={quickBusy}
                    onClick={() => void confirmExtractedPackage()}
                  >
                    确认入档
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={quickBusy}
                    onClick={() => setExtractedPkg(null)}
                  >
                    忽略
                  </Button>
                </div>
              </div>
            )}
          </section>

          <section className="profile-layer1-grid" aria-label="基础机构画像三步配置">
            <article className="profile-step-card">
              <div className="profile-step-head">
                <div className="profile-step-title">
                  <span className="step-num">1</span>
                  <Building2 size={15} />
                  <h2>主体与注册地</h2>
                </div>
                <Button type="button" size="sm" variant="outline" onClick={openAddEntity}>
                  <Plus size={13} />
                  添加
                </Button>
              </div>
              {entities.length > 0 ? (
                <ul className="profile-item-list">
                  {entities.map((e) => (
                    <li key={e.id}>
                      <strong>{e.name}</strong>
                      <span>
                        {jurisdictions[e.jurisdiction] || e.jurisdiction || "注册地待填"}
                        {" · "}
                        {words[e.entity_kind] ||
                          (e.entity_kind === "unknown" ? "类型待填" : e.entity_kind)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="subtle">尚未登记机构主体，点击右上角添加。</p>
              )}
            </article>

            <article className="profile-step-card">
              <div className="profile-step-head">
                <div className="profile-step-title">
                  <span className="step-num">2</span>
                  <ShieldCheck size={15} />
                  <h2>牌照与监管备案</h2>
                </div>
              </div>
              {licenses.length > 0 && (
                <ul className="profile-item-list">
                  {licenses.map((l) => (
                    <li key={l.id}>
                      <strong>{words[l.license_kind] || l.license_kind}</strong>
                      <span>
                        {entityNameMap.get(l.entity_id) || "未关联主体"}
                        {l.scope_desc ? ` · ${l.scope_desc}` : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              <div className="preset-chip-group" aria-label="常见牌照快捷添加">
                {LICENSE_PRESETS.map((preset) => {
                  const added = existingLicenseKinds.has(preset.code)
                  return (
                    <button
                      key={preset.code}
                      type="button"
                      className={"preset-chip" + (added ? " active" : "")}
                      disabled={added || applyingPreset !== ""}
                      onClick={() => void addPresetLicense(preset)}
                    >
                      {added ? <Check size={12} /> : <Plus size={12} />}
                      {preset.label}
                    </button>
                  )
                })}
                <button
                  type="button"
                  className="preset-chip muted"
                  disabled={applyingPreset !== ""}
                  onClick={() => void markNoLicense()}
                >
                  暂无金融牌照
                </button>
              </div>
            </article>

            <article className="profile-step-card">
              <div className="profile-step-head">
                <div className="profile-step-title">
                  <span className="step-num">3</span>
                  <Landmark size={15} />
                  <h2>合作银行与结算币种</h2>
                </div>
                <Button type="button" size="sm" variant="outline" onClick={openAddBank}>
                  <Plus size={13} />
                  添加
                </Button>
              </div>
              {accounts.length > 0 ? (
                <ul className="profile-item-list">
                  {accounts.map((a) => (
                    <li key={a.id}>
                      <strong>{a.name}</strong>
                      <span>
                        {words[a.account_kind] ||
                          (a.account_kind === "unknown"
                            ? "常规结算账户"
                            : a.account_kind)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="subtle">尚未登记主要合作银行与币种，点击右上角添加。</p>
              )}
            </article>
          </section>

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

          <details className="audit-fold">
            <summary>
              <span className="audit-fold-title">
                高级审计与控制明细（按需展开）
              </span>
              <span className="audit-fold-hint">
                含抵销权放弃条款、法律户名归属、上游代理行、控制抽样与证据核验
                {auditItemCount > 0 ? ` · ${auditItemCount} 项记录` : ""}
              </span>
            </summary>
            <div className="audit-fold-body">
              <Register wid={wid} records={records} refresh={refresh} />
            </div>
          </details>
        </>
      )}
      {editor && <EditDialog editor={editor} close={() => setEditor(null)} />}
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
