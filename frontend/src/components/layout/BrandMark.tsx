/** Platform mark: a ship-to-shore crane over the quay line, on the navy frame. Decorative. */
export function BrandMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="7" fill="#163a5c" />
      <path d="M9 24V10.5M9 10.5h15M13 10.5V7M9 7h4M20 10.5v5.5" stroke="#e6edf3" strokeWidth="2" strokeLinecap="round" fill="none" />
      <rect x="17.5" y="16" width="5" height="3.2" rx="0.6" fill="#3bb8b0" />
      <path d="M5 24.5h22" stroke="#3bb8b0" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}
