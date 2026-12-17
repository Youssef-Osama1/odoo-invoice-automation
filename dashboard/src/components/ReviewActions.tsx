import { useQuery } from '@tanstack/react-query'
import { Check, RotateCcw, X } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Select, Textarea } from '@/components/ui/field'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { blockingExceptions, exceptionLabels, reviewableStatuses } from '@/lib/labels'
import { useInvoiceAction } from '@/lib/useInvoiceAction'
import type { InvoiceDetail } from '@/types'

export function GlAccountPicker({ invoice }: { invoice: InvoiceDetail }) {
  const editable = reviewableStatuses.includes(invoice.status)
  const accounts = useQuery({
    queryKey: ['gl-accounts'],
    queryFn: api.glAccounts,
    enabled: editable,
    staleTime: 5 * 60_000,
  })
  const save = useInvoiceAction(invoice.id, (id: number | null) => api.setGlAccount(invoice.id, id))
  const current = invoice.gl_account
  const unmatched = invoice.lines.filter((line) => !line.po_line).length

  return (
    <section className="rounded-lg border border-line bg-surface p-5">
      <h2 className="font-semibold">Expense account</h2>
      <p className="mt-1 text-sm text-muted">
        {unmatched > 0
          ? `Used in Odoo for the ${unmatched} ${unmatched === 1 ? 'line' : 'lines'} not on a purchase order. Without one, Odoo uses the journal's default account.`
          : 'Every line comes from a purchase order, so Odoo takes the account from the product.'}
      </p>
      {editable ? (
        <Select
          className="mt-3"
          aria-label="Expense account"
          value={current?.id ?? ''}
          disabled={save.isPending || accounts.isPending}
          onChange={(event) =>
            save.mutate(event.target.value ? Number(event.target.value) : null)
          }
        >
          <option value="">Journal default</option>
          {accounts.data?.map((account) => (
            <option key={account.id} value={account.id}>
              {account.code} {account.name}
            </option>
          ))}
        </Select>
      ) : (
        <p className="mt-3 text-sm">
          {current ? `${current.code} ${current.name}` : 'Journal default'}
        </p>
      )}
      {(save.isError || accounts.isError) && (
        <p role="alert" className="mt-2 text-sm text-alarm">
          {(save.error ?? accounts.error)?.message}
        </p>
      )}
    </section>
  )
}

export function Decision({ invoice }: { invoice: InvoiceDetail }) {
  const { isManager } = useAuth()
  const [note, setNote] = useState('')
  const [rejecting, setRejecting] = useState(false)
  const approve = useInvoiceAction(invoice.id, (text: string | null) =>
    api.approve(invoice.id, text),
  )
  const reject = useInvoiceAction(invoice.id, (reason: string) => api.reject(invoice.id, reason))

  if (!reviewableStatuses.includes(invoice.status)) return null

  const blocking = invoice.exceptions.filter((item) => blockingExceptions.includes(item.type))
  const others = invoice.exceptions.filter((item) => !blockingExceptions.includes(item.type))
  const busy = approve.isPending || reject.isPending
  const error = approve.error ?? reject.error
  const text = note.trim()

  return (
    <section className="rounded-lg border border-line bg-surface p-5">
      <h2 className="font-semibold">Decision</h2>
      {blocking.length > 0 ? (
        <p className="mt-1 text-sm text-alarm">
          Fix {blocking.map((item) => exceptionLabels[item.type].toLowerCase()).join(', ')} before
          approving, or reject the invoice.
        </p>
      ) : others.length > 0 ? (
        <p className="mt-1 text-sm text-muted">
          Only a manager can approve with open issues, and must write a note saying why.
          {!isManager && ' You can still reject it or correct the fields.'}
        </p>
      ) : (
        <p className="mt-1 text-sm text-muted">
          Approving posts this invoice to Odoo as a vendor bill.
        </p>
      )}
      <label className="mt-4 block space-y-1.5 text-sm">
        <span className="text-muted">
          {rejecting ? 'Reason for rejecting (required)' : 'Note (optional when there are no issues)'}
        </span>
        <Textarea
          className="min-h-20"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          disabled={busy}
          maxLength={2000}
        />
      </label>
      {error && (
        <p role="alert" className="mt-3 text-sm text-alarm">
          {error.message}
        </p>
      )}
      <div className="mt-4 flex flex-wrap justify-end gap-3">
        {rejecting ? (
          <>
            <Button variant="outline" onClick={() => setRejecting(false)} disabled={busy}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => reject.mutate(text)} disabled={busy || !text}>
              <X aria-hidden />
              {reject.isPending ? 'Rejecting' : 'Confirm reject'}
            </Button>
          </>
        ) : (
          <>
            <Button variant="danger" onClick={() => setRejecting(true)} disabled={busy}>
              <X aria-hidden />
              Reject
            </Button>
            <Button
              size="lg"
              onClick={() => approve.mutate(text || null)}
              disabled={busy || blocking.length > 0}
            >
              <Check aria-hidden />
              {approve.isPending ? 'Approving' : 'Approve and post to Odoo'}
            </Button>
          </>
        )}
      </div>
    </section>
  )
}

export function PostAgain({ invoice }: { invoice: InvoiceDetail }) {
  const { isManager } = useAuth()
  const retry = useInvoiceAction(invoice.id, () => api.postAgain(invoice.id))
  if (invoice.status !== 'failed' || invoice.approval?.decision !== 'approved') return null

  return (
    <section className="rounded-lg border border-line bg-surface p-5">
      <h2 className="font-semibold">Posting failed</h2>
      <p className="mt-1 text-sm text-muted">
        {isManager
          ? 'Fix the cause in Odoo first, for example the receipt or the PO, then post again.'
          : 'A manager can post this invoice again once the cause is fixed in Odoo.'}
      </p>
      {retry.isError && (
        <p role="alert" className="mt-3 text-sm text-alarm">
          {retry.error.message}
        </p>
      )}
      {isManager && (
        <div className="mt-4 flex justify-end">
          <Button onClick={() => retry.mutate(undefined)} disabled={retry.isPending}>
            <RotateCcw aria-hidden />
            {retry.isPending ? 'Queueing' : 'Post again'}
          </Button>
        </div>
      )}
    </section>
  )
}
