/* Alerts: phone alerts (ntfy). The channel name is private: it goes to the app once and is never sent back.
   v0.1.7: the notification preferences (a "Notifications" card right below "Phone alerts", the existing Switch / Choice
   components), the last notification's delivery status in the Phone alerts card (it replaces the "Last test" line; an
   older app without it keeps that line), and the full trigger list with each trigger's real state. */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useEffect, useState } from "react";
import { Bell, BellRing, Clock, Copy, Eraser, Flag, KeyRound, MapPin, OctagonAlert, Play, Save, Send, ShieldAlert, Smartphone } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DsScope } from "@/components/ui/ds-scope";
import { Switch } from "@/components/ui/switch";
import { Section, type Icon } from "@/components/common";
import { ActionButton, ReplyNote, useLatestMsg } from "@/components/controls";
import { confirmLocal, send } from "@/bridge/client";
import { cn } from "@/lib/utils";
import { Choice } from "@/screens/calibration/shared";
import {
  TRIGGERS, deliveryText, deliveryTone, normalizeDelivery, normalizePrefs, prefArg, statusMinutes, triggerState,
  type NotifyPrefs, type PrefName,
} from "./alerts-model";

const TRIGGER_ICON: Record<string, Icon> = { lie_detector: ShieldAlert, wrong_map: MapPin, key: KeyRound, stops: OctagonAlert,
  started: Play, finished: Flag, status: Clock };
const STEPS = ["Install the free ntfy app on your phone (Android or iPhone).",
  "Tap + (subscribe to topic) and type the channel name exactly - use Copy channel name to avoid typos.",
  "Press Send test - your phone should show it within seconds."];

/* Type your own channel (as the Qt channel field, saved on Enter) or remove it. The field is cleared after saving. */
function ChannelForm({ on }: { on: boolean }) {
  const [name, setName] = useState(""); const [msg, setMsg] = useLatestMsg();
  const save = async () => { const r = await send("alerts.set_channel", { name }); setMsg(r); if (r.ok) setName(""); };
  return (
    <div className="mt-3 flex flex-col gap-2 text-[13px]">
      <label className="flex flex-wrap items-center gap-2"><span className="text-muted">{on ? "Use another channel" : "Your channel name"}</span>
        <input className="h-8 w-64 rounded-md border border-border bg-card-2 px-2 text-[13px] outline-none focus:border-primary/60"
          type="password" autoComplete="off" spellCheck={false} maxLength={64} value={name}
          placeholder="12-64 letters, digits, - or _" onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) void save(); }} /></label>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!name.trim()} onClick={save}><Save />Save channel</Button>
        <Button size="sm" disabled={!on} onClick={async () => {
          if (await confirmLocal({ title: "Remove channel", text: "Remove the phone channel? Phone alerts stop; the PC still beeps.", confirm: "Remove channel", destructive: true }))
            setMsg(await send("alerts.set_channel", { name: "" })); }}>
          <Eraser />Remove channel</Button>
        <ReplyNote r={msg} />
      </div>
    </div>
  );
}

/* The last notification (any kind, the test included): "sent" only means ntfy.sh accepted it */
function DeliveryLine({ d }: { d: any }) {
  const last = normalizeDelivery(d.last);
  if (last) {
    const tone = deliveryTone(last);
    return <div className={cn("mt-2 text-[12.5px]", tone === "ok" ? "text-success" : tone === "bad" ? "text-danger" : "text-muted")}
      data-delivery={last.state}>Last notification: {deliveryText(last)}</div>;
  }
  const lt = d.last_test;                               // an app without the delivery status: its test line, as before
  if (!lt) return null;
  return <div className={cn("mt-2 text-[12.5px]", lt.state === "ok" ? "text-success" : lt.state === "failed" ? "text-danger" : "text-muted")}>
    Last test ({lt.at}): {lt.state === "ok" ? "sent - ntfy.sh accepted it. Check that your phone shows it." : lt.state === "failed" ? "failed (" + lt.detail + ") - check the internet connection and the channel name" : "sending..."}</div>;
}

const ROWS: [PrefName, string, string][] = [
  ["started", "Session started", "Once Smart Patrol is running."],
  ["finished", "Session finished", "When the session time is over, with the time it ran and the EXP gained."],
  ["stops", "Unexpected stops", "When a run stops by itself (character lost, HP limit, game window closed, a safety check). Not your Stop or F12."],
  ["status", "Status updates", "While a run is active: time, running or paused, EXP gained and level."],
];

