import * as Radix from '@radix-ui/react-dropdown-menu'
import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { cx } from './cx'

export function Menu({ trigger, children, align = 'end', side, focusAfter }: {
  trigger: ReactNode
  children: ReactNode
  align?: 'start' | 'end'
  side?: 'top' | 'bottom'
  focusAfter?: () => boolean // puts the focus somewhere else than on the button, and says whether it did
}) {
  return (
    // Not modal: the modal kind adds a <style> to the page, which the security policy refuses
    <Radix.Root modal={false}>
      <Radix.Trigger asChild>{trigger}</Radix.Trigger>
      <Radix.Portal>
        <Radix.Content
          align={align}
          side={side}
          sideOffset={6}
          collisionPadding={8}
          onCloseAutoFocus={(e) => focusAfter?.() && e.preventDefault()}
          className="animate-pop z-50 min-w-52 rounded-panel border border-line bg-surface-3 p-1 shadow-float"
        >
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  )
}

const item =
  'flex h-9 max-md:h-11 w-full cursor-pointer items-center gap-2.5 rounded-control px-2.5 text-left outline-none ' +
  'data-highlighted:bg-text/8 data-disabled:opacity-50'

export function MenuItem({ icon: Icon, danger, children, ...rest }: Radix.DropdownMenuItemProps & { icon?: LucideIcon; danger?: boolean }) {
  return (
    <Radix.Item {...rest} className={cx(item, danger && 'text-danger')}>
      {rest.asChild ? (
        children
      ) : (
        <>
          {Icon && <Icon size={16} className={danger ? '' : 'text-text-3'} aria-hidden />}
          {children}
        </>
      )}
    </Radix.Item>
  )
}

export const MenuLabel = ({ children }: { children: ReactNode }) => (
  <Radix.Label className="px-2.5 pt-2 pb-1 text-xs text-text-3">{children}</Radix.Label>
)
export const MenuLine = () => <Radix.Separator className="my-1 h-px bg-line-strong/40" />
