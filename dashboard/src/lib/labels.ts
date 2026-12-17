import type { AuditEvent, ExceptionType, InvoiceStatus } from '@/types'

export const exceptionLabels: Record<ExceptionType, string> = {
  unknown_vendor: 'Unknown vendor',
  total_mismatch: 'Totals do not add up',
  duplicate: 'Possible duplicate',
  missing_po: 'No matching purchase order',
  price_variance: 'Price differs from the PO',
  quantity_variance: 'Quantity differs from what was received',
  missing_fields: 'Missing fields',
  extraction_failed: 'Could not read the PDF',
}

export const blockingExceptions: ExceptionType[] = [
  'unknown_vendor',
  'missing_fields',
  'extraction_failed',
  'missing_po',
]

export const auditLabels: Record<AuditEvent, string> = {
  received: 'Received',
  extracted: 'Read by AI',
  extraction_failed: 'Could not be read',
  validated: 'Checked',
  failed: 'Failed',
  corrected: 'Corrected',
  gl_account_set: 'Expense account set',
  approved: 'Approved',
  rejected: 'Rejected',
  posted: 'Posted to Odoo',
  post_retried: 'Posting retried',
}

export const fieldLabels: Record<string, string> = {
  vendor_name: 'Vendor name',
  vendor_tax_id: 'Vendor tax ID',
  invoice_number: 'Invoice number',
  invoice_date: 'Invoice date',
  due_date: 'Due date',
  po_number: 'PO number',
  currency: 'Currency',
  subtotal: 'Subtotal',
  tax_amount: 'Tax',
  total: 'Total',
  iban: 'IBAN',
  lines: 'Lines',
}

export const workingStatuses: InvoiceStatus[] = [
  'received',
  'extracting',
  'validating',
  'approved',
  'posting',
]

export const reviewableStatuses: InvoiceStatus[] = ['needs_review', 'pending_approval']
