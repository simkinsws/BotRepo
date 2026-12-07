/* Diagnostics: game connection (and its capture settings while disconnected), recognition, safety state. */
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useState, type ReactNode } from "react";
import { Activity, Copy, ExternalLink, Ghost, Plug, Save, ScrollText, Unplug } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { KV, Section, field } from "@/components/common";
import { ActionButton, ReplyNote, useLatestMsg } from "@/components/controls";
import { send } from "@/bridge/client";
import { cn } from "@/lib/utils";

/* The capture settings of the Qt Diagnostics page (source, window title, scale, screenshot file), while disconnected. */
function CaptureForm({ d }: { d: any }) {
  const [src, setSrc] = useState<string>(d.source_index === 1 ? "file" : "window");
  const [title, setTitle] = useState<string>(d.window_title || "MapleStory");
  const [scale, setScale] = useState<boolean>(!!d.scale);
  const [msg, setMsg] = useLatestMsg();
  return (
    <div className="mt-3 flex flex-col gap-2 rounded-md border border-border bg-card-2/50 p-3 text-[13px]">
      <label className="flex items-center gap-3"><span className="w-32 text-muted">Source</span>
        <select className={field} value={src} onChange={(e) => setSrc(e.target.value)}>
          <option value="window">Game window</option><option value="file">Screenshot file or folder</option></select></label>
      {src === "window" ? <label className="flex items-center gap-3"><span className="w-32 text-muted">Window title</span>
        <input className={cn(field, "w-48")} value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} /></label>
        : <div className="flex flex-wrap items-center gap-3"><span className="w-32 text-muted">File</span>
          <span className="max-w-[260px] truncate">{d.file || "None chosen"}</span>
          <ActionButton label="Choose file..." icon={Save} cmd="ui.open_dialog" args={{ name: "choose_file" }} />
          <label className="flex items-center gap-1.5"><input type="checkbox" checked={scale} onChange={(e) => setScale(e.target.checked)} />Scale to 1366 x 768</label></div>}
      <div className="flex items-center gap-2"><Button size="sm" onClick={async () =>
        setMsg(await send("capture.config", src === "window" ? { source: src, title } : { source: src, scale }))}>Apply</Button>
        <ReplyNote r={msg} /></div>
    </div>
  );
}

export function DiagnosticsScreen({ d, bridge, lab }: { d: any; bridge: [string, ReactNode][]; lab: boolean }) {
  return (
    <div className="grid gap-3 min-[1000px]:grid-cols-2">
      <Section title="Game connection" icon={d.connected ? Plug : Unplug} right={<Badge tone={d.connected ? "ok" : "info"}>{d.connected ? "Connected" : "Not connected"}</Badge>}>
        <KV rows={[["Source", d.source], ["Window title", d.window_title || "-"], ["Screenshot file", d.file || "None chosen"],
          ["Scale to 1366 x 768", d.scale ? "On" : "Off"], ["Picture", d.capture ?? "-"],
          ["Frame", d.frame ? `${d.frame[0]} × ${d.frame[1]}` : "-"], ["Processing", d.fps != null ? `${d.fps} fps` : "-"]]} />
        {!d.connected && <CaptureForm d={d} />}
        <div className="mt-3 flex flex-wrap gap-2">
          <ActionButton label="Connect" icon={Plug} cmd="capture.connect" disabled={d.connected} />
          <ActionButton label="Disconnect" icon={Unplug} cmd="capture.disconnect" disabled={!d.connected} />
          <ActionButton label="Run checks" icon={Activity} cmd="ui.open_dialog" args={{ name: "startup_checks" }} />
          <ActionButton label="Copy details" icon={Copy} cmd="diag.copy" /></div>
      </Section>
      <Section title="Recognition (latest picture)" icon={Ghost}>
        <div className="flex flex-col gap-1 text-[12.5px]">{d.recognition.map((r: any) => (
          <div key={r.name} className="grid grid-cols-[14px_100px_1fr] items-start gap-2">
            <span className={cn("mt-1.5 inline-block size-2 rounded-full", r.state === "ok" ? "bg-success" : r.state === "bad" ? "bg-danger" : "bg-faint")} />
            <span className="text-muted">{r.name}</span><span className="break-words">{r.value}</span></div>))}</div>
      </Section>
      {lab && <Section title="Developer window (lab)" icon={ExternalLink}>
        <div className="mb-3 text-[12.5px] text-muted">The original Qt window: a developer / debug fallback in the lab. Not needed for normal use.</div>
        <ActionButton label="Open developer window" icon={ExternalLink} cmd="ui.show" args={{ page: "dashboard" }} />
      </Section>}
      <Section title="Safety state" icon={Activity}>
        <KV rows={[["Emergency stop", d.estop.latched ? `LATCHED - ${d.estop.reason}` : "Not latched"],
          ["Geometry layer", d.geometry ? `${d.geometry.enabled ? "On" : "Off"} · ${d.geometry.status} · ${d.geometry.reason}` : "Not in this launcher"]]} />
      </Section>
      <Section title="Connection to the bot" icon={ScrollText}><KV rows={bridge} /></Section>
    </div>
  );
}
