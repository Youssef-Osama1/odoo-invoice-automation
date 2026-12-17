import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, FileText, LogOut, Stamp, Store } from 'lucide-react'
import { Link, Outlet, useLocation } from 'react-router'

import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/utils'

export function Layout() {
  const { user, signOut } = useAuth()
  const location = useLocation()
  const currentStatus = new URLSearchParams(location.search).get('status') ?? ''
  const stats = useQuery({ queryKey: ['stats'], queryFn: api.stats, refetchInterval: 15_000 })
  const review = stats.data?.needs_review ?? 0
  const approval = stats.data?.pending_approval ?? 0
  const failed = stats.data?.failed ?? 0

  const links = [
    {
      to: '/invoices',
      path: '/invoices',
      status: '',
      label: 'All invoices',
      icon: FileText,
      count: 0,
      tone: '',
    },
    {
      to: '/invoices?status=needs_review',
      path: '/invoices',
      status: 'needs_review',
      label: 'Needs review',
      icon: AlertTriangle,
      count: review,
      tone: 'alarm',
    },
    {
      to: '/invoices?status=pending_approval',
      path: '/invoices',
      status: 'pending_approval',
      label: 'To approve',
      icon: Stamp,
      count: approval,
      tone: 'amber',
    },
    {
      to: '/vendors',
      path: '/vendors',
      status: '',
      label: 'Vendors',
      icon: Store,
      count: 0,
      tone: '',
    },
  ]

  return (
    <div className="min-h-dvh md:grid md:grid-cols-[15rem_1fr]">
      <aside className="flex flex-col border-b border-line bg-ink px-4 py-5 text-paper md:sticky md:top-0 md:h-dvh md:border-b-0">
        <div className="px-2">
          <p className="wordmark text-2xl">GenZ's</p>
          <p className="text-sm text-paper/60">Supplier invoices</p>
        </div>
        <nav
          className="-mx-1 mt-6 flex gap-1 overflow-x-auto px-1 [scrollbar-width:none] md:mx-0 md:mt-8 md:flex-col md:px-0"
          aria-label="Main"
        >
          {links.map(({ to, path, status, label, icon: Icon, count, tone }) => {
            const onList = location.pathname === path
            const active = onList
              ? currentStatus === status
              : location.pathname.startsWith(path) && status === ''
            return (
              <Link
                key={to}
                to={to}
                aria-current={active ? 'page' : undefined}
                className={cn(
                  'flex shrink-0 items-center gap-3 rounded-md px-3 py-2 text-sm font-medium whitespace-nowrap text-paper/75 transition-colors hover:bg-white/8 hover:text-paper',
                  active && 'bg-white/12 text-paper',
                )}
              >
                <Icon className="size-4" aria-hidden />
                <span className="flex-1">{label}</span>
                {count > 0 && (
                  <span
                    className={cn(
                      'rounded-full px-2 text-xs font-bold text-ink',
                      tone === 'alarm' ? 'bg-[#f29b94]' : 'bg-[#f2c66d]',
                    )}
                    aria-label={`${count} waiting`}
                  >
                    {count}
                  </span>
                )}
              </Link>
            )
          })}
        </nav>
        <div className="mt-auto hidden border-t border-white/10 pt-4 md:block">
          <p className="truncate px-2 text-sm text-paper">{user?.name}</p>
          <p className="truncate px-2 text-xs text-paper/60 capitalize">{user?.role}</p>
          <Button
            variant="ghost"
            size="sm"
            className="mt-2 w-full justify-start text-paper/75 hover:bg-white/8 hover:text-paper"
            onClick={signOut}
          >
            <LogOut aria-hidden />
            Sign out
          </Button>
        </div>
      </aside>
      <main className="min-w-0 px-5 py-8 md:px-10">
        {failed > 0 && (
          <p className="mb-6 rounded-md border border-alarm/30 bg-alarm-soft px-4 py-3 text-sm text-alarm">
            {failed} {failed === 1 ? 'invoice' : 'invoices'} failed after every retry.{' '}
            <Link to="/invoices?status=failed" className="font-semibold underline">
              See which
            </Link>
          </p>
        )}
        <Outlet />
      </main>
    </div>
  )
}
