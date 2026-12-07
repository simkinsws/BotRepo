/* Logs: the latest lines (live) or the full history on demand. Search and the level filter change this view only. */
import { useMemo, useState } from "react";
import { Copy, Download, ScrollText } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Section } from "@/components/common";
import { ActionButton } from "@/components/controls";
import { useLogHistory } from "@/bridge/hooks";
import { cn } from "@/lib/utils";

const LEVEL_TONE: Record<string, "info" | "ok" | "warn" | "bad"> = { INFO: "info", DEBUG: "info", WARNING: "warn", ERROR: "bad", CRITICAL: "bad" };

export function LogsScreen({ d: latest }: { d: string[][] }) {
  const [q, setQ] = useState(""); const [lvl, setLvl] = useState("ALL"); const [full, setFull] = useState(false);
  const history = useLogHistory();
  const d = full && history ? history : latest;
  const rows = useMemo(() => d.filter(([, l, s, m]) => (lvl === "ALL" || (lvl === "WARNING" ? l === "WARNING" : lvl === "ERROR" ? l === "ERROR" || l === "CRITICAL" : true))
    && (!q || `${s} ${m}`.toLowerCase().includes(q.toLowerCase()))), [d, q, lvl]);
  return (
    <Section title="Log" icon={ScrollText} right={<span className="text-[12px] text-muted">{rows.length} of {d.length} {full ? "(full history, as loaded)" : "(latest lines, live)"}</span>}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <ActionButton label="Copy" icon={Copy} cmd="logs.copy" args={{ level: lvl, query: q.slice(0, 100) }} />
        <ActionButton label="Export" icon={Download} cmd="logs.export" args={{ level: lvl, query: q.slice(0, 100) }} />
        {full ? <Button size="sm" onClick={() => setFull(false)}>Back to latest (live)</Button>
          : <ActionButton label="Load full history" icon={ScrollText} cmd="logs.history" onDone={(r) => { if (r.ok) setFull(true); }} />}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search this view..." aria-label="Search the log (this view only)"
          className="h-8 w-60 rounded-md border border-border bg-card-2 px-2.5 text-[13px] outline-none focus:border-primary/60" />
        {["ALL", "WARNING", "ERROR"].map((k) => (
          <button key={k} onClick={() => setLvl(k)} title="Filters this view only"
            className={cn("h-8 rounded-md border px-2.5 text-[12px] font-semibold", lvl === k ? "border-primary/60 bg-primary/15 text-foreground" : "border-border text-muted")}>
            {k === "ALL" ? "All" : k === "WARNING" ? "Warnings" : "Errors"}</button>))}
      </div>
      <div className="max-h-[calc(100vh-230px)] overflow-y-auto rounded-md border border-border bg-background font-mono text-[12px]">
        {rows.length === 0 ? <div className="p-3 text-muted">No lines</div> : rows.map(([t, l, s, m], i) => (
          <div key={i} className="grid grid-cols-[64px_74px_minmax(0,150px)_1fr] items-start gap-2 border-b border-border/50 px-2 py-1 last:border-0">
            <span className="text-faint">{t}</span><span><Badge tone={LEVEL_TONE[l] ?? "info"}>{l}</Badge></span>
            <span className="truncate text-muted">{s}</span><span className="break-words">{m}</span></div>))}
      </div>
    </Section>
  );
}
