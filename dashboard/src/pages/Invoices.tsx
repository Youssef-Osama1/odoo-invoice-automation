import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Mail, Upload } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { PageHeader, QueryState } from '@/components/PageParts'
import { StatusBadge, statusLabels } from '@/components/StatusBadge'
import { UploadButton } from '@/components/UploadButton'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/field'
import { PAGE_SIZE, api } from '@/lib/api'
import { formatDate, formatDay, formatMoney } from '@/lib/utils'
import type { InvoiceStatus } from '@/types'

const descriptions: Partial<Record<InvoiceStatus, string>> = {
  needs_review: 'Invoices the checks could not pass. Fix the fields or reject them.',
  pending_approval: 'Invoices that passed the checks and wait for a decision.',
  failed: 'Invoices that failed after every retry.',
}

export function Invoices() {
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? ''
  const page = Number(params.get('page') ?? '0')
  const [uploadError, setUploadError] = useState<string | null>(null)

  const invoices = useQuery({
    queryKey: ['invoices', status, page],
    queryFn: () => api.invoices(status, page * PAGE_SIZE),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  })

  function update(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    if (key !== 'page') next.delete('page')
    setParams(next)
  }

  const total = invoices.data?.total ?? 0
  const lastPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1)
  const title = status ? statusLabels[status as InvoiceStatus] : 'All invoices'

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        title={title}
        description={
          descriptions[status as InvoiceStatus] ??
          'Every supplier invoice received by email or upload.'
        }
        actions={<UploadButton onError={setUploadError} />}
      />
      {uploadError && (
        <p role="alert" className="mt-5 rounded-md bg-alarm-soft px-4 py-3 text-sm text-alarm">
          {uploadError}
        </p>
      )}

      <div className="mt-6 flex flex-wrap gap-3">
        <Select
          className="w-56"
          aria-label="Filter by status"
          value={status}
          onChange={(event) => update('status', event.target.value)}
        >
          <option value="">All statuses</option>
          {(Object.keys(statusLabels) as InvoiceStatus[]).map((key) => (
            <option key={key} value={key}>
              {statusLabels[key]}
            </option>
          ))}
        </Select>
      </div>

      <QueryState query={invoices} empty={total === 0} emptyText="No invoices here.">
        <div className="mt-6 overflow-x-auto rounded-lg border border-line bg-surface">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th className="px-4 py-3 font-medium">Vendor</th>
                <th className="px-4 py-3 font-medium">Invoice</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 text-right font-medium">Total</th>
                <th className="px-4 py-3 text-right font-medium">Received</th>
              </tr>
            </thead>
            <tbody>
              {invoices.data?.items.map((invoice) => {
                const SourceIcon = invoice.source === 'email' ? Mail : Upload
                return (
                  <tr
                    key={invoice.id}
                    className="relative border-b border-line last:border-0 hover:bg-paper"
                  >
                    <td className="px-4 py-3">
                      <Link
                        to={`/invoices/${invoice.id}`}
                        className="font-medium after:absolute after:inset-0 hover:underline"
                      >
                        {invoice.vendor?.name ?? invoice.vendor_name ?? 'Unknown vendor'}
                      </Link>
                      {!invoice.vendor && invoice.vendor_name && (
                        <span className="block text-xs text-muted">Not matched to a vendor</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span className="block">
                        {invoice.invoice_number ?? invoice.original_filename}
                      </span>
                      <span className="block text-xs text-muted">
                        {formatDay(invoice.invoice_date)}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={invoice.status} />
                      {invoice.exception_count > 0 && (
                        <span className="mt-1 block text-xs text-muted">
                          {invoice.exception_count}{' '}
                          {invoice.exception_count === 1 ? 'issue' : 'issues'}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums">
                      {formatMoney(invoice.total, invoice.currency)}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap text-muted tabular-nums">
                      <SourceIcon
                        className="mr-1.5 inline size-3.5 align-[-2px]"
                        aria-label={invoice.source === 'email' ? 'By email' : 'Uploaded'}
                      />
                      {formatDate(invoice.created_at)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <div className="mt-4 flex items-center justify-between text-sm text-muted">
          <span>
            {total} {total === 1 ? 'invoice' : 'invoices'}
          </span>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page === 0}
              onClick={() => update('page', String(page - 1))}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= lastPage}
              onClick={() => update('page', String(page + 1))}
            >
              Next
            </Button>
          </div>
        </div>
      </QueryState>
    </div>
  )
}
