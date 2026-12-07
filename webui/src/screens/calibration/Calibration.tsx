/* Calibration (the developer window's CalibrationDialog as a screen): works on a FROZEN frame. 1. choose what to set,
   2. drag / click on the frame, 3. Apply. Every action edits the app's copy of the setup; Save stores it through the
   app's own save path, Close discards it. The app (msbot.calibration_flow) does all of it; this only shows its state. */
import { Camera, Check, Crosshair, FlipHorizontal2, FlaskConical, Map as MapIcon, Plus, Save, Trash2, Undo2, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FrameView } from "./FrameView";
import { Choice, MessageBox, Panel, SpinField, askText, run } from "./shared";
import type { CalibState, Pt, Rect } from "./model";

const say = (label: string, name: string, args?: Record<string, unknown>) => run("calib", label, name, args);

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card className="flex flex-col gap-2 p-3">
      <div className="text-[13px] font-semibold text-foreground">{title}</div>
      {children}
    </Card>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(150px,max-content)_1fr] items-center gap-x-3 text-[13px]">
      <span className="text-muted">{label}</span><div className="min-w-0">{children}</div>
    </div>
  );
}

export function CalibrationScreen({ s }: { s: CalibState }) {
  const busy = !!s.busy;
  const targets = s.targets ?? [];
  const target = targets.find((t) => t.key === s.target);
  const spins = s.options?.spins ?? {};
  const set = (name: string, value: unknown, label: string) => void say(label, "settings", { [name]: value });
  const onRect = async (r: Rect) => (await say("Selection", "rect", { x1: r[0], y1: r[1], x2: r[2], y2: r[3] })).ok;
  const onPoint = (p: Pt) => void say("Selection", "point", { x: p[0], y: p[1] });
  const addMonster = async () => {
    const n = await askText("Add monster", s.add_prompt ?? "Monster name:", "Monster name", s.name_max ?? 40);
    if (n != null) void say("Add monster", "add_monster", { name: n });
  };
  return (
    <Panel title="Calibration" subtitle={s.profile ? `Setup '${s.profile}'` : undefined} busy={busy}
      onClose={() => void say("Close", "close")} closeLabel="Close without saving">
      <div className="flex min-h-0 flex-1 gap-3 p-3 max-[900px]:flex-col max-[900px]:overflow-y-auto">
        <div className="flex min-h-[300px] min-w-0 flex-1 flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" disabled={busy || !s.can_grab} onClick={() => void say("Grab new frame", "grab")}><Camera />Grab new frame</Button>
            <span className="min-w-0 flex-1 text-[12.5px] text-muted">{s.tip}</span>
            {s.frame && s.frame.raw === false && <span className="rounded-md border border-primary/40 bg-primary/10 px-2 py-0.5 text-[11.5px] text-primary"
              title="The frame shows the drawing of the last Test. Selections still use frame pixels.">Showing the test result</span>}
          </div>
          <FrameView frame={s.frame} selection={s.selection} point={s.point} marked={s.marked} disabled={busy}
            onRect={onRect} onPoint={onPoint} className="min-h-[260px] flex-1" />
        </div>

        <div className="flex w-[460px] shrink-0 flex-col gap-2 max-[900px]:w-full">
          <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto overflow-x-hidden pr-1">
            <Group title="1. Choose what to set, 2. drag/click on the frame, 3. Apply">
              <Choice label="What to set" value={s.target} disabled={busy} options={targets.map((t) => [t.key, t.label])}
                onChange={(key) => void say("Target", "target", { key })} className="w-full" />
              {target && <div className="flex gap-2 text-[12.5px] text-muted">
                <Crosshair className="mt-0.5 size-3.5 shrink-0" /><span>{target.how}</span></div>}
              <div className="flex items-center gap-2">
                <span className="text-[13px] text-muted">Monster:</span>
                <Choice label="Monster" value={s.monster} disabled={busy} placeholder="No monster yet"
                  options={(s.monsters ?? []).map((m) => [m, m])} onChange={(name) => void say("Monster", "monster", { name })} className="flex-1" />
                <Button size="sm" disabled={busy} onClick={() => void addMonster()}><Plus />Add...</Button>
                <Button size="sm" disabled={busy || !s.monster} onClick={() => void say("Remove monster", "remove_monster")}><Trash2 />Remove</Button>
              </div>
              <div className="text-[12.5px] text-foreground/90">{s.selection_text}</div>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="primary" disabled={busy} onClick={() => void say("Apply selection", "apply")}><Check />Apply selection</Button>
                <Button size="sm" disabled={busy} onClick={() => void say("Mirror", "mirror")}
                  title="Create the right-facing template by mirroring the left one (character or selected monster)"><FlipHorizontal2 />RIGHT = mirror of LEFT</Button>
                <Button size="sm" disabled={busy || !s.undo} onClick={() => void say("Undo", "undo")}><Undo2 />Undo</Button>
                <Button size="sm" variant="ghost" disabled={busy || !(s.selection || s.point)} onClick={() => void say("Clear selection", "clear")}><XCircle />Clear</Button>
              </div>
            </Group>

            <Group title="Templates in this profile">
              {!s.templates?.length ? <div className="text-[12.5px] text-faint">No templates yet</div> :
                <div className="grid grid-cols-2 gap-2">{s.templates.map((t) => (
                  <div key={t.key} className="flex items-center gap-2 rounded-md bg-background p-1.5" title={t.key}>
                    <div className="flex h-[72px] w-[96px] shrink-0 items-center justify-center overflow-hidden">
                      <img src={t.src} alt={t.label} className="max-h-full max-w-full [image-rendering:pixelated]"
                        style={{ width: t.width * 3, height: t.height * 3, objectFit: "contain" }} />
                    </div>
                    <div className="min-w-0 text-[12px]"><div className="truncate">{t.label}</div><div className="text-faint">{t.width}x{t.height}</div></div>
                  </div>))}</div>}
            </Group>

            <Group title="Thresholds and options (scores are NOT probabilities)">
              <Row label="Character method">
                <Choice label="Character method" value={s.settings?.method} disabled={busy} options={s.options?.methods ?? []}
                  onChange={(v) => set("method", v, "Character method")} className="w-full" /></Row>
              <Row label="Character threshold">
                <SpinField label="Character threshold" value={s.settings?.char_threshold} spin={spins.char_threshold} disabled={busy}
                  onCommit={(v) => set("char_threshold", v, "Character threshold")} /></Row>
              <Row label="Selected monster threshold">
                <SpinField label="Selected monster threshold" value={s.settings?.monster_threshold} spin={spins.monster_threshold}
                  disabled={busy || !s.monster_threshold_enabled} onCommit={(v) => set("monster_threshold", v, "Selected monster threshold")} /></Row>
              <Row label="Monster matching interval (s)">
                <SpinField label="Monster matching interval (s)" value={s.settings?.interval} spin={spins.interval} disabled={busy}
                  onCommit={(v) => set("interval", v, "Monster matching interval")} /></Row>
              <Row label="Minimap mode">
                <Choice label="Minimap mode" value={s.settings?.minimap_mode} disabled={busy} options={s.options?.minimap_modes ?? []}
                  onChange={(v) => set("minimap_mode", v, "Minimap mode")} className="w-full" /></Row>
              <Row label="Feet offsets"><span className="text-[12.5px]">{s.feet}</span></Row>
            </Group>

            <div className="flex flex-wrap gap-2">
              <Button size="sm" disabled={busy} onClick={() => void say("Fix minimap", "fix_minimap")}
                title="Detects the minimap rectangle on this frame and stores it as the manual rectangle, so it can never change between frames.">
                <MapIcon />Minimap: use the detected rectangle as MANUAL (fixed)</Button>
              <Button size="sm" disabled={busy} onClick={() => void say("Test", "test")}><FlaskConical />Test on this frame</Button>
            </div>
          </div>

          <MessageBox msg={s.message} placeholder="Results and checks appear here." />
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button size="sm" disabled={busy} onClick={() => void say("Close", "close")}>Close without saving</Button>
            <Button size="sm" variant="success" disabled={busy} onClick={() => void say("Save", "save")}><Save />Save calibration</Button>
          </div>
        </div>
      </div>
    </Panel>
  );
}
