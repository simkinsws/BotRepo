/* Settings: an overview of what the bot is set to, the game client, the character profile and the lab-only R-B8
   diagnostics switch. */
/* eslint-disable @typescript-eslint/no-explicit-any */
import type { ReactNode } from "react";
import { ListChecks, MonitorCog, Plug, RotateCcw, Save, ScanSearch, ScrollText, Settings, UserRound } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { KV, Section, human, num, yes } from "@/components/common";
import { Switch } from "@/components/ui/switch";
import { ActionButton, ReplyNote, useCtl, useLatestMsg } from "@/components/controls";
import { act, confirmLocal, send } from "@/bridge/client";
import { Choice } from "@/screens/calibration/shared";
import { cn } from "@/lib/utils";
import { EDIT_HINT, type KeysRow, attackRow, potionRow } from "./keyboard";
import { setupProfileText } from "./dashboard/honesty";
import { automaticRangeText } from "./farming-model";

const MODE: Record<string, string> = { dry_run: "Practice (no keys are pressed)", movement_only: "Walk only", attack: "Walk + attack",
  smart_patrol: "Smart Patrol", smart_patrol_dry: "Smart Patrol - no keys (internal)" };

/* Game client: the app identifies it by the game window's size (msbot.client); the choice here overrides that.
   It changes how the game is read (minimap marker, map titles) - never whether keys may be pressed. */
const CLIENT_CHOICES: [string, string][] = [["auto", "Automatic (by window size)"], ["cosmic", "Cosmic (800x600)"], ["classic", "Classic (1366x768)"]];
const CLIENT_NAME: Record<string, string> = { cosmic: "Cosmic", classic: "Classic" };
const CLIENT_SOURCE: Record<string, string> = { automatic: "Automatic", manual: "Manual", lab: "Lab launcher" };

function identified(c: any): string {
  if (!c) return "Shown after the app reports it";
  if (!c.client) return c.size ? `Not identified - window ${c.size[0]}x${c.size[1]} (Classic rules until identified)`
    : "Not identified yet - connect to the game (Classic rules until then)";
  const how = CLIENT_SOURCE[c.source] ?? c.source;
  return `${CLIENT_NAME[c.client] ?? c.client} · ${how}${c.source === "automatic" && c.size ? ` (window ${c.size[0]}x${c.size[1]})` : ""}`;
}

function GameClientCard({ choice, c }: { choice: string | undefined; c: any }) {
  const ctl = useCtl();
  const lab = c?.source === "lab";
  return (
    <Section title="Game client" icon={MonitorCog} right={c?.client ? <Badge tone="ok">{CLIENT_NAME[c.client] ?? c.client}</Badge> : <Badge tone="info">Automatic</Badge>}>
      <KV rows={[["Identified", identified(c)]]} />
      <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px]">
        <span className="font-medium">Game client</span>
        <Choice label="Game client" value={choice ?? null} options={CLIENT_CHOICES} className="w-60"
          disabled={choice === undefined || lab || !!ctl?.farming}
          onChange={(v) => void act("Game client", "settings.set", { name: "game_client", value: v })} />
      </div>
      <div className="mt-1.5 text-[12px] text-faint">
        {lab ? "The lab launcher always reads the game as Cosmic." : ctl?.farming ? "Stop farming to change it."
          : "Automatic reads the game window's size: 800x600 = Cosmic, 1366x768 = Classic. Choose one only if it is identified wrongly. It never changes whether keys may be pressed."}
      </div>
    </Section>
  );
}

/* The character profile - ONE per data folder, independent of maps; restored at every start. Calibration uses the
   existing native dialog; saving it updates the profile (previous version backed up). */
/* R-10 (W1, owner decision 1): in a customer build "Calibrate character..." opens the setup wizard at its character
   step (onboarding.open, the wizard's own examples and checks); the developer calibration panel (calib.open) stays in
   development builds only. */
