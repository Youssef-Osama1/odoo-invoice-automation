import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'

import { api } from '@/lib/api'

export function PdfViewer({ invoiceId, filename }: { invoiceId: number; filename: string }) {
  const file = useQuery({
    queryKey: ['invoice-file', invoiceId],
    queryFn: () => api.invoiceFile(invoiceId),
    staleTime: Infinity,
  })
  const url = useMemo(() => (file.data ? URL.createObjectURL(file.data) : null), [file.data])

  useEffect(() => {
    return () => {
      if (url) URL.revokeObjectURL(url)
    }
  }, [url])

  return (
    <section className="flex min-h-[70dvh] flex-col overflow-hidden rounded-lg border border-line bg-surface lg:sticky lg:top-8 lg:h-[calc(100dvh-4rem)]">
      <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-2.5 text-sm">
        <span className="truncate font-medium">{filename}</span>
        {url && (
          <a href={url} target="_blank" rel="noreferrer" className="shrink-0 text-cobalt hover:underline">
            Open in a new tab
          </a>
        )}
      </header>
      {url ? (
        <iframe title={`Invoice PDF ${filename}`} src={`${url}#navpanes=0&view=FitH`}
          className="w-full flex-1 bg-concrete" />
      ) : (
        <p className="m-auto text-sm text-muted" role={file.isError ? 'alert' : undefined}>
          {file.isError ? `Could not load the PDF: ${file.error.message}` : 'Loading the PDF'}
        </p>
      )}
    </section>
  )
}
