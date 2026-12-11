import { useEffect, useMemo, useState } from "react"
import {
  AlertTriangle,
  Building2,
  CalendarClock,
  Check,
  ChevronRight,
  ExternalLink,
  History,
  Landmark,
  Lock,
  Pencil,
  Plus,
  ShieldCheck,
  Unlock,
} from "lucide-react"
import { Graph } from "./Graph"
import type { GraphDetail, Link, Party } from "./graph-data"
import { Modal } from "./components/ui/dialog"
import { Button } from "./components/ui/button"
import { DatePicker } from "./components/ui/date-picker"
import {
  api,
  CAPABILITY_ITEMS,
  CAPABILITY_STATUS_OPTIONS,
  CHANNEL_STATUS_OPTIONS,
  computeProfileReminders,
  CONTROL_RELATION_OPTIONS,
  ENTITY_ROLE_OPTIONS,
  errText,
  formatMaybeUnknown,
  jurisdictions,
  recordsToDraft,
  words,
  type CapabilityKey,
  type CapabilityStatus,
  type ChannelStatus,
  type ControlRelation,
  type EntityRole,
  type OpsSubstanceStatus,
  type OutsourcingSlaStatus,
  type PcgStatus,
  type ProfileAccountDraft,
  type ProfileDiffPreview,
  type ProfileDraftPayload,
  type ProfileEntityDraft,
  type ProfileLicenseDraft,
  type ProfileSnapshotDetail,
  type ProfileSnapshotSummary,
  type RiskControls,
  type Row,
  type Workspace,
} from "./studio-api"
import { EditDialog, items, Register, type Editor } from "./Governance"
import { PrivateKnowledge } from "./PrivateKnowledge"
import { ProfileDiffModal } from "./ProfileDiffModal"
import {
  AccountFieldsCard,
  EntityFieldsCard,
  LicenseFieldsCard,
  type EntityChoiceItem,
} from "./ProfileFormCards"
import {
  defaultLicenseForEntity,
  MOTHER_LICENSE_BY_CODE,
  normalizeControlRelation,
} from "./regulatory-presets"

function entityStatusBadge(
  e: ProfileEntityDraft,
  isMulti: boolean,
): { badge: string; tone: "ok" | "warn" | "neutral" } {
  if (e.entity_role === "external_affiliate_ref") {
    return { badge: "外部关联业务方", tone: "neutral" }
  }
  if (e.pcg_status === "parent_guarantee_or_credit") {
    return { badge: "存在母公司担保/连带", tone: "warn" }
  }
  if (
    e.outsourcing_sla_status === "missing" ||
    (e.outsourcing_sla_status === "unknown" &&
      (e.ops_substance_status === "cross_border_outsourced" ||
        e.entity_role === "group_tech_ops"))
  ) {
    return { badge: "外包服务协议待核实", tone: "warn" }
  }
  if (e.pcg_status === "no_parent_guarantee") {
    return { badge: "无母公司担保连带", tone: "ok" }
  }
  if (isMulti && e.outsourcing_sla_status === "unknown") {
    return { badge: "外包服务协议待核实", tone: "warn" }
  }
  return { badge: "待核实", tone: "neutral" }
}

function buildGroupRelationGraph(
  entities: ProfileEntityDraft[],
  licenses: ProfileLicenseDraft[],
): { nodes: Party[]; links: Link[] } {
  const activeEntities = entities.filter((e) => e.is_active)
  const isMulti = activeEntities.length >= 2
  const idOf = (e: ProfileEntityDraft, i: number) => e.id || e.ref || `ent-${i}`
  const byId = new Map(activeEntities.map((e, i) => [idOf(e, i), e]))

  const nodes: Party[] = activeEntities.map((e, i) => {
    const eid = idOf(e, i)
    const { badge, tone } = entityStatusBadge(e, isMulti)
    const heldLicenses = licenses
      .filter((l) => l.is_active && l.entity_id === eid)
      .map((l) => words[l.license_kind] || l.license_kind)
    return {
      id: eid,
      name: e.name,
      code: [
        jurisdictions[e.jurisdiction || ""] || e.jurisdiction || "待核实",
        words[e.entity_role] || e.entity_role,
      ].join(" · "),
      variant:
        e.entity_role === "external_affiliate_ref"
          ? "external_affiliate"
          : "default",
      badge,
      badgeTone: tone,
      detail: {
        title: e.name,
        records: [
          ["职责定位", words[e.entity_role] || e.entity_role],
          [
            "注册法域",
            jurisdictions[e.jurisdiction || ""] || e.jurisdiction || "待核实",
          ],
          ["股权与控制关系", words[e.control_relation] || e.control_relation],
          ["最终实控方属地", formatMaybeUnknown(e.ownership_origin)],
          ["注册地实际团队", formatMaybeUnknown(e.ops_substance_status)],
          ["主体间外包协议", formatMaybeUnknown(e.outsourcing_sla_status)],
          ["母公司担保连带", formatMaybeUnknown(e.pcg_status)],
          ["持有牌照", heldLicenses.join("、") || "无登记牌照"],
        ],
      },
    }
  })

  const links: Link[] = []
  const linkedPairs = new Set<string>()
  for (const [eid, e] of byId.entries()) {
    if (e.parent_entity_id && byId.has(e.parent_entity_id)) {
      const parent = byId.get(e.parent_entity_id)!
      linkedPairs.add(`${e.parent_entity_id}->${eid}`)
      links.push({
        id: `eq-${e.parent_entity_id}-${eid}`,
        from: e.parent_entity_id,
        to: eid,
        layer: "资金",
        edgeStyle: "solid",
        title: `${parent.name} → ${e.name}（股权控制）`,
        evidence: `股权关系：${words[e.control_relation] || e.control_relation}；担保状态：${formatMaybeUnknown(e.pcg_status)}`,
      })
    }
  }

  const techEntities = Array.from(byId.entries()).filter(
    ([, e]) => e.entity_role === "group_tech_ops",
  )
  const licensedEntities = Array.from(byId.entries()).filter(
    ([, e]) => e.entity_role === "licensed_operating",
  )
  for (const [tid, tech] of techEntities) {
    for (const [lid, licEnt] of licensedEntities) {
      if (tid === lid || linkedPairs.has(`${tid}->${lid}`)) continue
      links.push({
        id: `ops-${tid}-${lid}`,
        from: tid,
        to: lid,
        layer: "控制",
        edgeStyle: "dashed",
        title: `${tech.name} → ${licEnt.name}（技术运营外包）`,
        evidence: `外包协议状态：${formatMaybeUnknown(licEnt.outsourcing_sla_status)}`,
      })
    }
  }

  return { nodes, links }
}

