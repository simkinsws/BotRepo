/* Where a popover (the item picker) opens beside its button (owner, 2026-12-09): never over an emergency-stop region
   ([data-estop-zone]: the app header's Emergency stop and F12 notice, the import dialog's own emergency stop). Pure
   arithmetic on the rectangles the component measures. */

export const GAP = 6;
export const MARGIN = 8;

type Span = { top: number; bottom: number };

/** The vertical band a popover opened from `r` may use: the window less MARGIN, and never over an emergency-stop region
    of its own layer. A region above the button bounds the band's top, one below it the band's bottom. */
export function popoverBand(r: Span, zones: readonly Span[], height: number): { lo: number; hi: number } {
  let lo = MARGIN, hi = height - MARGIN;
  for (const z of zones) {
    if (z.bottom <= r.top) lo = Math.max(lo, z.bottom + MARGIN);
    else if (z.top >= r.bottom) hi = Math.min(hi, z.top - MARGIN);
  }
  return { lo, hi };
}

/** Where the popover goes in its band: below its button when it fits, else above when it fits, else on the side with
    more room, its height limited to that room (the list scrolls). `cap`: its own maximum height (stylesheet). */
export function placePopover(r: Span, h: number, band: { lo: number; hi: number }, cap: number): { top: number; maxHeight: number } {
  const below = band.hi - (r.bottom + GAP), above = (r.top - GAP) - band.lo;
  const down = h <= below || (h > above && below >= above);
  const maxHeight = Math.max(0, Math.min(cap, down ? below : above));
  return { top: down ? r.bottom + GAP : r.top - GAP - Math.min(h, maxHeight), maxHeight };
}
