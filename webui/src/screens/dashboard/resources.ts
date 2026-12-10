/* System Resources (production Dashboard, owner specification 2026-12-09 section 6): the app's own CPU and RAM, from
   the "resources" channel (msbot/ui/dashboard_commands.py resources_payload, sampled by msbot/ui/app_resources.py at
   most every 5 s on a background thread, only while the Desktop / Compact Dashboard's card is shown).
   - CPU: the app's process and its Qt WebEngine processes, CPU time used between two samples / the time between them /
     the number of logical processors (the Task Manager convention: 100 % = the whole machine). An AVERAGE over the
     sampling interval (5 s), said in the sub-label (INV-69): Task Manager refreshes about every second, so compare
     averaged readings of the same processes. Offline check against an independent reading of the same processes'
     CPU time: poc_readiness/poc_out/visual_fixes_2026-12-10/resource_check.json (no defect).
   - RAM (INV-66): the sum of their PHYSICAL memory, the private working set: the counter of Task Manager's "Memory"
     column, over the same processes (Details tab: the app's MSFarmBot row + its QtWebEngineProcess rows added up;
     during a run the frozen build's key-release guard is a SECOND MSFarmBot.exe row (release_guard.command), left out;
     Processes tab: the app's grouped row, which during a run also holds the key-release guard). Shared pages are not counted, so nothing is counted twice. In MiB (2^20 bytes),
     the unit Task Manager writes as "MB". null with a reading available: Windows did not report it for every process
     (an older Windows version or an unreadable process): shown as not available, never replaced by another counter.
   The first CPU figure needs two samples ("Measuring..."); nothing is estimated here. When the app refuses or does not
   answer the request to measure (dash.resources), the card says so (review m5) instead of "Measuring...".

   Pure (no React, no bridge): unit-tested in webui/tests/dashboard-ui.test.ts. */

export const RESOURCES = "resources";
export const RESOURCES_CMD = "dash.resources";

export interface ResourcesState {
  on: boolean;                       // the sampler runs (the card asked for it)
  refused?: boolean;                 // the request to measure was refused or not answered (reason: the app's reply)
  available: boolean | null;         // null: off or no reading yet
  cpu_pct: number | null; ram_mb: number | null; processes: number | null; cpus: number | null;
  interval_s: number | null; reason: string | null;
}

type Obj = Record<string, unknown>;
const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) && x >= 0 ? x : null);

/** The channel's payload, checked field by field; anything not understood is unknown (null), never 0. */
export function normalizeResources(raw: unknown): ResourcesState | null {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return null;
  const r = raw as Obj;
  if (typeof r.on !== "boolean") return null;
  return { on: r.on, available: typeof r.available === "boolean" ? r.available : null, cpu_pct: num(r.cpu_pct),
           ram_mb: num(r.ram_mb), processes: num(r.processes), cpus: num(r.cpus), interval_s: num(r.interval_s),
           reason: typeof r.reason === "string" && r.reason ? r.reason : null };
}

/** The card's state after the app refused (or did not answer) the request to switch the measurement on. */
export function refusedResources(detail: string | null | undefined): ResourcesState {
  return { on: false, refused: true, available: false, cpu_pct: null, ram_mb: null, processes: null, cpus: null,
           interval_s: null, reason: typeof detail === "string" && detail.trim() ? detail.trim() : "no reason given" };
}

/** Sends the wanted state only when it changes (pure; use-resources.ts wires it to the page). */
export class ResourcesSwitch {
  private sent: boolean | null = null;
  private readonly ask: (on: boolean) => void;
  constructor(ask: (on: boolean) => void) { this.ask = ask; }
  /** mounted: the card is shown; visible: the page is visible (document.visibilityState) */
  update(mounted: boolean, visible: boolean): void {
    const want = mounted && visible;
    if (want === this.sent || (!want && this.sent === null)) return;   // unchanged, or never switched on
    this.sent = want;
    this.ask(want);
  }
}

export const MEASURING = "Measuring...";
export interface ResourcesView {
  cpu: string; cpuSub: string; cpuBar: number | null;
  ram: string; ramSub: string;
  ramTip: string | null;             // the RAM meter's tooltip (the design system's data-ds-tip): what it is, Task Manager
  note: string;
}

/** MiB, as Task Manager counts its "MB": 412 -> "412 MiB", 1536 -> "1,536 MiB" (one unit, so it reads against Task
    Manager's figure directly). */
export function memoryText(mib: number): string {
  return `${String(Math.round(mib)).replace(/\B(?=(\d{3})+(?!\d))/g, ",")} MiB`;
}

/** What the RAM figure is and where Task Manager shows the same figure (INV-66). */
export const RAM_WHAT = "Physical memory (private working set)";
export const RAM_TASK_MANAGER = "Task Manager's Memory column counts the same. Details tab: add up the app's MSFarmBot "
  + "row and its QtWebEngineProcess rows; during a run leave out the second MSFarmBot row (the key-release guard). "
  + "Processes tab: the app's row, which during a run also holds the key-release guard. Its \"MB\" is MiB";

/** The RAM meter's tooltip with a figure: what it is and where Task Manager shows the same figure (review fix: the
    visible sub-label stays about one line; the mapping is in the tooltip). */
export const RAM_TIP = `${RAM_WHAT} of the app and its page renderer, in MiB. ${RAM_TASK_MANAGER}.`;
/** ... and without one: why there is no figure (never another counter in its place). */
export const RAM_NA_TIP = `${RAM_WHAT}: Windows did not report it for every app process (an older Windows version, or `
  + "a process that could not be read). No other figure is shown in its place.";

/** The card's text. r null: nothing from the app yet (the card has just asked). */
export function resourcesView(r: ResourcesState | null): ResourcesView {
  const every = `Sampled every ${Math.round(r?.interval_s ?? 5)} s while this card is shown`;
  if (r?.refused) {
    const why = `Not measured: ${r.reason ?? "no reason given"}`;
    return { cpu: "—", cpuSub: why, cpuBar: null, ram: "—", ramSub: why, ramTip: null, note: "Measured only when the app accepts the request" };
  }
  if (!r || !r.on || r.available === null) {
    return { cpu: MEASURING, cpuSub: "Share of the whole processor", cpuBar: null, ram: MEASURING, ramSub: RAM_WHAT,
             ramTip: RAM_TIP, note: every };
  }
  if (!r.available) {
    const why = r.reason ? `Not available: ${r.reason}` : "Not available";
    return { cpu: "—", cpuSub: why, cpuBar: null, ram: "—", ramSub: why, ramTip: null, note: every };
  }
  const procs = r.processes !== null ? `${r.processes} process${r.processes === 1 ? "" : "es"}` : "the app's processes";
  const cpus = r.cpus !== null ? `${r.cpus} logical processors` : "the whole processor";
  return {
    cpu: r.cpu_pct === null ? MEASURING : `${r.cpu_pct.toFixed(1)}%`,
    cpuSub: `Share of all ${cpus}, about a ${Math.round(r.interval_s ?? 5)} s average`,   // between two samples, >= 5 s apart
    cpuBar: r.cpu_pct === null ? null : Math.max(0, Math.min(1, r.cpu_pct / 100)),
    ram: r.ram_mb === null ? "—" : memoryText(r.ram_mb),
    ramSub: r.ram_mb === null ? "Not available: not reported for every app process" : `${RAM_WHAT}, ${procs}`,
    ramTip: r.ram_mb === null ? RAM_NA_TIP : RAM_TIP,
    note: every,
  };
}
