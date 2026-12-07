/* The design system's breakpoints (CSS cannot read custom properties inside @media, so they live here and in the
   comment at the top of tokens.css). A @media rule in design-system or module CSS uses only these values
   (tests/design-system.test.ts). Container queries of a component (the keyboard board) are that component's own. */
export const BREAKPOINTS = {
  /** <= 1279px wide: condensed desktop (tighter gaps, narrower side columns) */
  condensed: 1279,
  /** <= 1099px wide: compact stacked layout (smaller type and controls) */
  compact: 1099,
  /** <= 899px wide: narrow fallback */
  narrow: 899,
  /** <= 760px high (with compact): the sticky action bar drops its note */
  shortCompact: 760,
  /** <= 640px high: the page header scrolls with the content */
  short: 640,
} as const;

export const MEDIA = {
  condensed: `(max-width: ${BREAKPOINTS.condensed}px)`,
  compact: `(max-width: ${BREAKPOINTS.compact}px)`,
  narrow: `(max-width: ${BREAKPOINTS.narrow}px)`,
} as const;
