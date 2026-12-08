/* The wizard steps that need no calibration session: Welcome, Game connection, Map, Keys and the Final check. Each
   only shows existing state and sends existing commands (capture.connect, map.detect, map.choose through MapChooser,
   map.change, settings.set + farm.save, farm.potion). */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useEffect, useState, type ReactNode } from "react";
import { CircleCheck, Gamepad2, KeyRound, MapPin, Monitor, Plug, Save, Search, ShieldAlert, Unplug } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/badge";
import { Field, Input } from "@/components/ui/input";
import { SelectInput } from "@/components/ui/select";
import { useCtl } from "@/components/controls";
import { freshness } from "@/components/status";
import { act, send } from "@/bridge/client";
import { useApp, useNow, usePages, useSnapshot } from "@/bridge/hooks";
import type { AppInfo } from "@/bridge/types";
import { MapChooser } from "@/screens/chooser";
import { normalizeSmartPatrol, potionPct } from "@/screens/farming-model";
import { F12_RESERVED, PART_EXAMPLES, STEP_IDS, STEP_TITLES, itemsOf, keysNote, type ObState, type StepId } from "./model";
import { Examples, ItemList, Note } from "./parts";
import { MinimapFallback } from "./character";

export interface StepProps { s: ObState | null; compact: boolean; go: (step: StepId) => void }

const CLIENT_SOURCE: Record<string, string> = { automatic: "found automatically", manual: "chosen in Settings", lab: "lab launcher" };

function clientText(c: ObState["client"]): string {
  if (!c) return "Shown once the app reports it.";
  if (!c.client) return c.size ? `Not identified: the game window is ${c.size[0]} x ${c.size[1]}.` : "Not identified yet: the game window has not been measured.";
  const how = c.source ? CLIENT_SOURCE[c.source] ?? c.source : "";
  return `${c.label}${how ? ` (${how}` : ""}${c.size ? `${how ? ", " : " ("}window ${c.size[0]} x ${c.size[1]})` : how ? ")" : ""}`;
}

