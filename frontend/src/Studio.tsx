import { lazy, Suspense, useEffect, useRef, useState } from "react"
import {
  CheckCircle2, Pencil,
  SlidersHorizontal, SquarePen, Trash2, Workflow,
} from "lucide-react"
import { Button } from "./components/ui/button"
import { Modal } from "./components/ui/dialog"
import { EditDialog, newBusiness, type Editor, type Records } from "./Governance"
import { OrganizationMenu } from "./OrganizationMenu"
import { ModelDialog } from "./ModelDialog"
import { ProfileDiffModal } from "./ProfileDiffModal"
import { WorkbenchComposer } from "./WorkbenchComposer"
import { WorkbenchRail } from "./WorkbenchRail"
import { TurnAnswer } from "./TurnAnswer"
import { WorkingBrief } from "./WorkingBrief"
import type { BusinessSelection } from "./BusinessHubPage"
import type { InboxSelection } from "./InboxReviewPage"
import type { ArchiveTab } from "./WorkspaceData"
import {
  api, errText, recordsToDraft, words, DEFAULT_SANDBOX_OVERLAY,
  parseSandboxOverlay, type ProfileDiffPreview, type ProfileDraftPayload, type ProposalRoute,
  type Session, type SessionMode, type SandboxOverlay, type OptionCard, type Workspace,
  type Status, type Snapshot, type Row, type Turn, type InboxResponse, type WorkingBriefItem,
} from "./studio-api"

const OnboardingWizard = lazy(() => import("./OnboardingWizard").then((m) => ({ default: m.OnboardingWizard })))
const BusinessHubPage = lazy(() => import("./BusinessHubPage").then((m) => ({ default: m.BusinessHubPage })))
const InboxReviewPage = lazy(() => import("./InboxReviewPage").then((m) => ({ default: m.InboxReviewPage })))
const Archive = lazy(() => import("./WorkspaceData").then((m) => ({ default: m.Archive })))
const pages = ["工作台", "业务与评估", "待办与复核", "机构档案与知识"] as const
type Page = typeof pages[number]

type ExampleScenario = {
  id: string
  title: string
  mode: SessionMode
  summary: string
  prompt: string
}

const EXAMPLE_SCENARIOS: ExampleScenario[] = [
  {
    id: "trade-review",
    title: "常规货物贸易跨境收结汇核验",
    mode: "review",
    summary: "一般贸易 0110 出口货款经境外持牌主体代收后直付境内出口商同名银行账户。",
    prompt:
      "某境内出口贸易商以一般贸易（0110）方式向欧盟买方出口家用电器，具备完整买卖合同、商业发票、报关单与海运提单，由香港 MSO 主体代收买方电汇货款后，直接向境内出口商同名商业银行外汇账户划付货款并由出口商自行结汇。请核验我方承做边界、常规核对要点及主要风险。",
  },
  {
    id: "market-procurement-1039",
    title: "1039 市场采购委托报关收汇主体错配核验",
    mode: "review",
    summary: "市场经营户委托第三方报关出口、以个体户自身名义在银行收汇（汇发〔2023〕28号例外核查）。",
    prompt:
      "义乌市场采购贸易（1039）个体工商户委托备案外贸公司代理报关出口日用百货至中东买方，报关单经营单位为代理报关行，买方将美元货款汇入我方香港 MSO 收款户后，拟直付该市场经营户在境内合作银行开立的同名外汇结算账户。请核验主体不一致是否触碰买单出口红线、我方准入前提及必查材料。",
  },
  {
    id: "mso-sandbox",
    title: "单一香港 MSO 资质下的跨境合作架构比选",
    mode: "design_sandbox",
    summary: "在现有单牌照边界内，对比合作银行隔离专户与外部持牌机构分段协作路径。",
    prompt:
      "我方目前仅持有香港 MSO 牌照，拟服务跨境电商卖家承接欧洲与东南亚终端买方电汇货款并回款至中国大陆境内供货商。在不新申请未覆盖法域牌照的前提下，请基于合作银行隔离专户 / VA、外部持牌机构分段协作及贸易合同衔接，对比可落地的合规资金编排架构。",
  },
  {
    id: "high-risk-sandbox",
    title: "高敏感品类跨境收款通道准入与风险隔离设计",
    mode: "design_sandbox",
    summary: "针对二手机械设备出口场景，设计兼顾银行通道准入与资金风险隔离的合规方案。",
    prompt:
      "拟承接二手机械设备出口跨境收款业务，买方位于东南亚及中东地区，单笔金额较高且合作银行对二手设备及转口贸易审查严格。请设计兼顾银行通道准入、在途资金隔离与拒付/冻户风险缓释的合规架构方案，并列出必须规避的合规红线。",
  },
]

async function writeClipboard(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return
    } catch {
      // Fallback below for restricted clipboard contexts.
    }
  }
  const el = document.createElement("textarea")
  el.value = text
  el.setAttribute("readonly", "")
  el.style.position = "fixed"
  el.style.opacity = "0"
  document.body.appendChild(el)
  el.select()
  document.execCommand("copy")
  document.body.removeChild(el)
}

