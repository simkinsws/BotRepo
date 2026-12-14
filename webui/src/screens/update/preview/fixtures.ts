/* PREVIEW ONLY: simulated "update" payloads for the isolated update-card preview (update-preview.html). FIXTURE DATA,
   no backend: nothing here is sent anywhere, and the production build never imports this folder. Each payload goes
   through the page's own normalizeUpdate, so a fixture is shown only if Python could have sent it.
   - Versions follow the owner's decision (2026-12-09): 0.1.4 = the manually installed baseline (perf1 + the Auto
     Update improvements only); 0.1.5 = the integrated version, delivered by Auto Update from 0.1.4 (its manifest's
     min_version = 0.1.4).
   - The app's messages are the strings msbot/ui/update_commands.py sends; the reasons in brackets (the update core's
     own words) are ILLUSTRATIVE examples. The size and the release dates are examples.
   - The release-notes texts are FIXTURE TEXT for the layout. NOTES_014 names only the Auto Update improvements of
     0.1.4 (this branch); NOTES_015 names only changes the owner accepted as completed (the Overlay V2 HUD, offline
     closure, tag overlay-v2-offline) and nothing unfinished. Neither is the published text: the owner writes and signs
     the real notes (release_build/PUBLISHING.md). */
import { APP_NAME, type UpdateInfo } from "../model";

export const SIZE = 231412345;
const BASE = "0.1.3", CUR = "0.1.4", NEW = "0.1.5";

/** FIXTURE TEXT: 0.1.4's notes, the Auto Update improvements only (the Patch Notes preview). */
export const NOTES_014 = [
  "Release date: 2026-12-10",
  "This version improves how MS Farm Bot updates itself.",
  "",
  "Important Notices",
  "- Install this version with the full installer. Later versions arrive through the update card.",
  "",
  "New Features",
  "- Release notes in sections, with the version and its release date.",
  "- A confirmation once an update has started correctly, with the version you now have.",
  "",
  "Improvements",
  "- The update card shows the exact download size from the signed update information.",
  "- Each step is shown as it happens: download (with its percentage), check, install and restart.",
  "- Clearer messages when an update fails: what happened, what it means and what to do next.",
  "",
  "Bug Fixes",
  "- A new version is kept only once its window and controls are working. If it cannot get that far,",
  "  MS Farm Bot goes back to the previous version by itself and tells you.",
].join("\n");

/** FIXTURE TEXT: 0.1.5's notes, only owner-accepted completed changes (the Overlay V2 HUD). */
export const NOTES = [
  "Release date: 2026-12-20",
  "This version brings the new in-game overlay.",
  "",
  "Improvements",
  "- The in-game overlay is one compact status panel instead of many boxes on the game picture.",
  "- HP, MP and the target show a dash when their reading is out of date, never an old value as current.",
  "",
  "Performance Improvements",
  "- The overlay takes about half the time to draw.",
].join("\n");

/** Notes without any recognised heading: one plain block, as before. */
export const PLAIN = [
  "What's new:",
  "- The in-game overlay is one compact status panel.",
  "- Clearer update messages.",
  "",
  "See you in the next version.",
].join("\n");

/** Notes that contain literal HTML, a script and javascript: addresses: shown as text (U-3). */
export const HOSTILE = [
  "<b>This is not bold</b> and <i>not slanted</i>.",
  "",
  "New Features",
  "- <img src=x onerror=alert(1)> stays text",
  "- <script>alert('not run')</script>",
  "- [a link](javascript:alert(2)) and javascript:alert(3) are not links",
  "",
  "Bug Fixes",
  "- <a href=\"https://example.com\">not a link either</a> &amp; &lt;b&gt;",
].join("\n");

const offer: UpdateInfo = { state: "available", current_version: CUR, available_version: NEW, notes: NOTES, size: SIZE,
                            progress: null, updated_from: null, error: null };
const at = (o: Partial<UpdateInfo>): UpdateInfo => ({ ...offer, ...o });
const failed = (code: string, message: string, o: Partial<UpdateInfo> = {}): UpdateInfo =>   // Python sends no size with "failed"
  at({ state: "failed", size: null, error: { code, message }, ...o });
const atCheck = { available_version: null, notes: null, size: null };        // a check result: no offer

export interface Fixture {
  id: string;
  label: string;
  u: UpdateInfo | null;
  /** "ready": seconds left before the app closes */
  left?: number;
  /** show the confirmation (the app's prompt) over the card */
  confirm?: boolean;
  /** the user asked for this check (Try again): its "checking" and "up to date" show */
  manual?: boolean;
  note?: string;
}

