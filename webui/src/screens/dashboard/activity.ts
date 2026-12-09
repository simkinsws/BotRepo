/* Recent Activity (production Dashboard, owner specification 2026-12-09 section 3): the events the app ALREADY reports,
   in customer wording. Source: the status snapshot's log tail (msbot/ui/status_service.py log_tail: the last 6 lines of
   the app's log, [time, level, message]). Only the messages below are shown, each from one known log call of the app;
   anything else (UI command lines, recognition and lab details, unknown text) is left out here and stays in Logs.
   Nothing is invented: an event is a log line that exists.

   The tail is short, so the card keeps the events it has seen while it is mounted (merge below, bounded): a known event
   stays listed when later lines push it out of the tail. Remounting starts from the tail again.

   Pure (no React, no bridge): unit-tested in webui/tests/dashboard-ui.test.ts. */

export type ActivityTone = "ok" | "info" | "warn" | "bad";
export interface ActivityEvent { key: string; time: string; text: string; tone: ActivityTone }
export const ACTIVITY_MAX = 8;

const MODE: Record<string, string> = { dry_run: "Practice", movement_only: "Walk only", attack: "Walk + attack" };
const unquote = (x: string) => x.trim().replace(/^(['"])(.*)\1$/, "$2");
const minutes = (s: string) => { const n = Number(s); return Number.isFinite(n) && n > 0 && n < 1e8 ? `, run limit ${Math.round(n / 60)} min` : ""; };

type Rule = [RegExp, (m: RegExpMatchArray) => string, ActivityTone];
/* [the app's message (msbot, the log call named), customer text, tone]; the first match wins */
const RULES: Rule[] = [
  // msbot/ui/shell/session.py
  [/^bot opened for map (.+) \(React shell\)$/, (m) => `Bot opened for ${unquote(m[1])}`, "info"],
  [/^map recognised from the minimap title: (.+)$/, (m) => `Map recognised: ${m[1]}`, "ok"],
  [/^map recognised from the minimap title \(catalog, \d+ pictures\): \S+ (.+)$/, (m) => `Map recognised: ${m[1]}`, "ok"],
  [/^map chosen by hand \(not verified\): (.+?) -> setup /, (m) => `Map chosen by hand: ${m[1]} (not verified)`, "info"],
  [/^map chosen: (.+)$/, (m) => `Map chosen: ${m[1]}`, "info"],
  // msbot/ui/main_window.py
  [/^profile (.+) active \(/, (m) => `Profile ${unquote(m[1])} in use`, "info"],
  [/^markers on the game window: on\b/, () => "Detection overlay turned on", "info"],
  [/^markers on the game window: off\b/, () => "Detection overlay turned off", "info"],
  // msbot/smart_patrol/app_run.py
  [/^smart patrol run started WITH GAME INPUT: map \S+, ([\d.]+) s,/, (m) => `Smart Patrol started${minutes(m[1])}`, "ok"],
  [/^smart patrol run started \(no keys are sent\)/, () => "Smart Patrol started without game input (no keys)", "info"],
  [/^smart patrol run stopped: (.+)$/, (m) => `Smart Patrol stopped: ${m[1]}`, "info"],
  // msbot/farm/loop.py (the development modes)
  [/^farm loop started in (\S+) mode\b/, (m) => `Farming started (${MODE[m[1]] ?? m[1]})`, "ok"],
  [/^farm loop latched stop: (.+)$/, (m) => `Stopped for safety: ${m[1]}`, "bad"],
  [/^farm loop stopped: (.+)$/, (m) => `Farming stopped: ${m[1]}`, "info"],
  [/^(\w+) potion worked: (\d+)% -> (\d+)%$/, (m) => `${m[1]} potion used: ${m[2]}% to ${m[3]}%`, "ok"],
  // msbot/farm/input.py
  [/^EMERGENCY STOP: (.+)$/, (m) => `Emergency stop: ${m[1]}`, "bad"],
  [/^emergency stop reset by the user$/, () => "Emergency stop reset", "info"],
  // msbot/ui/farm_panel.py
  [/^Lie Detector window detected\b/, () => "Lie Detector appeared - farming stopped", "bad"],
  [/^START FARM refused(?: \([^)]*\))?: (.+)$/, (m) => `Start refused: ${m[1]}`, "warn"],
];

/** One log line in customer wording, or null (left out). time "18:38:27" is shown as "18:38". */
export function activityEvent(line: readonly [string, string, string]): ActivityEvent | null {
  const [time, level, msg] = line;
  const text = String(msg ?? "").trim();
  for (const [re, words, tone] of RULES) {
    const m = text.match(re);
    if (!m) continue;
    const t = level === "ERROR" || level === "CRITICAL" ? "bad" : tone === "info" && level === "WARNING" ? "warn" : tone;
    return { key: `${time}|${level}|${text}`, time: /^\d\d:\d\d/.test(time) ? time.slice(0, 5) : time, text: words(m), tone: t };
  }
  return null;
}

/** The card's list: the events seen before, then the tail's events not yet listed, at most `max` (the newest kept). */
export function mergeActivity(prev: readonly ActivityEvent[], tail: readonly (readonly [string, string, string])[],
                              max: number = ACTIVITY_MAX): ActivityEvent[] {
  const seen = new Set(prev.map((e) => e.key));
  const added: ActivityEvent[] = [];
  for (const line of tail) {
    const e = activityEvent(line);
    if (e && !seen.has(e.key)) { seen.add(e.key); added.push(e); }
  }
  if (!added.length) return prev as ActivityEvent[];
  return [...prev, ...added].slice(-max);
}
