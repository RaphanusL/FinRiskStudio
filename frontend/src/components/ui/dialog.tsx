import { useRef, type ReactNode } from "react"
import { Dialog } from "radix-ui"
import { X } from "lucide-react"

export function Modal({ title, children, close }: {
  title: string
  children: ReactNode
  close: () => void
}) {
  const opener = useRef<HTMLElement | null>(null)
  return (
    <Dialog.Root defaultOpen onOpenChange={(open) => { if (!open) close() }}>
      <Dialog.Portal>
        <Dialog.Overlay data-slot="dialog-overlay" />
        <Dialog.Content
          data-slot="dialog-content"
          aria-describedby={undefined}
          onOpenAutoFocus={() => {
            opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            opener.current?.focus({ preventScroll: true })
          }}
        >
          <div className="modal-title">
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close className="icon-btn" aria-label="关闭弹窗"><X size={18} /></Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
