/* "Selected key" (spec revision 3, 7.1 / 7.4): the user's label for the selected key (a reference, chosen by name; never
   a verification of the game's binding), what the bot does with that key (never a claim that an item or a skill is
   used), the role buttons for keys the role allows, and the key's own label errors. A role's messages (its status,
   conflicts, advisories) show once, in "The bot presses"; here a key in a conflict only turns its cap red. F12 never
   has a label. */
import { Bot, Eraser, Search, Target } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { type Problem, RESERVED_CODE, botUseText, codeText, itemName, roleOf, unavailableItems } from "../state/characterKeys";
import { backendOf } from "../state/backendKeys";
import { itemsById } from "../state/itemCatalog";
import { useKeys } from "../state/keysPageStore";
import { GoneItemName, ItemName, KeyCap, Note } from "./itemParts";

/** the problems "The bot presses" shows (BotPressesCard): not repeated here */
const ROLE_PROBLEM = (p: Problem) => ["attack-key", "attack-label", "hp-key", "hp-level", "role-conflict", "hp-on-other", "jump-key"].includes(p.code)
  || p.code.startsWith("attack-on-");

export function SelectedKeyCard() {
  const { state, dispatch, d } = useKeys();
  const { selected: code, draft, page, received } = state;
  const block = d.blocked;
  if (!code) {
    return (
      <Card as="section" className="km-selected" aria-labelledby="km-selected-title" data-loading={page.loaded ? undefined : "true"}>
        <h2 id="km-selected-title" className="km-card-label">Selected key</h2>
        <p className="km-selected__empty">Select a key on the keyboard: you see your label for it and what the bot does with it.</p>
      </Card>
    );
  }
  const id = draft.items[code];
  const gone = !!id && unavailableItems({ [code]: id }, received.catalog).length > 0;
  const x = gone ? undefined : itemsById(received.catalog).get(id ?? "");
  const role = roleOf(code, draft, page.rules);
  const name = backendOf(code);
  const reserved = code === RESERVED_CODE;
  const free = role !== "move" && role !== "jump" && !reserved;
  const canAttack = free && !!name && page.rules.allowedAttack.includes(name) && role !== "attack";
  const canHp = free && !!name && page.rules.allowedHp.includes(name) && role !== "hp_potion";
  const mine = d.check.errors.filter((p) => p.keys.includes(code));
  const errors = mine.filter((p) => !ROLE_PROBLEM(p));
  const advisories = d.check.advisories.filter((p) => p.keys.includes(code) && !ROLE_PROBLEM(p));
  const k = codeText(code);
  const roleKey = role === "attack" || role === "hp_potion";
  return (
    <Card as="section" className="km-selected" aria-labelledby="km-selected-title">
      <h2 id="km-selected-title" className="km-card-label">
        Selected key <KeyCap code={code} tone={mine.length ? "conflict" : roleKey ? "bot" : undefined} />
      </h2>
      {/* the user's label (left) and what the bot does with the key (right) when the card is wide enough: the
          stylesheet sets the two parts side by side under the keyboard, one above the other in a narrow card */}
      <div className="km-selected__body">
        <div className="km-selected__what">
          <div className="km-selected__row">
            <span className="km-selected__label">Your label</span>
            {reserved ? <span className="km-muted">never has a label</span>
              : gone ? <GoneItemName name={itemName(id!, received.catalog)} />
                : x ? <ItemName item={x} client={page.client} /> : <span className="km-muted">none</span>}
          </div>
          {gone && <Note tone="muted">The next Save drops it. Choose another item, or Clear.</Note>}
          {!reserved && (
            <div className="km-selected__actions">
              <Button size="sm" icon={Search} data-picker-anchor={`draft:${code}`} disabled={!!block} tip={block}
                onClick={() => dispatch({ type: "picker/open", target: "draft", code })}>Choose item…</Button>
              <Button size="sm" icon={Eraser} disabled={!!block || !id} tip={block ?? (id ? null : `${k} has no label.`)}
                onClick={() => dispatch({ type: "item", target: "draft", code, id: null })}>Clear</Button>
            </div>
          )}
        </div>
        <div className="km-selected__does">
          <p className="km-selected__bot" data-role={role ?? "none"}>
            <Bot aria-hidden="true" /><span>{botUseText(code, draft, page.rules, page.status, received.catalog, !roleKey)}</span>
          </p>
          {(canAttack || canHp) && (
            <div className="km-selected__roles">
              {canAttack && <Button size="sm" variant="ghost" icon={Target} disabled={!!block} tip={block}
                onClick={() => dispatch({ type: "role", role: "attack", name: name! })}>Use {k} as the attack key</Button>}
              {canHp && <Button size="sm" variant="ghost" icon={Target} disabled={!!block} tip={block}
                onClick={() => dispatch({ type: "role", role: "hp_potion", name: name! })}>Use {k} as the HP potion key</Button>}
            </div>
          )}
          {errors.map((p) => <Note key={p.code} tone="danger">{p.text}</Note>)}
          {advisories.map((p) => <Note key={p.code} tone="warning">{p.text}</Note>)}
        </div>
      </div>
    </Card>
  );
}
