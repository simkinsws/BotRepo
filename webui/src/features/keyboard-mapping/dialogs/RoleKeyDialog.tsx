/* Change the attack key or the HP potion key (spec revision 3, 7.1 "[Change]"; the capture pattern of the earlier
   RebindDialog). Only the keys the backend allows for that role (page data) can be chosen: by pressing one while the
   capture area has the focus, or from the list. The capture is an ordinary React keydown on one element: no global
   hook, no synthetic input; repeats count once; F12 (the emergency stop) is never intercepted; Escape and Tab keep
   their dialog meaning. The change goes to the draft only. */
import { useRef, useState, type KeyboardEvent } from "react";
import { Check, Keyboard, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { AlertBanner } from "@/components/ui/feedback";
import { tip } from "@/components/ui/ds-context";
import { backendOf, codeOf } from "../state/backendKeys";
import { keyText } from "../state/characterKeys";
import { itemsById } from "../state/itemCatalog";
import { KEY_BY_ID } from "../state/keyboardLayout";
import { useKeys } from "../state/keysPageStore";
import { ItemName } from "../components/itemParts";

const WORDS = {
  attack: { title: "Change the attack key", role: "the attack key",
    what: "The bot presses this key in bursts to attack. Choose the key that holds Attack in your game." },
  hp_potion: { title: "Change the HP potion key", role: "the HP potion key",
    what: "The bot presses this key once when HP falls below your level. Choose the key that holds an HP potion in your game." },
} as const;

export function RoleKeyDialog({ role }: { role: "attack" | "hp_potion" }) {
  const { state, dispatch } = useKeys();
  const { draft, page, received } = state;
  const w = WORDS[role];
  const allowed = role === "attack" ? page.rules.allowedAttack : page.rules.allowedHp;
  const current = role === "attack" ? draft.attack_key : draft.hp_potion_key;
  const other = role === "attack" ? draft.hp_potion_key : draft.attack_key;
  const [picked, setPicked] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const area = useRef<HTMLDivElement>(null);
  const ids = itemsById(received.catalog);
  const close = () => dispatch({ type: "dialog", dialog: null });

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape" || e.key === "Tab") return;
    if (e.code === "F12") { setNote("F12 is the bot's emergency stop; it is never a bot key."); return; }
    if (e.repeat) { e.preventDefault(); return; }
    e.preventDefault();
    const name = backendOf(e.code);
    if (!name || !allowed.includes(name)) {
      setNote(`${KEY_BY_ID.get(e.code)?.name ?? e.key} cannot be ${w.role}. Choose one of the keys below.`);
      return;
    }
    setNote(null);
    setPicked(name);
  };
  const shown = picked ?? current;
  const item = (name: string) => { const c = codeOf(name); return c ? ids.get(draft.items[c] ?? "") : undefined; };
  const shownItem = shown ? item(shown) : undefined;
  const valid = !!picked && picked !== current;
  const clash = !!picked && picked === other;
  return (
    <Dialog size="lg" title={w.title} description={w.what} onClose={close} initialFocus={area} className="km-rolekey"
      footer={<>
        <Button onClick={close}>Cancel</Button>
        <Button variant="primary" icon={Check} disabled={!valid} tip={valid ? null : picked ? "This is the key already." : "Press or choose a key first."}
          onClick={() => { if (picked) dispatch({ type: "role", role, name: picked }); }}>
          {picked ? `Use ${keyText(picked)}` : "Use this key"}
        </Button>
      </>}>
      <div ref={area} className="km-capture km-rolekey__capture" tabIndex={0} role="textbox" aria-label={`Press the key for ${w.role}`}
        aria-describedby="km-rolekey-hint" onKeyDown={onKeyDown}>
        <Keyboard aria-hidden="true" className="km-rolekey__icon" />
        <span className="km-capture__key">{shown ? keyText(shown) : "Press a key"}</span>
        <span className="km-capture__hint" id="km-rolekey-hint">
          {shownItem ? <>In your game: <ItemName item={shownItem} kind={false} /></> : "Press a key while this area has the focus, or choose one below."}
        </span>
      </div>
      <div className="km-rolekey__list" role="group" aria-label={`Keys allowed for ${w.role}`}>
        {allowed.map((name) => {
          const x = item(name);
          return (
            <button key={name} type="button" className="km-rolekey__key" aria-pressed={name === shown}
              data-current={name === current ? "true" : undefined}
              {...tip(x ? `In your game: ${x.name}` : "No item set on this key")} onClick={() => { setNote(null); setPicked(name); }}>
              {keyText(name)}
              {x && <span className="km-rolekey__dot" aria-hidden="true" />}
            </button>
          );
        })}
      </div>
      <p className="km-meta">Keys with a dot hold an item in your game (as set on this page). The bot cannot use other keys for {w.role}.</p>
      {note && <AlertBanner tone="warning" icon={TriangleAlert} role="alert"><span>{note}</span></AlertBanner>}
      {clash && (
        <AlertBanner icon={TriangleAlert} role="alert">
          <span>{keyText(picked!)} is also {role === "attack" ? "the HP potion key" : "the attack key"}. Save stays disabled until each role has its own key.</span>
        </AlertBanner>
      )}
    </Dialog>
  );
}
