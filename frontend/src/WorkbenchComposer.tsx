import { useState, type RefObject } from "react"
import { ChevronDown, ChevronUp, ArrowUp, Maximize2, Minimize2 } from "lucide-react"
import { Button } from "./components/ui/button"
import { DatePicker } from "./components/ui/date-picker"
import { type SessionMode, type SandboxOverlay, type Status } from "./studio-api"

const PRESET_JURISDICTIONS = ["SG", "EU", "US", "CN", "GB", "AE"] as const
const REVIEW_ELEMENT_CHIPS: {
  id: string
  label: string
  detect: RegExp
  snippet: string
}[] = [
  {
    id: "trade_mode",
    label: "贸易监管方式",
    detect: /0110|1039|9610|9710|9810|一般贸易|市场采购|转口|跨境电商|离岸/,
    snippet: "【贸易方式：0110 一般贸易 / 1039 市场采购】",
  },
  {
    id: "fund_settlement",
    label: "资金链与结汇落点",
    detect: /代收|电汇|同名|结汇|外汇账户|外汇户|隔离专户|VA|原币|划付/,
    snippet:
      "【资金链与结汇端：买方电汇 → 我方持牌收款户 → 境内出口商同名商业银行外汇户自行结汇】",
  },
  {
    id: "goods_route",
    label: "物理货流与品类",
    detect: /直发|海运|空运|转运|过境|提单|报关单|家电|机械|电子|贵金属|百货/,
    snippet: "【物理货流与品类：境内港口直发买方目的港（非经港卸货转运），普货品类且单证齐全】",
  },
  {
    id: "decision_action",
    label: "本次拟决定动作",
    detect: /核验|准入|立项|放款|承做|止付|退汇|宣传|解付|开通/,
    snippet: "【拟定动作：核验我方承做边界、单笔核对要点及在途资金风险】",
  },
]