function defaultWorkspaceId(list: Workspace[]): string {
  return list.find((w) => Number(w.is_default) === 1)?.id || list[0]?.id || ""
}

function mergeUnknownFillProposal(
  proposal: Row,
  records: Record<string, Row[]>,
  workspace?: Workspace | null,
): ProfileDraftPayload {
  const base = recordsToDraft(records, workspace)
  const pkg = JSON.parse(proposal.package_json || "{}")
  const objs: { kind: string; fields: Record<string, unknown> }[] =
    pkg.objects || []
  for (const obj of objs) {
    if (obj.kind !== "fact") continue
    const f = obj.fields || {}
    const fname = String(f.field_name || "")
    const val = f.value
    if (f.entity_id) {
      const target = base.entities.find((e) => e.id === String(f.entity_id))
      if (target) {
        if (fname === "extraterritorial_flags") {
          target.extraterritorial_flags = Array.isArray(val)
            ? val.map(String)
            : String(val || "")
                .split(/[,，、]/)
                .map((s) => s.trim())
                .filter(Boolean)
        } else if (fname === "ownership_origin") {
          target.ownership_origin = String(val || "unknown")
        } else if (fname === "ops_substance_status") {
          target.ops_substance_status = String(val || "unknown") as typeof target.ops_substance_status
        } else if (fname === "outsourcing_sla_status") {
          target.outsourcing_sla_status = String(val || "unknown") as typeof target.outsourcing_sla_status
        } else if (fname === "pcg_status") {
          target.pcg_status = String(val || "unknown") as typeof target.pcg_status
        }
      }
    } else if (f.account_id) {
      const target = base.accounts.find((a) => a.id === String(f.account_id))
      if (target) {
        if (fname === "setoff_waived_status") {
          target.setoff_waived_status = String(val || "unknown")
        } else if (fname === "legal_ownership_status") {
          target.legal_ownership_status = String(val || "unknown")
        } else if (fname === "correspondent_bank") {
          target.correspondent_bank = String(val || "unknown")
        } else if (fname === "clearing_network") {
          target.clearing_network = String(val || "") || null
        } else if (fname === "local_licensed_partner") {
          target.local_licensed_partner = String(val || "") || null
        } else if (fname === "review_due_date") {
          target.review_due_date = String(val || "") || null
        }
      }
    }
  }
  return base
}

function makeSessionTitle(raw: string): string {
  const text = raw.replace(/\s+/g, " ").trim()
  if (text.length <= 28) return text
  const slice = text.slice(0, 28)
  const punct = slice.search(/[，。？！；、,.?!;](?=[^，。？！；、,.?!;]*$)/)
  if (punct >= 14) return slice.slice(0, punct) + "…"
  return slice + "…"
}

