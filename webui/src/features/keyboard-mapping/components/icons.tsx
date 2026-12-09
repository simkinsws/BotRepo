/* Icons: lucide outline icons for the interface, and ORIGINAL inline-SVG placeholder illustrations for consumables and
   skills (flasks and abstract glyphs drawn here; no game-owned image is copied or traced). The gradients live once in
   <IconDefs/> (mounted at the module root), so every illustration references the same definitions. */
import { memo } from "react";
import {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Ban, BookOpen, ChevronsUp, FlaskConical, Hand, Lock, MessageCircle, Monitor, Move, Package,
  Pause, Play, Settings, Sparkles, Sword, Swords, Zap, type LucideIcon,
} from "lucide-react";
import type { KeyboardCategory } from "../keyboardMapping.types";
import { type CatalogItem, iconSource } from "../state/itemCatalog";

const LUCIDE: Record<string, LucideIcon> = {
  "arrow-up": ArrowUp, "arrow-down": ArrowDown, "arrow-left": ArrowLeft, "arrow-right": ArrowRight, jump: ChevronsUp,
  sword: Sword, swords: Swords, hand: Hand, play: Play, pause: Pause, settings: Settings, monitor: Monitor, lock: Lock,
  // the item catalog's generic and game-shortcut placeholders (revision 2)
  zap: Zap, sparkles: Sparkles, flask: FlaskConical, backpack: Package, book: BookOpen, chat: MessageCircle,
  // a stored item the catalog no longer offers (characterKeys.UNAVAILABLE_ICON): neutral
  "no-longer-available": Ban,
};

export const CATEGORY_ICON: Record<KeyboardCategory, LucideIcon> = {
  movement: Move, combat: Swords, potions: FlaskConical, skills: Zap, "app-control": Settings,
};

/** The shared gradient definitions. Rendered once, zero-sized (not display:none, which would disable the gradients). */
export function IconDefs() {
  const liquid = (id: string, light: string, mid: string, dark: string) => (
    <radialGradient id={id} cx="0.4" cy="0.35" r="0.75">
      <stop offset="0" stopColor={light} /><stop offset="0.55" stopColor={mid} /><stop offset="1" stopColor={dark} />
    </radialGradient>
  );
  return (
    <svg width="0" height="0" aria-hidden="true" focusable="false" style={{ position: "absolute", width: 0, height: 0, overflow: "hidden" }}>
      <defs>
        {liquid("km-liq-red", "#FFB3B3", "#F0323F", "#8E0B1C")}
        {liquid("km-liq-blue", "#B5E4FF", "#2F86F6", "#14318F")}
        {liquid("km-liq-gold", "#FFF3B0", "#F5B70F", "#9A5A04")}
        {liquid("km-liq-purple", "#F0C8FF", "#A64DF0", "#4C1590")}
        {liquid("km-liq-orange", "#FFD9A8", "#F5801F", "#93380B")}
        {liquid("km-liq-white", "#FFFFFF", "#D9DEF0", "#7B819E")}
        <linearGradient id="km-glass" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#FFFFFF" stopOpacity="0.35" /><stop offset="1" stopColor="#FFFFFF" stopOpacity="0.06" />
        </linearGradient>
        <radialGradient id="km-g-burst" cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="#FFFFFF" /><stop offset="0.3" stopColor="#F0ABFC" /><stop offset="0.7" stopColor="#A855F7" />
          <stop offset="1" stopColor="#5B21B6" />
        </radialGradient>
        <linearGradient id="km-g-flame" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#FFF1A8" /><stop offset="0.45" stopColor="#FF8A1F" /><stop offset="1" stopColor="#D61F3C" />
        </linearGradient>
        <linearGradient id="km-g-swirl" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#C8F3FF" /><stop offset="0.5" stopColor="#3FA4FF" /><stop offset="1" stopColor="#1E3FD8" />
        </linearGradient>
        <linearGradient id="km-g-ice" x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="#0E5A8A" /><stop offset="0.5" stopColor="#22D3EE" /><stop offset="1" stopColor="#E6FDFF" />
        </linearGradient>
        <linearGradient id="km-g-shield" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#FFE9A8" /><stop offset="0.5" stopColor="#F5A70B" /><stop offset="1" stopColor="#A25E04" />
        </linearGradient>
        <linearGradient id="km-g-bg" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1B2342" /><stop offset="1" stopColor="#090C1C" />
        </linearGradient>
      </defs>
    </svg>
  );
}