/* The preferences: each switch saves at once (alerts.prefs); the app's answer replaces the edit, a refusal shows. */
function NotificationPrefs({ prefs, minutes, on }: { prefs: NotifyPrefs; minutes: number[]; on: boolean }) {
  const [cur, setCur] = useState(prefs); const [msg, setMsg] = useLatestMsg();
  useEffect(() => setCur(prefs), [prefs.started, prefs.finished, prefs.stops, prefs.status, prefs.statusMin]);   // eslint-disable-line react-hooks/exhaustive-deps
  const set = async (name: PrefName | "statusMin", v: boolean | number) => {
    const before = cur; setCur({ ...cur, [name]: v });
    const r = await send("alerts.prefs", prefArg(name, v)); setMsg(r);
    if (!r.ok) setCur(before);
  };
  return (
    <Section title="Notifications" icon={BellRing}>
      <div className="text-[12.5px] text-muted">{on ? "What your phone gets. Each switch is saved at once." : "Set a phone channel first - nothing is sent without one. Your choices are kept."}</div>
      <div className="mt-2 flex flex-col">
        {ROWS.map(([name, title, text]) => (
          <div key={name} className="flex items-start gap-3 border-t border-border/60 py-2 first:border-t-0" data-pref={name}>
            {/* the design system's purple switch (owner: keep the purple / pink design), scoped to the switch only */}
            <DsScope tooltips={false} className="mt-0.5 flex-none">
              <Switch checked={cur[name]} aria-label={title} onCheckedChange={(v) => void set(name, v === true)} />
            </DsScope>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2 text-[13.5px] font-semibold">{title}
                <span className="text-[12px] font-medium text-muted">{cur[name] ? "On" : "Off"}</span></div>
              <div className="text-[12.5px] text-muted">{text}</div>
              {name === "status" && <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[12.5px]"><span className="text-muted">Every</span>
                <Choice label="Status update interval" className="h-8 w-[120px]" disabled={!cur.status} value={String(cur.statusMin)}
                  options={minutes.map((m) => [String(m), `${m} minutes`] as [string, string])} onChange={(v) => void set("statusMin", Number(v))} />
                </div>}
            </div>
          </div>))}
      </div>
      <div className="mt-1 text-[12px] text-faint">Always sent when a channel is set: the Lie Detector, a wrong map, and a key that may still be held down after a stop.</div>
      <div className="mt-1 min-h-[18px]"><ReplyNote r={msg} /></div>
    </Section>
  );
}

export function AlertsScreen({ d }: { d: any }) {
  const on = d.channel === "set";
  const prefs = normalizePrefs(d.prefs);
  return (
    <div className="grid items-start gap-3 min-[1000px]:grid-cols-2">
      <div className="flex min-w-0 flex-col gap-3">
        <Section title="Phone alerts" icon={Smartphone} right={<Badge tone={on ? (d.valid ? "ok" : "warn") : "info"}>{on ? (d.valid ? "On" : "Check name") : "Off"}</Badge>}>
          <div className="text-[15px] font-semibold">{on ? "On - phone alerts are set up" : "Off - only the PC beeps"}</div>
          <div className="mt-1 text-[12.5px] text-muted">{on ? (d.valid ? "Channel name set (hidden here - anyone who knows it can read your alerts)."
            : "The channel name is not valid (12-64 letters, digits, - or _). Enter a valid one below or generate a private channel.") : "No channel set (PC beep only)."}</div>
          <div className="mt-3 flex flex-wrap gap-2">
            <ActionButton label="Copy channel name" icon={Copy} cmd="alerts.copy_channel" disabled={!on} /></div>
          <ChannelForm on={on} />
          <div className="mt-2 flex flex-wrap gap-2">
            <ActionButton label="Generate private channel" icon={KeyRound} cmd="alerts.new_channel"
              ask={on ? "Replace your current phone channel with a new private one? Your phone must then subscribe to the new name." : undefined} />
            <ActionButton label="Send test" icon={Send} cmd="alerts.test" disabled={!on || !d.valid} /></div>
          <DeliveryLine d={d} />
          <div className="mt-3 text-[12.5px] font-semibold">Get alerts on your phone</div>
          <ol className="mt-1 list-decimal pl-5 text-[12.5px] text-muted">{STEPS.map((x) => <li key={x}>{x}</li>)}</ol>
          <div className="mt-1 text-[11.5px] text-faint">Only a short fixed text is sent - no account, no personal data. "Sent" means ntfy.sh accepted it; check that your phone shows it.</div>
        </Section>
        {prefs && <NotificationPrefs prefs={prefs} minutes={statusMinutes(d.status_minutes)} on={on && !!d.valid} />}
      </div>
      <Section title="You are alerted when" icon={Bell}>
        <div className="flex flex-col gap-3">{TRIGGERS.filter((t) => t.pref === null || prefs).map((t) => {
          const I = TRIGGER_ICON[t.key] ?? Bell; const state = triggerState(t, on, prefs);
          return (
            <div key={t.key} className="flex gap-2.5" data-trigger={t.key}><I className="mt-0.5 size-[18px] shrink-0 text-warning" />
              <div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2 text-[13.5px] font-semibold">{t.title}
                <Badge tone={state === "On" || state === "Always" ? "ok" : "info"}>{state}</Badge></div>
                <div className="text-[12.5px] text-muted">{t.text}</div></div></div>);
        })}
          <div className="text-[12px] text-faint">Safety stops (HP limit, fall, character lost, emergency stop) always beep on this PC.</div>
        </div>
      </Section>
    </div>
  );
}