export function App() {
  const [page, view] = useState<Page>("工作台"),
    [sessions, list] = useState<Session[]>([]),
    [spaces, setSpaces] = useState<Workspace[]>([]),
    [wid, workspace] = useState(""),
    [records, archive] = useState<Record<string, Row[]>>({})
  const [status, configure] = useState<Status | null>(null),
    [settings, open] = useState(false),
    [data, snapshot] = useState<Snapshot | null>(null),
    [turns, write] = useState<Turn[]>([])
  const [question, input] = useState(""),
    [disclose, consent] = useState<string | null>(""),
    [date, day] = useState(""),
    [busy, working] = useState(false),
    [error, fail] = useState(""),
    [selected, selectTurn] = useState("")
  const [decision, chooseDecision] = useState<{ id: string; i: number } | null>(
      null,
    ),
    [reason, reasonText] = useState("")
  const [editor, edit] = useState<Editor | null>(null)
  const [copiedKey, setCopiedKey] = useState(""),
    [sessionQuery, setSessionQuery] = useState(""),
    [deleteTarget, setDeleteTarget] = useState<Session | null>(null)
  const [proposalDiff, setProposalDiff] = useState<{
    proposalId: string
    draft: ProfileDraftPayload
    preview: ProfileDiffPreview
  } | null>(null)
  const [sessionMode, setSessionMode] = useState<SessionMode>("review"),
    [overlay, setOverlay] = useState<SandboxOverlay>(() => ({
      ...DEFAULT_SANDBOX_OVERLAY,
      hypothetical_jurisdictions: [],
    })),
    [railTab, setRailTab] = useState<"review" | "graph">("review"),
    [selectingOptionId, setSelectingOptionId] = useState(""),
    [notice, setNotice] = useState("")
  const [business, selectBusiness] = useState<BusinessSelection>()
  const [inboxFilter, setInboxFilter] = useState<InboxSelection>()
  const [archiveTab, setArchiveTab] = useState<ArchiveTab>("profile")
  const [focusKnowledge, setFocusKnowledge] = useState(false)
  const [inbox, setInbox] = useState<InboxResponse | null>(null)
  const [saving, setSaving] = useState(false)
  const loadId = useRef(0)

  const active = useRef(""),
    widRef = useRef(""),
    run = useRef<AbortController | null>(null),
    sequence = useRef(0),
    consentRequest = useRef(0),
    copyTimer = useRef<number | null>(null),
    bottom = useRef<HTMLDivElement>(null),
    composerRef = useRef<HTMLTextAreaElement>(null)
  widRef.current = wid
  async function lists(targetWid?: string) {
    const w = await api<Workspace[]>("workspaces")
    if (targetWid && targetWid !== widRef.current) return { sessions: [], workspaces: w, workspaceId: "" }
    setSpaces(w)
    const effectiveWid =
      targetWid !== undefined
        ? targetWid
        : widRef.current && w.some((x) => x.id === widRef.current)
          ? widRef.current
          : defaultWorkspaceId(w)
    if (effectiveWid !== widRef.current) {
      widRef.current = effectiveWid
      workspace(effectiveWid)
    }
    if (!effectiveWid) {
      list([])
      return { sessions: [] as Session[], workspaces: w, workspaceId: "" }
    }
    const s = await api<Session[]>(
      "sessions?workspace_id=" + encodeURIComponent(effectiveWid),
    )
    if (effectiveWid !== widRef.current) return { sessions: [], workspaces: w, workspaceId: "" }
    list(s)
    return { sessions: s, workspaces: w, workspaceId: effectiveWid }
  }
  async function copyContent(key: string, text: string) {
    try {
      await writeClipboard(text)
      setCopiedKey(key)
      if (copyTimer.current) window.clearTimeout(copyTimer.current)
      copyTimer.current = window.setTimeout(() => setCopiedKey(""), 1800)
    } catch {
      fail("复制失败，请手动选中文本复制")
    }
  }
  async function refresh(sid: string) {
    const stamp = sequence.current
    const d = await api<Snapshot>("sessions/" + sid)
    if (active.current !== sid || sequence.current !== stamp) return
    snapshot(d)
    write(d.turns)
    const nextWid = d.session.workspace_id || widRef.current
    if (nextWid && nextWid !== widRef.current) {
      widRef.current = nextWid
      workspace(nextWid)
    }
    setSessionMode(
      d.session.session_mode === "design_sandbox" ? "design_sandbox" : "review",
    )
    setOverlay(parseSandboxOverlay(d.session.sandbox_overlay_json))
    await Promise.all([lists(nextWid), reloadWorkspace()])
  }
  function stop() {
    sequence.current++
    consent((value) => value ?? "")
    run.current?.abort()
    run.current = null
    working(false)
    write((ts) =>
      ts.map((t) =>
        ["streaming", "reviewing"].includes(t.state)
          ? { ...t, state: "cancelled" }
          : t,
      ),
    )
  }
  function switchTo(id: string) {
    stop()
    clearConsent()
    active.current = id
    selectTurn("")
    day("")
    snapshot(null)
    write([])
    input("")
    fail("")
    setNotice("")
    setRailTab("review")
    setSessionMode("review")
    setOverlay({ ...DEFAULT_SANDBOX_OVERLAY, hypothetical_jurisdictions: [] })
    view("工作台")
    if (id) void refresh(id).catch((e) => fail(errText(e)))
  }
  async function selectWorkspace(nextWid: string) {
    switchTo("")
    list([])
    widRef.current = nextWid
    workspace(nextWid)
    selectBusiness(undefined)
    setInboxFilter(undefined)
    setInbox(null)
    archive({})
    setArchiveTab("profile")
    setFocusKnowledge(false)
    setSessionQuery("")
    try {
      const { sessions: nextSessions, workspaces: nextSpaces } =
        await lists(nextWid)
      if (widRef.current !== nextWid) return
      const targetSpace = nextSpaces.find((w) => w.id === nextWid)
      if (targetSpace && Number(targetSpace.onboarding_completed) === 0) {
        view("工作台")
      } else if (nextSessions[0]) {
        switchTo(nextSessions[0].id)
      }
    } catch (e) {
      fail(errText(e))
    }
  }
  async function updateSandboxConfig(
    nextMode: SessionMode,
    nextOverlay: SandboxOverlay,
  ) {
    const sid = active.current
    clearConsent()
    setSessionMode(nextMode)
    setOverlay(nextOverlay)
    setNotice("")
    if (sid) {
      setSaving(true)
      try {
        await api("sessions/" + sid, "PATCH", {
          session_mode: nextMode,
          sandbox_overlay: nextOverlay,
        })
        await lists(wid)
      } catch (e) {
        if (active.current === sid) {
          setSessionMode(sessionMode)
          setOverlay(overlay)
          fail(errText(e))
        }
      } finally {
        setSaving(false)
      }
    }
  }
  async function selectCandidateOption(turnId: string, option: OptionCard) {
    if (!active.current) return
    const sid = active.current
    clearConsent()
    setSelectingOptionId(option.option_id)
    fail("")
    try {
      await api(
        `sessions/${active.current}/turns/${turnId}/select-option`,
        "POST",
        { option_id: option.option_id },
      )
      if (active.current !== sid) return
      setRailTab("review")
      await refresh(sid)
      if (active.current !== sid) return
      setNotice(
        `已选定 ${option.option_id}（${option.title}），已生成计划态待审提议并自动切回「方案审单」模式。`,
      )
    } catch (e) {
      fail(errText(e))
    } finally {
      setSelectingOptionId("")
    }
  }
  function startQuickAsk() {
    switchTo("")
  }
  useEffect(() => {
    void api<Status>("settings/model")
      .then((s) => {
        configure(s)
        open(!s.configured)
      })
      .catch((e) => fail(errText(e)))
    void lists()
      .then(({ sessions: s, workspaces: w, workspaceId }) => {
        const current = w.find((x) => x.id === workspaceId)
        if (current && Number(current.onboarding_completed) !== 0 && s[0]) {
          switchTo(s[0].id)
        }
      })
      .catch((e) => fail(errText(e)))
    return () => {
      run.current?.abort()
      if (copyTimer.current) window.clearTimeout(copyTimer.current)
    }
  }, [])
  function clearConsent() {
    consentRequest.current++
    consent("")
  }

  async function reloadWorkspace() {
    if (!wid || wid !== widRef.current) return
    clearConsent()
    const request = ++loadId.current
    try {
      const base = "workspaces/" + wid + "/"
      const [rows, pending] = await Promise.all([
        api<Records>(base + "records"), api<InboxResponse>(base + "inbox"),
      ])
      if (request !== loadId.current || wid !== widRef.current) return
      archive(rows)
      setInbox(pending)
    } catch (e) {
      if (request === loadId.current && wid === widRef.current) fail("刷新业务和待办失败，" + errText(e))
    }
  }
  useEffect(() => {
    void reloadWorkspace()
  }, [wid])

  function navigate(next: Page) {
    if (page === next) return
    if (busy) stop()
    clearConsent()
    if (next === "待办与复核") setInboxFilter(undefined)
    if (next === "机构档案与知识") {
      setArchiveTab(needsOnboarding ? "knowledge" : "profile")
      setFocusKnowledge(false)
    }
    if (next === "工作台" && active.current) {
      void refresh(active.current).catch((e) => fail(errText(e)))
    }
    view(next)
  }
  async function openAssessment(aid: string) {
    const assessment = await api<{ corridor_id: string | null }>("assessments/" + aid)
    if (widRef.current !== wid) return
    selectBusiness({ cid: assessment.corridor_id, aid, tab: "评估与决策" })
    navigate("业务与评估")
  }
  async function continueBusiness(sid: string | undefined, cid: string) {
    if (sid) return switchTo(sid)
    const name = records.corridors?.find((b) => b.id === cid)?.name
    try {
      const session = await api<{ id: string }>("sessions", "POST", {
        workspace_id: wid, title: makeSessionTitle(name || "业务研判"), corridor_id: cid,
      })
      if (widRef.current === wid) switchTo(session.id)
    } catch (e) {
      fail(errText(e))
    }
  }
  async function patchContext(patch: { corridor_id?: string | null; working_brief?: WorkingBriefItem[] }) {
    if (contextBusy || busy) return
    clearConsent()
    setSaving(true)
    fail("")
    const stamp = sequence.current
    try {
      let sid = active.current
      if (!sid) {
        const created = await api<{ id: string }>("sessions", "POST", {
          workspace_id: wid, title: makeSessionTitle(question || "新会话"),
          session_mode: sessionMode, sandbox_overlay: overlay,
        })
        if (sequence.current !== stamp) return
        active.current = sid = created.id
      }
      try {
        await api("sessions/" + sid, "PATCH", patch)
      } catch (e) {
        if (sequence.current === stamp && !data) await refresh(sid)
        throw e
      }
      if (sequence.current !== stamp) return
      await refresh(sid)
      if (sequence.current !== stamp) return
      if ("corridor_id" in patch) {
        setNotice("")
        if (patch.corridor_id && turns.length) {
          const name = records.corridors?.find((r) => r.id === patch.corridor_id)?.name ||
            (await api<{ name: string }>(`workspaces/${wid}/businesses/${patch.corridor_id}`)).name
          if (sequence.current === stamp) {
            setNotice(`已绑定至《${name}》，后续提问将按该业务档案独立隔离上下文。如需沿用此前关键前提，请记入本单前提便签。`)
          }
        }
      }
    } finally {
      setSaving(false)
    }
  }
  useEffect(() => {
    if (page !== "工作台") return
    if (selected) {
      document.getElementById("turn-" + selected)?.scrollIntoView({ block: "nearest" })
    } else {
      bottom.current?.scrollIntoView({ block: "end" })
    }
  }, [page, selected, turns.at(-1)?.answer, turns.at(-1)?.state, turns.length])
  async function confirmDisclosure(checked: boolean) {
    const request = ++consentRequest.current
    consent(checked ? null : "")
    if (!checked) return
    const stamp = sequence.current
    try {
      const query = new URLSearchParams({ for_disclosure: "true" })
      if (wid) query.set("workspace_id", wid)
      const latest = await api<Status>("settings/model?" + query)
      if (stamp !== sequence.current || request !== consentRequest.current) return
      if (latest.revision !== status?.revision || latest.endpoint !== status?.endpoint ||
          latest.model !== status?.model || !latest.disclosure_scope) {
        consent("")
        configure(latest)
        fail("模型配置或所挂载的机构档案已变更，请重新确认外发脱敏范围")
        return
      }
      consent(latest.disclosure_scope)
    } catch (e) {
      if (stamp === sequence.current && request === consentRequest.current) {
        consent("")
        fail(errText(e))
      }
    }
  }
  async function send(override?: { text: string; waivedPolicyIds?: string[] }) {
    const text = (override ? override.text : question).trim()
    const waivedPolicyIds = override?.waivedPolicyIds || []
    if (contextBusy || !text || (status?.mode === "external" && !disclose)) return
    if (!status?.configured) {
      open(true)
      return
    }
    stop()
    const controller = new AbortController()
    run.current = controller
    working(true)
    fail("")
    if (!override) input("")
    setNotice("")
    selectTurn("")
    setRailTab("review")
    const current = () =>
      run.current === controller && !controller.signal.aborted
    try {
      let sid = active.current
      if (!sid) {
        const session = {
          title: makeSessionTitle(text),
          workspace_id: wid || null,
          corridor_id: null,
          session_mode: sessionMode,
        }
        const created = await api<{ id: string }>("sessions", "POST", {
          ...session,
          sandbox_overlay: sessionMode === "design_sandbox" ? overlay : undefined,
        })
        if (!current()) return
        active.current = sid = created.id
        snapshot({ session: { ...session, id: sid, working_brief: [] }, turns: [], proposals: [], decisions: [] })
        await lists(wid)
      }
      if (!current()) return
      const response = await fetch("/api/sessions/" + sid + "/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          provenance: disclose ? "manually_redacted" : "local_only",
          disclosure_scope: disclose || undefined,
          event_date: date || null,
          ...(waivedPolicyIds.length > 0
            ? { waived_policy_ids: waivedPolicyIds }
            : {}),
        }),
        signal: controller.signal,
      })
      if (response.status === 412 && current()) {
        consent("")
        input((draft) => draft || text)
        const latest = await api<Status>("settings/model")
        if (current()) configure(latest)
      }
      if (!response.ok) throw Error((await response.json()).detail)
      const reader = response
        .body!.pipeThrough(new TextDecoderStream())
        .getReader()
      let buffer = ""
      while (current()) {
        const part = await reader.read()
        if (part.done) break
        buffer += part.value
        let at
        while ((at = buffer.indexOf("\n\n")) >= 0) {
          const frame = buffer.slice(0, at)
          buffer = buffer.slice(at + 2)
          const [name, payload] = frame.split("\n")
          const v = JSON.parse(payload.slice(6))
          if (!current() || v.session_id !== sid) continue
          if (name === "event: turn_started")
            write((ts) => [
              ...ts,
              {
                id: v.turn_id,
                question: text,
                answer: "",
                state: "streaming",
                review_json: null,
                turn_mode: v.turn_mode || sessionMode,
                candidate_options_json: null,
                selected_option_id: null,
              },
            ])
          if (name === "event: stage1_delta")
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id ? { ...t, answer: t.answer + v.text } : t,
              ),
            )
          if (name === "event: stage1_done") {
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id
                  ? {
                      ...t,
                      state: "reviewing",
                      review_json: JSON.stringify({
                        assessment_issues: [],
                        client_advisories: [],
                        review_notes: [],
                        deep_verified: false,
                        turn_mode: v.turn_mode || t.turn_mode,
                        stage1_summary: v.stage1_summary || t.answer,
                        stage1_facts: v.stage1_facts || undefined,
                        turn_topology: v.turn_topology || undefined,
                      }),
                    }
                  : t,
              ),
            )
          }
          if (name === "event: cards_ready" || name === "event: stage2_done")
            write((ts) =>
              ts.map((t) =>
                t.id === v.turn_id
                  ? {
                      ...t,
                      answer:
                        typeof v.final_answer === "string" &&
                        v.final_answer.trim()
                          ? v.final_answer
                          : t.answer,
                      state:
                        name === "event: stage2_done"
                          ? "complete"
                          : "reviewing",
                      review_json: JSON.stringify(v),
                      candidate_options_json: v.candidate_options
                        ? JSON.stringify(v.candidate_options)
                        : t.candidate_options_json,
                      applied_policies_json: v.applied_policies
                        ? JSON.stringify(v.applied_policies)
                        : t.applied_policies_json,
                      waived_policy_ids_json: v.waived_policy_ids
                        ? JSON.stringify(v.waived_policy_ids)
                        : t.waived_policy_ids_json,
                      has_hypothesis_conditions: v.has_hypothesis_conditions
                        ? 1
                        : 0,
                      hypothesis_prerequisites_json: v.hypothesis_prerequisites
                        ? JSON.stringify(v.hypothesis_prerequisites)
                        : t.hypothesis_prerequisites_json,
                      confidentiality_mode:
                        v.confidentiality_mode || t.confidentiality_mode,
                    }
                  : t,
              ),
            )
          if (name === "event: failed") {
            if (v.disclosure_invalid) consent("")
            fail(v.reason)
          }
        }
      }
      if (current()) await refresh(sid)
    } catch (e) {
      if (current()) fail(errText(e))
    } finally {
      if (current()) {
        working(false)
        run.current = null
      }
    }
  }
  async function action(path: string, body?: unknown, notice?: string) {
    const sid = active.current
    if (!sid || contextBusy || busy) return
    clearConsent()
    setSaving(true)
    try {
      await api(path, "POST", body)
      if (active.current !== sid) {
        await reloadWorkspace()
        return
      }
      if (notice) setNotice(notice)
      await refresh(sid)
    } catch (e) {
      if (active.current === sid) fail(errText(e))
    } finally {
      setSaving(false)
    }
  }
  const currentSpace = spaces.find((s) => s.id === wid)
  const needsOnboarding = Boolean(
    currentSpace && Number(currentSpace.onboarding_completed) === 0,
  )
  const contextBusy = saving || !!selectingOptionId || (!!active.current && !data && !busy)
  const businessNames = new Map(records.corridors?.map((b) => [b.id, b.name]))
  const trimmedQuery = sessionQuery.trim().toLowerCase()
  const visibleSessions = sessions.filter((s) => {
    if (trimmedQuery && ![s.title, businessNames.get(s.corridor_id || "")].join(" ").toLowerCase().includes(trimmedQuery)) return false
    return true
  })
  async function handleProposalConfirm(p: Row) {
    const route = (p.proposal_route as ProposalRoute) || "planned_todo"
    const path = "proposals/" + p.id
    fail("")
    if (route === "planned_todo") {
      return action(path + "/route", { action: "to_todo" }, "已转为计划待办，仍须核实前提。")
    }
    if (route === "internal_policy") {
      return action(path + "/route", { action: "to_internal_policy" }, "已归入机构内部审单口径。")
    }
    if (route === "active_corridor") {
      return action(path + "/confirm", undefined, "已归入现行业务路径。")
    }
    if (route !== "profile_unknown_fill" || !wid) return fail("请先核对提议类型和机构档案")
    const sid = active.current
    setSaving(true)
    try {
      const draft = mergeUnknownFillProposal(p, records, currentSpace)
      const preview = await api<ProfileDiffPreview>(
        `workspaces/${wid}/profile-snapshot/preview-diff`, "POST", draft,
      )
      if (active.current === sid && widRef.current === wid) {
        setProposalDiff({ proposalId: p.id, draft, preview })
      }
    } catch (e) {
      if (active.current === sid) fail(errText(e))
    } finally {
      setSaving(false)
    }
  }
  async function setAsDefaultWorkspace() {
    if (!wid) return
    try {
      await api("workspaces/" + wid + "/default", "POST", {
        is_default: true,
      })
      await lists(wid)
      setNotice(`已将「${currentSpace?.name || "当前档案"}」设为默认档案。`)
    } catch (e) {
      fail(errText(e))
    }
  }
  async function confirmDeleteSession() {
    if (!deleteTarget) return
    const target = deleteTarget
    setDeleteTarget(null)
    try {
      await api("sessions/" + target.id, "DELETE")
      await Promise.all([lists(wid), reloadWorkspace()])
      if (active.current === target.id) {
        startQuickAsk()
      }
    } catch (e) {
      fail(errText(e))
    }
  }
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-icon">
            <Workflow size={20} />
          </span>
          <strong>
            FinRisk <span>Studio</span>
          </strong>
        </div>
        <nav aria-label="主导航">
          {pages.map((key) => (
            <button key={key} aria-label={key} aria-current={page === key ? "page" : undefined}
              onClick={() => navigate(key)}>
              {key}
              {key === "待办与复核" && !!inbox?.counts.total &&
                <span className="inbox-count" aria-label={inbox.counts.total + " 项待办"}>{inbox.counts.total}</span>}
            </button>
          ))}
        </nav>
        <div className="topbar-right">
          <OrganizationMenu {...{ wid, spaces, records, selectWorkspace, setAsDefaultWorkspace, fail }}
            openArchive={() => navigate("机构档案与知识")} />
          <button
            className={
              "endpoint studio-endpoint" +
              (status?.mode === "external" ? " endpoint-external" : "")
            }
            title={status?.configured ? "配置问答模型 · " + status.model : "配置问答模型"}
            onClick={() => open(true)}
          >
            <span>
              {status?.configured
                ? status.mode === "ollama" ? "本机" : "外部 · 仅脱敏"
                : "配置模型"}
            </span>
            <SlidersHorizontal size={12} className="endpoint-gear" />
          </button>
        </div>
      </header>
      <div className="body">
        <Suspense fallback={<main className="pages"><p role="status">正在读取…</p></main>}>
          {page === "工作台" && !needsOnboarding && (
            <aside className="sidebar">
              <button className="quick" onClick={() => startQuickAsk()}>
                <SquarePen size={16} />
                新建会话
              </button>
              <div
                className="mode-toggle"
                role="group"
                aria-label="工作台推理模式"
              >
                <button
                  type="button"
                  aria-pressed={sessionMode === "review"}
                  disabled={busy || contextBusy}
                  onClick={() => void updateSandboxConfig("review", overlay)}
                >
                  方案审单
                </button>
                <button
                  type="button"
                  aria-pressed={sessionMode === "design_sandbox"}
                  disabled={busy || contextBusy}
                  onClick={() =>
                    void updateSandboxConfig("design_sandbox", overlay)
                  }
                >
                  架构沙盒
                </button>
              </div>
              <div className="session-controls">
                <input
                  type="search"
                  className="session-search"
                  aria-label="搜索历史会话"
                  placeholder="搜索会话或业务…"
                  value={sessionQuery}
                  onChange={(e) => setSessionQuery(e.target.value)}
                />
              </div>
              <div className="session-list">
                {visibleSessions.map((s) => (
                  <div
                    key={s.id}
                    className={
                      "session-row" + (s.id === active.current ? " selected" : "")
                    }
                  >
                    <button
                      type="button"
                      className="session-main"
                      title={s.title}
                      onClick={() => switchTo(s.id)}
                    >
                      <span className="session-title">{s.title}</span>
                      {s.corridor_id && <span className="session-space">{businessNames.get(s.corridor_id)}</span>}
                    </button>
                    <div className="session-ops">
                      <button
                        type="button"
                        className="session-op"
                        title="重命名会话"
                        aria-label={"重命名会话：" + s.title}
                        onClick={() =>
                          edit({
                            title: "重命名会话",
                            fields: [
                              {
                                key: "title",
                                label: "会话标题（最多 80 字）",
                                value: s.title,
                                required: true,
                              },
                            ],
                            save: async (v) => {
                              await api("sessions/" + s.id, "PATCH", {
                                title: v.title,
                              })
                              await lists(wid)
                              if (active.current === s.id) {
                                await refresh(s.id)
                              }
                            },
                          })
                        }
                      >
                        <Pencil size={12} />
                      </button>
                      <button
                        type="button"
                        className="session-op danger"
                        title="删除会话"
                        aria-label={"删除会话：" + s.title}
                        onClick={() => setDeleteTarget(s)}
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>
                ))}
                {!visibleSessions.length && (
                  <p className="session-empty">
                    {sessions.length ? "无匹配历史会话" : "当前机构暂无历史会话"}
                  </p>
                )}
              </div>
            </aside>
          )}
          {needsOnboarding && page !== "机构档案与知识" ? (
            <main className="pages">
              <OnboardingWizard
                workspace={currentSpace!}
                modelStatus={status}
                onOpenModelDialog={() => open(true)}
                onCompleted={async (res) => {
                  await lists(currentSpace!.id)
                  await reloadWorkspace()
                  setNotice(`机构档案已启用（${res.display_label}）`)
                  view("工作台")
                }}
              />
            </main>
          ) : page === "工作台" ? (
            <main className="workspace">
              <section className="conversation">
                <div className="thread-head">
                  <div className="thread-head-main">
                    <h1>
                      {sessions.find((s) => s.id === active.current)?.title ||
                        (sessionMode === "design_sandbox"
                          ? "多方案架构设计沙盒"
                          : "一句话快问")}
                    </h1>
                  </div>
                  {wid && (
                    <label className="business-binding">
                      关联业务
                      <select aria-label="关联业务" value={data?.session.corridor_id || ""}
                        disabled={busy || contextBusy}
                        onChange={(e) => {
                          const id = e.target.value
                          if (id === "new") {
                            edit(newBusiness(wid, records, async (cid) => {
                              await patchContext({ corridor_id: cid })
                            }))
                          } else {
                            void patchContext({ corridor_id: id || null }).catch((e) => fail(errText(e)))
                          }
                        }}>
                        <option value="">不绑定 / 临时快问</option>
                        {records.corridors?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                        <option value="new">+ 新建业务</option>
                      </select>
                    </label>
                  )}
                </div>
                {notice && (
                  <div className="sandbox-notice" role="status">
                    <CheckCircle2 size={14} />
                    <span>{notice}</span>
                    <button type="button" onClick={() => setNotice("")}>
                      知道了
                    </button>
                  </div>
                )}
                <div className="transcript">
                  {!turns.length && (
                    <div className="quick-empty">
                      {status &&
                        (!status.configured ||
                          (status.mode === "external" && !status.masked_key)) && (
                          <section
                            className="onboarding-card"
                            aria-label="系统初始化引导"
                          >
                            <div className="onboarding-head">
                              <h2>系统初始化引导</h2>
                              <Button
                                type="button"
                                size="sm"
                                onClick={() => open(true)}
                              >
                                配置模型连接
                              </Button>
                            </div>
                            <p>先配置模型连接。使用外部模型时，仅可发送已脱敏的内容。</p>
                          </section>
                        )}
                      <div className="quick-empty-head">
                        <SquarePen />
                        <h2>
                          {sessionMode === "design_sandbox"
                            ? "输入业务场景，推演多路径合规架构"
                            : "选择典型场景或直接输入待核业务问题"}
                        </h2>
                      </div>
                      <div
                        className="example-grid"
                        aria-label="典型业务场景示例"
                      >
                        {EXAMPLE_SCENARIOS.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            className="example-card"
                            disabled={busy || contextBusy}
                            onClick={() => {
                              void updateSandboxConfig(item.mode, overlay)
                              input(item.prompt)
                              composerRef.current?.focus()
                            }}
                          >
                            <div className="example-card-head">
                              <strong>{item.title}</strong>
                              <span
                                className={
                                  "example-mode-tag " + item.mode
                                }
                              >
                                {words[item.mode]}
                              </span>
                            </div>
                            <p>{item.summary}</p>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {turns.map((t) => (
                    <TurnAnswer key={t.id} t={t} send={send} copiedKey={copiedKey} copyContent={copyContent}
                      canReassess={!busy && !contextBusy && (status?.mode !== "external" || !!disclose)}
                      inspect={(id) => { selectTurn(id); setRailTab("review") }} />
                  ))}
                  <div ref={bottom} />
                </div>
                <WorkbenchComposer {...{ composerRef, question, input, date, day, sessionMode, overlay,
                  updateSandboxConfig, status, disclose, confirmDisclosure, busy, stop, send, saving: contextBusy }} />
              </section>
              <WorkbenchRail key={active.current} {...{ turns, data, wid, records, selected, selectTurn,
                railTab, setRailTab, selectingOptionId, selectCandidateOption, copiedKey, copyContent,
                handleProposalConfirm, action, edit, fail, openAssessment }}
                busy={busy || contextBusy}
                onDecide={(id, i) => { reasonText(""); chooseDecision({ id, i }) }}>
                {wid && <WorkingBrief entries={data?.session.working_brief || []}
                  disabled={busy || contextBusy} edit={edit}
                  save={(working_brief) => patchContext({ working_brief })} />}
              </WorkbenchRail>
            </main>
          ) : page === "机构档案与知识" ? (
            <main className="pages lifecycle-page">
              <Archive key={wid} wid={needsOnboarding ? "" : wid} workspace={currentSpace} records={records}
                initial={archiveTab} focusKnowledge={focusKnowledge} refresh={reloadWorkspace}
                onWorkspaceChanged={async () => { await lists(wid) }} />
            </main>
          ) : !wid ? (
            <main className="pages"><p className="empty">请先在顶栏切换或新建机构档案。</p></main>
          ) : page === "业务与评估" ? (
            <BusinessHubPage key={wid} wid={wid} records={records} refresh={reloadWorkspace}
              selection={business} select={selectBusiness} openSession={continueBusiness}
              openInbox={(cid, kind, id) => {
                navigate("待办与复核")
                setInboxFilter({ cid, kind, id })
              }} />
          ) : (
            <InboxReviewPage key={wid} wid={wid} records={records} inbox={inbox}
              initial={inboxFilter} refresh={reloadWorkspace} openSession={switchTo}
              openBusiness={(cid, controls) => {
                selectBusiness({ cid, tab: controls ? "适用控制与抽样" : "会话与未决事项" })
                navigate("业务与评估")
              }}
              openAssessment={(aid) => { void openAssessment(aid).catch((e) => fail(errText(e))) }}
              openArchive={(knowledge) => {
                navigate("机构档案与知识")
                setArchiveTab(knowledge ? "knowledge" : "profile")
                setFocusKnowledge(knowledge)
              }} />
          )}
        </Suspense>
      </div>
      {error && (
        <div role="alert" className="studio-error">
          {error} <button onClick={() => fail("")}>关闭</button>
        </div>
      )}
      {settings && status && (
        <ModelDialog
          status={status}
          close={() => open(false)}
          saved={(s) => {
            configure(s)
            open(false)
            stop()
            consent("")
          }}
        />
      )}
      {editor && <EditDialog editor={editor} close={() => edit(null)} />}
      {proposalDiff && wid && (
        <ProfileDiffModal
          wid={wid}
          draft={proposalDiff.draft}
          preview={proposalDiff.preview}
          defaultBasis="核对并更新机构档案待核实属性"
          sourceProposalId={proposalDiff.proposalId}
          onCommitted={async (res) => {
            setProposalDiff(null)
            setNotice(`已更新机构档案并生成快照：${res.display_label}`)
            await refresh(active.current)
          }}
          close={() => setProposalDiff(null)}
        />
      )}
      {deleteTarget && (
        <Modal title="确认删除会话" close={() => setDeleteTarget(null)}>
          <div className="studio-form">
            <p>
              确定删除历史会话「{deleteTarget.title}」？该操作仅清理未转入评估且未入账的快问记录，删除后不可恢复。
            </p>
            <div className="form-actions">
              <Button variant="outline" onClick={() => setDeleteTarget(null)}>
                取消
              </Button>
              <Button variant="destructive" onClick={() => void confirmDeleteSession()}>
                确认删除
              </Button>
            </div>
          </div>
        </Modal>
      )}
      {decision && (
        <Modal title="记录商业风险决定" close={() => chooseDecision(null)}>
          <div className="studio-form">
            <label>
              接受残余风险的依据
              <textarea
                rows={4}
                value={reason}
                onChange={(e) => reasonText(e.target.value)}
              />
            </label>
            <div className="form-actions">
              <Button variant="outline" onClick={() => chooseDecision(null)}>
                取消
              </Button>
              <Button
                disabled={!reason.trim()}
                onClick={() => {
                  void action(
                    "turns/" + decision.id + "/issues/" + decision.i + "/decision",
                    { rationale: reason },
                  )
                  chooseDecision(null)
                }}
              >
                保存决定
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
