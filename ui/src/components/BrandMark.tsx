export function BrandMark({ size = 42 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" role="img" aria-label="隐文标志">
      <defs>
        <linearGradient id="brand-bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#EA8A66" />
          <stop offset="1" stopColor="#C44C31" />
        </linearGradient>
      </defs>
      <rect x="1" y="1" width="46" height="46" rx="14" fill="url(#brand-bg)" />
      <path d="M13 15h22M13 22h10M13 29h22" stroke="#FFF7EA" strokeWidth="3" strokeLinecap="round" />
      <rect x="27.5" y="19" width="8" height="6" rx="2.2" fill="#173B36" />
      <circle cx="37.5" cy="29" r="2.1" fill="#FFF7EA" />
      <path d="M14 35.5h12" stroke="#FFF7EA" strokeOpacity=".48" strokeWidth="2.3" strokeLinecap="round" />
    </svg>
  );
}