export const FIXTURES: Fixture[] = [
  { id: "available", label: `Available: ${NEW} (fixture notes: accepted changes only) and the download size`, u: offer },
  { id: "notes-014", label: `Patch Notes: the ${CUR} release notes (FIXTURE TEXT: the Auto Update improvements only)`,
    u: at({ current_version: BASE, available_version: CUR, notes: NOTES_014 }),
    note: `${CUR} is installed manually over ${BASE}; this only shows how its notes render on the card.` },
  { id: "available-plain", label: "Available: notes without headings (one plain block)", u: at({ notes: PLAIN }) },
  { id: "available-html", label: "Available: notes with literal HTML, a script and javascript: text", u: at({ notes: HOSTILE }) },
  { id: "available-empty", label: "Available: no release notes", u: at({ notes: "" }) },
  { id: "confirm", label: "Install... pressed: the existing confirmation (the size, the notes as plain text)", u: offer, confirm: true },
  { id: "checking", label: "Try again pressed: checking for updates", u: at({ state: "checking", ...atCheck }), manual: true },
  { id: "up-to-date", label: "Try again pressed: up to date", u: at({ state: "up_to_date", ...atCheck }), manual: true },
  { id: "downloading-0", label: "Downloading: 0 %", u: at({ state: "downloading", progress: 0 }) },
  { id: "downloading-37", label: "Downloading: 37 %", u: at({ state: "downloading", progress: 0.37 }) },
  { id: "downloading-100", label: "Downloading: 100 %", u: at({ state: "downloading", progress: 1 }) },
  { id: "verifying", label: "Checking the download (a named step, no percentage)", u: at({ state: "verifying" }) },
  { id: "installing", label: "Installing (a named step, no percentage)", u: at({ state: "installing" }) },
  { id: "ready", label: "Installed: the restart countdown", u: at({ state: "ready", size: null }), left: 3 },
  { id: "ready-relaunch", label: "Installed, but the app could not restart itself (error relaunch)", left: 2,
    u: at({ state: "ready", size: null, error: { code: "relaunch",
      message: `Version ${NEW} is installed, but ${APP_NAME} could not restart by itself. It closes now: start it again from the Start menu.` } }) },
  { id: "updated", label: `Success: ${NEW} started correctly (readiness recorded)`,
    u: at({ state: "updated", current_version: NEW, updated_from: CUR, ...atCheck }) },
  { id: "failed-farming", label: "Failed: farming running or the bot's state unreadable at the install step (farming)",
    u: failed("farming", "The update was not installed: farming was running, or the bot's state could not be read, at "
              + "the install step. Make sure farming is stopped and a map is open, then install again.") },
  { id: "failed-signature", label: "Failed: the signature could not be verified (signature)",
    u: failed("signature", `The update was refused: it is not signed by the ${APP_NAME} update key (no built-in key verifies the manifest's signature).`, atCheck) },
  { id: "failed-manifest", label: "Failed: update information unreadable (manifest)",
    u: failed("manifest", "The update information could not be read (GitHub could not be reached (timed out)).", atCheck) },
  { id: "failed-package", label: "Failed: the download was interrupted or the package was refused (package)",
    u: failed("package", "The downloaded update did not verify; nothing was installed.") },
  { id: "failed-apply", label: "Failed: the install was refused (apply)",
    u: failed("apply", "The update could not be installed; the installed version is unchanged (apply refused: the current version has not yet recorded that it starts (pending)).") },
  { id: "failed-changed", label: "Failed: the offer changed after the confirmation (changed)",
    u: failed("changed", "The update offer changed after you confirmed it; nothing was installed. Check again.") },
  { id: "failed-error", label: "Failed: an unexpected error (error)",
    u: failed("error", "The update failed; nothing was installed (an unexpected error).") },
  { id: "manual-required", label: "Needs the full installer (manual_required)",
    u: failed("manual_required", "Version 0.2.0 needs the full installer: this version is too old to update directly.",
              { available_version: "0.2.0", size: null }) },
  { id: "rolled-back", label: `Rollback: ${NEW} did not finish starting, ${CUR} restored (rolled_back, first start after it)`,
    u: failed("rolled_back", `The update to version ${NEW} did not finish starting, so ${APP_NAME} went back to version ${CUR}. `
              + "Your settings, profiles and calibration are kept.", atCheck) },
  { id: "unavailable", label: "Not available in this build (unavailable): nothing is shown, unchanged",
    u: { ...offer, ...atCheck, state: "idle", error: { code: "unavailable",
      message: "Updates are not available in this build (this is not an installed build)." } },
    note: "The card stays quiet for a build without updates (a run from source, no key, no source): unchanged behaviour." },
];
