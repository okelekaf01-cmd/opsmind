'use client'

export function BrandMark({ size = 30 }: { size?: number }) {
  const stroke = size <= 26 ? 1.35 : 1.55

  return (
    <div
      aria-hidden="true"
      style={{
        width: size,
        height: size,
        borderRadius: Math.round(size * 0.32),
        background: 'linear-gradient(145deg, color-mix(in srgb, var(--brand) 86%, white 10%), color-mix(in srgb, var(--brand) 58%, #10131c 42%))',
        boxShadow: 'inset 0 1px 0 rgba(255,255,255,0.2), 0 10px 24px rgba(0,0,0,0.24)',
        display: 'grid',
        placeItems: 'center',
        flexShrink: 0,
      }}
    >
      <svg
        width={Math.round(size * 0.72)}
        height={Math.round(size * 0.72)}
        viewBox="0 0 24 24"
        fill="none"
      >
        <path d="M5 16.75V11.75" stroke="rgba(255,255,255,0.72)" strokeWidth={stroke} strokeLinecap="round" />
        <path d="M10 16.75V8.5" stroke="rgba(255,255,255,0.88)" strokeWidth={stroke} strokeLinecap="round" />
        <path d="M15 16.75V5.5" stroke="rgba(255,255,255,0.98)" strokeWidth={stroke} strokeLinecap="round" />
        <path d="M4.5 17.2H18.9" stroke="rgba(255,255,255,0.28)" strokeWidth={stroke} strokeLinecap="round" />
        <path
          d="M6.75 11.6L10 8.5L13.2 10.2L17.25 5.9"
          stroke="#FFE08A"
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="17.25" cy="5.9" r="1.45" fill="#FFE08A" />
      </svg>
    </div>
  )
}
