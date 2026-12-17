import './index.css'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { Navigate, RouterProvider, createBrowserRouter } from 'react-router'

import { Layout } from '@/components/Layout'
import { AuthProvider, useAuth } from '@/lib/auth'
import { InvoiceDetail } from '@/pages/InvoiceDetail'
import { Invoices } from '@/pages/Invoices'
import { Login } from '@/pages/Login'
import { Vendors } from '@/pages/Vendors'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: true } },
})

function RequireAuth({ children }: { children: ReactNode }) {
  const { ready, user } = useAuth()
  if (!ready) return null
  return user ? children : <Navigate to="/login" replace />
}

const router = createBrowserRouter([
  { path: '/login', element: <Login /> },
  {
    path: '/',
    element: (
      <RequireAuth>
        <Layout />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <Navigate to="/invoices" replace /> },
      { path: 'invoices', element: <Invoices /> },
      { path: 'invoices/:id', element: <InvoiceDetail /> },
      { path: 'vendors', element: <Vendors /> },
    ],
  },
  { path: '*', element: <Navigate to="/invoices" replace /> },
])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>
  </StrictMode>,
)
