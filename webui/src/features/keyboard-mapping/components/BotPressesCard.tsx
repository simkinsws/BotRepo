/* "The bot presses" (spec revision 3, 7.1): the only keys the bot ever presses. Attack and HP potion are KEYS (the
   user's label on a key is a reference only, never a verification of the game's binding); WHEN each is used comes from page data (Farming switches,
   approvals). Fixed movement and jump keys, the reserved F12 and the MP potion (its line from its status, 0.1.6 key scope
   P1: the Farming page's capability state) are shown, never edited. */
import { type ChangeEvent } from "react";
import { Lock, Pencil, PowerOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { type Problem, keyText, whenUsed } from "../state/characterKeys";
import { codeOf } from "../state/backendKeys";
import { itemsById } from "../state/itemCatalog";
import { useKeys } from "../state/keysPageStore";
import { ItemName, KeyCap, Note } from "./itemParts";

const pick = (list: Problem[], codes: (c: string) => boolean) => list.filter((p) => codes(p.code));

export function BotPressesCard() {
  const { state, dispatch, d } = useKeys();
  const { draft, page, received } = state;
  const block = d.blocked;
  const ids = itemsById(received.catalog);
  const attackCode = codeOf(draft.attack_key);
  const attackItem = attackCode ? ids.get(draft.items[attackCode] ?? "") : undefined;
  const hpCode = draft.hp_potion_key ? codeOf(draft.hp_potion_key) : null;
  const hpItem = hpCode ? ids.get(draft.items[hpCode] ?? "") : undefined;
  const atk = whenUsed("attack", page.status);
  const hp = whenUsed("hp_potion", page.status);
  const mp = whenUsed("mp_potion", page.status);
  const { errors, advisories } = d.check;
  const atkErrors = pick(errors, (c) => c === "attack-key" || c === "attack-label");
  const hpErrors = pick(errors, (c) => c === "hp-key" || c === "hp-level" || c === "role-conflict");
  const conflict = errors.some((p) => p.code === "role-conflict");
  const select = (code: string | null) => code && dispatch({ type: "select", code });
  const onPct = (e: ChangeEvent<HTMLInputElement>) => dispatch({ type: "hp/pct", value: e.target.value === "" ? Number.NaN : Math.round(Number(e.target.value)) });
  const roleKey = (role: "attack" | "hp_potion") => dispatch({ type: "dialog", dialog: { kind: "roleKey", role } });

  // before the bot's data arrives no value is shown (the draft holds the defaults, not your keys) and nothing is editable
  if (!page.loaded) {
    return (
      <Card as="section" className="km-roles" aria-labelledby="km-roles-title" data-loading="true">
        <h2 id="km-roles-title" className="km-card-label">The bot presses</h2>
        <ul className="km-roles__list">
          {["Attack", "HP potion"].map((label) => (
            <li key={label} className="km-role">
              <span className="km-role__label">{label}</span>
              <span className="km-role__key"><span className="km-role__skeleton km-role__skeleton--key" aria-hidden="true" /></span>
              <span className="km-role__actions"><Button size="sm" icon={Pencil} disabled tip={block}>Change</Button></span>
              <div className="km-role__notes"><span className="km-role__skeleton" aria-hidden="true" /></div>
            </li>
          ))}
          <li className="km-role km-role--static">
            <span className="km-role__label">Reserved</span>
            <span className="km-role__value"><Lock aria-hidden="true" />F12 emergency stop</span>
          </li>
        </ul>
      </Card>
    );
  }

  return (
    <Card as="section" className="km-roles" aria-labelledby="km-roles-title">
      <h2 id="km-roles-title" className="km-card-label">The bot presses</h2>
      <ul className="km-roles__list">
        <li className="km-role" data-used={atk.used}>
          <span className="km-role__label">Attack</span>
          <button type="button" className="km-role__key" onClick={() => select(attackCode)} aria-label={`Attack key ${keyText(draft.attack_key)}: show it on the keyboard`}>
            <KeyCap name={draft.attack_key} tone={conflict || atkErrors.length ? "conflict" : "bot"} />
          </button>
          <span className="km-role__actions">
            <Button size="sm" icon={Pencil} disabled={!!block} tip={block} onClick={() => roleKey("attack")}>Change</Button>
          </span>
          <div className="km-role__notes">
            <p className="km-role__line">your label: {attackItem ? <ItemName item={attackItem} kind={false} client={page.client} /> : <span className="km-muted">none</span>}</p>
            <p className="km-role__when" data-used={atk.used}>{atk.text}</p>
            {atkErrors.map((p) => <Note key={p.code} tone="danger">{p.text}</Note>)}
            {pick(advisories, (c) => c.startsWith("attack-on-")).map((p) => <Note key={p.code} tone="warning">{p.text}</Note>)}
          </div>
        </li>
        <li className="km-role" data-used={!!hpCode && hp.used}>
          <span className="km-role__label">HP potion</span>
          {hpCode
            ? <button type="button" className="km-role__key" onClick={() => select(hpCode)} aria-label={`HP potion key ${keyText(draft.hp_potion_key)}: show it on the keyboard`}>
                <KeyCap name={draft.hp_potion_key} tone={conflict || hpErrors.some((p) => p.code === "hp-key") ? "conflict" : "bot"} />
              </button>
            : <span className="km-role__key"><KeyCap name="" /></span>}
          <span className="km-role__actions">
            <Button size="sm" icon={Pencil} disabled={!!block} tip={block} onClick={() => roleKey("hp_potion")}>{hpCode ? "Change" : "Choose key"}</Button>
            {hpCode && <Button size="sm" icon={PowerOff} disabled={!!block} tip={block ?? "Turn the HP potion key off: the bot then drinks no potion."}
              onClick={() => dispatch({ type: "role", role: "hp_potion", name: "" })}>Off</Button>}
          </span>
          <div className="km-role__notes">
            {hpCode ? <>
              <p className="km-role__line">your label: {hpItem ? <ItemName item={hpItem} kind={false} client={page.client} /> : <span className="km-muted">none</span>}</p>
              <label className="km-role__line km-role__pct">
                drink below
                <Input type="number" inputMode="numeric" min={page.rules.minHpPct + 1} max={page.rules.maxHpPct} step={1}
                  value={Number.isFinite(draft.hp_potion_pct) ? draft.hp_potion_pct : ""} onChange={onPct} disabled={!!block}
                  aria-invalid={hpErrors.some((p) => p.code === "hp-level") || undefined} aria-label="Drink one HP potion below this HP percentage" />
                % HP
              </label>
              <p className="km-role__when" data-used={hp.used}>{hp.text}</p>
            </> : <p className="km-role__when" data-used="false">No HP potion key: the bot drinks no potion.</p>}
            {hpErrors.map((p) => <Note key={p.code} tone="danger">{p.text}</Note>)}
            {pick(advisories, (c) => c === "hp-on-other").map((p) => <Note key={p.code} tone="warning">{p.text}</Note>)}
          </div>
        </li>
        <li className="km-role km-role--static">
          <span className="km-role__label">Fixed</span>
          <span className="km-role__value"><Lock aria-hidden="true" />Arrows · Jump {keyText(page.rules.fixedJump)}</span>
          <div className="km-role__notes">
            <p className="km-role__when" data-used="true">Fixed in this version</p>
            {pick(advisories, (c) => c === "jump-key").map((p) => <Note key={p.code} tone="warning">{p.text}</Note>)}
          </div>
        </li>
        <li className="km-role km-role--static">
          <span className="km-role__label">Reserved</span>
          <span className="km-role__value"><Lock aria-hidden="true" />F12 emergency stop</span>
        </li>
        {/* round 4 R3-m1: the status text as is and its real used state (the static row's CSS greys only an unused one) */}
        <li className="km-role km-role--static" data-used={mp.used}>
          <span className="km-role__label">MP potion</span>
          <span className="km-role__value">{mp.text}</span>
        </li>
      </ul>
    </Card>
  );
}
