import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, PenLine } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'

import { AuditTrail } from '@/components/AuditTrail'
import { CorrectionForm } from '@/components/CorrectionForm'
import { Fields, Issues, Lines } from '@/components/InvoiceParts'
import { PdfViewer } from '@/components/PdfViewer'
import { QueryState } from '@/components/PageParts'
import { Decision, GlAccountPicker, PostAgain } from '@/components/ReviewActions'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'
import { reviewableStatuses, workingStatuses } from '@/lib/labels'
import { formatDate, formatMoney } from '@/lib/utils'
import type { InvoiceDetail as Invoice } from '@/types'

function StatusNote({ invoice }: { invoice: Invoice }) {
  const approval = invoice.approval
  if (invoice.status === 'posted') {
    return (
      <p className="rounded-md bg-go-soft px-4 py-3 text-sm text-go">
        Posted to Odoo as <strong>{invoice.odoo_bill_name}</strong> on{' '}
        {formatDate(invoice.posted_at)}.
      </p>
    )
  }
  if (invoice.status === 'failed') {
    return (
      <p className="rounded-md bg-alarm-soft px-4 py-3 text-sm text-alarm">
        {invoice.error ?? 'This invoice failed.'}
      </p>
    )
  }
  if (invoice.status === 'rejected' && approval) {
    return (
      <p className="rounded-md bg-concrete px-4 py-3 text-sm">
        Rejected by {approval.user.name} on {formatDate(approval.created_at)}: {approval.note}
      </p>
    )
  }
  if ((invoice.status === 'approved' || invoice.status === 'posting') && approval) {
    return (
      <p className="rounded-md bg-[#e9ebfb] px-4 py-3 text-sm text-cobalt">
        Approved by {approval.user.name} on {formatDate(approval.created_at)}. Posting to Odoo
        {invoice.post_attempts > 0 && `, attempt ${invoice.post_attempts}`}.
        {invoice.error && <span className="block text-alarm">Last error: {invoice.error}</span>}
      </p>
    )
  }
  if (['received', 'extracting', 'validating'].includes(invoice.status)) {
    return (
      <p className="rounded-md bg-concrete px-4 py-3 text-sm">
        The AI is reading and checking this invoice. This page updates by itself.
        {invoice.error && <span className="block text-alarm">Last error: {invoice.error}</span>}
      </p>
    )
  }
  return null
}

export function InvoiceDetail() {
  const id = Number(useParams().id)
  const invoice = useQuery({
    queryKey: ['invoice', id],
    queryFn: () => api.invoice(id),
    refetchInterval: (query) =>
      query.state.data && workingStatuses.includes(query.state.data.status) ? 3_000 : false,
  })
  const data = invoice.data
  const [editing, setEditing] = useState(false)
  const canEdit = data !== undefined && reviewableStatuses.includes(data.status)

  return (
    <div className="mx-auto max-w-[96rem]">
      <Link to="/invoices" className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        All invoices
      </Link>
      <QueryState query={invoice} empty={false} emptyText="">
        {data && (
          <>
            <header className="mt-4 flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
              <div className="min-w-0">
                <h1 className="text-2xl font-bold tracking-tight">
                  {data.vendor?.name ?? data.vendor_name ?? 'Unknown vendor'}
                  {data.invoice_number && (
                    <span className="font-normal text-muted"> {data.invoice_number}</span>
                  )}
                </h1>
                <div className="mt-2 flex flex-wrap items-center gap-3 text-sm text-muted">
                  <StatusBadge status={data.status} />
                  <span>
                    {data.source === 'email'
                      ? `Email from ${data.sender_email ?? 'unknown sender'}`
                      : 'Uploaded'}
                    , {formatDate(data.created_at)}
                  </span>
                  {data.purchase_order && <span>PO {data.purchase_order.name}</span>}
                </div>
              </div>
              <p className="text-2xl font-bold tabular-nums">
                {formatMoney(data.total, data.currency)}
              </p>
            </header>

            <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
              <PdfViewer invoiceId={data.id} filename={data.original_filename} />
              <div className="min-w-0 space-y-6">
                <StatusNote invoice={data} />
                <Issues invoice={data} />
                <PostAgain invoice={data} />
                <section className="rounded-lg border border-line bg-surface p-5">
                  <div className="flex items-center justify-between gap-3">
                    <h2 className="font-semibold">
                      {editing ? 'Correct the fields' : 'What the AI read'}
                    </h2>
                    {canEdit && !editing && (
                      <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
                        <PenLine aria-hidden />
                        Correct
                      </Button>
                    )}
                  </div>
                  {editing && canEdit ? (
                    <div className="mt-4">
                      <CorrectionForm invoice={data} onClose={() => setEditing(false)} />
                    </div>
                  ) : (
                    <>
                      <div className="mt-4">
                        <Fields invoice={data} />
                      </div>
                      <h3 className="mt-6 mb-3 text-sm font-semibold text-muted">Lines</h3>
                      <Lines invoice={data} />
                    </>
                  )}
                </section>
                <GlAccountPicker invoice={data} />
                {!editing && <Decision key={data.status} invoice={data} />}
                <AuditTrail invoiceId={data.id} version={data.status} />
              </div>
            </div>
          </>
        )}
      </QueryState>
    </div>
  )
}