function CharacterCard({ ch, keys, hp, release }: { ch: any; keys: KeysRow; hp: KeysRow | null; release?: boolean }) {
  const when = (t: number | null) => (t ? new Date(t * 1000).toLocaleString() : "-");
  return (
    <Section title="Character" icon={UserRound} right={<Badge tone={ch?.calibrated ? (ch.in_use ? "ok" : "warn") : "info"}>
      {!ch ? "Not available" : !ch.calibrated ? "Not calibrated" : ch.in_use ? "In use" : "Not saved yet"}</Badge>}>
      {!ch ? <div className="text-[13px] text-muted">The character profile is set up by the map launcher.</div> : <>
        {ch.calibrated ? <>
          <div className="mb-2 flex flex-wrap gap-3">{(["left", "right", "name"] as const).map((k) => (
            <div key={k} className="flex flex-col items-center gap-1 text-[11.5px] text-muted">
              <div className="grid h-14 min-w-14 place-items-center rounded-md border border-border bg-card-2 px-1">
                {ch.refs[k] ? <img src={ch.refs[k]} alt={k} className={k === "name" ? "max-h-12 max-w-28" : "size-12"} style={{ imageRendering: "pixelated", objectFit: "contain" }} />
                  : <span className="text-faint">none</span>}</div>{k === "name" ? "Name tag" : `Head ${k}`}</div>))}</div>
          <KV rows={[["Calibrated", when(ch.calibrated_at)], ["Feet offset", `${ch.feet_offset} px`],
            ["Method", `${ch.method} · threshold ${ch.threshold}`], ["HP / MP bars", `${yes(ch.hp_bar, "HP set", "HP not set")} · ${yes(ch.mp_bar, "MP set", "MP not set")}`],
            ["Used for", "every map (independent of the map setup)"], ["Backups", String(ch.backups)]]} />
        </> : <div className="mb-2 text-[13px] text-muted">No character calibrated yet - connect to the game and calibrate.</div>}
        {!!ch.conflicts?.length && <div className="mt-2 text-[12.5px] text-warning">Other character calibrations were found in: {ch.conflicts.join(", ")} - kept there, not used. Recalibrate if the wrong one was chosen.</div>}
        {ch.calibrated && !ch.in_use && <div className="mt-2 text-[12.5px] text-warning">The open set-up has a different character than the saved profile - Save setup to keep it, or reopen the map to use the saved one.</div>}
        <div className="mt-3 flex flex-wrap gap-2">
          {release
            ? <ActionButton label="Calibrate character..." icon={UserRound} cmd="onboarding.open" args={{ step: "appearance" }} />
            : <ActionButton label="Calibrate character..." icon={UserRound} cmd="calib.open" />}
          <ActionButton label="Save setup" icon={Save} cmd="setup.save" /></div>
        <div className="mt-1.5 text-[11.5px] text-faint">{release
          ? "Calibrate opens the setup at your character's head, with examples; the feet, name tag and HP / MP bars follow. Saving updates this profile. Needs a game picture (Connect first)."
          : "Calibrate opens the calibration screen (head left / right, feet, name tag, HP / MP bars); saving it updates this profile. Needs a game picture (Connect first)."}</div>
      </>}
      {/* the character's keys (Keyboard Mapping, spec 7.6): read-only, as K-5 sends them; the HP potion as the Farming
          screen shows it (left out when K-5 sends none) */}
      <div className="mt-3 border-t border-border pt-3">
        <KV rows={[["Keys", <span className={cn(keys.warn && "text-warning")}>Attack {keys.text}{hp ? ` · HP potion ${hp.text}` : ""} · {EDIT_HINT}</span>]]} />
      </div>
      <SetupRow />
    </Section>
  );
}

/* The setup wizard (0.1.3 W2): the whole setup, or one part of it again (onboarding.open; the wizard opens at that step). */
const REDO: [string, string][] = [["appearance", "Head"], ["feet", "Feet"], ["name", "Name tag"], ["bars", "HP and MP bars"], ["keys", "Keys"]];
function SetupRow() {
  return (
    <div className="mt-3 border-t border-border pt-3">
      <div className="flex flex-wrap items-center gap-2">
        <ActionButton label="Open setup" icon={ListChecks} cmd="onboarding.open" />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-[12.5px]">
        <span className="text-muted">Set one part again:</span>
        {REDO.map(([step, label]) => <ActionButton key={step} label={label} icon={RotateCcw} cmd="onboarding.open" args={{ step }} />)}
      </div>
      <div className="mt-1.5 text-[11.5px] text-faint">The setup guides you step by step, with examples. A new head box also needs the feet and the name tag again.</div>
    </div>
  );
}

/* R-B8 diagnostics (lab): the overlay's monster boxes come from R-B8 instead of the engine - display only */
function Rb8Row({ on, r }: { on: boolean; r: any }) {
  const state = !on ? "Off - overlay shows the engine's monster recognition"
    : r.error ? `On - ${r.error}`
    : !r.running ? "On - starts after Connect (paused while a Walk mode runs)"
    : r.map ? `On - map ${r.map} · ${r.status} · ${r.refs} references · ${r.boxes} boxes · ${r.ms} ms`
    : "On - waiting for the map identity (minimap title)";
  return (
    <div className="mt-3 border-t border-border pt-3">
      <div className="mb-1 flex items-center justify-between gap-2 text-[13px]">
        <span className="font-medium">R-B8 diagnostics (overlay, lab)</span>
        <ActionButton label={on ? "Turn off" : "Turn on"} icon={ScanSearch} cmd="settings.set" args={{ name: "rb8_diagnostics", value: !on }} />
      </div>
      <div className="text-[12.5px] text-muted">{state}</div>
      <div className="mt-1 text-[12px] text-faint">Display only: boxes from the original monster sprites; the engine's monster search is off meanwhile.
        Never used for farming. New maps: calibrate their title on Maps & Calibration.</div>
    </div>
  );
}

