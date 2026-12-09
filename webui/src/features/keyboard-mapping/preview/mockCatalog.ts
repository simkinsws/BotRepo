/* PREVIEW ONLY: the stand-in for the catalog `keys.catalog` pushes (spec revision 3.3, 4.1), for the preview harness and
   the tests. Never imported by the app: the page uses the catalog it RECEIVES (state/itemCatalog.ts). Its names are
   placeholders pending the owner's list (A-5) and its icons are the original placeholder glyphs of components/icons.tsx
   (no game image). The app's build is checked to contain none of it (tests/keyboard-mapping-wiring.test.ts). */
import type { CatalogItem, GameClient, ItemCatalog, ItemKind, ItemSuggests } from "../state/itemCatalog";

const C: readonly GameClient[] = ["cosmic"];
const item = (n: number, id: string, name: string, kind: ItemKind, icon: string, suggests: ItemSuggests = null): CatalogItem =>
  ({ n, id, name, kind, icon, suggests, clients: C });

/** MOCK: stands for the catalog `keys.catalog` would push. Names are placeholders (A-5). */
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
