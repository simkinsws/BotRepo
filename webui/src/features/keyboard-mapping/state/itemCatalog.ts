/* The named item catalog (spec revision 3.3, 4.1): the labels the user gives a key (what they use it for in their game;
   never a verification of the game's binding), by NAME, with an icon. The catalog is one JSON in the Python package,
   pushed to the page once per session (`keys.catalog`); the page uses the catalog it RECEIVES, never its own constant
   (the preview's stand-in is preview/mockCatalog.ts, never part of the app). One catalog serves both clients; its
   version is client-neutral (`items.N`).

   Items are LABELS. `suggests` is used only for advisories and the import's "Use as" offers; it never changes what the
   bot presses. Every entry carries a permanent wire index `n` (1..9999), append-only and never reused: a removed entry
   stays in the catalog as `retired` (its name and icon are still shown on a key that holds it). An item of the other
   client stays a label, shown with "(Cosmic)" / "(Classic)".

   C-6: the real catalog comes from the owner's list with the game's ORIGINAL icons. Each item may carry `art` (its icon
   as a PNG data URL from the icon pack Python verified), `job` (the in-game skill book title), `source` (an opaque key
   of the owner's catalog) and `confirmed`. The page names no item, id or icon of its own: it shows what the push
   contains, and the generic glyphs (`icon`) stay the fallback by kind. */
export type ItemKind = "function" | "skill" | "buff" | "potion" | "other";
export type ItemSuggests = "attack" | "hp_potion" | "mp_potion" | null;
export type GameClient = "cosmic" | "classic";

export interface CatalogItem {
  /** permanent wire index, append-only, never reused */
  n: number;
  id: string;
  name: string;
  kind: ItemKind;
  /** an icon id of components/icons.tsx (placeholder glyphs) */
  icon: string;
  suggests: ItemSuggests;
  clients: readonly GameClient[];
  /** kept for its index; never offered, never encoded */
  retired?: boolean;
  /** C-6: the item's original game icon, a PNG data URL (validArt); null / absent: the generic glyph of `icon` */
  art?: string | null;
  /** C-6: the in-game skill book title (skills and buffs), shown where entries share a name */
  job?: string | null;
  /** C-6: the owner's catalog key ("<source>/<number>"): opaque, used only to tell same-named entries apart */
  source?: string | null;
  /** C-6: false = an uncertain classification (a label like any other) */
  confirmed?: boolean;
}

export interface ItemCatalog { version: string; items: readonly CatalogItem[] }

export const KIND_ORDER: readonly ItemKind[] = ["function", "potion", "skill", "buff", "other"];
export const KIND_TITLE: Readonly<Record<ItemKind, string>> = {
  function: "Game functions", potion: "Potions", skill: "Skills", buff: "Buffs", other: "Other",
};
export const KIND_WORD: Readonly<Record<ItemKind, string>> = {
  function: "game function", potion: "potion", skill: "skill", buff: "buff", other: "item",
};
export const ID_RULE = /^[a-z][a-z0-9_]{0,23}$/;
export const MAX_N = 9999;
export const CLIENT_WORD: Readonly<Record<GameClient, string>> = { cosmic: "Cosmic", classic: "Classic" };
/** the generic entries (no free-text names): shown in the picker's "Other" group */
export const GENERIC_IDS: readonly string[] = ["other_skill", "other_buff", "other_potion"];

export const itemsById = (c: ItemCatalog): Map<string, CatalogItem> => new Map(c.items.map((x) => [x.id, x]));

/** The one prefix an item's art may have: Python sends the verified PNG bytes as this data URL. */
export const ART_PREFIX = "data:image/png;base64,";
/** an icon of the pack is at most 64 KiB; its base64 text is shorter than this */
export const MAX_ART_CHARS = 90_000;
const BASE64 = /^[A-Za-z0-9+/]+={0,2}$/;

/** The art as received when it is a PNG data URL ("data:image/png;base64," and base64 text, not too long), else null:
    no art means the item's generic glyph, never an error. */
export function validArt(s: unknown): string | null {
  if (typeof s !== "string" || !s.startsWith(ART_PREFIX) || s.length > ART_PREFIX.length + MAX_ART_CHARS) return null;
  const b = s.slice(ART_PREFIX.length);
  return b.length % 4 === 0 && BASE64.test(b) ? s : null;
}

/** What draws an item's icon, in the one order (C-6): its original game art, else its glyph id (components/icons.tsx
    ActionIcon: an illustration, else a Lucide icon, else nothing). */
export const iconSource = (x: Pick<CatalogItem, "art" | "icon">): { art: string } | { iconId: string } => {
  const art = validArt(x.art);
  return art ? { art } : { iconId: x.icon };
};

const DISTINCTIONS = new WeakMap<ItemCatalog, ReadonlyMap<string, string>>();

/** {id: text} for the offered entries whose name another offered entry shares: the skill book title when it tells
    them apart, else the number of the owner's catalog key ("#2000016"), after the book title when both are needed.
    Text from the catalog's own data; computed once per catalog. */