/* 0.1.6 D-2: "Detailed run logs" (settings.diagnostics; msbot.release.detailed_diagnostics decides, the app sends the
   result). Text logs only, never pictures. Switching on asks for the app's consent text first; refused while running
   (a run keeps the logs it started with). Existing components only (Switch, ReplyNote). */
export const DIAG_WHY: Record<string, string> = { "your setting": "your setting", "development checkout": "development copy",
  "administrator account": "administrator account", "standard (default)": "default" };
export function diagnosticsText(g: any): string {
  if (!g || typeof g.on !== "boolean") return "Shown after the app reports it";
  return `${g.on ? "On" : "Off"} (${DIAG_WHY[g.why] ?? g.why})`;
}
function DiagnosticsRow({ g }: { g: any }) {
  const ctl = useCtl();
  const [msg, setMsg] = useLatestMsg();
  const ok = !!g && typeof g.on === "boolean" && typeof g.consent === "string";
  const set = async (on: boolean) => {
    if (!ok) return;
    if (on && !(await confirmLocal({ title: "Detailed run logs", text: g.consent, confirm: "Turn on" }))) return;
    setMsg(await send("settings.diagnostics", on ? { on, consent: g.consent } : { on }));
  };
  return (
    <div className="mt-3 border-t border-border pt-3">
      <div className="mb-1 flex items-center justify-between gap-2 text-[13px]">
        <span className="font-medium">Detailed run logs</span>
        <span className="inline-flex items-center gap-2"><ReplyNote r={msg} />
          <Switch checked={ok && g.on} disabled={!ok || g.running || !!ctl?.farming} aria-label="Detailed run logs"
            onCheckedChange={(v) => void set(v === true)} /></span>
      </div>
      <div className="text-[12.5px] text-muted">{diagnosticsText(g)}{ok && g.running ? " - the running session keeps the logs it started with" : ""}</div>
      <div className="mt-1 text-[12px] text-faint">Off: each run keeps a summary and a short events log; the app keeps the newest 30.
        On: every run also writes detailed text logs, which the app never deletes (Start is refused when they fill 2 GB). No pictures either way.
        Used from the next Start.</div>
    </div>
  );
}

/** `potion`: the HP potion K-5 sends with the Farming screen's data (farming.smart_patrol.potion), or null */
export function SettingsScreen({ d, potion = null, release = false }: { d: any; potion?: { key: string; pct: number } | null; release?: boolean }) {
  const b = d.bot;
  /* INV-79 (0.1.6 C1): in customer builds the attack range is automatic, as on Farming - the saved value (which Smart
     Patrol does not use) is never shown as the range; development builds unchanged. */
  const range = release ? automaticRangeText(b.basic_range_px) : `${b.attack_range_px} px`;
  const farm = Object.entries(d.farm).map(([k, v]) =>
    (release && k === "attack_range_px" ? ["Attack range", range] : [human(k), num(v)]) as [string, ReactNode]);
  return (
    <div className="grid gap-3 min-[1000px]:grid-cols-2">
      <CharacterCard ch={d.character} keys={attackRow(b.attack_key, b.keys_note)} hp={potionRow(potion)} release={release} />
      <Section title="Bot settings" icon={Settings}>
        <KV rows={[["Mode", MODE[b.mode] ?? b.mode], ["I'm watching the game", yes(b.watching)], ["Detection overlay", yes(b.overlay, "On", "Off")],
          ["Map geometry (lab)", yes(b.geometry, "On", "Off")], ["Attack range", range],
          ["Platform tolerance", `${b.platform_tol_px} px`], ["Phone alerts", b.alert_channel === "set" ? "Channel set (name hidden)" : "Not set"]]} />
        {d.rb8 && <Rb8Row on={!!b.rb8_diagnostics} r={d.rb8} />}
        {d.run_logs !== undefined && <DiagnosticsRow g={d.run_logs} />}
      </Section>
      <GameClientCard choice={b.game_client} c={d.client} />
      <Section title="Capture and setup" icon={Plug}>
        <KV rows={[["Source", d.capture.source], ["Window title", d.capture.window_title || "-"], ["Screenshot file", yes(d.capture.file, "Chosen", "None")],
          ["Setup (profile)", setupProfileText(d.profile)]]} />
      </Section>
      <Section title="Farming settings (saved with the setup)" icon={ScrollText}>
        <KV rows={farm} />
        <div className="mt-2 text-[12px] text-faint">{release ? "Platform tolerance is changed on Farming; the attack range is automatic."
          : "Attack range, tolerance and edges are changed on Farming."} The other values are developer
          settings (the farm configuration file) - not changed in the app.</div>
      </Section>
      <Card className="flex items-start gap-2 border-primary/35 bg-primary/5 p-4 text-[13px] text-muted">
        <Settings className="mt-0.5 size-4 shrink-0 text-primary" />Overview. Change Mode, I'm watching and the overlay on the Dashboard, attack values and edges on Farming, phone alerts on Alerts, capture on Diagnostics, the game client here. Values come from the bot's settings model and saved farm settings.
      </Card>
    </div>
  );
}
