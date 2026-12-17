import { useQuery } from '@tanstack/react-query'

import { api } from '@/lib/api'
import { auditLabels, exceptionLabels, fieldLabels } from '@/lib/labels'
import { formatDate } from '@/lib/utils'
import type { AuditEntry, ExceptionType } from '@/types'

function show(value: unknown) {
  if (value === null || value === undefined || value === '') return 'empty'
  if (Array.isArray(value)) return `${value.length} lines`
  return String(value)
}

function details(entry: AuditEntry): string[] {
  const data = entry.data
  switch (entry.event) {
    case 'received':
      return [`${data.source === 'email' ? 'By email' : 'Uploaded'}: ${show(data.filename)}`]
    case 'extracted':
      return [`${show(data.lines)} lines found`]
    case 'extraction_failed':
      return [show(data.reason)]
    case 'validated': {
      const found = (data.exceptions as { type: ExceptionType }[] | undefined) ?? []
      return found.length === 0
        ? ['All checks passed']
        : found.map((item) => exceptionLabels[item.type] ?? item.type)
    }
    case 'failed':
      return [show(data.error)]
    case 'corrected':
      return ((data.changes as { field: string; old: unknown; new: unknown }[]) ?? []).map(
        (change) =>
          change.field === 'lines'
            ? `Lines edited, ${show(change.new)} now`
            : `${fieldLabels[change.field] ?? change.field}: ${show(change.old)} → ${show(change.new)}`,
      )
    case 'gl_account_set':
      return [`${show(data.old)} → ${show(data.new)}`]
    case 'approved':
      return data.note ? [`Note: ${show(data.note)}`] : []
    case 'rejected':
      return [`Reason: ${show(data.reason)}`]
    case 'posted':
      return [`Bill ${show(data.bill_name)}`]
    case 'post_retried':
      return data.previous_error ? [`Last error: ${show(data.previous_error)}`] : []
  }
}

export function AuditTrail({ invoiceId, version }: { invoiceId: number; version: string }) {
  const audit = useQuery({
    queryKey: ['audit', invoiceId, version],
    queryFn: () => api.audit(invoiceId),
  })

  return (
    <section className="rounded-lg border border-line bg-surface p-5">
      <h2 className="font-semibold">History</h2>
      {audit.isError && (
        <p role="alert" className="mt-3 text-sm text-alarm">
          Could not load the history: {audit.error.message}
        </p>
      )}
      {audit.data?.length === 0 && (
        <p className="mt-3 text-sm text-muted">No events recorded for this invoice.</p>
      )}
      <ol className="mt-3 space-y-3 border-l border-line pl-4">
        {audit.data?.map((entry) => (
          <li key={entry.id} className="relative text-sm">
            <span className="absolute top-1.5 -left-[1.3rem] size-2 rounded-full bg-muted" />
            <p>
              <span className="font-semibold">{auditLabels[entry.event] ?? entry.event}</span>
              <span className="text-muted">
                {' '}
                by {entry.user?.name ?? 'the system'}, {formatDate(entry.created_at)}
              </span>
            </p>
            {details(entry).map((line, index) => (
              <p key={index} className="text-muted break-words">
                {line}
              </p>
            ))}
          </li>
        ))}
      </ol>
    </section>
  )
}
