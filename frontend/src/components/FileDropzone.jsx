import React, { useEffect, useId, useRef, useState } from 'react'
import { Upload, FileText, Eye, RefreshCw, Trash2, Camera, AlertCircle, X } from 'lucide-react'

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function getExt(name = '') {
  const parts = String(name).split('.')
  return parts.length > 1 ? parts.pop().toLowerCase() : ''
}

/**
 * Reusable drag-and-drop file upload control matching the RouteMind theme.
 * Supports drag highlight, browse/Choose File, mobile camera capture, image thumbnails,
 * PDF preview modal/tab, Replace & Remove controls, and client-side format/size validation.
 */
export function FileDropzone({
  label,
  accept = '.pdf,.png,.jpg,.jpeg,.webp',
  allowedExtensions = ['pdf', 'png', 'jpg', 'jpeg', 'webp'],
  maxSizeBytes = 5 * 1024 * 1024,
  value = null,
  onChange,
  required = false,
  capture = undefined,
  helperText = '',
}) {
  const inputId = useId()
  const camId = useId()
  const inputRef = useRef(null)
  const camRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState('')
  const [previewUrl, setPreviewUrl] = useState('')
  const [pdfModalOpen, setPdfModalOpen] = useState(false)

  useEffect(() => {
    if (!value) {
      setPreviewUrl('')
      return undefined
    }
    const url = URL.createObjectURL(value)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [value])

  const isImage = Boolean(value && (value.type.startsWith('image/') || ['png', 'jpg', 'jpeg', 'webp'].includes(getExt(value.name))))
  const isPdf = Boolean(value && (value.type === 'application/pdf' || getExt(value.name) === 'pdf'))

  const validateAndSet = (file) => {
    setError('')
    if (!file) return
    const ext = getExt(file.name)
    if (!allowedExtensions.includes(ext)) {
      setError(`Unsupported file format (.${ext || 'unknown'}). Allowed: ${allowedExtensions.map((e) => e.toUpperCase()).join(', ')}.`)
      return
    }
    if (file.size <= 0) {
      setError('Selected file is empty. Please choose a valid document.')
      return
    }
    if (file.size > maxSizeBytes) {
      setError(`File exceeds the maximum size of ${(maxSizeBytes / (1024 * 1024)).toFixed(0)} MB (${formatBytes(file.size)} selected).`)
      return
    }
    onChange(file)
  }

  const handleDrop = (e) => {
    e.preventDefault()
    e.stopPropagation()
    setDragging(false)
    const dropped = e.dataTransfer?.files?.[0]
    if (dropped) validateAndSet(dropped)
  }

  const handleDragOver = (e) => {
    e.preventDefault()
    e.stopPropagation()
    if (!dragging) setDragging(true)
  }

  const handleDragLeave = (e) => {
    e.preventDefault()
    e.stopPropagation()
    setDragging(false)
  }

  const handleInput = (e) => {
    const file = e.target.files?.[0]
    if (file) validateAndSet(file)
    // Reset value so re-selecting the exact same file after removal triggers onChange
    e.target.value = ''
  }

  const clearFile = () => {
    setError('')
    setPdfModalOpen(false)
    onChange(null)
  }

  return (
    <div className="space-y-1.5 min-w-0">
      <span className="rm-label block">
        {label} {required && <span className="text-[var(--rm-danger-text)]">*</span>}
      </span>

      <input
        ref={inputRef}
        id={inputId}
        type="file"
        accept={accept}
        onChange={handleInput}
        className="sr-only"
      />
      {capture && (
        <input
          ref={camRef}
          id={camId}
          type="file"
          accept="image/*"
          capture={capture}
          onChange={handleInput}
          className="sr-only"
        />
      )}

      {!value ? (
        <div
          role="button"
          tabIndex={0}
          onClick={() => inputRef.current?.click()}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault()
              inputRef.current?.click()
            }
          }}
          onDragEnter={handleDragOver}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          aria-label={`Upload ${label}`}
          className={`rounded-xl border-2 border-dashed p-3.5 text-center transition cursor-pointer focus:outline-none focus:ring-2 focus:ring-[var(--rm-accent)] ${
            dragging
              ? 'border-[var(--rm-primary)] bg-[var(--rm-info-bg)]'
              : error
              ? 'border-red-400 bg-[var(--rm-danger-bg)]/40'
              : 'border-[var(--rm-border)] bg-[var(--rm-surface-alt)]/50 hover:border-[var(--rm-accent)] hover:bg-[var(--rm-surface-alt)]'
          }`}
        >
          <Upload className={`w-5 h-5 mx-auto mb-1.5 ${dragging ? 'text-[var(--rm-primary)]' : 'text-[var(--rm-text-muted)]'}`} />
          <div className="text-xs font-semibold text-[var(--rm-text)]">
            {dragging ? 'Drop file here' : 'Drag & drop file here'}
          </div>
          <div className="text-[11px] text-[var(--rm-text-muted)] mt-0.5">
            {helperText || `${allowedExtensions.map((e) => e.toUpperCase()).join(', ')} · Max ${(maxSizeBytes / (1024 * 1024)).toFixed(0)} MB`}
          </div>
          <div className="flex flex-wrap items-center justify-center gap-1.5 mt-2.5">
            <span className="inline-flex items-center px-2.5 py-1 rounded-lg bg-[var(--rm-surface)] border border-[var(--rm-border)] text-[11px] font-semibold text-[var(--rm-text)]">
              Choose File
            </span>
            {capture && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation()
                  camRef.current?.click()
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--rm-surface)] border border-[var(--rm-border)] text-[11px] font-semibold text-[var(--rm-text)] hover:border-[var(--rm-accent)]"
              >
                <Camera className="w-3 h-3" /> Camera
              </button>
            )}
          </div>
        </div>
      ) : (
        <div
          onDragEnter={handleDragOver}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={`rounded-xl border p-3 space-y-2.5 transition ${
            dragging ? 'border-[var(--rm-primary)] bg-[var(--rm-info-bg)]' : 'border-[var(--rm-border)] bg-[var(--rm-surface)]'
          }`}
        >
          <div className="flex items-start gap-2.5 min-w-0">
            {isImage && previewUrl ? (
              <img
                src={previewUrl}
                alt={`Preview of ${value.name}`}
                className="w-12 h-12 rounded-lg object-cover border border-[var(--rm-border)] shrink-0"
              />
            ) : (
              <div className="w-12 h-12 rounded-lg bg-[var(--rm-info-bg)] text-[var(--rm-primary)] flex items-center justify-center shrink-0">
                <FileText className="w-5 h-5" />
              </div>
            )}
            <div className="min-w-0 flex-1">
              <div className="text-xs font-bold text-[var(--rm-text)] truncate" title={value.name}>
                {value.name}
              </div>
              <div className="text-[11px] text-[var(--rm-text-muted)] mt-0.5">
                {formatBytes(value.size)} · {(value.type || getExt(value.name).toUpperCase() || 'File')}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {isPdf && previewUrl && (
              <button
                type="button"
                onClick={() => setPdfModalOpen(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] text-[11px] font-semibold text-[var(--rm-text)] hover:border-[var(--rm-accent)]"
              >
                <Eye className="w-3 h-3" /> Preview PDF
              </button>
            )}
            {isImage && previewUrl && (
              <a
                href={previewUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] text-[11px] font-semibold text-[var(--rm-text)] hover:border-[var(--rm-accent)]"
              >
                <Eye className="w-3 h-3" /> View
              </a>
            )}
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--rm-surface-alt)] border border-[var(--rm-border)] text-[11px] font-semibold text-[var(--rm-text)] hover:border-[var(--rm-accent)]"
            >
              <RefreshCw className="w-3 h-3" /> Replace
            </button>
            <button
              type="button"
              onClick={clearFile}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--rm-danger-bg)] border border-red-300/60 text-[11px] font-semibold text-[var(--rm-danger-text)] hover:opacity-90"
            >
              <Trash2 className="w-3 h-3" /> Remove
            </button>
          </div>
        </div>
      )}

      {error && (
        <div role="alert" className="flex items-start gap-1.5 text-[11px] font-semibold text-[var(--rm-danger-text)]">
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {pdfModalOpen && previewUrl && (
        <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label={`PDF preview: ${value?.name}`}>
          <div className="rm-card w-full max-w-3xl max-h-[88vh] flex flex-col overflow-hidden">
            <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--rm-border)]">
              <div className="text-sm font-bold text-[var(--rm-text)] truncate">{value?.name}</div>
              <div className="flex items-center gap-2 shrink-0">
                <a href={previewUrl} target="_blank" rel="noopener noreferrer" className="rm-btn-secondary py-1 px-2.5 text-xs">
                  Open in new tab
                </a>
                <button type="button" onClick={() => setPdfModalOpen(false)} aria-label="Close preview" className="p-1.5 rounded-lg hover:bg-[var(--rm-surface-alt)]">
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <iframe src={previewUrl} title={`Preview ${value?.name}`} className="w-full h-[70vh] bg-white" />
          </div>
        </div>
      )}
    </div>
  )
}
