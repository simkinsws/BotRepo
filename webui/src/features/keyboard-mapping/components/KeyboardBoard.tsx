/* The keyboard visualisation (spec 7.3-7.5; revision 2, 7.4 key states): one component for the editor, the mini
   previews, the import picture and every breakpoint. Keys are placed on a quarter-unit CSS grid from the layout data;
   each key is memoised so a change to one key re-renders only the keys whose state changed. Clicking only selects.
   Per key it draws: the category attribute (data-cat), an icon, and the marks of the one-page editor: the BOT mark in
   the upper right corner (the bot presses this key), a lock in the same corner (fixed / reserved), a quieter legend
   (the bot cannot press it), an amber dot (advisory) and a dashed rim (changed against the saved keys). */
import { memo, useState, type MouseEvent } from "react";
import { Bot, ChevronDown, Lock, TriangleAlert } from "lucide-react";
import type { KeyDef, KeySection } from "../keyboardMapping.types";
import { keysIn } from "../state/keyboardLayout";
import { ActionIcon, ItemIcon } from "./icons";
import { Button } from "@/components/ui/button";
import { cx, tip } from "@/components/ui/ds-context";

/** One key's state. The one-page editor passes characterKeys.BoardKeyView; the earlier prototype's KeyState (a
    `bindings` list) still fits until those modules are removed. */
export interface BoardKey {
  visual: string;
  /** the colour category (data-cat); default: the visual */
  cat?: string;
  conflict: boolean;
  tip: string;
  iconId?: string | null;
  /** C-6: the item's original game art (a PNG data URL) and its name; drawn instead of the glyph when valid */
  art?: string | null;
  artName?: string;
  /** default: the visual is neither "unassigned" nor "reserved" */
  assigned?: boolean;
  bindings?: readonly { iconId: string | null }[];
  bot?: boolean;
  lock?: boolean;
  dim?: boolean;
  advisory?: boolean;
  changed?: boolean;
}

/** Shorter legends for the mini previews, where a key unit is under 20px wide (the full name stays in the tooltip). */
const MINI_LABEL: Record<string, string> = { Backspace: "Bksp", ContextMenu: "☰" };

interface KeyProps {
  k: KeyDef;
  mini: boolean;
  visual: string;
  cat: string;
  conflict: boolean;
  iconId: string | null;
  art: string | null;
  artName: string;
  assigned: boolean;
  bot: boolean;
  lock: boolean;
  dim: boolean;
  advisory: boolean;
  changed: boolean;
  tipText: string;
  selected: boolean;
  interactive: boolean;
  onSelect?: (id: string) => void;
  onMenu?: (id: string, x: number, y: number) => void;
}

const KeyboardKey = memo(function KeyboardKey({ k, mini, visual, cat, conflict, iconId, art, artName, assigned, bot, lock, dim, advisory, changed, tipText,
  selected, interactive, onSelect, onMenu }: KeyProps) {
  const style = { gridColumn: `${k.x * 4 + 1} / span ${k.w * 4}`, gridRow: `${k.y === 0 ? 1 : k.y + 2} / span ${k.h}` };
  const content = (
    <>
      <span className="km-key__label">{(mini && MINI_LABEL[k.id]) || k.label}</span>
      {visual === "reserved" ? <span className="km-key__icon"><Lock aria-hidden="true" /></span>
        : assigned ? <span className="km-key__icon">{art ? <ItemIcon item={{ art, icon: iconId ?? "", name: artName }} size={24} />
          : iconId && <ActionIcon iconId={iconId} />}</span>
          : k.sub ? <span className="km-key__sub">{k.sub}</span> : null}
      {bot && <span className="km-key__bot" aria-hidden="true"><Bot /></span>}
      {lock && visual !== "reserved" && <span className="km-key__lock" aria-hidden="true"><Lock /></span>}
      {advisory && !conflict && <span className="km-key__advice" aria-hidden="true" />}
      {conflict && <span className="km-key__warn" aria-hidden="true"><TriangleAlert /></span>}
    </>
  );
  // a legend longer than about three characters per key unit, or a two-line legend (Num / Lock), uses the small
  // legend size (11px); data-key lets the stylesheet give the few legends that still need it 10px on narrow boards.
  // A lone character on an unassigned key ("W", "7", "↑") is drawn at the keycap glyph size (data-glyph).
  const common = { className: "km-key", "data-key": k.id, "data-cat": cat, "data-assigned": assigned ? "true" : undefined,
    "data-small": k.label.length > Math.floor(k.w * 3.5) || (k.sub?.length ?? 0) > 1 ? "true" : undefined,
    "data-glyph": !assigned && visual !== "reserved" && [...k.label].length === 1 && !k.sub ? "true" : undefined,
    "data-selected": selected ? "true" : undefined, "data-conflict": conflict ? "true" : undefined,
    "data-bot": bot ? "true" : undefined, "data-dim": dim ? "true" : undefined, "data-changed": changed ? "true" : undefined };
  if (!interactive) {
    return <div className="km-key-wrap" style={style}><span {...common} {...tip(tipText)} role="img" aria-label={tipText}>{content}</span></div>;
  }
  return (
    <div className="km-key-wrap" style={style}>
      <button type="button" {...common} {...tip(tipText)} aria-label={tipText} aria-pressed={selected}
        onClick={() => onSelect?.(k.id)}
        onContextMenu={(e: MouseEvent) => {
          e.preventDefault();
          const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
          const x = e.clientX || r.left + r.width / 2, y = e.clientY || r.bottom;
          onMenu?.(k.id, x, y);
        }}>
        {content}
      </button>
    </div>
  );
});

