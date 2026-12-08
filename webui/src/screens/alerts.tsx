/* Alerts: phone alerts (ntfy). The channel name is private: it goes to the app once and is never sent back. */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useState } from "react";
import { Bell, Copy, Eraser, KeyRound, MapPin, Save, Send, ShieldAlert, Smartphone } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Section, type Icon } from "@/components/common";
import { ActionButton, ReplyNote, useLatestMsg } from "@/components/controls";
import { confirmLocal, send } from "@/bridge/client";
import { cn } from "@/lib/utils";

const TRIGGERS: [Icon, string, string][] = [
  [ShieldAlert, "Lie Detector on screen", "The bot stops at once and sends a release for every held key. Pass it by hand."],
  [MapPin, "Wrong map or map not confirmed", "You left the map this setup belongs to (portal, town), or the minimap is closed. The bot stops."],
];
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

export function AlertsScreen({ d }: { d: any }) {
  const on = d.channel === "set"; const lt = d.last_test;
  return (
    <div className="grid gap-3 min-[1000px]:grid-cols-2">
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
        {lt && <div className={cn("mt-2 text-[12.5px]", lt.state === "ok" ? "text-success" : lt.state === "failed" ? "text-danger" : "text-muted")}>
          Last test ({lt.at}): {lt.state === "ok" ? "sent - your phone should show it now" : lt.state === "failed" ? "failed (" + lt.detail + ") - check the internet connection and the channel name" : "sending..."}</div>}
        <div className="mt-3 text-[12.5px] font-semibold">Get alerts on your phone</div>
        <ol className="mt-1 list-decimal pl-5 text-[12.5px] text-muted">{STEPS.map((x) => <li key={x}>{x}</li>)}</ol>
        <div className="mt-1 text-[11.5px] text-faint">Only a short fixed text is sent - no account, no personal data.</div>
      </Section>
      <Section title="You are alerted when" icon={Bell}>
        <div className="flex flex-col gap-3">{TRIGGERS.map(([I, t, x]) => (
          <div key={t} className="flex gap-2.5"><I className="mt-0.5 size-[18px] shrink-0 text-warning" />
            <div><div className="text-[13.5px] font-semibold">{t}</div><div className="text-[12.5px] text-muted">{x}</div></div></div>))}
          <div className="text-[12px] text-faint">Safety stops (HP limit, fall, character lost, emergency stop) always beep on this PC.</div>
        </div>
      </Section>
    </div>
  );
}