const DEFAULT_RISK_CONTROLS: Omit<RiskControls, "workspace_id"> = {
  control_capabilities: {
    sanctions_screening: "live_unverified",
    shipping_doc_screening: "live_unverified",
    cross_merchant_linkage: "live_unverified",
    post_tx_category_drift: "live_unverified",
    str_reporting: "live_unverified",
  },
  allow_prefunding: "unknown",
  max_float_days_limit: null,
  daily_ledger_reconciliation: "unknown",
  escalation_threshold_note: null,
  standard_contract_role: "unknown",
  updated_at: null,
}

export function Archive({
  records,
  wid,
  workspace,
  refresh,
  onWorkspaceChanged,
}: {
  records: Record<string, Row[]>
  refresh: () => Promise<void>
  onWorkspaceChanged?: () => Promise<void>
  wid: string
  workspace?: Workspace | null
}) {
  const [partition, setPartition] = useState<"profile" | "risk">("profile")
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<ProfileDraftPayload>(() =>
    recordsToDraft(records, workspace),
  )
  const [showInactive, setShowInactive] = useState(false)
  const [graphWide, setGraphWide] = useState(false)
  const [detail, show] = useState<GraphDetail | null>(null)
  const [editor, setEditor] = useState<Editor | null>(null)
  const [profileModal, setProfileModal] = useState<
    | { kind: "entity"; idx?: number; value: ProfileEntityDraft }
    | { kind: "license"; idx?: number; value: ProfileLicenseDraft }
    | { kind: "account"; idx?: number; value: ProfileAccountDraft }
    | null
  >(null)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")

  // Diff review modal
  const [diffPreview, setDiffPreview] = useState<ProfileDiffPreview | null>(null)
  const [diffBusy, setDiffBusy] = useState(false)

  // Snapshot history drawer/modal
  const [historyOpen, setHistoryOpen] = useState(false)
  const [snapshots, setSnapshots] = useState<ProfileSnapshotSummary[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [selectedSnapshot, setSelectedSnapshot] =
    useState<ProfileSnapshotDetail | null>(null)

  // Partition 2: risk controls
  const [riskControls, setRiskControls] = useState<RiskControls | null>(null)
  const [riskBusy, setRiskBusy] = useState(false)
  const [riskSavedMsg, setRiskSavedMsg] = useState("")

  useEffect(() => {
    if (!editing) {
      setDraft(recordsToDraft(records, workspace))
    }
  }, [records, workspace, editing])

  useEffect(() => {
    if (!wid) {
      setRiskControls(null)
      return
    }
    let alive = true
    api<RiskControls>(`workspaces/${wid}/risk-controls`)
      .then((res) => {
        if (alive) setRiskControls(res)
      })
      .catch(() => {
        if (alive)
          setRiskControls({ workspace_id: wid, ...DEFAULT_RISK_CONTROLS })
      })
    return () => {
      alive = false
    }
  }, [wid])

  const liveDraft = editing ? draft : recordsToDraft(records, workspace)

  const reminders = useMemo(() => computeProfileReminders(records), [records])

  const groupGraph = useMemo(
    () => buildGroupRelationGraph(liveDraft.entities, liveDraft.licenses),
    [liveDraft.entities, liveDraft.licenses],
  )

  const entityNameMap = useMemo(() => {
    const map = new Map<string, string>()
    for (const e of liveDraft.entities) {
      const k = e.id || e.ref || ""
      if (k) map.set(k, e.name)
    }
    return map
  }, [liveDraft.entities])

  const activeEntityOptions = useMemo(
    () =>
      (records.entities || [])
        .filter((e) => Number(e.is_active ?? 1) === 1)
        .map((e): [string, string] => [e.id, e.name]),
    [records.entities],
  )

  const activeAccountOptions = useMemo(
    () =>
      (records.accounts || [])
        .filter((a) => Number(a.is_active ?? 1) === 1)
        .map((a): [string, string] => [a.id, a.name]),
    [records.accounts],
  )

  const plannedTodos = useMemo(
    () =>
      (records.facts || [])
        .filter((f) => f.field_name === "planned_todo")
        .map((f) => {
          try {
            const parsed = JSON.parse(f.value_json || "{}")
            return {
              id: f.id,
              summary: String(parsed.summary || f.value_json || ""),
              note: String(parsed.note || ""),
              sessionTitle: String(parsed.session_title || ""),
              recordedAt: f.recorded_at || "",
            }
          } catch {
            return {
              id: f.id,
              summary: f.value_json || "",
              note: "",
              sessionTitle: "",
              recordedAt: f.recorded_at || "",
            }
          }
        }),
    [records.facts],
  )

  async function openHistory() {
    if (!wid) return
    setHistoryOpen(true)
    setSelectedSnapshot(null)
    setHistoryLoading(true)
    try {
      const list = await api<ProfileSnapshotSummary[]>(
        `workspaces/${wid}/profile-snapshots`,
      )
      setSnapshots(list)
      if (list[0]) {
        const detailRes = await api<ProfileSnapshotDetail>(
          `workspaces/${wid}/profile-snapshots/${list[0].snapshot_id}`,
        )
        setSelectedSnapshot(detailRes)
      }
    } catch (e) {
      setError(errText(e))
    } finally {
      setHistoryLoading(false)
    }
  }

  async function inspectSnapshot(snapshotId: string) {
    try {
      const detailRes = await api<ProfileSnapshotDetail>(
        `workspaces/${wid}/profile-snapshots/${snapshotId}`,
      )
      setSelectedSnapshot(detailRes)
    } catch (e) {
      setError(errText(e))
    }
  }

  function startEditing() {
    setDraft(recordsToDraft(records, workspace))
    setEditing(true)
    setError("")
    setNotice("")
  }

  function cancelEditing() {
    setEditing(false)
    setDraft(recordsToDraft(records, workspace))
    setError("")
  }

  async function requestDiffReview() {
    if (!wid) return
    setDiffBusy(true)
    setError("")
    try {
      const res = await api<ProfileDiffPreview>(
        `workspaces/${wid}/profile-snapshot/preview-diff`,
        "POST",
        draft,
      )
      setDiffPreview(res)
    } catch (e) {
      setError(errText(e))
    } finally {
      setDiffBusy(false)
    }
  }

  const draftEntityChoices: EntityChoiceItem[] = useMemo(
    () =>
      draft.entities
        .map((e, i) => ({
          key: e.id || e.ref || `@ent_${i}`,
          name: e.name || `主体 #${i + 1}`,
          role: e.entity_role,
          jurisdiction: e.jurisdiction,
          is_active: e.is_active,
        }))
        .filter((e) => e.is_active),
    [draft.entities],
  )

  const draftEntityMap = useMemo(() => {
    const map = new Map<string, ProfileEntityDraft>()
    draft.entities.forEach((e, i) => {
      map.set(e.id || e.ref || `@ent_${i}`, e)
    })
    return map
  }, [draft.entities])

  function openEntityModal(existing?: ProfileEntityDraft, idx?: number) {
    setProfileModal({
      kind: "entity",
      idx,
      value: existing
        ? { ...existing }
        : {
            id: null,
            ref: `@ent_${Math.random().toString(36).slice(2, 8)}`,
            name: "",
            entity_kind: "licensed_psp",
            jurisdiction: "HK",
            entity_role: "licensed_operating",
            parent_entity_id: null,
            control_relation: "independent",
            ownership_origin: "unknown",
            extraterritorial_flags: [],
            ops_substance_status: "unknown",
            outsourcing_sla_status: "unknown",
            pcg_status: "unknown",
            is_active: true,
          },
    })
  }

  function openLicenseModal(existing?: ProfileLicenseDraft, idx?: number) {
    const preferred =
      draftEntityChoices.find((e) => e.role === "licensed_operating") ||
      draftEntityChoices[0]
    const targetKey = preferred?.key || ""
    setProfileModal({
      kind: "license",
      idx,
      value: existing
        ? { ...existing }
        : defaultLicenseForEntity(draftEntityMap.get(targetKey), targetKey),
    })
  }

  function openAccountModal(existing?: ProfileAccountDraft, idx?: number) {
    const preferred =
      draftEntityChoices.find((e) => e.role === "licensed_operating") ||
      draftEntityChoices[0]
    const targetKey = preferred?.key || null
    setProfileModal({
      kind: "account",
      idx,
      value: existing
        ? { ...existing }
        : {
            id: null,
            ref: `@acc_${Math.random().toString(36).slice(2, 8)}`,
            name: "",
            account_kind: "va_segregated",
            issuer_entity_id: null,
            legal_holder_entity_id: targetKey,
            instruction_controller_entity_id: targetKey,
            upstream_correspondent_entity_id: null,
            legal_ownership_status: "unknown",
            setoff_waived_status: "unknown",
            channel_status: "primary_active",
            correspondent_bank: "unknown",
            clearing_network: null,
            local_licensed_partner: null,
            negative_redlines: [],
            review_due_date: null,
            is_active: true,
          },
    })
  }

  function saveProfileModal(e: React.FormEvent) {
    e.preventDefault()
    if (!profileModal) return
    setError("")
    if (profileModal.kind === "entity") {
      const v = profileModal.value
      if (!v.name.trim()) {
        setError("主体简称不能为空")
        return
      }
      const next: ProfileEntityDraft = {
        ...v,
        name: v.name.trim(),
        entity_kind:
          v.entity_role === "licensed_operating"
            ? "licensed_psp"
            : v.entity_role === "external_affiliate_ref"
              ? "partner_institution"
              : v.entity_role === "holding_company"
                ? "holding_entity"
                : "operating_entity",
        control_relation: normalizeControlRelation(
          Boolean(v.parent_entity_id),
          v.entity_role,
          v.control_relation,
        ),
        ownership_origin: v.ownership_origin?.trim() || "unknown",
      }
      setDraft((prev) => ({
        ...prev,
        entities:
          profileModal.idx !== undefined
            ? prev.entities.map((it, i) =>
                i === profileModal.idx ? next : it,
              )
            : [...prev.entities, next],
      }))
    } else if (profileModal.kind === "license") {
      const v = profileModal.value
      if (!v.license_kind.trim()) {
        setError("请选择金融母牌照类别")
        return
      }
      const next: ProfileLicenseDraft = {
        ...v,
        license_kind: v.license_kind.trim(),
        scope_desc: v.scope_desc?.trim() || null,
        volume_cap_note: v.volume_cap_note?.trim() || null,
      }
      setDraft((prev) => ({
        ...prev,
        licenses:
          profileModal.idx !== undefined
            ? prev.licenses.map((it, i) =>
                i === profileModal.idx ? next : it,
              )
            : [...prev.licenses, next],
      }))
    } else {
      const v = profileModal.value
      if (!v.name.trim()) {
        setError("通道 / 账户名称不能为空")
        return
      }
      const next: ProfileAccountDraft = {
        ...v,
        name: v.name.trim(),
        correspondent_bank: v.correspondent_bank?.trim() || "unknown",
        clearing_network: v.clearing_network?.trim() || null,
        local_licensed_partner: v.local_licensed_partner?.trim() || null,
      }
      setDraft((prev) => ({
        ...prev,
        accounts:
          profileModal.idx !== undefined
            ? prev.accounts.map((it, i) =>
                i === profileModal.idx ? next : it,
              )
            : [...prev.accounts, next],
      }))
    }
    setProfileModal(null)
  }

  async function saveRiskControls(next: RiskControls, flashText = "已即时保存") {
    if (!wid) return
    setRiskControls(next)
    setRiskBusy(true)
    setError("")
    try {
      const updated = await api<RiskControls>(
        `workspaces/${wid}/risk-controls`,
        "PUT",
        {
          control_capabilities: next.control_capabilities,
          allow_prefunding: next.allow_prefunding,
          max_float_days_limit: next.max_float_days_limit,
          daily_ledger_reconciliation: next.daily_ledger_reconciliation,
          escalation_threshold_note:
            next.escalation_threshold_note?.trim() || null,
          standard_contract_role: next.standard_contract_role,
        },
      )
      setRiskControls(updated)
      setRiskSavedMsg(flashText)
      window.setTimeout(() => setRiskSavedMsg(""), 2200)
    } catch (e) {
      setError(errText(e))
    } finally {
      setRiskBusy(false)
    }
  }

  function openAddCorridor(existing?: Row) {
    setEditor({
      title: existing ? "编辑存量业务路径" : "新增存量业务路径",
      description: "负责主体仅可从分区一当前已启用主体中选择，禁止手填未建档主体。",
      fields: [
        { key: "name", label: "业务路径名称", required: true, value: existing?.name || "" },
        {
          key: "owner_entity_id",
          label: "负责主体（已启用）",
          required: true,
          value: existing?.owner_entity_id || activeEntityOptions[0]?.[0] || "",
          options: activeEntityOptions,
        },
      ],
      save: async (v) => {
        await api(
          `workspaces/${wid}/corridors${existing ? "/" + existing.id : ""}`,
          existing ? "PATCH" : "POST",
          v,
        )
        await refresh()
      },
    })
  }

  function openAddFlow(corridorId: string) {
    setEditor({
      title: "新增存量流向节点",
      description: "起点、终点主体与经由账户严格限定为分区一当前已启用对象。",
      fields: [
        {
          key: "flow_kind",
          label: "流向类别",
          required: true,
          value: "fund_flow",
          options: [
            ["fund_flow", "资金流"],
            ["goods_flow", "货物流"],
            ["contract_relation", "合同关系"],
            ["payment_instruction", "支付指令"],
            ["dependency_rail", "依赖通道"],
          ],
        },
        {
          key: "from_entity_id",
          label: "起点主体（已启用）",
          options: activeEntityOptions,
        },
        {
          key: "via_account_id",
          label: "经由合作账户（已启用）",
          options: activeAccountOptions,
        },
        {
          key: "to_entity_id",
          label: "终点主体（已启用）",
          options: activeEntityOptions,
        },
      ],
      save: async (v) => {
        await api(`workspaces/${wid}/flows`, "POST", {
          corridor_id: corridorId,
          flow_kind: v.flow_kind,
          from_entity_id: v.from_entity_id || null,
          via_account_id: v.via_account_id || null,
          to_entity_id: v.to_entity_id || null,
        })
        await refresh()
      },
    })
  }

  const visibleEntities = liveDraft.entities
    .map((e, idx) => ({ item: e, idx }))
    .filter(({ item }) => showInactive || item.is_active)

  const visibleLicenses = liveDraft.licenses
    .map((l, idx) => ({ item: l, idx }))
    .filter(({ item }) => showInactive || item.is_active)

  const visibleAccounts = liveDraft.accounts
    .map((a, idx) => ({ item: a, idx }))
    .filter(({ item }) => showInactive || item.is_active)

  const inactiveCount =
    liveDraft.entities.filter((e) => !e.is_active).length +
    liveDraft.licenses.filter((l) => !l.is_active).length +
    liveDraft.accounts.filter((a) => !a.is_active).length

  return (
    <div className="document archive-page">
      <div className="archive-head">
        <div>
          <h1>机构档案</h1>
          <p className="archive-subtitle">
            {workspace?.name ? `${workspace.name} · ` : ""}
            资质与通道采用只读加锁与变更复核机制，风控规则与存量业务开放常规维护。
          </p>
        </div>
        {wid && (
          <div className="partition-tabs" role="tablist" aria-label="机构档案分区">
            <button
              type="button"
              role="tab"
              aria-selected={partition === "profile"}
              onClick={() => setPartition("profile")}
            >
              主体、牌照与通道
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={partition === "risk"}
              onClick={() => setPartition("risk")}
            >
              风控规则与存量业务
            </button>
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="gov-alert">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="quick-profile-notice">
          <Check size={13} />
          {notice}
        </p>
      )}

      {!wid ? (
        <p className="empty">请先在顶栏切换或新建机构档案。</p>
      ) : partition === "profile" ? (
        <section className="archive-partition" aria-label="主体、牌照与通道">
          <div className="partition-toolbar">
            <div className="partition-title-group">
              <h2>主体、牌照与通道</h2>
              <span className="snapshot-badge">
                {workspace?.active_snapshot_label || "尚未启用快照"}
              </span>
              <span className={"lock-pill" + (editing ? " unlocked" : "")}>
                {editing ? <Unlock size={12} /> : <Lock size={12} />}
                {editing ? "编辑中（保存须经变更复核）" : "只读保护"}
              </span>
            </div>
            <div className="partition-actions">
              {!editing ? (
                <>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void openHistory()}
                  >
                    <History size={14} />
                    历史生效快照
                  </Button>
                  <Button type="button" size="sm" onClick={startEditing}>
                    <Pencil size={14} />
                    修改配置
                  </Button>
                </>
              ) : (
                <>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={diffBusy}
                    onClick={cancelEditing}
                  >
                    取消修改
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    disabled={diffBusy}
                    onClick={() => void requestDiffReview()}
                  >
                    {diffBusy ? "正在比对变更…" : "保存并复核"}
                  </Button>
                </>
              )}
            </div>
          </div>

          {(reminders.sharedDependencyWarnings.length > 0 ||
            reminders.expiryReminders.length > 0) && (
            <div className="diff-alerts">
              {reminders.sharedDependencyWarnings.map((w, i) => (
                <div key={"sw-" + i} className="profile-alert-row warn">
                  <AlertTriangle size={14} />
                  <div>
                    <strong>共用底层清算行或合作机构</strong>
                    <span>{w.message}</span>
                  </div>
                </div>
              ))}
              {reminders.expiryReminders.map((r, i) => (
                <div key={"er-" + i} className="profile-alert-row info">
                  <CalendarClock size={14} />
                  <div>
                    <strong>证照续期与协议年审提醒</strong>
                    <span>{r.message}</span>
                  </div>
                </div>
              ))}
            </div>
          )}

          {groupGraph.nodes.length > 0 && (
            <div className={graphWide ? "studio-graph tall" : "studio-graph compact-org-graph"}>
              <Graph
                key={
                  "org:" +
                  wid +
                  ":" +
                  groupGraph.nodes.map((n) => `${n.id}:${n.badge || ""}`).join("|") +
                  groupGraph.links.map((l) => l.id).join("|")
                }
                id={`org-rel:${wid}`}
                fixture={groupGraph}
                persistLayout={false}
                expanded={graphWide}
                toggle={() => setGraphWide((v) => !v)}
                detail={show}
                title="集团股权、外包与担保关系"
                direction="LR"
                hideLayerToggles
                hideLinkList
                legendNote="实线＝股权控制 · 虚线＝集团技术运营外包 · 灰虚线框＝外部关联业务方"
              />
            </div>
          )}

          <div className="archive-filter-bar">
            <label className="inline-checkbox-row">
              <input
                type="checkbox"
                checked={showInactive}
                onChange={(e) => setShowInactive(e.target.checked)}
              />
              <span>
                显示已停用项{inactiveCount > 0 ? `（${inactiveCount}）` : ""}
              </span>
            </label>
          </div>

          {/* Table 1: Entities */}
          <section className="profile-table-block">
            <div className="profile-block-head">
              <h3>
                <Building2 size={15} />
                集团主体（{visibleEntities.length}）
              </h3>
              {editing && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => openEntityModal()}
                >
                  <Plus size={13} />
                  新增主体
                </Button>
              )}
            </div>
            <div className="gov-table sheet" tabIndex={0} role="region" aria-label="集团主体表">
              <table>
                <thead>
                  <tr>
                    <th>主体名称</th>
                    <th>法域</th>
                    <th>职责定位</th>
                    <th>股权与上级</th>
                    <th>风险隔离与外包</th>
                    <th>状态</th>
                    {editing && <th>操作</th>}
                  </tr>
                </thead>
                <tbody>
                  {visibleEntities.length === 0 ? (
                    <tr>
                      <td colSpan={editing ? 7 : 6} className="table-empty-cell">
                        暂无主体记录
                      </td>
                    </tr>
                  ) : (
                    visibleEntities.map(({ item: e, idx }) => {
                      const badge = entityStatusBadge(
                        e,
                        liveDraft.entities.length >= 2,
                      )
                      return (
                        <tr
                          key={e.id || e.ref || idx}
                          className={!e.is_active ? "row-inactive" : undefined}
                        >
                          <td>
                            <strong>{e.name}</strong>
                            {e.ownership_origin &&
                              e.ownership_origin !== "unknown" && (
                                <small>控股属地：{e.ownership_origin}</small>
                              )}
                          </td>
                          <td>
                            {jurisdictions[e.jurisdiction || ""] ||
                              e.jurisdiction ||
                              "待核实"}
                          </td>
                          <td>{words[e.entity_role] || e.entity_role}</td>
                          <td>
                            {words[e.control_relation] || e.control_relation}
                            {e.parent_entity_id && (
                              <small>
                                上级：
                                {entityNameMap.get(e.parent_entity_id) || "待核实"}
                              </small>
                            )}
                          </td>
                          <td>
                            <span className={"status-tag " + badge.tone}>
                              {badge.badge}
                            </span>
                            <small>
                              实际运营：{formatMaybeUnknown(e.ops_substance_status)}
                            </small>
                          </td>
                          <td>
                            <span
                              className={
                                "active-pill " +
                                (e.is_active ? "active" : "inactive")
                              }
                            >
                              {e.is_active ? "启用中" : "已停用"}
                            </span>
                          </td>
                          {editing && (
                            <td>
                              <div className="gov-actions">
                                <button
                                  type="button"
                                  onClick={() => openEntityModal(e, idx)}
                                >
                                  编辑
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setDraft((prev) => ({
                                      ...prev,
                                      entities: prev.entities.map((it, i) =>
                                        i === idx
                                          ? { ...it, is_active: !it.is_active }
                                          : it,
                                      ),
                                    }))
                                  }
                                >
                                  {e.is_active ? "停用" : "恢复"}
                                </button>
                              </div>
                            </td>
                          )}
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* Table 2: Licenses */}
          <section className="profile-table-block">
            <div className="profile-block-head">
              <div className="profile-block-title-row">
                <h3>
                  <ShieldCheck size={15} />
                  持牌与登记资质（{visibleLicenses.length}）
                </h3>
                {editing ? (
                  <label className="inline-checkbox-row compact">
                    <input
                      type="checkbox"
                      checked={draft.unlicensed_elsewhere_declared}
                      onChange={(e) =>
                        setDraft((prev) => ({
                          ...prev,
                          unlicensed_elsewhere_declared: e.target.checked,
                        }))
                      }
                    />
                    <span>未登记法域默认按未持牌处理</span>
                  </label>
                ) : (
                  <span className="boundary-pill-inline">
                    {liveDraft.unlicensed_elsewhere_declared
                      ? "未登记法域默认按未持牌处理"
                      : "未声明未登记法域按未持牌"}
                  </span>
                )}
              </div>
              {editing && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => openLicenseModal()}
                >
                  <Plus size={13} />
                  新增资质
                </Button>
              )}
            </div>
            <div className="gov-table sheet" tabIndex={0} role="region" aria-label="持牌与登记资质表">
              <table>
                <thead>
                  <tr>
                    <th>牌照 / 登记类别</th>
                    <th>持牌主体</th>
                    <th>许可业务范围</th>
                    <th>证照续期日</th>
                    <th>限额备注</th>
                    <th>状态</th>
                    {editing && <th>操作</th>}
                  </tr>
                </thead>
                <tbody>
                  {visibleLicenses.length === 0 ? (
                    <tr>
                      <td colSpan={editing ? 7 : 6} className="table-empty-cell">
                        未登记持牌资质（按未持牌边界处理）
                      </td>
                    </tr>
                  ) : (
                    visibleLicenses.map(({ item: l, idx }) => {
                      const isExpiring = Boolean(
                        l.id && reminders.expiringLicenseIds.has(l.id),
                      )
                      return (
                        <tr
                          key={l.id || l.ref || idx}
                          className={!l.is_active ? "row-inactive" : undefined}
                        >
                          <td>
                            <strong>
                              {MOTHER_LICENSE_BY_CODE.get(l.license_kind)
                                ?.shortLabel ||
                                words[l.license_kind] ||
                                l.license_kind}
                            </strong>
                          </td>
                          <td>{entityNameMap.get(l.entity_id) || "待核实"}</td>
                          <td>{l.scope_desc || "待核实"}</td>
                          <td>
                            <span>{l.renewal_due_date || l.valid_to || "待核实"}</span>
                            {isExpiring && (
                              <small className="inline-alert-tag info">
                                证照续期与协议年审提醒
                              </small>
                            )}
                          </td>
                          <td>{l.volume_cap_note || "—"}</td>
                          <td>
                            <span
                              className={
                                "active-pill " +
                                (l.is_active ? "active" : "inactive")
                              }
                            >
                              {l.is_active ? "启用中" : "已停用"}
                            </span>
                          </td>
                          {editing && (
                            <td>
                              <div className="gov-actions">
                                <button
                                  type="button"
                                  onClick={() => openLicenseModal(l, idx)}
                                >
                                  编辑
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setDraft((prev) => ({
                                      ...prev,
                                      licenses: prev.licenses.map((it, i) =>
                                        i === idx
                                          ? { ...it, is_active: !it.is_active }
                                          : it,
                                      ),
                                    }))
                                  }
                                >
                                  {l.is_active ? "停用" : "恢复"}
                                </button>
                              </div>
                            </td>
                          )}
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* Table 3: Accounts / Channels */}
          <section className="profile-table-block">
            <div className="profile-block-head">
              <h3>
                <Landmark size={15} />
                合作账户与清算通道（{visibleAccounts.length}）
              </h3>
              {editing && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => openAccountModal()}
                >
                  <Plus size={13} />
                  新增通道
                </Button>
              )}
            </div>
            <div className="gov-table sheet" tabIndex={0} role="region" aria-label="合作账户与清算通道表">
              <table>
                <thead>
                  <tr>
                    <th>通道 / 账户名称</th>
                    <th>归属主体</th>
                    <th>通道状态</th>
                    <th>中转清算行与当地合作方</th>
                    <th>资金隔离与抵销权</th>
                    <th>协议年审日</th>
                    {editing && <th>操作</th>}
                  </tr>
                </thead>
                <tbody>
                  {visibleAccounts.length === 0 ? (
                    <tr>
                      <td colSpan={editing ? 7 : 6} className="table-empty-cell">
                        暂未登记合作账户与清算通道
                      </td>
                    </tr>
                  ) : (
                    visibleAccounts.map(({ item: a, idx }) => {
                      const isShared = Boolean(
                        a.id && reminders.sharedAccountIds.has(a.id),
                      )
                      const isExpiring = Boolean(
                        a.id && reminders.expiringAccountIds.has(a.id),
                      )
                      return (
                        <tr
                          key={a.id || a.ref || idx}
                          className={!a.is_active ? "row-inactive" : undefined}
                        >
                          <td>
                            <strong>{a.name}</strong>
                            <small>
                              {words[a.account_kind] || a.account_kind}
                              {a.clearing_network ? ` · ${a.clearing_network}` : ""}
                            </small>
                            {a.negative_redlines.length > 0 && (
                              <small className="redline-mini">
                                禁入：{a.negative_redlines.join("、")}
                              </small>
                            )}
                          </td>
                          <td>
                            {a.legal_holder_entity_id
                              ? entityNameMap.get(a.legal_holder_entity_id) ||
                                "待核实"
                              : "待核实"}
                          </td>
                          <td>
                            <span
                              className={
                                "channel-status-pill " +
                                (a.is_active ? a.channel_status : "inactive")
                              }
                            >
                              {a.is_active
                                ? words[a.channel_status] || a.channel_status
                                : "已停用"}
                            </span>
                          </td>
                          <td>
                            <span>
                              中转行：{formatMaybeUnknown(a.correspondent_bank)}
                            </span>
                            {a.local_licensed_partner && (
                              <small>当地合作方：{a.local_licensed_partner}</small>
                            )}
                            {isShared && (
                              <small className="inline-alert-tag warn">
                                共用底层清算行或合作机构
                              </small>
                            )}
                          </td>
                          <td>
                            <small>
                              隔离：{formatMaybeUnknown(a.legal_ownership_status)}
                            </small>
                            <small>
                              抵销权：{formatMaybeUnknown(a.setoff_waived_status)}
                            </small>
                          </td>
                          <td>
                            <span>{a.review_due_date || "待核实"}</span>
                            {isExpiring && (
                              <small className="inline-alert-tag info">
                                证照续期与协议年审提醒
                              </small>
                            )}
                          </td>
                          {editing && (
                            <td>
                              <div className="gov-actions">
                                <button
                                  type="button"
                                  onClick={() => openAccountModal(a, idx)}
                                >
                                  编辑
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setDraft((prev) => ({
                                      ...prev,
                                      accounts: prev.accounts.map((it, i) =>
                                        i === idx
                                          ? { ...it, is_active: !it.is_active }
                                          : it,
                                      ),
                                    }))
                                  }
                                >
                                  {a.is_active ? "停用" : "恢复"}
                                </button>
                              </div>
                            </td>
                          )}
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </section>
      ) : (
        <section className="archive-partition" aria-label="风控规则与存量业务">
          <div className="partition-toolbar">
            <div className="partition-title-group">
              <h2>风控规则与存量业务</h2>
              <span className="open-maint-pill">常规开放维护</span>
              {riskSavedMsg && (
                <span role="status" className="saved-inline-pill">
                  <Check size={12} />
                  {riskSavedMsg}
                </span>
              )}
            </div>
          </div>

          {/* Top 2-column grid */}
          {riskControls && (
            <div className="risk-top-grid">
              <article className="risk-panel-card">
                <div className="risk-card-head">
                  <h3>风控控制能力现状</h3>
                  <small>点击状态即刻生效，供工作台审单对照</small>
                </div>
                <div className="capability-matrix">
                  {CAPABILITY_ITEMS.map(({ key, label }) => {
                    const currentVal =
                      riskControls.control_capabilities[key] || "live_unverified"
                    return (
                      <div key={key} className="capability-row">
                        <span className="capability-label">{label}</span>
                        <div
                          className="capability-radios"
                          role="radiogroup"
                          aria-label={label}
                        >
                          {CAPABILITY_STATUS_OPTIONS.map((opt) => (
                            <button
                              key={opt.value}
                              type="button"
                              role="radio"
                              aria-checked={currentVal === opt.value}
                              disabled={riskBusy}
                              className={
                                "cap-state-btn " +
                                opt.value +
                                (currentVal === opt.value ? " selected" : "")
                              }
                              onClick={() => {
                                const next: RiskControls = {
                                  ...riskControls,
                                  control_capabilities: {
                                    ...riskControls.control_capabilities,
                                    [key as CapabilityKey]:
                                      opt.value as CapabilityStatus,
                                  },
                                }
                                void saveRiskControls(next, `已更新：${label}`)
                              }}
                            >
                              {opt.label}
                            </button>
                          ))}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </article>

              <article className="risk-panel-card">
                <div className="risk-card-head">
                  <h3>资金留存与协议角色要求</h3>
                  <Button
                    type="button"
                    size="sm"
                    disabled={riskBusy}
                    onClick={() =>
                      void saveRiskControls(riskControls, "资金与协议要求已保存")
                    }
                  >
                    保存要求
                  </Button>
                </div>
                <div className="risk-rules-form">
                  <label>
                    <span>垫资政策</span>
                    <select
                      value={riskControls.allow_prefunding}
                      onChange={(e) =>
                        setRiskControls({
                          ...riskControls,
                          allow_prefunding: e.target
                            .value as RiskControls["allow_prefunding"],
                        })
                      }
                    >
                      <option value="unknown">待核实</option>
                      <option value="prohibited">禁止垫资</option>
                      <option value="allowed">允许垫资（须授信审批）</option>
                    </select>
                  </label>
                  <label>
                    <span>最长资金留存天数</span>
                    <input
                      type="number"
                      min={0}
                      placeholder="留空为待核实"
                      value={
                        riskControls.max_float_days_limit === null
                          ? ""
                          : String(riskControls.max_float_days_limit)
                      }
                      onChange={(e) =>
                        setRiskControls({
                          ...riskControls,
                          max_float_days_limit:
                            e.target.value === "" ? null : Number(e.target.value),
                        })
                      }
                    />
                  </label>
                  <label>
                    <span>客户分户账逐日核对状态</span>
                    <select
                      value={riskControls.daily_ledger_reconciliation}
                      onChange={(e) =>
                        setRiskControls({
                          ...riskControls,
                          daily_ledger_reconciliation: e.target
                            .value as RiskControls["daily_ledger_reconciliation"],
                        })
                      }
                    >
                      <option value="unknown">待核实</option>
                      <option value="verified">已核验</option>
                      <option value="unverified">未核验</option>
                    </select>
                  </label>
                  <label>
                    <span>标准对客协议角色</span>
                    <select
                      value={riskControls.standard_contract_role}
                      onChange={(e) =>
                        setRiskControls({
                          ...riskControls,
                          standard_contract_role: e.target
                            .value as RiskControls["standard_contract_role"],
                        })
                      }
                    >
                      <option value="unknown">待核实</option>
                      <option value="pure_clearing_agent">纯清算受托方</option>
                      <option value="payee_agent">收款代理方</option>
                    </select>
                  </label>
                  <label className="span-2">
                    <span>升级审批敞口说明</span>
                    <input
                      type="text"
                      placeholder="例如：单笔超过 10 万美元或高敏感品类须升级合规负责人审批"
                      value={riskControls.escalation_threshold_note || ""}
                      onChange={(e) =>
                        setRiskControls({
                          ...riskControls,
                          escalation_threshold_note: e.target.value || null,
                        })
                      }
                    />
                  </label>
                </div>
              </article>
            </div>
          )}

          {/* Internal Policy Section */}
          <div className="risk-sub-section">
            <PrivateKnowledge
              wid={wid}
              records={records}
              heading="机构内部审单口径"
            />
          </div>

          {/* Active Corridors & Flows */}
          <section className="risk-sub-section" aria-label="存量业务路径">
            <div className="gov-heading">
              <h2>存量业务路径 · {(records.corridors || []).length}</h2>
              <Button
                type="button"
                size="sm"
                disabled={activeEntityOptions.length === 0}
                onClick={() => openAddCorridor()}
              >
                <Plus size={14} />
                新增存量业务路径
              </Button>
            </div>
            {(records.corridors || []).length === 0 ? (
              <p className="empty gov-empty-box">
                暂无存量业务路径；点击右上角新增（仅允许引用分区一当前已启用主体与通道）。
              </p>
            ) : (
              <div className="gov-table sheet" tabIndex={0} role="region" aria-label="存量业务路径表">
                <table>
                  <thead>
                    <tr>
                      <th>路径名称</th>
                      <th>负责主体</th>
                      <th>关联流向节点</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(records.corridors || []).map((c) => {
                      const cFlows = (records.flows || []).filter(
                        (f) => f.corridor_id === c.id,
                      )
                      const allNames = Object.fromEntries([
                        ...items(records.entities),
                        ...items(records.accounts),
                      ])
                      return (
                        <tr key={c.id}>
                          <td>
                            <strong>{c.name}</strong>
                          </td>
                          <td>{allNames[c.owner_entity_id] || "待核实"}</td>
                          <td>
                            {cFlows.length === 0 ? (
                              <span className="subtle">暂未配置流向节点</span>
                            ) : (
                              <ul className="corridor-flow-list">
                                {cFlows.map((f) => (
                                  <li key={f.id}>
                                    <span>{words[f.flow_kind] || f.flow_kind}：</span>
                                    {[
                                      f.from_entity_id && allNames[f.from_entity_id],
                                      f.via_account_id && allNames[f.via_account_id],
                                      f.to_entity_id && allNames[f.to_entity_id],
                                    ]
                                      .filter(Boolean)
                                      .join(" → ") || "节点待补全"}
                                  </li>
                                ))}
                              </ul>
                            )}
                          </td>
                          <td>
                            <div className="gov-actions">
                              <button
                                type="button"
                                onClick={() => openAddCorridor(c)}
                              >
                                编辑
                              </button>
                              <button
                                type="button"
                                onClick={() => openAddFlow(c.id)}
                              >
                                新增流向
                              </button>
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {plannedTodos.length > 0 && (
            <section className="risk-sub-section" aria-label="已转入待办事项">
              <div className="gov-heading">
                <h2>已转入待办事项 · {plannedTodos.length}</h2>
              </div>
              <div className="gov-table sheet">
                <table>
                  <thead>
                    <tr>
                      <th>待办内容</th>
                      <th>来源会话</th>
                      <th>备注</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plannedTodos.map((td) => (
                      <tr key={td.id}>
                        <td>{td.summary}</td>
                        <td>{td.sessionTitle || "工作台推演"}</td>
                        <td>{td.note || "待落实前置资质或通道"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          <details className="audit-fold">
            <summary>
              <span className="audit-fold-title">
                控制抽样、证据核验与上游缺口明细（按需展开）
              </span>
              <span className="audit-fold-hint">
                含控制测试、证据状态与上游代理行缺口记录
              </span>
            </summary>
            <div className="audit-fold-body">
              <Register wid={wid} records={records} refresh={refresh} />
            </div>
          </details>
        </section>
      )}

      {editor && <EditDialog editor={editor} close={() => setEditor(null)} />}

      {profileModal && (
        <Modal
          title={
            profileModal.kind === "entity"
              ? profileModal.idx !== undefined
                ? "编辑集团主体与合规边界"
                : "新增集团主体与合规边界"
              : profileModal.kind === "license"
                ? profileModal.idx !== undefined
                  ? "编辑金融母牌照与跨境准入增项"
                  : "新增金融母牌照与跨境准入增项"
                : profileModal.idx !== undefined
                  ? "编辑合作账户与清算通道"
                  : "新增合作账户与清算通道"
          }
          close={() => setProfileModal(null)}
        >
          <form className="profile-modal-form" onSubmit={saveProfileModal}>
            {profileModal.kind === "entity" && (
              <EntityFieldsCard
                entity={profileModal.value}
                otherEntities={draft.entities
                  .map((o, i) => ({
                    key: o.id || o.ref || `@ent_${i}`,
                    name: o.name || `主体 #${i + 1}`,
                  }))
                  .filter((_, i) => i !== profileModal.idx)}
                showGroupFields={true}
                onChange={(patch) =>
                  setProfileModal((prev) =>
                    prev && prev.kind === "entity"
                      ? { ...prev, value: { ...prev.value, ...patch } }
                      : prev,
                  )
                }
              />
            )}
            {profileModal.kind === "license" && (
              <LicenseFieldsCard
                license={profileModal.value}
                entityChoices={draftEntityChoices}
                fullEntities={draftEntityMap}
                showTermDates={true}
                onChange={(patch) =>
                  setProfileModal((prev) =>
                    prev && prev.kind === "license"
                      ? { ...prev, value: { ...prev.value, ...patch } }
                      : prev,
                  )
                }
              />
            )}
            {profileModal.kind === "account" && (
              <AccountFieldsCard
                account={profileModal.value}
                entityChoices={draftEntityChoices}
                fullEntities={draftEntityMap}
                onChange={(patch) =>
                  setProfileModal((prev) =>
                    prev && prev.kind === "account"
                      ? { ...prev, value: { ...prev.value, ...patch } }
                      : prev,
                  )
                }
              />
            )}
            <div className="form-actions">
              <Button
                type="button"
                variant="outline"
                onClick={() => setProfileModal(null)}
              >
                取消
              </Button>
              <Button type="submit">保存至草稿（待保存复核）</Button>
            </div>
          </form>
        </Modal>
      )}

      {diffPreview && (
        <ProfileDiffModal
          wid={wid}
          draft={draft}
          preview={diffPreview}
          onCommitted={async (res) => {
            setEditing(false)
            setDiffPreview(null)
            setNotice(`已生成新快照：${res.display_label}`)
            await refresh()
            if (onWorkspaceChanged) await onWorkspaceChanged()
          }}
          close={() => setDiffPreview(null)}
        />
      )}

      {historyOpen && (
        <Modal title="历史生效快照" close={() => setHistoryOpen(false)}>
          <div className="snapshot-history-body">
            {historyLoading ? (
              <p className="subtle">正在读取历史快照…</p>
            ) : snapshots.length === 0 ? (
              <p className="empty">暂无历史生效快照。</p>
            ) : (
              <div className="snapshot-history-grid">
                <ul className="snapshot-list" aria-label="生效快照版本列表">
                  {snapshots.map((s) => (
                    <li key={s.snapshot_id}>
                      <button
                        type="button"
                        className={
                          "snapshot-item-btn" +
                          (selectedSnapshot?.snapshot_id === s.snapshot_id
                            ? " selected"
                            : "")
                        }
                        onClick={() => void inspectSnapshot(s.snapshot_id)}
                      >
                        <strong>{s.display_label}</strong>
                        <span>{s.change_basis}</span>
                        <small>
                          修订 #{s.revision_no} · {s.created_at.replace("T", " ").slice(0, 19)}
                        </small>
                      </button>
                    </li>
                  ))}
                </ul>
                {selectedSnapshot && (
                  <div className="snapshot-detail-pane">
                    <h4>{selectedSnapshot.display_label}</h4>
                    <p className="snapshot-basis">
                      <strong>变更依据：</strong>
                      {selectedSnapshot.change_basis}
                    </p>
                    <p className="snapshot-sha">
                      <strong>防篡改摘要：</strong>
                      <code>{selectedSnapshot.snapshot_sha256.slice(0, 24)}…</code>
                    </p>
                    {(() => {
                      try {
                        const snapData = JSON.parse(selectedSnapshot.snapshot_json)
                        const ents = snapData.entities || []
                        const lics = snapData.licenses || []
                        const accs = snapData.accounts || []
                        return (
                          <div className="snapshot-counts">
                            <span>主体 {ents.length} 项</span>
                            <span>牌照 {lics.length} 项</span>
                            <span>通道 {accs.length} 项</span>
                          </div>
                        )
                      } catch {
                        return null
                      }
                    })()}
                  </div>
                )}
              </div>
            )}
          </div>
        </Modal>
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
        <div className="search-date">
          <span>适用基准日</span>
          <DatePicker
            variant="compact"
            ariaLabel="适用日期"
            placeholder="选择日期"
            value={date}
            onChange={day}
          />
        </div>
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
      {error && (
        <p role="alert" className="gov-alert">
          {error}
        </p>
      )}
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
              <Button variant="outline" size="sm" onClick={() => select(null)}>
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
                生效日：{open.effective_from || "待核实"} · 来源核验：
                {open.original_verified_date || "待核实"}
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
