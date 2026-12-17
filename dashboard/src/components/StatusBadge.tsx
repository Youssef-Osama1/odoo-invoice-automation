import { cn } from '@/lib/utils'
import type { InvoiceStatus } from '@/types'

const statusStyles: Record<InvoiceStatus, { label: string; className: string }> = {
  received: { label: 'Received', className: 'bg-concrete text-ink' },
  extracting: { label: 'Reading', className: 'bg-concrete text-ink' },
  validating: { label: 'Checking', className: 'bg-concrete text-ink' },
  needs_review: { label: 'Needs review', className: 'bg-alarm-soft text-alarm' },
  pending_approval: { label: 'Waiting for approval', className: 'bg-amber-soft text-amber' },
  approved: { label: 'Approved', className: 'bg-[#e9ebfb] text-cobalt' },
  rejected: { label: 'Rejected', className: 'bg-concrete text-muted' },
  posting: { label: 'Posting to Odoo', className: 'bg-[#e9ebfb] text-cobalt' },
  posted: { label: 'Posted', className: 'bg-go-soft text-go' },
  failed: { label: 'Failed', className: 'bg-alarm text-white' },
}

export const statusLabels = Object.fromEntries(
  Object.entries(statusStyles).map(([key, value]) => [key, value.label]),
) as Record<InvoiceStatus, string>

export function StatusBadge({ status }: { status: InvoiceStatus }) {
  const style = statusStyles[status]
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap',
        style.className,
      )}
    >
      {style.label}
    </span>
  )
}
