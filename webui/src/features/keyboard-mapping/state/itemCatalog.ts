/* The named item catalog (spec revision 2, 4.1 "Item catalog"). PREVIEW: the structure is the proposal; the ENTRIES are
   MOCK data until the owner supplies the item names (A-5) and decides on icons (D-5). Every icon is an original
   placeholder glyph from components/icons.tsx: no game image is used.

   An item is a LABEL on a key. The bot never presses a key because of an item: its behaviour is defined only by the
   roles (characterKeys.ts). `role` says which bot role the item may fill (the page uses it for advisories and import
   suggestions, never to set a role by itself). The catalog is append-only within one version: the candidate save
   encoding (saveEncoding.ts) refers to entries by their position. */

export type ItemKind = "attack" | "skill" | "buff" | "potion" | "movement" | "other" | "app";
export type ItemRole = "attack" | "hp_potion" | "mp_potion" | "none";
export type GameClient = "cosmic" | "classic";

export interface CatalogItem {
  /** short slug, at most 24 characters */
  id: string;
  /** the game's name, as the owner supplies it */
  name: string;
  kind: ItemKind;
  /** a placeholder glyph id (icons.tsx) until the owner's icons are approved */
  icon: string;
  role: ItemRole;
  clients: readonly GameClient[];
}

export interface ItemCatalog {
  version: string;
  items: readonly CatalogItem[];
}

export const KIND_ORDER: readonly ItemKind[] = ["attack", "potion", "buff", "skill", "movement", "other", "app"];
export const KIND_TITLE: Readonly<Record<ItemKind, string>> = {
  attack: "Attack", skill: "Skill", buff: "Buff", potion: "Potion", movement: "Movement", other: "Other", app: "Bot",
};

/** id rule: lower-case slug, at most 24 characters */
export const ID_RULE = /^[a-z][a-z0-9_]{0,23}$/;

const item = (id: string, name: string, kind: ItemKind, icon: string, role: ItemRole = "none",
  clients: readonly GameClient[] = ["cosmic"]): CatalogItem => ({ id, name, kind, icon, role, clients });

/** MOCK entries (names to be replaced by the owner's list, A-5). The three generic entries let any key be labelled
    without a complete catalog; there are no free-text names. */
export const MOCK_CATALOG: ItemCatalog = {
  version: "mock-1",
  items: [
    item("basic_attack", "Attack", "attack", "sword", "attack"),
    item("lucky_seven", "Lucky Seven", "attack", "skill-burst", "attack"),
    item("dark_sight", "Dark Sight", "skill", "skill-swirl"),
    item("other_skill", "Other skill", "skill", "zap"),
    item("haste", "Haste", "buff", "skill-flame"),
    item("claw_booster", "Claw Booster", "buff", "skill-shield"),
    item("other_buff", "Other buff", "buff", "sparkles"),
    item("red_potion", "Red Potion", "potion", "potion-red", "hp_potion"),
    item("orange_potion", "Orange Potion", "potion", "potion-orange", "hp_potion"),
    item("white_potion", "White Potion", "potion", "potion-white", "hp_potion"),
    item("blue_potion", "Blue Potion", "potion", "potion-blue", "mp_potion"),
    item("mana_elixir", "Mana Elixir", "potion", "potion-purple", "mp_potion"),
    item("other_potion", "Other potion", "potion", "flask"),
    item("jump", "Jump", "movement", "jump"),
    item("pick_up", "Pick up", "other", "hand"),
    item("inventory", "Item inventory", "other", "backpack"),
    item("skill_window", "Skill window", "other", "book"),
    // the bot's own reserved key (F12): shown on the board, never placeable on a key
    item("emergency_stop", "Emergency stop", "app", "lock", "none", ["cosmic", "classic"]),
  ],
};

/** the generic entries every catalog must keep */
export const GENERIC_IDS: readonly string[] = ["other_skill", "other_buff", "other_potion"];

export const itemsById = (c: ItemCatalog): ReadonlyMap<string, CatalogItem> => new Map(c.items.map((x) => [x.id, x]));

/** an item may be placed on a key (the bot's own app entry may not) */
export const placeable = (x: CatalogItem): boolean => x.kind !== "app";

/** Catalog integrity: ids, kinds, roles, the generic entries, one app entry. Returns the problems (empty = valid). */
export function catalogProblems(c: ItemCatalog): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  if (!c.version) out.push("no catalog version");
  for (const x of c.items) {
    if (!ID_RULE.test(x.id)) out.push(`${x.id}: id is not a slug of at most 24 characters`);
    if (seen.has(x.id)) out.push(`${x.id}: duplicate id`);
    seen.add(x.id);
    if (!x.name.trim()) out.push(`${x.id}: no name`);
    if (!KIND_ORDER.includes(x.kind)) out.push(`${x.id}: unknown kind`);
    if (!["attack", "hp_potion", "mp_potion", "none"].includes(x.role)) out.push(`${x.id}: unknown role`);
    if ((x.role === "hp_potion" || x.role === "mp_potion") && x.kind !== "potion") out.push(`${x.id}: a potion role needs the potion kind`);
    if (x.role === "attack" && x.kind !== "attack") out.push(`${x.id}: the attack role needs the attack kind`);
    if (!x.clients.length) out.push(`${x.id}: no client`);
    if (!x.icon) out.push(`${x.id}: no icon`);
  }
  for (const g of GENERIC_IDS) if (!seen.has(g)) out.push(`${g}: generic entry missing`);
  if (c.items.filter((x) => x.kind === "app").length !== 1) out.push("exactly one app entry (the emergency stop)");
  return out;
}

export interface ItemGroup { kind: ItemKind; title: string; items: CatalogItem[] }

/** The item picker's list: placeable items of one client whose name (or kind) contains the query, grouped by kind in
    KIND_ORDER. Case and surrounding spaces are ignored. */
export function searchItems(c: ItemCatalog, query: string, client: GameClient = "cosmic"): ItemGroup[] {
  const q = query.trim().toLocaleLowerCase();
  const hit = (x: CatalogItem) => !q || x.name.toLocaleLowerCase().includes(q) || KIND_TITLE[x.kind].toLocaleLowerCase().includes(q);
  return KIND_ORDER.map((kind) => ({ kind, title: KIND_TITLE[kind],
    items: c.items.filter((x) => x.kind === kind && placeable(x) && x.clients.includes(client) && hit(x)) }))
    .filter((g) => g.items.length > 0);
}
