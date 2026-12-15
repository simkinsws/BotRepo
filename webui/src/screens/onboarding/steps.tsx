/* The wizard steps that need no calibration session: Welcome, Game connection, Map, Keys and the Final check. Each
   only shows existing state and sends existing commands (capture.connect, map.detect, map.choose through MapChooser,
   map.change; the Keys step: the Keyboard Mapping editor's keys.* commands). */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { CircleCheck, Gamepad2, MapPin, Monitor, Plug, RotateCcw, Save, Search, ShieldAlert, Unplug } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/badge";
import { Dialog } from "@/components/ui/dialog";
import { useCtl } from "@/components/controls";
import { freshness } from "@/components/status";
import { act, send } from "@/bridge/client";
import { useApp, useNow, useSnapshot } from "@/bridge/hooks";
import type { AppInfo } from "@/bridge/types";
import { MapChooser } from "@/screens/chooser";
import { KeysEditorHost, useLeaveWithoutSaving } from "@/screens/keyboard";
import { useKeys } from "@/features/keyboard-mapping/state/keysPageStore";
import { F12_RESERVED, MINIMAP_NOT_FOUND, PART_EXAMPLES, STEP_IDS, STEP_TITLES, customerItem, itemsOf, mapIdentityText, pictureBadge,
  showFeetDetails, CLASSIC_RECOGNITION_NOTE, CLASSIC_KEY_IMPORT_NOTE, type ObState, type StepId } from "./model";
import { Examples, ItemList, Note } from "./parts";
import { MinimapFallback } from "./character";

export interface StepProps { s: ObState | null; compact: boolean; go: (step: StepId) => void }

const CLIENT_SOURCE: Record<string, string> = { automatic: "found automatically", manual: "chosen in Settings", lab: "detected automatically" };

/** U-1 (W1): what to do when the client is not identified */
export const CLIENT_HELP = "Leave the game window at its normal size (Cosmic 800 x 600, Classic 1366 x 768), or choose the client in Settings > Game client.";

