import type { UseQueryResult } from '@tanstack/react-query'
import type { ReactNode } from 'react'

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: string
  actions?: ReactNode
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-muted">{description}</p>}
      </div>
      {actions}
    </header>
  )
}

export function QueryState({
  query,
  empty,
  emptyText,
  children,
}: {
  query: UseQueryResult
  empty: boolean
  emptyText: string
  children: ReactNode
}) {
  if (query.isPending) {
    return <p className="mt-10 text-muted">Loading</p>
  }
  if (query.isError) {
    return (
      <p role="alert" className="mt-10 text-alarm">
        Could not load this page: {query.error.message}. Check that the API is running.
      </p>
    )
  }
  if (empty) {
    return <p className="mt-10 text-muted">{emptyText}</p>
  }
  return <>{children}</>
}
