/* DsScope: the design system's opt-in boundary (U1). It renders <div class="ds-root"> (the only element the design-
   system base styles apply to), switches the components of this folder to their design-system markup and runs the ONE
   tooltip layer for everything inside it (a nested DsScope reuses the outer layer). This is the only file that imports
   the design-system stylesheets, so a screen that does not render a DsScope gets neither the styles nor the markup. */
import { forwardRef, useContext, useImperativeHandle, useRef, type HTMLAttributes } from "react";
import "@/design-system/tokens.css";
import "@/design-system/base.css";
import "@/design-system/components.css";
import { DsContext, cx } from "./ds-context";
import { TooltipLayer } from "./tooltip";

export interface DsScopeProps extends HTMLAttributes<HTMLDivElement> {
  /** false when the host already runs a tooltip layer over this element (an outer DsScope always counts as one) */
  tooltips?: boolean;
}

export const DsScope = forwardRef<HTMLDivElement, DsScopeProps>(function DsScope({ className, tooltips = true, children, ...rest }, ref) {
  const nested = useContext(DsContext);
  const root = useRef<HTMLDivElement>(null);
  useImperativeHandle(ref, () => root.current!, []);
  return (
    <div ref={root} className={cx("ds-root", className)} {...rest}>
      <DsContext.Provider value={true}>{children}</DsContext.Provider>
      {!nested && tooltips && <TooltipLayer root={root} />}
    </div>
  );
});
