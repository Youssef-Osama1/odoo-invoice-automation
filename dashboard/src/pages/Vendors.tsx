import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'

import { PageHeader, QueryState } from '@/components/PageParts'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/utils'

export function Vendors() {
  const { isManager } = useAuth()
  const queryClient = useQueryClient()
  const vendors = useQuery({ queryKey: ['vendors'], queryFn: api.vendors })
  const sync = useMutation({
    mutationFn: api.sync,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['vendors'] })
      queryClient.invalidateQueries({ queryKey: ['gl-accounts'] })
    },
  })
  const items = vendors.data ?? []

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        title="Vendors"
        description="Copied from Odoo, which stays the source of truth. Edit vendors in Odoo, then sync."
        actions={
          isManager && (
            <Button onClick={() => sync.mutate()} disabled={sync.isPending}>
              <RefreshCw className={cn(sync.isPending && 'animate-spin')} aria-hidden />
              {sync.isPending ? 'Syncing' : 'Sync from Odoo'}
            </Button>
          )
        }
      />
      {sync.isSuccess && (
        <p role="status" className="mt-5 rounded-md bg-go-soft px-4 py-3 text-sm text-go">
          Synced {sync.data.vendors} vendors, {sync.data.purchase_orders} purchase orders and{' '}
          {sync.data.gl_accounts} expense accounts.
        </p>
      )}
      {sync.isError && (
        <p role="alert" className="mt-5 rounded-md bg-alarm-soft px-4 py-3 text-sm text-alarm">
          Sync failed: {sync.error.message}
        </p>
      )}
      <QueryState
        query={vendors}
        empty={items.length === 0}
        emptyText="No vendors yet. A manager can sync them from Odoo."
      >
        <div className="mt-6 overflow-x-auto rounded-lg border border-line bg-surface">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th className="px-4 py-3 font-medium">Vendor</th>
                <th className="px-4 py-3 font-medium">Tax ID</th>
                <th className="px-4 py-3 font-medium">IBAN</th>
                <th className="px-4 py-3 font-medium">Matching</th>
                <th className="px-4 py-3 text-right font-medium">Purchase orders</th>
              </tr>
            </thead>
            <tbody>
              {items.map((vendor) => (
                <tr key={vendor.id} className="border-b border-line last:border-0">
                  <td className="px-4 py-3 font-medium">{vendor.name}</td>
                  <td className="px-4 py-3 tabular-nums">{vendor.tax_id ?? 'None'}</td>
                  <td className="px-4 py-3 font-mono text-xs">{vendor.iban ?? 'None'}</td>
                  <td className="px-4 py-3">
                    {vendor.match_policy === 'three_way' ? (
                      <span className="text-ink">PO and receipt</span>
                    ) : (
                      <span className="text-muted">Service, no PO</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">
                    {vendor.purchase_order_count}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </QueryState>
    </div>
  )
}
