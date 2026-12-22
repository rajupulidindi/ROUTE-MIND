import React, { useRef, useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'

/**
 * Reusable password field with an independent visibility toggle.
 * - Hidden by default (type="password")
 * - Never submits enclosing form (type="button")
 * - Preserves entered value and caret/selection position
 */
export function PasswordInput({
  id,
  name,
  value,
  onChange,
  placeholder,
  required = false,
  minLength,
  autoComplete,
  disabled = false,
  className = '',
  leftIcon: LeftIcon = null,
}) {
  const [visible, setVisible] = useState(false)
  const inputRef = useRef(null)

  const toggleVisibility = () => {
    const el = inputRef.current
    const start = el ? el.selectionStart : null
    const end = el ? el.selectionEnd : null
    setVisible((v) => !v)
    if (el && start !== null && end !== null) {
      requestAnimationFrame(() => {
        try {
          el.focus({ preventScroll: true })
          el.setSelectionRange(start, end)
        } catch {
          // ignore browsers rejecting selection range on password switch
        }
      })
    }
  }

  return (
    <div className="relative">
      {LeftIcon && (
        <LeftIcon className="w-4 h-4 text-[var(--rm-text-muted)] absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
      )}
      <input
        ref={inputRef}
        id={id}
        name={name}
        type={visible ? 'text' : 'password'}
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        required={required}
        minLength={minLength}
        autoComplete={autoComplete}
        disabled={disabled}
        className={`rm-input ${LeftIcon ? 'pl-10' : ''} pr-10 ${className}`.trim()}
      />
      <button
        type="button"
        onMouseDown={(e) => e.preventDefault()}
        onClick={toggleVisibility}
        disabled={disabled}
        aria-label={visible ? 'Hide password' : 'Show password'}
        aria-pressed={visible}
        title={visible ? 'Hide password' : 'Show password'}
        className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-md text-[var(--rm-text-muted)] hover:text-[var(--rm-text)] focus:outline-none focus:ring-2 focus:ring-[var(--rm-accent)] disabled:opacity-50"
      >
        {visible ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
      </button>
    </div>
  )
}