function Section({ title, icon, description, children, actions }: { title: string; icon?: any; description?: ReactNode; children?: ReactNode; actions?: ReactNode }) {
  return (
    <Card as="section" className="ob-card">
      <CardHeader icon={icon} title={title} description={description} actions={actions} level={3} />
      {children}
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------ welcome
export function WelcomeStep({ s }: StepProps) {
  const marks = new Map((s?.steps ?? []).map((x) => [x.id, x.level]));
  return (
    <div className="ob-stack">
      <Section title="Set up the bot for your character" icon={Gamepad2}
        description="A few short steps: the bot learns your character, your bars and your keys, and checks that it can see the game.">
        <ol className="ob-overview">
          {STEP_IDS.filter((id) => id !== "welcome").map((id) => (
            <li key={id}><span>{STEP_TITLES[id]}</span>
              {marks.get(id) === "required" && <span className="ob-level" data-level="required">Required</span>}
              {marks.get(id) === "recommended" && <span className="ob-level" data-level="recommended">Recommended</span>}</li>
          ))}
        </ol>
      </Section>
      <Section title="Before you start" icon={Monitor}>
        <ul className="ob-list">
          <li>Start the game and log in. Leave the game window at its normal size.</li>
          <li>Stand on the map you want to farm, with the minimap open.</li>
          <li>You can stop here and come back later: Settings has "Open setup".</li>
        </ul>
      </Section>
      <Note icon={ShieldAlert} tone="accent">The setup never presses a key in the game. Press F12 at any time to stop everything (emergency stop).</Note>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ connection
export function ConnectionStep({ s }: StepProps) {
  const app = useApp(); const snap = useSnapshot(); const ctl = useCtl(); const now = useNow(1000);
  const main = s?.phase === "main";
  const detected = app?.maps.find((m) => m.detected) ?? null;
  const fresh = main ? freshness(snap, now) : null;
  const tone = fresh?.kind === "live" ? "success" : fresh?.kind === "stale" || fresh?.kind === "silent" ? "stale" : "neutral";
  const freshText: Record<string, string> = { live: "Live picture", stale: "Stale picture", silent: "No update", not_connected: "Not connected", no_data: "Waiting for a picture" };
  return (
    <div className="ob-stack">
      <Section title="Game client" icon={Monitor} description="Identified by the game window's size: 800 x 600 is Cosmic, 1366 x 768 is Classic. It never decides whether keys may be pressed.">
        <p className="ob-fact">{clientText(s?.client ?? null)}</p>
      </Section>
      {main ? (
        <Section title="Connection" icon={Plug}
          description="Connect lets the bot watch the game window. It sends no key."
          actions={ctl && <Button size="sm" variant={ctl.connected ? "secondary" : "primary"} icon={ctl.connected ? Unplug : Plug}
            disabled={ctl.farming} tip={ctl.farming ? "Stop farming first." : null} onClick={ctl.toggleConn}>{ctl.connected ? "Disconnect" : "Connect"}</Button>}>
          <div className="ob-row">
            <StatusBadge tone={snap?.view.capturing ? "success" : "neutral"}>{snap?.view.capturing ? "Connected" : "Not connected"}</StatusBadge>
            {fresh && <StatusBadge tone={tone}>{freshText[fresh.kind] ?? fresh.kind}</StatusBadge>}
          </div>
          {fresh?.text && <p className="ob-muted">{fresh.text}</p>}
          <ItemList items={itemsOf(s, "connection")} />
        </Section>
      ) : (
        <Section title="Connection" icon={Plug} description="The bot connects to the game after you open your map (next step).">
          <p className="ob-muted">To check now which map the game shows, use Find my map. It looks at the game window once; it sends no key.</p>
          <div className="ob-row">
            <Button size="sm" variant="secondary" icon={Search} onClick={() => void act("Find my map", "map.detect")}>Find my map</Button>
            {detected && <StatusBadge tone="success" icon={MapPin}>The game shows {detected.name}</StatusBadge>}
          </div>
        </Section>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ map
export function MapStep({ s, compact }: StepProps) {
  const app = useApp(); const snap = useSnapshot();
  if (s?.phase !== "main") {
    return (
      <div className="ob-stack">
        <Note icon={MapPin}>Open the minimap in the game so its title is visible, then choose your map and open the bot with it. The next steps need the open map.</Note>
        <div className="ob-split" data-compact={compact ? "true" : undefined}>
          <div className="ob-chooser">{app ? <MapChooser app={app as AppInfo} /> : <p className="ob-muted">Loading the maps...</p>}</div>
          <Examples ids={PART_EXAMPLES.map} title="What the game should show" />
        </div>
      </div>
    );
  }
  const ident = snap?.map_identity ?? null;
  const minimap = itemsOf(s, "map").find((i) => i.id === "minimap");
  return (
    <div className="ob-stack">
      <Section title="Your map" icon={MapPin} description="The bot reads the map from the minimap's title. The minimap must stay open."
        actions={<Button size="sm" variant="secondary" onClick={() => void act("Change map", "map.change")}>Change map</Button>}>
        {ident && <p className="ob-fact">{ident.label ?? "Not recognised"}{ident.reason ? ` - ${ident.reason}` : ""}</p>}
        <ItemList items={itemsOf(s, "map")} />
      </Section>
      {minimap?.status === "action_required" && <MinimapFallback compact={compact} />}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ keys
const NO_POTION = "";

export function KeysStep({ s }: StepProps) {
  const pages = usePages(); const ctl = useCtl();
  const d = pages?.farming as any;
  const sp = normalizeSmartPatrol(d?.smart_patrol);
  const keys: string[] = Array.isArray(d?.keys) ? d.keys.filter((k: unknown): k is string => typeof k === "string") : [];
  const current: string | null = typeof d?.combat?.attack_key === "string" ? d.combat.attack_key : null;
  const [attack, setAttack] = useState<string>(current ?? "");
  const [pkey, setPkey] = useState<string>(sp?.potion?.key ?? NO_POTION);
  const [pct, setPct] = useState<string>(String(sp?.potion?.pct ?? 50));
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (current !== null) setAttack(current); }, [current]);
  useEffect(() => { if (sp?.potion) { setPkey(sp.potion.key); setPct(String(sp.potion.pct)); } }, [sp?.potion?.key, sp?.potion?.pct]);  // eslint-disable-line react-hooks/exhaustive-deps
  const running = !!ctl?.farming || !!sp?.running;
  const pctValue = potionPct(pct);
  const saveAttack = async () => {
    setBusy(true);
    try {
      if (attack !== current && !(await act("Attack key", "settings.set", { name: "attack_key", value: attack })).ok) return;
      await new Promise((r) => setTimeout(r, 150));              // the setting is applied before saving (as Farming does)
      await act("Save keys", "farm.save");
    } finally { setBusy(false); void send("onboarding.state"); }
  };
  const savePotion = async () => {
    if (pctValue == null) return;
    setBusy(true);
    try { await act("HP potion", "farm.potion", { key: pkey, pct: pctValue }); } finally { setBusy(false); void send("onboarding.state"); }
  };
  if (!d) return <p className="ob-muted">The keys show once the bot's data arrives.</p>;
  const why = running ? "Stop farming first." : null;
  return (
    <div className="ob-stack">
      <Section title="Attack key" icon={KeyRound} description="The key your character attacks with in the game.">
        <div className="ob-form">
          <Field label="Attack key" htmlFor="ob-attack-key">
            <SelectInput id="ob-attack-key" label="Attack key" value={attack} onChange={setAttack} disabled={running || busy}
              options={(keys.length ? keys : current ? [current] : []).map((k) => ({ value: k, label: k }))} />
          </Field>
          <Button size="sm" variant="primary" icon={Save} disabled={running || busy || !attack} tip={why} onClick={() => void saveAttack()}>Save attack key</Button>
        </div>
      </Section>
      <Section title="HP potion" icon={KeyRound} description="The key of your HP potion and the HP level at which the bot drinks it. MP potions are not used.">
        {sp ? (
          <div className="ob-form">
            <Field label="Potion key" htmlFor="ob-potion-key">
              <SelectInput id="ob-potion-key" label="Potion key" value={pkey} onChange={setPkey} disabled={running || busy}
                options={[{ value: NO_POTION, label: "No HP potion" }, ...sp.potionKeys.map((k) => ({ value: k, label: k }))]} />
            </Field>
            <Field label="Drink below (%)" htmlFor="ob-potion-pct" error={pctValue == null ? "From 1 to 95 %." : null}>
              <Input id="ob-potion-pct" type="number" min={1} max={95} value={pct} disabled={running || busy || pkey === NO_POTION}
                onChange={(e) => setPct(e.target.value)} />
            </Field>
            <Button size="sm" variant="primary" icon={Save} disabled={running || busy || pctValue == null} tip={why} onClick={() => void savePotion()}>Save HP potion</Button>
          </div>
        ) : <p className="ob-muted">The potion settings show once the bot's data arrives.</p>}
      </Section>
      <Note icon={ShieldAlert} tone="accent">{F12_RESERVED}</Note>
      <Note>{keysNote(sp?.potion?.label ?? null)}</Note>
      <ItemList items={itemsOf(s, "keys")} />
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ final
export function FinalStep({ s, go }: StepProps) {
  if (!s) return null;
  const fixLabel = (id: StepId) => `Fix this: ${STEP_TITLES[id]}`;
  const groups: [string, (l: string) => boolean][] = [["Required", (l) => l === "mandatory"], ["Recommended", (l) => l === "recommended"], ["Optional", (l) => l === "optional"]];
  return (
    <div className="ob-stack">
      {s.completed && s.canFinish && <Note icon={CircleCheck} tone="accent">Setup complete. You can start Smart Patrol from the Dashboard.</Note>}
      {s.phase !== "main" && <Note>The final check needs your map open and the game connected.</Note>}
      {groups.map(([title, pick]) => {
        const items = s.items.filter((i) => pick(i.level));
        return items.length ? (
          <Section key={title} title={title} description={title === "Required" ? "Finish is possible when no required part needs action and your character head, feet, HP bar and MP bar are ready. Other parts not checked yet do not block Finish; Smart Patrol checks them again at Start." : undefined}>
            <ItemList items={items} onFix={go} fixLabel={fixLabel} />
          </Section>
        ) : null;
      })}
    </div>
  );
}
