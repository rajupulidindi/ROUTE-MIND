import React from 'react'

/**
 * Original RouteMind Logo — restrained geometric R mark combining
 * a branching route path and directional arrow in forest green.
 */
export function RouteMindLogo({ size = 32, showWordmark = true, light = false, className = '' }) {
  const primary = light ? '#F1F4F0' : '#203B32'
  const accent = light ? '#A5C6B4' : 'var(--rm-accent)'

  return (
    <div className={`inline-flex items-center gap-2.5 select-none ${className}`}>
      <svg
        width={size}
        height={size}
        viewBox="0 0 40 40"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-label="RouteMind logo"
      >
        <rect
          x="1"
          y="1"
          width="38"
          height="38"
          rx="10"
          fill={light ? 'rgba(241,244,240,0.08)' : '#203B32'}
          stroke={light ? 'rgba(145,182,162,0.45)' : '#203B32'}
          strokeWidth="1.5"
        />
        {/* Clean minimal R + directional route */}
        <path
          d="M12.5 29V11H21.2C24.8 11 27.2 13.1 27.2 16.3C27.2 19.1 25.3 21.1 22.3 21.5L27.8 29"
          stroke="#F7F7F2"
          strokeWidth="2.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M12.5 21.6H21.1"
          stroke="#F7F7F2"
          strokeWidth="2.8"
          strokeLinecap="round"
        />
        {/* Subtle route node accent */}
        <circle cx="27.8" cy="29" r="2.6" fill="#91B6A2" />
        <circle cx="12.5" cy="29" r="2.2" fill={light ? '#F7F7F2' : '#F7F7F2'} />
      </svg>
      {showWordmark && (
        <span
          className="text-lg font-extrabold tracking-tight leading-none"
          style={{ color: light ? '#F1F4F0' : undefined }}
        >
          <span className={light ? '' : 'text-[#182320] dark:text-[#F1F4F0]'}>Route</span>
          <span style={{ color: accent }}>Mind</span>
        </span>
      )}
      <span className="sr-only">{primary}</span>
    </div>
  )
}
