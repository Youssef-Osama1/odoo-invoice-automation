import { Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/field'
import { api } from '@/lib/api'
import { fieldLabels } from '@/lib/labels'
import { useInvoiceAction } from '@/lib/useInvoiceAction'
import type { InvoiceCorrection, InvoiceDetail, LineInput } from '@/types'

const headerFields = [
  'vendor_name',
  'vendor_tax_id',
  'invoice_number',
  'po_number',
  'invoice_date',
  'due_date',
  'subtotal',
  'tax_amount',
  'total',
  'currency',
  'iban',
] as const

type HeaderField = (typeof headerFields)[number]

const inputTypes: Partial<Record<HeaderField, string>> = {
  invoice_date: 'date',
  due_date: 'date',
}

const amountFields: HeaderField[] = ['subtotal', 'tax_amount', 'total']

function blank(value: string | null) {
  return value ?? ''
}

function lineInputs(invoice: InvoiceDetail): LineInput[] {
  return invoice.lines.map((line) => ({
    description: line.description,
    quantity: line.quantity,
    unit_price: line.unit_price,
    line_total: line.line_total,
  }))
}

function sameNumber(a: string | null, b: string | null) {
  if (!a || !b) return blank(a) === blank(b)
  return Number(a) === Number(b)
}

function sameLines(a: LineInput[], b: LineInput[]) {
  return (
    a.length === b.length &&
    a.every(
      (line, index) =>
        blank(line.description) === blank(b[index].description) &&
        sameNumber(line.quantity, b[index].quantity) &&
        sameNumber(line.unit_price, b[index].unit_price) &&
        sameNumber(line.line_total, b[index].line_total),
    )
  )
}

export function CorrectionForm({
  invoice,
  onClose,
}: {
  invoice: InvoiceDetail
  onClose: () => void
}) {
  const [values, setValues] = useState<Record<HeaderField, string>>(
    () =>
      Object.fromEntries(headerFields.map((field) => [field, blank(invoice[field])])) as Record<
        HeaderField,
        string
      >,
  )
  const [lines, setLines] = useState<LineInput[]>(() => lineInputs(invoice))
  const save = useInvoiceAction(invoice.id, (correction: InvoiceCorrection) =>
    api.correct(invoice.id, correction),
  onClose)

  function changes(): InvoiceCorrection {
    const correction: InvoiceCorrection = {}
    for (const field of headerFields) {
      const value = values[field].trim()
      const original = invoice[field]
      const same = amountFields.includes(field)
        ? sameNumber(value || null, original)
        : value === blank(original)
      if (!same) correction[field] = value || null
    }
    const cleaned = lines.map((line) => ({
      description: line.description?.trim() || null,
      quantity: line.quantity?.trim() || null,
      unit_price: line.unit_price?.trim() || null,
      line_total: line.line_total?.trim() || null,
    }))
    if (!sameLines(cleaned, lineInputs(invoice))) correction.lines = cleaned
    return correction
  }

  const pending = changes()
  const changed = Object.keys(pending).length > 0

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate(pending)
  }

  function setLine(index: number, key: keyof LineInput, value: string) {
    setLines((current) =>
      current.map((line, position) => (position === index ? { ...line, [key]: value } : line)),
    )
  }

  return (
    <form onSubmit={submit}>
      <div className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
        {headerFields.map((field) => (
          <label
            key={field}
            className={field === 'iban' ? 'space-y-1 sm:col-span-2' : 'space-y-1'}
          >
            <span className="text-xs text-muted">{fieldLabels[field]}</span>
            <Input
              type={inputTypes[field] ?? 'text'}
              inputMode={amountFields.includes(field) ? 'decimal' : undefined}
              value={values[field]}
              onChange={(event) => setValues({ ...values, [field]: event.target.value })}
              disabled={save.isPending}
            />
          </label>
        ))}
      </div>

      <h3 className="mt-6 mb-2 text-sm font-semibold text-muted">Lines</h3>
      <div className="space-y-2">
        <div className="hidden grid-cols-[minmax(0,1fr)_5rem_7rem_7rem_2rem] gap-2 text-xs text-muted sm:grid">
          <span>Description</span>
          <span>Qty</span>
          <span>Price</span>
          <span>Total</span>
        </div>
        {lines.map((line, index) => (
          <div
            key={index}
            className="grid grid-cols-[1fr_1fr_1fr_2rem] gap-2 sm:grid-cols-[minmax(0,1fr)_5rem_7rem_7rem_2rem]"
          >
            <Input
              className="col-span-4 sm:col-span-1"
              aria-label={`Line ${index + 1} description`}
              value={blank(line.description)}
              onChange={(event) => setLine(index, 'description', event.target.value)}
            />
            <Input
              aria-label={`Line ${index + 1} quantity`}
              inputMode="decimal"
              value={blank(line.quantity)}
              onChange={(event) => setLine(index, 'quantity', event.target.value)}
            />
            <Input
              aria-label={`Line ${index + 1} unit price`}
              inputMode="decimal"
              value={blank(line.unit_price)}
              onChange={(event) => setLine(index, 'unit_price', event.target.value)}
            />
            <Input
              aria-label={`Line ${index + 1} total`}
              inputMode="decimal"
              value={blank(line.line_total)}
              onChange={(event) => setLine(index, 'line_total', event.target.value)}
            />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-10 px-0"
              aria-label={`Remove line ${index + 1}`}
              onClick={() => setLines(lines.filter((_, position) => position !== index))}
            >
              <Trash2 aria-hidden />
            </Button>
          </div>
        ))}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() =>
            setLines([
              ...lines,
              { description: null, quantity: null, unit_price: null, line_total: null },
            ])
          }
        >
          <Plus aria-hidden />
          Add a line
        </Button>
      </div>

      <div className="mt-5 flex flex-wrap items-center justify-end gap-3">
        {save.isError && (
          <p role="alert" className="mr-auto text-sm text-alarm">
            Not saved: {save.error.message}
          </p>
        )}
        <Button type="button" variant="outline" onClick={onClose} disabled={save.isPending}>
          Cancel
        </Button>
        <Button type="submit" disabled={!changed || save.isPending}>
          {save.isPending ? 'Saving and checking again' : 'Save and check again'}
        </Button>
      </div>
      <p className="mt-2 text-right text-xs text-muted">
        After a correction, someone else must approve this invoice.
      </p>
    </form>
  )
}
