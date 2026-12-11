import { useEffect, useMemo, useRef, useState } from "react"
import { Popover } from "radix-ui"
import {
  Calendar,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  X,
} from "lucide-react"

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"] as const
const MONTHS = [
  "1月",
  "2月",
  "3月",
  "4月",
  "5月",
  "6月",
  "7月",
  "8月",
  "9月",
  "10月",
  "11月",
  "12月",
] as const

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/

function pad2(n: number): string {
  return String(n).padStart(2, "0")
}

function toIsoDate(year: number, monthIndex: number, day: number): string {
  return `${year}-${pad2(monthIndex + 1)}-${pad2(day)}`
}

function parseIsoDate(raw: string): { year: number; month: number; day: number } | null {
  const m = ISO_DATE_RE.exec(raw.trim())
  if (!m) return null
  const year = Number(m[1])
  const month = Number(m[2]) - 1
  const day = Number(m[3])
  if (month < 0 || month > 11 || day < 1 || day > 31) return null
  const probe = new Date(year, month, day)
  if (
    probe.getFullYear() !== year ||
    probe.getMonth() !== month ||
    probe.getDate() !== day
  ) {
    return null
  }
  return { year, month, day }
}

function todayIsoDate(): string {
  const now = new Date()
  return toIsoDate(now.getFullYear(), now.getMonth(), now.getDate())
}

function shiftDays(iso: string, delta: number): string {
  const parsed = parseIsoDate(iso)
  if (!parsed) return todayIsoDate()
  const d = new Date(parsed.year, parsed.month, parsed.day + delta)
  return toIsoDate(d.getFullYear(), d.getMonth(), d.getDate())
}

function shiftMonths(year: number, month: number, delta: number): { year: number; month: number } {
  const d = new Date(year, month + delta, 1)
  return { year: d.getFullYear(), month: d.getMonth() }
}

type DayCell = {
  iso: string
  day: number
  outside: boolean
}

function buildMonthGrid(year: number, month: number): DayCell[] {
  const firstDay = new Date(year, month, 1)
  // Monday = 0, ..., Sunday = 6
  const lead = (firstDay.getDay() + 6) % 7
  const start = new Date(year, month, 1 - lead)
  const cells: DayCell[] = []
  for (let i = 0; i < 42; i++) {
    const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i)
    cells.push({
      iso: toIsoDate(d.getFullYear(), d.getMonth(), d.getDate()),
      day: d.getDate(),
      outside: d.getMonth() !== month,
    })
  }
  return cells
}