/* a round glass flask that fills most of its box: cork, neck, the liquid ball, a glass sheen and two highlights */
function Potion({ fill }: { fill: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <rect x="12.2" y="1.2" width="7.6" height="3.8" rx="1.3" fill="#B98552" stroke="#5A3A1E" strokeWidth="0.6" />
      <rect x="12.9" y="1.7" width="6.2" height="1.1" rx="0.5" fill="#E2B985" opacity="0.8" />
      <path d="M12.9 4.8h6.2v4.5a11 11 0 1 1-6.2 0z" fill="#1A1F38" stroke="#DCE3FF" strokeOpacity="0.7" strokeWidth="0.9" />
      <circle cx="16" cy="19.9" r="9.5" fill={`url(#${fill})`} />
      <path d="M12.9 4.8h6.2v4.5a11 11 0 1 1-6.2 0z" fill="url(#km-glass)" />
      <ellipse cx="11.6" cy="17" rx="2" ry="4" fill="#FFFFFF" opacity="0.62" transform="rotate(18 11.6 17)" />
      <circle cx="20.8" cy="24.2" r="1.5" fill="#FFFFFF" opacity="0.36" />
      <path d="M9.5 26.5a9.4 9.4 0 0 0 13 0" fill="none" stroke="#FFFFFF" strokeOpacity="0.18" strokeWidth="0.9" strokeLinecap="round" />
    </svg>
  );
}

const SKILL: Record<string, () => JSX.Element> = {
  "skill-burst": () => (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <path d="M16 2l2.6 9.2L27 6.4l-4.8 8.4L31 16l-8.8 1.4 4.8 8.4-8.4-4.8L16 30l-2.6-9-8.4 4.8 4.8-8.4L1 16l8.8-1.2L5 6.4l8.4 4.8z"
        fill="url(#km-g-burst)" />
      <circle cx="16" cy="16" r="3.2" fill="#FFFFFF" opacity="0.9" />
    </svg>
  ),
  "skill-flame": () => (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <path d="M4 27C10 22 15 14 27 4c-4 8-7 15-13 21 3-1 6-3 9-6-2 5-7 9-13 10-2 0-4-1-6-2z" fill="url(#km-g-flame)" />
      <path d="M9 23c4-4 8-9 14-15-3 6-6 10-11 15z" fill="#FFF4C2" opacity="0.55" />
    </svg>
  ),
  "skill-swirl": () => (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <path d="M26.5 10.5C24 5.5 15.5 4 10 8.5 4.5 13 5.5 22 12 24.5c5.5 2.2 11-1.5 10.5-6.5-.4-4-4.8-5.8-8-3.8-2.4 1.5-2 5 .6 5.4"
        fill="none" stroke="url(#km-g-swirl)" strokeWidth="3.6" strokeLinecap="round" />
      <path d="M5 26c6 2 16 1 22-5" fill="none" stroke="#9BE2FF" strokeWidth="1.6" strokeLinecap="round" opacity="0.8" />
    </svg>
  ),
  "skill-ice": () => (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <path d="M4 28l7-16 3 9z" fill="url(#km-g-ice)" />
      <path d="M11 28l9-24 2 14z" fill="url(#km-g-ice)" />
      <path d="M19 28l8-17 1 11z" fill="url(#km-g-ice)" />
      <path d="M3 29h26" stroke="#7DE8FA" strokeWidth="1.4" strokeLinecap="round" opacity="0.7" />
    </svg>
  ),
  "skill-shield": () => (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <path d="M16 2.5l11 4v8.2c0 7-4.6 12.2-11 14.8C9.6 26.9 5 21.7 5 14.7V6.5z" fill="url(#km-g-shield)" stroke="#5E3602" strokeWidth="0.8" />
      <path d="M16 6.2l7.6 2.8v5.9c0 4.8-3 8.6-7.6 10.7z" fill="#FFF3C4" opacity="0.45" />
    </svg>
  ),
};

const POTION_FILL: Record<string, string> = {
  "potion-red": "km-liq-red", "potion-blue": "km-liq-blue", "potion-gold": "km-liq-gold", "potion-purple": "km-liq-purple",
  "potion-orange": "km-liq-orange", "potion-white": "km-liq-white",
};

/** One icon for an action icon id: an original illustration for potions and skills, a lucide icon otherwise. */
export const ActionIcon = memo(function ActionIcon({ iconId }: { iconId: string | null }) {
  if (!iconId) return null;
  if (POTION_FILL[iconId]) return <Potion fill={POTION_FILL[iconId]} />;
  const Skill = SKILL[iconId];
  if (Skill) return <Skill />;
  const L = LUCIDE[iconId];
  return L ? <L aria-hidden="true" strokeWidth={2.2} /> : null;
});

/** An item's icon (C-6), in the one order of itemCatalog.iconSource: its original game art - an <img> sized by its HTML
    attributes to the slot (`size` px; the stylesheet is unchanged), never dragged, named by the item - else the
    illustration or Lucide glyph of its icon id. */
export const ItemIcon = memo(function ItemIcon({ item, size }: { item: Pick<CatalogItem, "art" | "icon" | "name">; size: number }) {
  const s = iconSource(item);
  return "art" in s ? <img src={s.art} width={size} height={size} alt={item.name} draggable={false} />
    : <ActionIcon iconId={s.iconId} />;
});

/** Whether an icon id is a full-colour illustration (no category tint needed). */
export const isIllustration = (iconId: string | null): boolean => !!iconId && (!!POTION_FILL[iconId] || !!SKILL[iconId]);