export function WorkbenchComposer({
  composerRef, question, input, date, day, sessionMode, overlay, updateSandboxConfig,
  status, disclose, confirmDisclosure, busy, stop, send, saving,
}: {
  composerRef: RefObject<HTMLTextAreaElement | null>
  question: string
  input: (value: string) => void
  date: string
  day: (value: string) => void
  sessionMode: SessionMode
  overlay: SandboxOverlay
  updateSandboxConfig: (mode: SessionMode, next: SandboxOverlay) => Promise<void>
  status: Status | null
  disclose: string | null
  confirmDisclosure: (checked: boolean) => Promise<void>
  busy: boolean
  saving: boolean
  stop: () => void
  send: () => Promise<void>
}) {
  const [jurDraft, setJurDraft] = useState("")
  const [composerHeight, setComposerHeight] = useState<number | null>(null)
  const [composerExpanded, setComposerExpanded] = useState(false)
  const [showComposerGuide, setShowComposerGuide] = useState(true)

  function startComposerResize(e: React.PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    e.preventDefault()
    const startY = e.clientY
    const startH =
      composerRef.current?.getBoundingClientRect().height ??
      composerHeight ??
      96
    const maxH = Math.max(240, Math.round(window.innerHeight * 0.56))
    const onMove = (ev: PointerEvent) => {
      const next = Math.min(maxH, Math.max(76, Math.round(startH + (startY - ev.clientY))))
      setComposerExpanded(false)
      setComposerHeight(next)
    }
    const onUp = () => {
      window.removeEventListener("pointermove", onMove)
      window.removeEventListener("pointerup", onUp)
      window.removeEventListener("pointercancel", onUp)
    }
    window.addEventListener("pointermove", onMove)
    window.addEventListener("pointerup", onUp)
    window.addEventListener("pointercancel", onUp)
  }

  function resetComposerSize() {
    setComposerHeight(null)
    setComposerExpanded(false)
  }

  function adjustComposerHeight(delta: number) {
    const cur =
      composerHeight ??
      composerRef.current?.getBoundingClientRect().height ??
      96
    const maxH = Math.max(240, Math.round(window.innerHeight * 0.56))
    setComposerExpanded(false)
    setComposerHeight(Math.min(maxH, Math.max(76, Math.round(cur + delta))))
  }

  function toggleOverlayFlag(
    key:
      | "allow_partner_psp"
      | "allow_bank_va_trust"
      | "allow_trade_contract_restructure"
      | "allow_hypothetical_licenses",
  ) {
    const next: SandboxOverlay = {
      ...overlay,
      [key]: !overlay[key],
    }
    void updateSandboxConfig(sessionMode, next)
  }
  function toggleJurisdiction(code: string) {
    const upper = code.trim().toUpperCase()
    if (!upper) return
    const exists = overlay.hypothetical_jurisdictions.includes(upper)
    const nextJurs = exists
      ? overlay.hypothetical_jurisdictions.filter((j) => j !== upper)
      : [...overlay.hypothetical_jurisdictions, upper].slice(0, 12)
    void updateSandboxConfig(sessionMode, {
      ...overlay,
      hypothetical_jurisdictions: nextJurs,
    })
  }
  return (
    <form
      className={
        "composer studio-composer" +
        (composerExpanded ? " is-expanded" : "") +
        (composerHeight !== null && !composerExpanded ? " is-resized" : "")
      }
      onSubmit={(e) => {
        e.preventDefault()
        void send()
      }}
    >
      <div
        className="composer-resizer"
        role="separator"
        aria-orientation="horizontal"
        aria-label="拖动调整输入框高度"
        title="上下拖动调整输入框高度，双击恢复自适应"
        tabIndex={0}
        onPointerDown={startComposerResize}
        onDoubleClick={resetComposerSize}
        onKeyDown={(e) => {
          if (e.key === "ArrowUp") {
            e.preventDefault()
            adjustComposerHeight(24)
          } else if (e.key === "ArrowDown") {
            e.preventDefault()
            adjustComposerHeight(-24)
          } else if (e.key === "Home" || e.key === "Escape") {
            e.preventDefault()
            resetComposerSize()
          }
        }}
      >
        <span className="composer-resizer-grip" aria-hidden="true" />
      </div>
      {sessionMode === "design_sandbox" && (
        <div className="sandbox-bar" aria-label="架构推演边界条件">
          <div className="sandbox-bar-head">
            <span className="sandbox-bar-title">架构推演边界条件</span>
            <button
              type="button"
              className="composer-guide-toggle"
              aria-expanded={showComposerGuide}
              onClick={() => setShowComposerGuide((v) => !v)}
            >
              {showComposerGuide ? (
                <>
                  <ChevronUp size={12} />
                  <span>收起</span>
                </>
              ) : (
                <>
                  <ChevronDown size={12} />
                  <span>展开条件</span>
                </>
              )}
            </button>
          </div>
          {showComposerGuide && (
            <>
          <div className="sandbox-toggles">
            <label className="sandbox-chip">
              <input
                type="checkbox"
                checked={overlay.allow_partner_psp}
                disabled={busy || saving}
                onChange={() => toggleOverlayFlag("allow_partner_psp")}
              />
              <span>引入外部持牌机构分段协作</span>
            </label>
            <label className="sandbox-chip">
              <input
                type="checkbox"
                checked={overlay.allow_bank_va_trust}
                disabled={busy || saving}
                onChange={() =>
                  toggleOverlayFlag("allow_bank_va_trust")
                }
              />
              <span>配置合作银行隔离专户 / VA</span>
            </label>
            <label className="sandbox-chip">
              <input
                type="checkbox"
                checked={overlay.allow_trade_contract_restructure}
                disabled={busy || saving}
                onChange={() =>
                  toggleOverlayFlag(
                    "allow_trade_contract_restructure",
                  )
                }
              />
              <span>调整合同关系与贸易申报结构</span>
            </label>
            <label
              className="sandbox-chip"
              title="默认关闭，即严格在现有持牌范围内设计合作路径；开启后可比选自建持牌方案"
            >
              <input
                type="checkbox"
                checked={overlay.allow_hypothetical_licenses}
                disabled={busy || saving}
                onChange={() =>
                  toggleOverlayFlag("allow_hypothetical_licenses")
                }
              />
              <span>纳入拟新增牌照假设</span>
            </label>
          </div>
          {overlay.allow_hypothetical_licenses && (
            <div className="sandbox-jurs" aria-label="目标假设法域">
              <span className="sandbox-jurs-label">目标法域</span>
              {PRESET_JURISDICTIONS.map((code) => (
                <button
                  key={code}
                  type="button"
                  className={
                    "jur-pill" +
                    (overlay.hypothetical_jurisdictions.includes(code)
                      ? " active"
                      : "")
                  }
                  aria-pressed={overlay.hypothetical_jurisdictions.includes(
                    code,
                  )}
                  disabled={busy || saving}
                  onClick={() => toggleJurisdiction(code)}
                >
                  {code}
                </button>
              ))}
              {overlay.hypothetical_jurisdictions
                .filter(
                  (c) =>
                    !(PRESET_JURISDICTIONS as readonly string[]).includes(
                      c,
                    ),
                )
                .map((code) => (
                  <button
                    key={code}
                    type="button"
                    className="jur-pill active"
                    aria-pressed={true}
                    disabled={busy || saving}
                    onClick={() => toggleJurisdiction(code)}
                  >
                    {code} ×
                  </button>
                ))}
              <input
                type="text"
                className="jur-input"
                aria-label="自定义法域代码"
                placeholder="如 MY/ID"
                value={jurDraft}
                disabled={busy || saving}
                onChange={(e) => setJurDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === ",") {
                    e.preventDefault()
                    const code = jurDraft.replace(",", "").trim()
                    if (code) {
                      toggleJurisdiction(code)
                      setJurDraft("")
                    }
                  }
                }}
                onBlur={() => {
                  const code = jurDraft.trim()
                  if (code) {
                    toggleJurisdiction(code)
                    setJurDraft("")
                  }
                }}
              />
            </div>
          )}
            </>
          )}
        </div>
      )}
      {sessionMode === "review" && (
        <div
          className={
            "composer-elements-bar" +
            (showComposerGuide ? "" : " is-collapsed")
          }
          aria-label="合规预审要素引导"
        >
          <div className="composer-elements-head">
            <span className="composer-elements-label">
              预审要素引导：
            </span>
            {showComposerGuide &&
              REVIEW_ELEMENT_CHIPS.map((chip) => {
                const covered = chip.detect.test(question)
                return (
                  <button
                    key={chip.id}
                    type="button"
                    disabled={busy || saving}
                    className={
                      "element-guide-chip" + (covered ? " covered" : "")
                    }
                    title={
                      covered
                        ? `已识别「${chip.label}」要素`
                        : `点击插入「${chip.label}」结构提示`
                    }
                    onClick={() => {
                      const sep =
                        question.trim() && !question.endsWith("\n")
                          ? "\n"
                          : ""
                      input(question + sep + chip.snippet)
                      composerRef.current?.focus()
                    }}
                  >
                    {covered ? "✓ " : "+ "}
                    {chip.label}
                  </button>
                )
              })}
            <button
              type="button"
              className="composer-guide-toggle"
              aria-expanded={showComposerGuide}
              onClick={() => setShowComposerGuide((v) => !v)}
            >
              {showComposerGuide ? (
                <>
                  <ChevronUp size={12} />
                  <span>收起</span>
                </>
              ) : (
                <>
                  <ChevronDown size={12} />
                  <span>展开要素</span>
                </>
              )}
            </button>
          </div>
        </div>
      )}
      <div className="composer-editor-body">
        <textarea
          ref={composerRef}
          rows={4}
          aria-label="输入问题"
          style={
            composerHeight !== null && !composerExpanded
              ? { height: composerHeight }
              : undefined
          }
          placeholder={
            sessionMode === "design_sandbox"
              ? "描述目标市场、品类、买方付款方式与商户诉求，推演多路径合规架构…（Ctrl+Enter 发送）"
              : "描述资金路径，或补充一条事实（Ctrl+Enter 发送）"
          }
          value={question}
          onChange={(e) => input(e.target.value)}
          onKeyDown={(e) => {
            if (
              !e.nativeEvent.isComposing &&
              (e.ctrlKey || e.metaKey) &&
              e.key === "Enter"
            ) {
              e.preventDefault()
              void send()
            }
          }}
        />
        <div className="composer-bar">
          <div className="composer-meta">
            <DatePicker
              variant="compact"
              compactLabel="业务发生日"
              ariaLabel="业务发生日"
              value={date}
              onChange={day}
            />
            {status?.mode === "external" && (
              <label className="composer-consent">
                <input
                  type="checkbox"
                  checked={disclose !== ""}
                  onChange={(e) =>
                    void confirmDisclosure(e.target.checked)
                  }
                />
                <span>
                  确认输入已脱敏（不含真实客户名、证件号、账号及保密信息）
                </span>
              </label>
            )}
          </div>
          <div className="composer-actions">
            <button
              type="button"
              className="composer-expand-btn"
              aria-label={composerExpanded ? "收起输入框" : "展开输入框"}
              aria-pressed={composerExpanded}
              title={composerExpanded ? "恢复默认高度" : "展开更大编辑区"}
              onClick={() => setComposerExpanded((prev) => !prev)}
            >
              {composerExpanded ? (
                <Minimize2 size={14} />
              ) : (
                <Maximize2 size={14} />
              )}
            </button>
            {busy && (
              <Button type="button" size="sm" variant="outline" onClick={stop}>
                停止
              </Button>
            )}
            <Button
              aria-label="发送问题"
              title={
                status?.mode === "external" && !disclose
                  ? "请先勾选脱敏确认后再发送"
                  : "发送问题（Ctrl+Enter）"
              }
              disabled={
                saving || !question.trim() ||
                (status?.mode === "external" && !disclose)
              }
            >
              <ArrowUp size={16} />
            </Button>
          </div>
        </div>
      </div>
    </form>
  )
}
