import { AlertTriangle, CheckCircle2 } from 'lucide-react'

import { blockingExceptions, exceptionLabels } from '@/lib/labels'
import { cn, formatDay, formatMoney, formatNumber } from '@/lib/utils'
import type { InvoiceDetail } from '@/types'

export function Issues({ invoice }: { invoice: InvoiceDetail }) {
  if (invoice.exceptions.length === 0) {
    if (!invoice.validated_at) return null
    return (
      <section className="flex items-center gap-2 rounded-lg border border-go/30 bg-go-soft px-5 py-4 text-sm text-go">
        <CheckCircle2 className="size-4 shrink-0" aria-hidden />
        All checks passed: vendor, totals, duplicates and purchase order.
      </section>
    )
  }
  const accepted = invoice.approval?.decision === 'approved'
  const count = invoice.exceptions.length
  return (
    <section
      className={cn(
        'rounded-lg border bg-surface p-5',
        accepted ? 'border-line' : 'border-alarm/30',
      )}
    >
      <h2
        className={cn('flex items-center gap-2 font-semibold', accepted ? 'text-ink' : 'text-alarm')}
      >
        <AlertTriangle className="size-4" aria-hidden />
        {accepted
          ? `${count} ${count === 1 ? 'issue' : 'issues'} accepted at approval`
          : `${count} ${count === 1 ? 'issue' : 'issues'} found`}
      </h2>
      <ul className="mt-3 space-y-3">
        {invoice.exceptions.map((exception, index) => {
          const blocking = blockingExceptions.includes(exception.type)
          return (
            <li key={index} className="text-sm">
              <p className="font-semibold">
                {exceptionLabels[exception.type]}
                {exception.line_position !== null && (
                  <span className="font-normal text-muted"> on line {exception.line_position}</span>
                )}
                {blocking && !accepted && (
                  <span className="ml-2 rounded-full bg-alarm-soft px-2 py-0.5 text-xs text-alarm">
                    Fix before approving
                  </span>
                )}
              </p>
              <p className="text-muted">{exception.details}</p>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Field({ label, value, wide }: { label: string; value: string | null; wide?: boolean }) {
  return (
    <div className={cn(wide && 'sm:col-span-2')}>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className={cn('mt-0.5 text-sm break-words', !value && 'text-muted')}>
        {value || 'Not found'}
      </dd>
    </div>
  )
}

export function Fields({ invoice }: { invoice: InvoiceDetail }) {
  const currency = invoice.currency
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2">
      <Field label="Vendor name on the invoice" value={invoice.vendor_name} />
      <Field label="Vendor tax ID" value={invoice.vendor_tax_id} />
      <Field label="Invoice number" value={invoice.invoice_number} />
      <Field label="PO number" value={invoice.po_number} />
      <Field label="Invoice date" value={formatDay(invoice.invoice_date)} />
      <Field label="Due date" value={formatDay(invoice.due_date)} />
      <Field label="Subtotal" value={formatMoney(invoice.subtotal, currency)} />
      <Field label="Tax" value={formatMoney(invoice.tax_amount, currency)} />
      <Field label="Total" value={formatMoney(invoice.total, currency)} />
      <Field label="Currency" value={invoice.currency} />
      <Field label="IBAN" value={invoice.iban} wide />
    </dl>
  )
}

export function Lines({ invoice }: { invoice: InvoiceDetail }) {
  if (invoice.lines.length === 0) {
    return <p className="text-sm text-muted">No lines were found on this invoice.</p>
  }
  const flagged = new Set(invoice.exceptions.map((exception) => exception.line_position))
  return (
    <div className="-mx-5 overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-y border-line text-muted">
          <tr>
            <th className="py-2 pr-2 pl-5 font-medium">#</th>
            <th className="px-2 py-2 font-medium">Description</th>
            <th className="px-2 py-2 text-right font-medium">Qty</th>
            <th className="px-2 py-2 text-right font-medium">Price</th>
            <th className="py-2 pr-5 pl-2 text-right font-medium">Total</th>
          </tr>
        </thead>
        <tbody>
          {invoice.lines.map((line) => (
            <tr
              key={line.position}
              className={cn(
                'border-b border-line align-top last:border-0',
                flagged.has(line.position) && 'bg-alarm-soft/50',
              )}
            >
              <td className="py-2.5 pr-2 pl-5 text-muted tabular-nums">{line.position}</td>
              <td className="px-2 py-2.5">
                <span className="block">{line.description ?? 'No description'}</span>
                {line.po_line ? (
                  <span className="block text-xs text-muted">
                    PO line: ordered {formatNumber(line.po_line.quantity)}, received{' '}
                    {formatNumber(line.po_line.qty_received)}, billed{' '}
                    {formatNumber(line.po_line.qty_invoiced)}, at{' '}
                    {formatMoney(line.po_line.price_unit)}
                  </span>
                ) : (
                  invoice.purchase_order && (
                    <span className="block text-xs text-alarm">Not on the purchase order</span>
                  )
                )}
              </td>
              <td className="px-2 py-2.5 text-right tabular-nums">{formatNumber(line.quantity)}</td>
              <td className="px-2 py-2.5 text-right tabular-nums">{formatMoney(line.unit_price)}</td>
              <td className="py-2.5 pr-5 pl-2 text-right tabular-nums">
                {formatMoney(line.line_total)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
