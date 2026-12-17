import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

const dateFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})

export function formatDate(value: string | null) {
  return value ? dateFormat.format(new Date(value)) : ''
}

const dayFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
})

export function formatDay(value: string | null) {
  return value ? dayFormat.format(new Date(`${value}T00:00:00`)) : ''
}

const moneyFormat = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

export function formatMoney(value: string | null, currency?: string | null) {
  if (value === null) return ''
  const amount = moneyFormat.format(Number(value))
  return currency ? `${amount} ${currency}` : amount
}

export function formatNumber(value: string | null) {
  if (value === null) return ''
  return Number(value).toLocaleString('en-US', { maximumFractionDigits: 3 })
}
