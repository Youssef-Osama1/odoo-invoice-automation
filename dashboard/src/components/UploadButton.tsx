import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Upload } from 'lucide-react'
import { useRef } from 'react'
import { useNavigate } from 'react-router'

import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'

export function UploadButton({ onError }: { onError: (message: string | null) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const upload = useMutation({
    mutationFn: api.upload,
    onMutate: () => onError(null),
    onSuccess: (invoice) => {
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['stats'] })
      navigate(`/invoices/${invoice.id}`)
    },
    onError: (error) => onError(`Upload failed: ${error.message}`),
  })

  return (
    <>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0]
          if (file) upload.mutate(file)
          event.target.value = ''
        }}
      />
      <Button onClick={() => input.current?.click()} disabled={upload.isPending}>
        <Upload aria-hidden />
        {upload.isPending ? 'Uploading' : 'Upload invoice PDF'}
      </Button>
    </>
  )
}