export function clientText(c: ObState["client"]): string {
  if (!c) return "Shown once the app reports it.";
  if (!c.client) return (c.size ? `Not identified: the game window is ${c.size[0]} x ${c.size[1]}. ` : "Not identified yet: the game window has not been measured. ") + CLIENT_HELP;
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
      <Note icon={ShieldAlert} tone="accent">The setup never presses a key in the game. Press F12 during a run to stop it at once (emergency stop).</Note>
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
  const picture = pictureBadge(fresh?.kind);            // owner S2 UX 3: no second badge repeating the connection
  return (
    <div className="ob-stack">
      <Section title="Game client" icon={Monitor} description="Identified by the game window's size: 800 x 600 is Cosmic, 1366 x 768 is Classic.">
        <p className="ob-fact">{clientText(s?.client ?? null)}</p>
      </Section>
      {main ? (
        <Section title="Connection" icon={Plug}
          description="Connect lets the bot watch the game window. It sends no key."
          actions={ctl && <Button size="sm" variant={ctl.connected ? "secondary" : "primary"} icon={ctl.connected ? Unplug : Plug}
            disabled={ctl.farming} tip={ctl.farming ? "Stop farming first." : null} onClick={ctl.toggleConn}>{ctl.connected ? "Disconnect" : "Connect"}</Button>}>
          <div className="ob-row">
            <StatusBadge tone={snap?.view.capturing ? "success" : "neutral"}>{snap?.view.capturing ? "Connected" : "Not connected"}</StatusBadge>
            {picture && <StatusBadge tone={tone}>{picture}</StatusBadge>}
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
        <Note icon={MapPin}>Open the minimap in the game so its title is visible, then choose your map and open the bot with it. The next steps need the open map, then Connect to the game.</Note>
        <div className="ob-split" data-compact={compact ? "true" : undefined}>
          <div className="ob-chooser">{app ? <MapChooser app={app as AppInfo} /> : <p className="ob-muted">Loading the maps...</p>}</div>
          <Examples ids={PART_EXAMPLES.map} title="What the game should show" />
        </div>
      </div>
    );
  }
  const identText = mapIdentityText(snap?.map_identity, showFeetDetails(app));   // owner S2 UX 4: plain words
  const minimap = itemsOf(s, "map").find((i) => i.id === "minimap");
  const connected = !!snap?.view.capturing;
  // fix round item 5: the card for a NOT-FOUND minimap only (readiness._minimap's reason on a current picture), never
  // for another not_verified state such as "Minimap not checked yet" (no current picture)
  const notFound = minimap?.status === "not_verified" && connected && MINIMAP_NOT_FOUND.test(minimap.reason);
  return (
    <div className="ob-stack">
      {/* U-3 (W1): the next steps take pictures of the game: Connect is offered here, never done by itself */}
      {!connected && <Note icon={Plug} tone="warning">
        <span>Connect to the game next: the following steps take pictures of the game window. Connect sends no key.</span>
        <span className="ob-actions"><Button size="sm" variant="primary" icon={Plug} onClick={() => void act("Connect", "capture.connect")}>Connect</Button></span>
      </Note>}
      <Section title="Your map" icon={MapPin} description="The bot reads the map from the minimap's title. The minimap must stay open."
        actions={<Button size="sm" variant="secondary" onClick={() => void act("Change map", "map.change")}>Change map</Button>}>
        {s.client?.client === "classic" && <Note tone="accent">{CLASSIC_RECOGNITION_NOTE}</Note>}
        {identText && <p className="ob-fact">{identText}</p>}
        <ItemList items={itemsOf(s, "map")} />
      </Section>
      {/* R-11 (W1): also when the automatic detection did not find it on a picture of the connected game */}
      {(minimap?.status === "action_required" || notFound) &&
        <MinimapFallback compact={compact} notFound={notFound} />}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ keys

/* The Keys step embeds the Keyboard Mapping editor (spec 7.6, C-8): the same editor as the page, with its own Save
   (keys.save); the old settings.set / farm.save / farm.potion Save is gone (K-7 refuses them while the character's keys
   file exists). Leaving the step with unsaved keys asks once (leaveKeys, the decided default): "Stay and save" (primary,
   and Escape) or "Continue without saving". Neither saves. "Continue without saving" also drops this editor's own kept
   draft (draftKeeper, MAJOR-2 / N-1), so it does not come back on the next visit; a draft still shown on the Keyboard
   Mapping screen under the wizard is not touched; the saved keys stay as they are. */
let keysGuard: (() => Promise<boolean>) | null = null;
/** Before leaving the Keys step (Next, Back, another step, Close): true = leave. */
export const leaveKeys = (): Promise<boolean> => (keysGuard ? keysGuard() : Promise.resolve(true));

function KeysLeaveQuestion() {
  const { d } = useKeys();
  const leaveWithoutSaving = useLeaveWithoutSaving();
  const dirty = useRef(d.dirty);
  dirty.current = d.dirty;
  const [answer, setAnswer] = useState<((leave: boolean) => void) | null>(null);
  const stay = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    keysGuard = () => (dirty.current ? new Promise<boolean>((resolve) => setAnswer(() => resolve)) : Promise.resolve(true));
    return () => { keysGuard = null; };
  }, []);
  const reply = (leave: boolean) => {
    if (leave) leaveWithoutSaving();
    answer?.(leave);
    setAnswer(null);
    // stay: the focus goes to Save (the editor's action bar); the user saves, nothing is saved for them
    if (!leave) requestAnimationFrame(() => document.querySelector<HTMLButtonElement>('.ob-shell .km-actionbar button[data-ds-variant="primary"]')?.focus());
  };
  if (!answer) return null;
  const n = d.changes.length;
  return (
    <Dialog size="sm" title="Your keys are not saved" onClose={() => reply(false)} initialFocus={stay}
      description={`${n} unsaved change${n === 1 ? "" : "s"}. If you continue, the bot keeps using your saved keys.`}
      footer={<>
        <Button onClick={() => reply(true)}>Continue without saving</Button>
        <Button ref={stay} variant="primary" icon={Save} onClick={() => reply(false)}>Stay and save</Button>
      </>} />
  );
}

const keysStatus = (text: string, retry?: () => void) => (
  <div className="ob-stack">
    <p className="ob-muted">{text}</p>
    {retry && <div><Button size="sm" variant="secondary" icon={RotateCcw} onClick={retry}>Try again</Button></div>}
  </div>
);

export function KeysStep({ s }: StepProps) {
  return (
    <div className="ob-stack">
      {s?.client?.client === "classic" && <Note tone="accent">{CLASSIC_KEY_IMPORT_NOTE}</Note>}
      <KeysEditorHost variant="wizard" status={keysStatus} onSaved={() => void send("onboarding.state")}><KeysLeaveQuestion /></KeysEditorHost>
      <Note icon={ShieldAlert} tone="accent">{F12_RESERVED}</Note>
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
          <Section key={title} title={title} description={title === "Required" ? "Finish is possible when no required part needs action or is unavailable, and your character head, feet, HP bar and MP bar are ready. Other parts not checked yet do not block Finish; Smart Patrol checks them again at Start." : undefined}>
            <ItemList items={items.map(customerItem)} onFix={go} fixLabel={fixLabel} />
          </Section>
        ) : null;
      })}
    </div>
  );
}
