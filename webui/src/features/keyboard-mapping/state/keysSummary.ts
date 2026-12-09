/* The character's keys as other screens show them (spec 7.6, C-8): Farming's and Settings' read-only rows, from K-5's
   page fields (msbot/ui/page_data.py: farming.combat.attack_key / keys_note, settings.bot.attack_key / keys_note,
   farming.smart_patrol.potion). The keys are changed on the Keyboard Mapping page only. While the character's keys file
   is unreadable K-5 sends no key (null) and its note: the row shows that note, NEVER a key. */
import { keyText } from "./characterKeys";

/** where the keys are changed (the sidebar entry; the rows are not links) */
export const EDIT_HINT = "Edit in Keyboard Mapping (sidebar)";
/** when K-5 sent neither a key nor its note */
export const NOT_SHOWN = "Not shown: the bot did not send it";

/** a row's text, and whether it is a warning (no key shown) */
export interface KeysRow { text: string; warn: boolean }

/** the attack key K-5 shows, or its "could not be read" note */
export function attackRow(attackKey: unknown, keysNote: unknown): KeysRow {
  if (typeof attackKey === "string" && attackKey) return { text: keyText(attackKey), warn: false };
  return { text: typeof keysNote === "string" && keysNote ? keysNote : NOT_SHOWN, warn: true };
}

/** the HP potion Smart Patrol would use on its map (null: not shown; the page then shows K-5's map_refusal) */
export function potionRow(p: { key: string; pct: number } | null): KeysRow | null {
  if (!p) return null;
  return { text: p.key ? `${keyText(p.key)} below ${p.pct} % HP` : "No HP potion", warn: false };
}
