import React from 'react'

/**
 * Crisp color-coded vector delivery truck matching RouteMind fleet livery.
 */
export function TruckIllustration({ color = '#2563EB', code = 'T1', className = 'w-28 h-16' }) {
  return (
    <svg viewBox="0 0 140 72" fill="none" xmlns="http://www.w3.org/2000/svg" className={className}>
      {/* Ground shadow */}
      <ellipse cx="70" cy="64" rx="58" ry="4.5" fill="#0F172A" fillOpacity="0.12" />
      {/* Cargo Box */}
      <rect x="8" y="10" width="84" height="42" rx="4" fill={color} />
      <rect x="8" y="10" width="84" height="42" rx="4" stroke="#0F172A" strokeOpacity="0.14" strokeWidth="1.5" />
      {/* Diagonal speed stripes matching RouteMind livery */}
      <path d="M56 52L76 10H84L64 52H56Z" fill="#FFFFFF" fillOpacity="0.22" />
      <path d="M68 52L88 10H92V14L74 52H68Z" fill="#FFFFFF" fillOpacity="0.32" />
      {/* Logo mark + label */}
      <rect x="18" y="21" width="14" height="14" rx="3" fill="#FFFFFF" fillOpacity="0.22" />
      <path d="M22 24H26C27.5 24 28.5 24.9 28.5 26.2C28.5 27.3 27.7 28 26.6 28.2L29 32H26.4L24.4 28.5H23.7V32H22V24Z" fill="#FFFFFF" />
      <text x="37" y="32" fill="#FFFFFF" fontSize="9.5" fontWeight="800" fontFamily="Plus Jakarta Sans, sans-serif">
        {code}
      </text>
      <rect x="18" y="40" width="38" height="3" rx="1.5" fill="#FFFFFF" fillOpacity="0.45" />
      {/* Chassis */}
      <rect x="10" y="51" width="118" height="5" rx="2" fill="#1E293B" />
      {/* Cab */}
      <path d="M94 22H112C116 22 119 24.5 121 28L127 39C128 40.5 128.5 42.5 128.5 44.5V52H94V22Z" fill="#F8FAFC" stroke="#CBD5E1" strokeWidth="1.5" />
      {/* Windshield */}
      <path d="M99 26H111C113.8 26 116 27.8 117.4 30.2L121 37H99V26Z" fill="#0F172A" fillOpacity="0.82" />
      <path d="M101 27.5L108 27.5L103 35.5L100 35.5L101 27.5Z" fill="#60A5FA" fillOpacity="0.35" />
      {/* Cab trim */}
      <rect x="94" y="42" width="34.5" height="5" fill={color} fillOpacity="0.85" />
      <rect x="122" y="46" width="6" height="3" rx="1" fill="#FEF08A" />
      {/* Rear Wheel */}
      <circle cx="34" cy="56" r="8.5" fill="#0F172A" />
      <circle cx="34" cy="56" r="4.2" fill="#CBD5E1" />
      <circle cx="34" cy="56" r="1.8" fill="#475569" />
      {/* Front Wheel */}
      <circle cx="110" cy="56" r="8.5" fill="#0F172A" />
      <circle cx="110" cy="56" r="4.2" fill="#CBD5E1" />
      <circle cx="110" cy="56" r="1.8" fill="#475569" />
    </svg>
  )
}
