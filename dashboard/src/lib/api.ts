import { getToken, sessionExpired } from '@/lib/auth'
import type {
  AuditEntry,
  GlAccount,
  InvoiceCorrection,
  InvoiceDetail,
  InvoicePage,
  InvoiceStats,
  InvoiceSummary,
  SyncCounts,
  Vendor,
} from '@/types'

const baseUrl = (import.meta.env.VITE_API_URL as string | undefined) ?? ''

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function errorText(body: unknown, fallback: string) {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { loc?: unknown[]; msg?: string }
    const field = first.loc?.slice(1).join(' ')
    return field ? `${field}: ${first.msg}` : (first.msg ?? fallback)
  }
  return fallback
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const token = getToken()
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {}
  if (init.body && !(init.body instanceof FormData)) headers['Content-Type'] = 'application/json'
  const response = await fetch(`${baseUrl}/api${path}`, {
    ...init,
    headers: { ...headers, ...(init.headers as Record<string, string> | undefined) },
  })
  if (!response.ok) {
    if (response.status === 401) sessionExpired()
    const body = await response.json().catch(() => null)
    throw new ApiError(response.status, errorText(body, response.statusText))
  }
  return response
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await send(path, init)
  return response.json() as Promise<T>
}

export const PAGE_SIZE = 25

export const api = {
  stats: () => request<InvoiceStats>('/invoices/stats'),
  invoices: (status: string, offset: number) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
    if (status) params.set('status', status)
    return request<InvoicePage>(`/invoices?${params}`)
  },
  upload: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<InvoiceSummary>('/invoices/upload', { method: 'POST', body: form })
  },
  invoice: (id: number) => request<InvoiceDetail>(`/invoices/${id}`),
  invoiceFile: async (id: number) => (await send(`/invoices/${id}/file`)).blob(),
  audit: (id: number) => request<AuditEntry[]>(`/invoices/${id}/audit`),
  correct: (id: number, correction: InvoiceCorrection) =>
    request<InvoiceDetail>(`/invoices/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(correction),
    }),
  setGlAccount: (id: number, glAccountId: number | null) =>
    request<InvoiceDetail>(`/invoices/${id}/gl-account`, {
      method: 'PUT',
      body: JSON.stringify({ gl_account_id: glAccountId }),
    }),
  approve: (id: number, note: string | null) =>
    request<InvoiceDetail>(`/invoices/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    }),
  reject: (id: number, reason: string) =>
    request<InvoiceDetail>(`/invoices/${id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  postAgain: (id: number) => request<InvoiceDetail>(`/invoices/${id}/post`, { method: 'POST' }),
  glAccounts: () => request<GlAccount[]>('/odoo/gl-accounts'),
  vendors: () => request<Vendor[]>('/vendors'),
  sync: () => request<SyncCounts>('/odoo/sync', { method: 'POST' }),
}
