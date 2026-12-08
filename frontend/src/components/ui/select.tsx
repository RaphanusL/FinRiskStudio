import { Select } from "radix-ui"
import { Check, ChevronDown } from "lucide-react"

export type SelectOption = {
  value: string
  label: string
  badge?: string
}

const EMPTY_SENTINEL = "__empty__"

export function CustomSelect({
  value,
  onValueChange,
  options,
  ariaLabel,
  placeholder = "请选择",
  className = "",
  disabled = false,
}: {
  value: string
  onValueChange: (next: string) => void
  options: SelectOption[]
  ariaLabel: string
  placeholder?: string
  className?: string
  disabled?: boolean
}) {
  const internalValue = value === "" ? EMPTY_SENTINEL : value
  const selected = options.find((o) => o.value === value)
  return (
    <Select.Root
      value={internalValue}
      disabled={disabled}
      onValueChange={(next) =>
        onValueChange(next === EMPTY_SENTINEL ? "" : next)
      }
    >
      <Select.Trigger
        aria-label={ariaLabel}
        data-value={value}
        className={"studio-select-trigger " + className}
      >
        <span className="studio-select-value">
          <Select.Value placeholder={placeholder}>
            {selected ? selected.label : placeholder}
          </Select.Value>
          {selected?.badge && (
            <span className="studio-select-badge">{selected.badge}</span>
          )}
        </span>
        <Select.Icon className="studio-select-icon">
          <ChevronDown size={14} />
        </Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Content
          position="popper"
          sideOffset={4}
          align="start"
          className="studio-select-content"
        >
          <Select.Viewport className="studio-select-viewport">
            {options.map((opt) => (
              <Select.Item
                key={opt.value || EMPTY_SENTINEL}
                value={opt.value === "" ? EMPTY_SENTINEL : opt.value}
                className="studio-select-item"
              >
                <Select.ItemText>{opt.label}</Select.ItemText>
                {opt.badge && (
                  <span className="studio-select-badge">{opt.badge}</span>
                )}
                <Select.ItemIndicator className="studio-select-check">
                  <Check size={13} />
                </Select.ItemIndicator>
              </Select.Item>
            ))}
          </Select.Viewport>
        </Select.Content>
      </Select.Portal>
    </Select.Root>
  )
}
