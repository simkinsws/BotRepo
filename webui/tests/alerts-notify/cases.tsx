/* Test helper (not a test): the Alerts page (v0.1.7 phone notifications) rendered with react-dom/server and bundled by
   tests/design-system/render.mjs (entry "../alerts-notify/cases.tsx"), on payloads shaped as msbot/ui/page_data.py
   PageData.alerts sends them: the channel (never its name), the preferences, the periodic status choices and the last
   notification's delivery status. Static markup only. */
import "../onboarding/window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AlertsScreen } from "@/screens/alerts";

const PREFS = { started: true, finished: true, stops: true, status: false, status_min: 15 };
const base = (over: Record<string, unknown> = {}) => ({
  channel: "set", valid: true, last_test: null, prefs: PREFS, status_minutes: [15, 30, 60], last: null, ...over,
});
const html = (n: React.ReactElement) => renderToStaticMarkup(n);

export function cases(): Record<string, string> {
  return {
    "defaults, nothing sent yet": html(<AlertsScreen d={base()} />),
    "sent": html(<AlertsScreen d={base({ last: { kind: "finished", label: "Session finished", at: "14:03:12", state: "sent", detail: "" } })} />),
    "test sent": html(<AlertsScreen d={base({ last: { kind: "test", label: "Test", at: "14:03:12", state: "sent", detail: "" } })} />),
    "failed 429": html(<AlertsScreen d={base({ last: { kind: "status", label: "Status update", at: "15:00:01", state: "failed",
      detail: "ntfy.sh answered HTTP 429 (too many messages - try again later)" } })} />),
    "sending": html(<AlertsScreen d={base({ last: { kind: "started", label: "Session started", at: "13:00:00", state: "sending", detail: "" } })} />),
    "status on every 30 min, started off": html(<AlertsScreen d={base({ prefs: { ...PREFS, started: false, status: true, status_min: 30 } })} />),
    "no channel": html(<AlertsScreen d={base({ channel: "not set", valid: false,
      last: { kind: "started", label: "Session started", at: "13:00:00", state: "failed", detail: "channel not set" } })} />),
    "an older app (no preferences, its test line)": html(<AlertsScreen d={{ channel: "set", valid: true,
      last_test: { state: "failed", detail: "URLError: x", at: "12:00:00" } }} />),
  };
}