export function DatePicker({
  value,
  onChange,
  ariaLabel,
  placeholder = "选择日期",
  compactLabel,
  variant = "default",
  disabled = false,
  required = false,
  className = "",
}: {
  value: string
  onChange: (next: string) => void
  ariaLabel: string
  placeholder?: string
  compactLabel?: string
  variant?: "default" | "compact"
  disabled?: boolean
  required?: boolean
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const gridRef = useRef<HTMLDivElement>(null)
  const [portalContainer, setPortalContainer] = useState<HTMLElement | undefined>(
    undefined,
  )

  const today = todayIsoDate()
  const parsedValue = parseIsoDate(value)
  const initialDate = parsedValue ?? parseIsoDate(today)!

  const [viewYear, setViewYear] = useState(initialDate.year)
  const [viewMonth, setViewMonth] = useState(initialDate.month)
  const [draftInput, setDraftInput] = useState(value)
  const [focusedIso, setFocusedIso] = useState(
    parsedValue ? value : today,
  )

  useEffect(() => {
    setDraftInput(value)
  }, [value])

  const cells = useMemo(
    () => buildMonthGrid(viewYear, viewMonth),
    [viewYear, viewMonth],
  )

  const yearOptions = useMemo(() => {
    const nowYear = new Date().getFullYear()
    const minYear = Math.min(1990, viewYear, nowYear - 30)
    const maxYear = Math.max(nowYear + 10, viewYear)
    const list: number[] = []
    for (let y = minYear; y <= maxYear; y++) list.push(y)
    return list
  }, [viewYear])

  function handleOpenChange(nextOpen: boolean) {
    if (disabled && nextOpen) return
    if (nextOpen) {
      const dialog = triggerRef.current?.closest(
        '[data-slot="dialog-content"]',
      ) as HTMLElement | null
      setPortalContainer(dialog ?? undefined)
      const anchor = parseIsoDate(value) ?? parseIsoDate(todayIsoDate())!
      setViewYear(anchor.year)
      setViewMonth(anchor.month)
      setDraftInput(value)
      setFocusedIso(parseIsoDate(value) ? value : todayIsoDate())
    }
    setOpen(nextOpen)
  }

  function selectDate(iso: string) {
    onChange(iso)
    setDraftInput(iso)
    setOpen(false)
  }

  function moveFocusTo(targetIso: string) {
    const p = parseIsoDate(targetIso)
    if (!p) return
    setViewYear(p.year)
    setViewMonth(p.month)
    setFocusedIso(targetIso)
    requestAnimationFrame(() => {
      const btn = gridRef.current?.querySelector<HTMLButtonElement>(
        `button[data-iso="${targetIso}"]`,
      )
      btn?.focus()
    })
  }

  function handleCellKeyDown(e: React.KeyboardEvent<HTMLButtonElement>, iso: string) {
    let next: string | null = null
    if (e.key === "ArrowLeft") next = shiftDays(iso, -1)
    else if (e.key === "ArrowRight") next = shiftDays(iso, 1)
    else if (e.key === "ArrowUp") next = shiftDays(iso, -7)
    else if (e.key === "ArrowDown") next = shiftDays(iso, 7)
    else if (e.key === "Home") {
      const p = parseIsoDate(iso)
      if (p) {
        const d = new Date(p.year, p.month, p.day)
        const offset = (d.getDay() + 6) % 7
        next = shiftDays(iso, -offset)
      }
    } else if (e.key === "End") {
      const p = parseIsoDate(iso)
      if (p) {
        const d = new Date(p.year, p.month, p.day)
        const offset = 6 - ((d.getDay() + 6) % 7)
        next = shiftDays(iso, offset)
      }
    } else if (e.key === "PageUp") {
      const p = parseIsoDate(iso)
      if (p) {
        const shifted = shiftMonths(p.year, p.month, e.shiftKey ? -12 : -1)
        const maxDay = new Date(shifted.year, shifted.month + 1, 0).getDate()
        next = toIsoDate(shifted.year, shifted.month, Math.min(p.day, maxDay))
      }
    } else if (e.key === "PageDown") {
      const p = parseIsoDate(iso)
      if (p) {
        const shifted = shiftMonths(p.year, p.month, e.shiftKey ? 12 : 1)
        const maxDay = new Date(shifted.year, shifted.month + 1, 0).getDate()
        next = toIsoDate(shifted.year, shifted.month, Math.min(p.day, maxDay))
      }
    }
    if (next) {
      e.preventDefault()
      moveFocusTo(next)
    }
  }

  function handleDraftChange(raw: string) {
    setDraftInput(raw)
    const parsed = parseIsoDate(raw)
    if (parsed) {
      setViewYear(parsed.year)
      setViewMonth(parsed.month)
      setFocusedIso(toIsoDate(parsed.year, parsed.month, parsed.day))
    }
  }

  function commitDraft() {
    const trimmed = draftInput.trim()
    if (!trimmed) {
      if (!required) {
        onChange("")
        setOpen(false)
      }
      return
    }
    const parsed = parseIsoDate(trimmed)
    if (parsed) {
      selectDate(toIsoDate(parsed.year, parsed.month, parsed.day))
    }
  }

  const canClear = !required && !disabled && Boolean(value)
  const displayText =
    variant === "compact"
      ? value
        ? compactLabel
          ? `${compactLabel} · ${value}`
          : value
        : compactLabel || placeholder
      : value || placeholder

  return (
    <div
      className={
        "studio-date-field" +
        (variant === "compact" ? " is-compact" : "") +
        (className ? " " + className : "")
      }
    >
      <Popover.Root open={open} onOpenChange={handleOpenChange}>
        <Popover.Trigger asChild>
          <button
            ref={triggerRef}
            type="button"
            disabled={disabled}
            aria-label={ariaLabel}
            aria-expanded={open}
            data-has-value={value ? "true" : "false"}
            className={
              variant === "compact"
                ? "studio-date-pill" + (value ? " has-value" : "")
                : "studio-date-trigger" + (value ? " has-value" : "")
            }
          >
            <Calendar size={variant === "compact" ? 13 : 14} aria-hidden="true" />
            <span className="studio-date-text">{displayText}</span>
          </button>
        </Popover.Trigger>
        {canClear && (
          <button
            type="button"
            className="studio-date-clear"
            aria-label={`清除${ariaLabel}`}
            title={`清除${ariaLabel}`}
            onClick={(e) => {
              e.preventDefault()
              e.stopPropagation()
              onChange("")
              setOpen(false)
            }}
          >
            <X size={12} aria-hidden="true" />
          </button>
        )}
        <Popover.Portal container={portalContainer}>
          <Popover.Content
            side="bottom"
            align="start"
            sideOffset={6}
            collisionPadding={12}
            className="studio-date-popover"
            onOpenAutoFocus={(e) => {
              e.preventDefault()
              const target = gridRef.current?.querySelector<HTMLButtonElement>(
                `button[data-iso="${focusedIso}"]`,
              )
              target?.focus()
            }}
          >
            <div className="sdp-head">
              <div className="sdp-nav-group">
                <button
                  type="button"
                  className="sdp-nav-btn"
                  aria-label="上一年"
                  title="上一年"
                  onClick={() => setViewYear((y) => y - 1)}
                >
                  <ChevronsLeft size={14} />
                </button>
                <button
                  type="button"
                  className="sdp-nav-btn"
                  aria-label="上一月"
                  title="上一月"
                  onClick={() => {
                    const next = shiftMonths(viewYear, viewMonth, -1)
                    setViewYear(next.year)
                    setViewMonth(next.month)
                  }}
                >
                  <ChevronLeft size={14} />
                </button>
              </div>
              <div className="sdp-selectors">
                <select
                  aria-label="选择年份"
                  className="sdp-select"
                  value={viewYear}
                  onChange={(e) => setViewYear(Number(e.target.value))}
                >
                  {yearOptions.map((y) => (
                    <option key={y} value={y}>
                      {y}年
                    </option>
                  ))}
                </select>
                <select
                  aria-label="选择月份"
                  className="sdp-select"
                  value={viewMonth}
                  onChange={(e) => setViewMonth(Number(e.target.value))}
                >
                  {MONTHS.map((label, idx) => (
                    <option key={label} value={idx}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="sdp-nav-group">
                <button
                  type="button"
                  className="sdp-nav-btn"
                  aria-label="下一月"
                  title="下一月"
                  onClick={() => {
                    const next = shiftMonths(viewYear, viewMonth, 1)
                    setViewYear(next.year)
                    setViewMonth(next.month)
                  }}
                >
                  <ChevronRight size={14} />
                </button>
                <button
                  type="button"
                  className="sdp-nav-btn"
                  aria-label="下一年"
                  title="下一年"
                  onClick={() => setViewYear((y) => y + 1)}
                >
                  <ChevronsRight size={14} />
                </button>
              </div>
            </div>

            <div className="sdp-weekdays" aria-hidden="true">
              {WEEKDAYS.map((w) => (
                <span key={w}>{w}</span>
              ))}
            </div>

            <div
              ref={gridRef}
              className="sdp-grid"
              role="grid"
              aria-label={`${viewYear}年${viewMonth + 1}月日历`}
            >
              {cells.map((cell) => {
                const isSelected = value === cell.iso
                const isToday = today === cell.iso
                const isTabStop = focusedIso === cell.iso
                const p = parseIsoDate(cell.iso)
                const label = p
                  ? `${p.year}年${p.month + 1}月${p.day}日`
                  : cell.iso
                return (
                  <button
                    key={cell.iso}
                    type="button"
                    data-iso={cell.iso}
                    tabIndex={isTabStop ? 0 : -1}
                    aria-label={label}
                    aria-pressed={isSelected}
                    className={
                      "sdp-day" +
                      (cell.outside ? " is-outside" : "") +
                      (isToday ? " is-today" : "") +
                      (isSelected ? " is-selected" : "")
                    }
                    onClick={() => selectDate(cell.iso)}
                    onKeyDown={(e) => handleCellKeyDown(e, cell.iso)}
                  >
                    {cell.day}
                  </button>
                )
              })}
            </div>

            <div className="sdp-foot">
              <input
                type="text"
                inputMode="numeric"
                className="sdp-manual-input"
                aria-label="手动输入日期 YYYY-MM-DD"
                placeholder="YYYY-MM-DD"
                value={draftInput}
                onChange={(e) => handleDraftChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault()
                    commitDraft()
                  }
                }}
              />
              <div className="sdp-foot-actions">
                <button
                  type="button"
                  className="sdp-foot-btn"
                  onClick={() => selectDate(todayIsoDate())}
                >
                  今天
                </button>
                {!required && (
                  <button
                    type="button"
                    className="sdp-foot-btn is-muted"
                    disabled={!value}
                    onClick={() => {
                      onChange("")
                      setDraftInput("")
                      setOpen(false)
                    }}
                  >
                    清除
                  </button>
                )}
              </div>
            </div>
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </div>
  )
}
