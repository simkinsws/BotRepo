/* The named item catalog (spec revision 3.3, 4.1): the labels the user gives a key (what they use it for in their game;
   never a verification of the game's binding), by NAME, with an icon. PREVIEW:
   the real catalog is one JSON in the Python package, pushed to the page once per session (`keys.catalog`); the page
   uses the catalog it RECEIVES, never its own constant. MOCK_CATALOG below stands for such a received catalog: its
   names are placeholders pending the owner's list (A-5) and its icons are the original placeholder glyphs of
   components/icons.tsx (no game image). One catalog serves both clients; its version is client-neutral (`items.N`).

   Items are LABELS. `suggests` is used only for advisories and the import's "Use as" offers; it never changes what the
   bot presses. Every entry carries a permanent wire index `n` (1..9999), append-only and never reused: a removed entry
   stays in the catalog as `retired` (its name and icon are still shown on a key that holds it). An item of the other
   client stays a label, shown with "(Cosmic)" / "(Classic)". */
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

const C: readonly GameClient[] = ["cosmic"];
const item = (n: number, id: string, name: string, kind: ItemKind, icon: string, suggests: ItemSuggests = null): CatalogItem =>
  ({ n, id, name, kind, icon, suggests, clients: C });

/** MOCK (preview): stands for the catalog `keys.catalog` would push. Names are placeholders (A-5). */
export const MOCK_CATALOG: ItemCatalog = {
  version: "items.3",
  items: [
    item(1, "attack", "Attack", "function", "sword", "attack"),
    item(2, "jump", "Jump", "function", "jump"),
    item(3, "pick_up", "Pick up", "function", "hand"),
    item(4, "npc_chat", "NPC / Chat", "function", "chat"),
    item(5, "item_inventory", "Item inventory", "function", "backpack"),
    item(6, "skill_window", "Skill window", "function", "book"),
    item(7, "red_potion", "Red Potion", "potion", "potion-red", "hp_potion"),
    item(8, "orange_potion", "Orange Potion", "potion", "potion-orange", "hp_potion"),
    item(9, "white_potion", "White Potion", "potion", "potion-white", "hp_potion"),
    item(10, "blue_potion", "Blue Potion", "potion", "potion-blue", "mp_potion"),
    item(11, "mana_elixir", "Mana Elixir", "potion", "potion-purple", "mp_potion"),
    item(12, "lucky_seven", "Lucky Seven", "skill", "skill-burst"),
    { ...item(13, "double_stab", "Double Stab", "skill", "skill-ice"), retired: true },
    item(14, "dark_sight", "Dark Sight", "skill", "skill-swirl"),
    item(15, "haste", "Haste", "buff", "skill-flame"),
    item(16, "claw_booster", "Claw Booster", "buff", "skill-shield"),
    item(17, "other_skill", "Other skill", "skill", "zap"),
    item(18, "other_buff", "Other buff", "buff", "sparkles"),
    item(19, "other_potion", "Other potion", "potion", "flask"),
    item(20, "elixir", "Elixir", "other", "potion-gold"),
    // an item of the other client (a label like any other; listed last in the picker)
    { ...item(21, "power_guard", "Power Guard", "buff", "skill-shield"), clients: ["classic"] },
  ],
};

export const itemsById = (c: ItemCatalog): Map<string, CatalogItem> => new Map(c.items.map((x) => [x.id, x]));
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

/** The picker's groups: game functions, potions, skills, buffs, "Other" (the generic entries and other items), then
    "Other client" (the other client's items, labels like any other; spec 7.3). Retired entries are never offered. Search
    by name (or a group title). */
export function searchItems(c: ItemCatalog, query: string, client: GameClient = "cosmic"): ItemGroup[] {
  const q = query.trim().toLowerCase();
  const out: ItemGroup[] = [];
  const offered = c.items.filter((x) => !x.retired);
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