export function itemDistinctions(c: ItemCatalog): ReadonlyMap<string, string> {
  const known = DISTINCTIONS.get(c);
  if (known) return known;
  const groups = new Map<string, CatalogItem[]>();
  for (const x of c.items) if (!x.retired) groups.set(x.name, [...(groups.get(x.name) ?? []), x]);
  const out = new Map<string, string>();
  for (const g of groups.values()) {
    if (g.length < 2) continue;
    for (const x of g) {
      const job = x.job ?? null;
      const num = x.source?.split("/").pop() || null;
      const uniqueJob = !!job && g.filter((y) => (y.job ?? null) === job).length === 1;
      const text = uniqueJob ? job : [job, num && `#${num}`].filter(Boolean).join(" ");
      if (text) out.set(x.id, text);
    }
  }
  DISTINCTIONS.set(c, out);
  return out;
}
export const itemsByN = (c: ItemCatalog): Map<number, CatalogItem> => new Map(c.items.map((x) => [x.n, x]));

/** Everything wrong with a catalog (empty = consistent). The real catalog is checked the same way in Python (C-6). */
export function catalogProblems(c: ItemCatalog): string[] {
  const out: string[] = [];
  if (!c.version) out.push("the catalog has no version");
  const ids = new Set<string>(), ns = new Set<number>();
  for (const x of c.items) {
    const where = `${x.id || "(no id)"}`;
    if (!ID_RULE.test(x.id)) out.push(`${where}: the id must be a slug of at most 24 characters`);
    if (ids.has(x.id)) out.push(`${where}: duplicate id`);
    ids.add(x.id);
    if (!Number.isInteger(x.n) || x.n < 1 || x.n > MAX_N) out.push(`${where}: n must be 1..${MAX_N}`);
    if (ns.has(x.n)) out.push(`${where}: duplicate n ${x.n} (an index is never reused)`);
    ns.add(x.n);
    if (!x.name?.trim()) out.push(`${where}: no name`);
    if (!KIND_ORDER.includes(x.kind)) out.push(`${where}: unknown kind ${x.kind}`);
    if (!x.icon) out.push(`${where}: no icon`);
    if (!x.clients.length) out.push(`${where}: no client`);
    if (x.suggests === "attack" && x.id !== "attack") out.push(`${where}: only the function Attack suggests the attack key`);
    if ((x.suggests === "hp_potion" || x.suggests === "mp_potion") && x.kind !== "potion") out.push(`${where}: only a potion suggests a potion key`);
  }
  for (const g of GENERIC_IDS) if (!ids.has(g)) out.push(`the generic entry ${g} is missing`);
  return out;
}

/** "(Classic)" for an item of the other client, else null (spec 4.1, 7.4) */
export const clientLabel = (x: CatalogItem, client: GameClient): string | null =>
  (x.clients.includes(client) ? null : `(${x.clients.map((c) => CLIENT_WORD[c]).join(" / ")})`);

/** a catalog item's note in the picker ("(Classic)", "reference only", "MP: not used") */
export function itemNote(x: CatalogItem, client: GameClient = "cosmic"): string | null {
  const other = clientLabel(x, client);
  if (other) return other;
  if (x.kind === "skill" || x.kind === "buff") return "reference only";
  if (x.suggests === "mp_potion") return "MP: not used";
  return null;
}

export interface ItemGroup { key: string; title: string; items: CatalogItem[] }

/** The picker's category filter (owner, 2026-12-09): All, or one item kind. Derived from each entry's `kind` (the
    catalog's own metadata), never from its id or name. An entry of kind "other" is under All only. */
export type PickerCategory = "all" | Exclude<ItemKind, "other">;
export const PICKER_CATEGORIES: readonly { key: PickerCategory; label: string }[] = [
  { key: "all", label: "All" }, { key: "skill", label: "Skills" }, { key: "potion", label: "Potions" }, { key: "buff", label: "Buffs" },
  { key: "function", label: "Functions" },
];

/** The picker's groups: game functions, potions, skills, buffs, "Other" (the generic entries and other items), then
    "Other client" (the other client's items, labels like any other; spec 7.3). Retired entries are never offered. Search
    by name (or a group title). `category` keeps the entries of one kind in those same groups (the generic "Other skill"
    stays in "Other", an item of the other client in "Other client"); search and category combine. */
export function searchItems(c: ItemCatalog, query: string, client: GameClient = "cosmic", category: PickerCategory = "all"): ItemGroup[] {
  const q = query.trim().toLowerCase();
  const out: ItemGroup[] = [];
  const offered = c.items.filter((x) => !x.retired && (category === "all" || x.kind === category));
  const mine = (x: CatalogItem) => x.clients.includes(client);
  const groups: { key: string; title: string; of: (x: CatalogItem) => boolean }[] = [
    ...KIND_ORDER.filter((k) => k !== "other").map((k) => ({ key: k, title: KIND_TITLE[k], of: (x: CatalogItem) => mine(x) && x.kind === k && !GENERIC_IDS.includes(x.id) })),
    { key: "other", title: KIND_TITLE.other, of: (x: CatalogItem) => mine(x) && (x.kind === "other" || GENERIC_IDS.includes(x.id)) },
    { key: "other-client", title: "Other client", of: (x: CatalogItem) => !mine(x) },
  ];
  for (const g of groups) {
    const all = offered.filter(g.of);
    const items = !q || g.title.toLowerCase().includes(q) ? all : all.filter((x) => x.name.toLowerCase().includes(q));
    if (items.length) out.push({ key: g.key, title: g.title, items });
  }
  return out;
}
