import React from 'react'
import { AlertTriangle, X } from 'lucide-react'

export function StatusBadge({ status }) {
  const s = String(status || '').toLowerCase()
  const styles = {
    active: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    available: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    approved: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    ready_for_dispatch: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    confirmed: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    delivered: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    completed: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    ready: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    planned: 'bg-[var(--rm-info-bg)] text-[var(--rm-info-text)] border-[var(--rm-border)]',
    assigned: 'bg-[var(--rm-info-bg)] text-[var(--rm-info-text)] border-[var(--rm-border)]',
    dispatched: 'bg-[var(--rm-surface-alt)] text-[var(--rm-text)] border-[var(--rm-border)]',
    on_delivery: 'bg-[var(--rm-surface-alt)] text-[var(--rm-text)] border-[var(--rm-border)]',
    in_transit: 'bg-sky-100 text-sky-900 border-sky-300 dark:bg-sky-950/70 dark:text-sky-200 dark:border-sky-700',
    pending: 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-500/30',
    needs_info: 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-500/30',
    unavailable: 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-500/30',
    moderate: 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-500/30',
    on_rest: 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-500/30',
    on_duty: 'bg-[var(--rm-info-bg)] text-[var(--rm-info-text)] border-[var(--rm-border)]',
    on_leave: 'bg-[var(--rm-warning-bg)] text-[var(--rm-warning-text)] border-amber-500/30',
    breakdown: 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-500/30',
    failed: 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-500/30',
    rejected: 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-500/30',
    suspended: 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-500/30',
    unassigned: 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-500/30',
    high: 'bg-[var(--rm-danger-bg)] text-[var(--rm-danger-text)] border-red-500/30',
    low: 'bg-[var(--rm-success-bg)] text-[var(--rm-success-text)] border-emerald-500/30',
    inactive: 'bg-[var(--rm-surface-alt)] text-[var(--rm-text-muted)] border-[var(--rm-border)]',
    cancelled: 'bg-[var(--rm-surface-alt)] text-[var(--rm-text-muted)] border-[var(--rm-border)]',
  }
  const label = String(status || 'Unknown').replace(/_/g, ' ')
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold border capitalize ${
        styles[s] || 'bg-[#F0F2EC] text-[#182320] border-[#DFE5DF] dark:bg-[#222F28] dark:text-[#F1F4F0] dark:border-[#303D35]'
      }`}
    >
      <span className="w-1.5 h-1.5 rounded-full bg-current" />
      {label}
    </span>
  )
}

export function KpiCard({ icon: Icon, label, value, sub, accent = 'forest' }) {
  const accentBg = {
    forest: 'bg-[#F0F2EC] text-[#203B32] dark:bg-[#222F28] dark:text-[#91B6A2]',
    blue: 'bg-[#F0F2EC] text-[#203B32] dark:bg-[#222F28] dark:text-[#91B6A2]',
    green: 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300',
    amber: 'bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
    red: 'bg-red-50 text-red-800 dark:bg-red-950/60 dark:text-red-300',
    slate: 'bg-stone-100 text-[#182320] dark:bg-[#222F28] dark:text-[#AAB8B0]',
  }
  return (
    <div className="rm-card p-4 flex items-center gap-3.5 min-w-0">
      {Icon && (
        <div className={`w-10 h-10 rounded-lg flex items-center justify-center shrink-0 ${accentBg[accent] || accentBg.forest}`}>
          <Icon className="w-5 h-5" />
        </div>
      )}
      <div className="min-w-0">
        <div className="text-xs font-medium text-[var(--rm-text-muted)] truncate">{label}</div>
        <div className="text-xl font-bold text-[var(--rm-text)] tracking-tight truncate">{value}</div>
        {sub && <div className="text-[11px] font-medium text-[var(--rm-text-muted)] truncate">{sub}</div>}
      </div>
    </div>
  )
}

export function SkeletonCard({ lines = 3, className = '' }) {
  return (
    <div className={`rm-card p-5 animate-pulse space-y-3 ${className}`}>
      <div className="h-4 bg-[#DFE5DF] dark:bg-[#303D35] rounded w-1/3" />
      {Array.from({ length: lines }).map((_, i) => (
        <div key={i} className="h-3 bg-[#F0F2EC] dark:bg-[#222F28] rounded w-full" />
      ))}
    </div>
  )
}

export function EmptyState({ icon: Icon, title, description, action }) {
  return (
    <div className="rm-card p-10 text-center flex flex-col items-center justify-center gap-3">
      {Icon && (
        <div className="w-12 h-12 rounded-xl bg-[#F0F2EC] dark:bg-[#222F28] text-[#203B32] dark:text-[#91B6A2] flex items-center justify-center">
          <Icon className="w-6 h-6" />
        </div>
      )}
      <h3 className="text-base font-bold text-[var(--rm-text)]">{title}</h3>
      <p className="text-sm text-[var(--rm-text-muted)] max-w-md">{description}</p>
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export function Modal({ open, onClose, title, children, maxWidth = 'max-w-lg' }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-[1000] flex items-center justify-center p-4 bg-[#111815]/55 backdrop-blur-xs">
      <div className={`rm-card w-full ${maxWidth} max-h-[90vh] flex flex-col overflow-hidden shadow-xl`}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--rm-border)]">
          <h3 className="text-base font-bold text-[var(--rm-text)]">{title}</h3>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-[var(--rm-text-muted)] hover:bg-[var(--rm-surface-alt)]"
            aria-label="Close modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
      </div>
    </div>
  )
}

export function ConfirmDialog({ open, onClose, onConfirm, title, message, confirmText = 'Confirm', danger = false }) {
  return (
    <Modal open={open} onClose={onClose} title={title} maxWidth="max-w-md">
      <div className="flex items-start gap-3 mb-5">
        <div className={`p-2 rounded-lg shrink-0 ${danger ? 'bg-red-50 text-red-700' : 'bg-[#F0F2EC] text-[#203B32]'}`}>
          <AlertTriangle className="w-5 h-5" />
        </div>
        <p className="text-sm text-[var(--rm-text-muted)] leading-relaxed">{message}</p>
      </div>
      <div className="flex justify-end gap-2.5">
        <button onClick={onClose} className="rm-btn-secondary">Cancel</button>
        <button
          onClick={() => {
            onConfirm()
            onClose()
          }}
          className={
            danger
              ? 'inline-flex items-center justify-center rounded-lg bg-[#B91C1C] hover:bg-red-800 text-white font-semibold px-4 py-2.5 text-sm'
              : 'rm-btn-primary'
          }
        >
          {confirmText}
        </button>
      </div>
    </Modal>
  )
}
