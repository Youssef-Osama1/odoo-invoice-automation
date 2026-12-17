export type InvoiceStatus =
  | 'received'
  | 'extracting'
  | 'validating'
  | 'needs_review'
  | 'pending_approval'
  | 'approved'
  | 'rejected'
  | 'posting'
  | 'posted'
  | 'failed'

export type InvoiceSource = 'email' | 'upload'
export type UserRole = 'clerk' | 'manager'
export type MatchPolicy = 'three_way' | 'none'

export type ExceptionType =
  | 'unknown_vendor'
  | 'total_mismatch'
  | 'duplicate'
  | 'missing_po'
  | 'price_variance'
  | 'quantity_variance'
  | 'missing_fields'
  | 'extraction_failed'

export type AuditEvent =
  | 'received'
  | 'extracted'
  | 'extraction_failed'
  | 'validated'
  | 'failed'
  | 'corrected'
  | 'gl_account_set'
  | 'approved'
  | 'rejected'
  | 'posted'
  | 'post_retried'

export interface User {
  id: number
  email: string
  name: string
  role: UserRole
}

export interface Ref {
  id: number
  name: string
}

export interface InvoiceSummary {
  id: number
  status: InvoiceStatus
  source: InvoiceSource
  original_filename: string
  vendor: Ref | null
  vendor_name: string | null
  invoice_number: string | null
  invoice_date: string | null
  total: string | null
  currency: string | null
  exception_count: number
  created_at: string
}

export interface InvoicePage {
  items: InvoiceSummary[]
  total: number
}

export interface PoLine {
  id: number
  description: string
  quantity: string
  qty_received: string
  qty_invoiced: string
  price_unit: string
}

export interface InvoiceLine {
  position: number
  description: string | null
  quantity: string | null
  unit_price: string | null
  line_total: string | null
  po_line: PoLine | null
}

export interface InvoiceException {
  type: ExceptionType
  details: string
  line_position: number | null
}

export interface GlAccount {
  id: number
  code: string
  name: string
  account_type?: string
}

export interface Approval {
  decision: 'approved' | 'rejected'
  user: Ref
  note: string | null
  created_at: string
}

export interface InvoiceDetail {
  id: number
  status: InvoiceStatus
  source: InvoiceSource
  original_filename: string
  sender_email: string | null
  attempts: number
  error: string | null
  vendor: Ref | null
  purchase_order: { id: number; name: string; vendor_ref: string | null } | null
  vendor_name: string | null
  vendor_tax_id: string | null
  invoice_number: string | null
  invoice_date: string | null
  due_date: string | null
  po_number: string | null
  currency: string | null
  subtotal: string | null
  tax_amount: string | null
  total: string | null
  iban: string | null
  lines: InvoiceLine[]
  exceptions: InvoiceException[]
  approval: Approval | null
  gl_account: GlAccount | null
  post_attempts: number
  odoo_bill_id: number | null
  odoo_bill_name: string | null
  created_at: string
  extracted_at: string | null
  validated_at: string | null
  posted_at: string | null
}

export interface AuditEntry {
  id: number
  event: AuditEvent
  user: Ref | null
  data: Record<string, unknown>
  created_at: string
}

export interface Vendor {
  id: number
  odoo_id: number
  name: string
  tax_id: string | null
  iban: string | null
  match_policy: MatchPolicy
  purchase_order_count: number
  updated_at: string
}

export type InvoiceStats = Record<InvoiceStatus, number>

export interface SyncCounts {
  vendors: number
  purchase_orders: number
  gl_accounts: number
}

export interface LineInput {
  description: string | null
  quantity: string | null
  unit_price: string | null
  line_total: string | null
}

export interface InvoiceCorrection {
  vendor_name?: string | null
  vendor_tax_id?: string | null
  invoice_number?: string | null
  invoice_date?: string | null
  due_date?: string | null
  po_number?: string | null
  currency?: string | null
  subtotal?: string | null
  tax_amount?: string | null
  total?: string | null
  iban?: string | null
  lines?: LineInput[]
}
