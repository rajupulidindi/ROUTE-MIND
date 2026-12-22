import React, { createContext, useContext, useState, useCallback } from 'react'
import { CheckCircle2, AlertTriangle, XCircle, Info, X } from 'lucide-react'

const ToastContext = createContext(null)

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])

  const addToast = useCallback((message, type = 'info', duration = 4000) => {
    const id = Date.now() + Math.random()
    setToasts((prev) => [...prev, { id, message, type }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, duration)
  }, [])

  const remove = (id) => setToasts((prev) => prev.filter((t) => t.id !== id))

  const icons = {
    success: <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />,
    warning: <AlertTriangle className="w-5 h-5 text-amber-500 shrink-0" />,
    error: <XCircle className="w-5 h-5 text-red-600 shrink-0" />,
    info: <Info className="w-5 h-5 text-[#203B32] dark:text-[#91B6A2] shrink-0" />,
  }

  const styles = {
    success: 'border-emerald-200 bg-emerald-50 text-emerald-950 dark:bg-emerald-950 dark:border-emerald-800 dark:text-emerald-100',
    warning: 'border-amber-200 bg-amber-50 text-amber-950 dark:bg-amber-950 dark:border-amber-800 dark:text-amber-100',
    error: 'border-red-200 bg-red-50 text-red-950 dark:bg-red-950 dark:border-red-800 dark:text-red-100',
    info: 'border-[#C5D7CE] dark:border-[#303D35] bg-[#F0F2EC] dark:bg-[#222F28] text-blue-950 dark:bg-blue-950 dark:border-[#303D35] dark:text-blue-100',
  }

  return (
    <ToastContext.Provider value={{ addToast }}>
      {children}
      <div className="fixed bottom-5 right-5 z-[9999] flex flex-col gap-2.5 max-w-sm w-full pointer-events-none px-4 sm:px-0">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-start gap-3 p-3.5 rounded-xl border shadow-lg text-sm font-medium transition-all ${styles[t.type] || styles.info}`}
          >
            {icons[t.type] || icons.info}
            <div className="flex-1 leading-snug">{t.message}</div>
            <button onClick={() => remove(t.id)} className="opacity-60 hover:opacity-100">
              <X className="w-4 h-4" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  return useContext(ToastContext)
}
