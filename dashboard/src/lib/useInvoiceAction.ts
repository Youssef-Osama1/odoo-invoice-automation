import { useMutation, useQueryClient } from '@tanstack/react-query'

import type { InvoiceDetail } from '@/types'

export function useInvoiceAction<T>(
  invoiceId: number,
  action: (input: T) => Promise<InvoiceDetail>,
  onDone?: () => void,
) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: action,
    onSuccess: (invoice) => {
      queryClient.setQueryData(['invoice', invoiceId], invoice)
      queryClient.invalidateQueries({ queryKey: ['audit', invoiceId] })
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['stats'] })
      onDone?.()
    },
  })
}
