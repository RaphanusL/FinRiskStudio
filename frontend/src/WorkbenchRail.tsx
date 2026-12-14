import { useEffect, useRef, useState, type ReactNode } from "react"
import { Check, Copy, GitBranch, Layers, ShieldAlert } from "lucide-react"
import { Button } from "./components/ui/button"
import { CustomSelect } from "./components/ui/select"
import { Modal } from "./components/ui/dialog"
import { Graph } from "./Graph"
import type { GraphDetail } from "./graph-data"
import { buildPreviewFixture, buildTopologyFixture, buildWorkspaceFixture } from "./business-graph"
import { activeItems, items, type Editor, type Records } from "./Governance"
import {
  api, gateSubtitles, gateTitles, liabilityPhrases, words, type Cards, type OptionCard,
  type ProposalRoute, type Row, type Snapshot, type Turn,
} from "./studio-api"

function formatClientAdvisories(advisories: Cards["client_advisories"]): string {
  return advisories
    .map(
      (a, idx) =>
        `${idx + 1}. ${a.summary}\n影响：${a.merchant_impact}\n建议动作：${a.suggested_client_adjustment}`,
    )
    .join("\n\n")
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

export function WorkbenchRail({
  turns, data, wid, records, selected, selectTurn, railTab, setRailTab, selectingOptionId, selectCandidateOption,
  copiedKey, copyContent, handleProposalConfirm, action, onDecide, edit, fail, openAssessment, children, busy,
}: {
  turns: Turn[]
  data: Snapshot | null
  wid: string
  records: Records
  selected: string
  selectTurn: (id: string) => void
  railTab: "review" | "graph"
  setRailTab: (tab: "review" | "graph") => void
  selectingOptionId: string
  selectCandidateOption: (turnId: string, option: OptionCard) => Promise<void>
  copiedKey: string
  copyContent: (key: string, text: string) => Promise<void>
  handleProposalConfirm: (proposal: Row) => Promise<void>
  action: (path: string) => Promise<void>
  onDecide: (id: string, i: number) => void
  edit: (editor: Editor) => void
  fail: (text: string) => void
  openAssessment: (aid: string) => Promise<void>
  children: ReactNode
  busy: boolean
}) {
  const rail = useRef<HTMLElement>(null)
  const [previewOption, setPreviewOption] = useState<{ turnId: string; option: OptionCard } | null>(null)
  const [preferWorkspaceGraph, setPreferWorkspaceGraph] = useState(false)
  const [railGraphWide, setRailGraphWide] = useState(false)
  const [graphDetail, setGraphDetail] = useState<GraphDetail | null>(null)
  const proposals = data?.proposals.filter((p) => p.status === "pending") || []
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
  const workspaceGraph = buildWorkspaceFixture(records, data?.session.corridor_id || null)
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
        {i.original_summary && <small className="subtle">原卡摘要已因未落实前提升级</small>}
        <div className="issue-foot">
          <span className="issue-owner">{ownerPhrase}</span>
          {d ? (
            <small className="issue-recorded-pill">已记录决定</small>
          ) : i.gate_effect === "commercial_mitigation" ? (
            <button
              type="button"
              className="issue-link-btn" disabled={busy}
              onClick={() => {
                onDecide(chosen!.id, n)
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
  const chosenConfidential =
    chosen?.confidentiality_mode === "str_confidential" ||
    cards?.confidentiality_mode === "str_confidential"

  useEffect(() => {
    if (rail.current) rail.current.scrollTop = 0
    setPreviewOption(null)
    setPreferWorkspaceGraph(false)
  }, [chosen?.id, chosen?.selected_option_id, proposals.length])

  return (
    <aside ref={rail} className="rail studio-rail">
      {proposals.length > 0 && <section className="pending-proposals" aria-label="待审提议">
        <h2>待审提议 · {proposals.length}</h2>
        {proposals.map((p) => {
          const index = turns.findIndex((t) => t.id === p.source_message_id)
          const option = turns[index]?.selected_option_id
          const route =
            (p.proposal_route as ProposalRoute) || "planned_todo"
          const meta =
            PROPOSAL_ROUTE_LABELS[route] ||
            PROPOSAL_ROUTE_LABELS.planned_todo
          return (
            <article key={p.id} className="proposal-card">
              <div className="proposal-head">
                <strong>{meta.pill}</strong>
                <small>{index >= 0 ? `第 ${index + 1} 轮` : "会话提议"}{option && " · " + option}</small>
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
                  size="sm" disabled={busy}
                  onClick={() => void handleProposalConfirm(p)}
                >
                  {meta.button}
                </Button>
                <Button
                  size="sm" disabled={busy}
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
      </section>}
      {children}
      <div className="rail-header">
        <div className="rail-title-row">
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
                    查看本业务路径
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
                    <strong>本业务已登记路径</strong>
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
                          已选定
                        </span>
                      ) : (
                        <Button
                          type="button"
                          size="sm"
                          disabled={
                            busy || otherSelected ||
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
                {!!cards?.assessment_issues.length && <span className="count">{cards.assessment_issues.length}</span>}
              </div>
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
                <Button variant="outline" className="promote-btn" disabled={busy} onClick={() => {
                  if (!data?.session.workspace_id) return fail("请先选择机构档案")
                  const entities = activeItems(records.entities)
                  if (cards.assessment_issues.length && !entities.length) return fail("请先在机构档案中添加主体")
                  const cid = data.session.corridor_id
                  edit({
                    title: "转入正式评估草稿",
                    description: cid ? "关联业务 · " + records.corridors?.find((r) => r.id === cid)?.name : undefined,
                    fields: [
                      ...(!cid ? [{ key: "cid", label: "目标业务", options: items(records.corridors),
                        emptyLabel: "未归属业务 / 快问评估" }] : []),
                      ...cards.assessment_issues.map((i, n) => ({
                        key: String(n), label: i.summary + " · 承受主体", required: true,
                        options: entities, value: entities.length === 1 ? entities[0][0] : "",
                      })),
                    ],
                    save: async (v) => {
                      const r = await api<{ id: string }>("turns/" + chosen.id + "/promote", "POST", {
                        corridor_id: cid || v.cid || null,
                        entity_ids: cards.assessment_issues.map((_, n) => v[String(n)]),
                      })
                      await openAssessment(r.id)
                    },
                  })
                }}>转入正式评估草稿</Button>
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
    </aside>
  )
}
