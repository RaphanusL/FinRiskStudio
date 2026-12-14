import { useEffect, useMemo, useRef, useState } from "react"
import { AlertTriangle, Building2, CalendarClock, ChevronDown, Plus } from "lucide-react"
import { Button } from "./components/ui/button"
import { api, computeProfileReminders, errText, words, type Workspace } from "./studio-api"
import type { Records } from "./Governance"

export function OrganizationMenu({
  wid, spaces, records, selectWorkspace, setAsDefaultWorkspace, openArchive, fail,
}: {
  wid: string
  spaces: Workspace[]
  records: Records
  selectWorkspace: (wid: string) => Promise<void>
  setAsDefaultWorkspace: () => Promise<void>
  openArchive: () => void
  fail: (message: string) => void
}) {
  const currentSpace = spaces.find((s) => s.id === wid)
  const isCurrentDefault = Number(currentSpace?.is_default) === 1
  const orgPopoverRef = useRef<HTMLDivElement>(null)
  const [orgPopoverOpen, setOrgPopoverOpen] = useState(false),
    [orgSwitcherOpen, setOrgSwitcherOpen] = useState(false),
    [newOrgName, setNewOrgName] = useState(""),
    [creatingOrg, setCreatingOrg] = useState(false)
  const orgReminders = useMemo(() => computeProfileReminders(records), [records])
  const hasOrgAlert =
    orgReminders.sharedDependencyWarnings.length > 0 ||
    orgReminders.expiryReminders.length > 0
  const activeEntities = (records.entities || []).filter(
    (e) => Number(e.is_active ?? 1) === 1,
  )
  const activeAccounts = (records.accounts || []).filter(
    (a) => Number(a.is_active ?? 1) === 1,
  )
  useEffect(() => {
    if (!orgPopoverOpen) return
    const onPointerDown = (e: MouseEvent) => {
      if (
        orgPopoverRef.current &&
        !orgPopoverRef.current.contains(e.target as Node)
      ) {
        setOrgPopoverOpen(false)
        setOrgSwitcherOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOrgPopoverOpen(false)
        setOrgSwitcherOpen(false)
      }
    }
    window.addEventListener("mousedown", onPointerDown)
    window.addEventListener("keydown", onKeyDown)
    return () => {
      window.removeEventListener("mousedown", onPointerDown)
      window.removeEventListener("keydown", onKeyDown)
    }
  }, [orgPopoverOpen])
  async function createNewWorkspace(e?: React.FormEvent) {
    e?.preventDefault()
    const cleaned = newOrgName.trim()
    if (!cleaned || creatingOrg) return
    setCreatingOrg(true)
    fail("")
    try {
      const created = await api<Workspace>("workspaces", "POST", {
        name: cleaned,
        template: "blank",
      })
      setNewOrgName("")
      setOrgSwitcherOpen(false)
      setOrgPopoverOpen(false)
      await selectWorkspace(created.id)
    } catch (err) {
      fail(errText(err))
    } finally {
      setCreatingOrg(false)
    }
  }
  return (
    <div className="org-capsule-wrap" ref={orgPopoverRef}>
      <button
        type="button"
        className={
          "org-capsule" +
          (currentSpace && !isCurrentDefault ? " non-default" : "")
        }
        aria-expanded={orgPopoverOpen}
        aria-label="机构档案标识与摘要"
        onClick={() => setOrgPopoverOpen((v) => !v)}
      >
        <Building2 size={13} aria-hidden="true" />
        <span className="org-capsule-label">
          {currentSpace
            ? isCurrentDefault
              ? currentSpace.name
              : `${currentSpace.name} · 非默认`
            : "新建机构档案"}
        </span>
        {hasOrgAlert && (
          <i
            className="org-alert-dot"
            title="存在共用底层依赖或证照续期/协议年审提醒"
            aria-hidden="true"
          />
        )}
        <ChevronDown size={12} className="org-capsule-caret" />
      </button>
      {orgPopoverOpen && (
        <div
          className="org-popover"
          role="region"
          aria-label="当前机构档案摘要"
        >
          {currentSpace ? (
            <>
              <div className="org-pop-head">
                <div>
                  <strong>{currentSpace.name}</strong>
                  <span className="org-pop-snap">
                    {currentSpace.active_snapshot_label || "尚未完成初始配置"}
                  </span>
                </div>
                {isCurrentDefault && (
                  <span className="org-pop-default-tag">默认</span>
                )}
              </div>
              <div className="org-pop-summary">
                <div>
                  <small>已启用主体</small>
                  <p>
                    {activeEntities.length > 0
                      ? activeEntities.map((e) => e.name).join("、")
                      : "尚未登记主体"}
                  </p>
                </div>
                <div>
                  <small>已启用通道</small>
                  <p>
                    {activeAccounts.length > 0
                      ? activeAccounts
                          .map(
                            (a) =>
                              `${a.name}（${words[a.channel_status] || "主用通道"}）`,
                          )
                          .join("；")
                      : "尚未登记通道"}
                  </p>
                </div>
              </div>
              {hasOrgAlert && (
                <div className="org-pop-alerts">
                  {orgReminders.sharedDependencyWarnings.map((w, i) => (
                    <div key={"pw-" + i} className="org-pop-alert warn">
                      <AlertTriangle size={12} />
                      <span>
                        <strong>共用底层清算行或合作机构：</strong>
                        {w.dependency_name}
                      </span>
                    </div>
                  ))}
                  {orgReminders.expiryReminders.map((r, i) => (
                    <div key={"pr-" + i} className="org-pop-alert info">
                      <CalendarClock size={12} />
                      <span>
                        <strong>证照续期与协议年审提醒：</strong>
                        {r.message}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              <div className="org-pop-footer">
                {!isCurrentDefault && (
                  <button
                    type="button"
                    className="org-pop-link"
                    onClick={() => void setAsDefaultWorkspace()}
                  >
                    设为默认档案
                  </button>
                )}
                <button
                  type="button"
                  className="org-pop-link"
                  onClick={() => {
                    setOrgPopoverOpen(false)
                    openArchive()
                  }}
                >
                  前往机构档案
                </button>
                <button
                  type="button"
                  className="org-pop-link primary"
                  onClick={() => setOrgSwitcherOpen((v) => !v)}
                >
                  切换或新建机构档案
                </button>
              </div>
            </>
          ) : (
            <div className="org-pop-empty">
              <p>当前尚未建立机构档案，请输入机构简称进入初始配置。</p>
            </div>
          )}

          {(orgSwitcherOpen || !currentSpace) && (
            <div className="org-switcher-box">
              {spaces.length > 0 && (
                <div className="org-switcher-list">
                  {spaces.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      className={
                        "org-switcher-item" +
                        (s.id === wid ? " active" : "")
                      }
                      onClick={() => {
                        setOrgSwitcherOpen(false)
                        setOrgPopoverOpen(false)
                        if (s.id !== wid) void selectWorkspace(s.id)
                      }}
                    >
                      <span>{s.name}</span>
                      <small>
                        {Number(s.is_default) === 1
                          ? "默认"
                          : Number(s.onboarding_completed) === 0
                            ? "待配置"
                            : "非默认"}
                      </small>
                    </button>
                  ))}
                </div>
              )}
              <form
                className="org-create-inline"
                onSubmit={(e) => void createNewWorkspace(e)}
              >
                <input
                  type="text"
                  aria-label="新机构简称"
                  placeholder="输入新机构简称（如 机构乙）"
                  value={newOrgName}
                  onChange={(e) => setNewOrgName(e.target.value)}
                />
                <Button
                  type="submit"
                  size="sm"
                  disabled={creatingOrg || !newOrgName.trim()}
                >
                  <Plus size={13} />
                  新建
                </Button>
              </form>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