function Section({ section, keys, selected, interactive, mini, onSelect, onMenu }: {
  section: KeySection; keys: ReadonlyMap<string, BoardKey>; selected: string | null; interactive: boolean; mini: boolean;
  onSelect?: (id: string) => void; onMenu?: (id: string, x: number, y: number) => void;
}) {
  const label = section === "main" ? "Main keys" : section === "nav" ? "Navigation keys" : "Numeric keypad";
  return (
    <div className="km-board-section" data-section={section} role="group" aria-label={label}>
      {keysIn(section).map((k) => {
        const s = keys.get(k.id)!;
        const iconId = s.iconId !== undefined ? s.iconId : s.bindings?.[0]?.iconId ?? null;
        const assigned = s.assigned ?? (s.visual !== "unassigned" && s.visual !== "reserved");
        return <KeyboardKey key={k.id} k={k} mini={mini} visual={s.visual} cat={s.cat ?? s.visual} conflict={s.conflict} iconId={iconId}
          art={s.art ?? null} artName={s.artName ?? ""} assigned={assigned}
          bot={!!s.bot} lock={!!s.lock} dim={!!s.dim} advisory={!!s.advisory} changed={!!s.changed}
          tipText={s.tip} selected={selected === k.id} interactive={interactive} onSelect={onSelect} onMenu={onMenu} />;
      })}
    </div>
  );
}

export function KeyboardBoard({ keys, selected = null, variant = "full", sections = ["main", "nav", "numpad"], onSelect, onMenu, label,
  defaultOpen = false }: {
  keys: ReadonlyMap<string, BoardKey>; selected?: string | null; variant?: "full" | "mini"; sections?: KeySection[];
  onSelect?: (id: string) => void; onMenu?: (id: string, x: number, y: number) => void; label: string;
  /** narrow boards: show the navigation keys and keypad from the start */
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const interactive = variant === "full" && !!onSelect;
  const mini = variant === "mini";
  const secondary = sections.filter((s) => s !== "main");
  const cols = sections.length === 3 ? undefined
    : { gridTemplateColumns: sections.map((s) => `minmax(0, ${s === "main" ? 15 : s === "nav" ? 3 : 4}fr)`).join(" ") };
  return (
    <div className="km-board-wrap">
      <div className={cx("km-board", variant === "mini" && "km-board--mini")} style={cols} role="group" aria-label={label}>
        {sections.includes("main") && <Section section="main" keys={keys} selected={selected} interactive={interactive} mini={mini} onSelect={onSelect} onMenu={onMenu} />}
        {secondary.length > 0 && (
          <>
            <Button size="sm" className="km-board-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
              <ChevronDown aria-hidden="true" style={{ transform: open ? "rotate(180deg)" : undefined }} />
              {open ? "Hide navigation keys and keypad" : "Show navigation keys and keypad"}
            </Button>
            <div className="km-board-secondary" data-open={open}>
              {secondary.map((s) => <Section key={s} section={s} keys={keys} selected={selected} interactive={interactive} mini={mini} onSelect={onSelect} onMenu={onMenu} />)}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
