import { Collapsible as Primitive } from "radix-ui"
import type { ComponentProps } from "react"

export const Collapsible = Primitive.Root
export const CollapsibleTrigger = Primitive.Trigger

export function CollapsibleContent(props: ComponentProps<typeof Primitive.Content>) {
  return <Primitive.Content data-slot="collapsible-content" {...props} />
}
