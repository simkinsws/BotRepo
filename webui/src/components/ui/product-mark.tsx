/* The product mark: an original glyph, not the reference's logo. One shared vector for the app shell's sidebar
   (App.tsx) and the Keyboard Mapping preview's fixture shell; moved here unchanged from the module's icons.tsx
   (application shell migration, 2026-12-09). Decorative: the product name is always written beside it. */
export function ProductMark() {
  return (
    <svg viewBox="0 0 40 40" aria-hidden="true">
      <defs>
        <linearGradient id="km-mark" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#D8B4FE" /><stop offset="0.5" stopColor="#A855F7" /><stop offset="1" stopColor="#5B21B6" />
        </linearGradient>
      </defs>
      <path d="M20 3l14 8v18l-14 8-14-8V11z" fill="url(#km-mark)" opacity="0.95" />
      <path d="M13 26l7-14 7 14h-4l-3-6-3 6z" fill="#0D0F1F" opacity="0.85" />
    </svg>
  );
}
