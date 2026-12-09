/* Test helper (not a test): the update card and its release notes rendered with react-dom/server, bundled by
   tests/design-system/render.mjs (entry "../update/cases.tsx"). Checked in tests/update-notes.test.ts (U-1, U-3).
   Tailwind also scans this folder: no class names here, and only plain words in the texts. */
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DsScope } from "@/components/ui/ds-scope";
import { notice, type UpdateInfo } from "@/screens/update/model";
import { ReleaseNotes } from "@/screens/update/notes-view";
import { UpdateCardView } from "@/screens/update/view";

/** Notes that try every kind of markup: each must stay literal text. */
export const HOSTILE = [
  "<b>bold</b> and <i>slanted</i>",
  "New Features",
  "- <img src=x onerror=alert(1)>",
  "- <script>alert(2)</script>",
  "- [link](javascript:alert(3)) and javascript:alert(4)",
  "Bug Fixes:",
  "* <a href=\"https://example.com\">a link</a>",
  "<iframe src=\"javascript:alert(5)\"></iframe> &amp; &lt;b&gt;",
].join("\n");

/** Every heading of the convention, with a release date (the notes as the card shows them). */
export const ALL = [
  "Release date: 2026-12-15",
  "One line of introduction.",
  "Important Notices",
  "- Read this first.",
  "New Features",
  "- A feature.",
  "Improvements",
  "- An improvement.",
  "Performance Improvements",
  "- Faster.",
  "Bug Fixes",
  "- A fix.",
].join("\n");

const base: UpdateInfo = { state: "available", current_version: "0.1.4", available_version: "0.1.5", notes: HOSTILE,
                           size: 231412345, progress: null, updated_from: null, error: null };
const check = { available_version: null, notes: null, size: null };
const card = (u: UpdateInfo, manual = false) => renderToStaticMarkup(
  <UpdateCardView u={u} n={notice(u, manual)!} left={null} onAction={() => undefined} />);
const notes = (text: string) => renderToStaticMarkup(<DsScope tooltips={false}><ReleaseNotes notes={text} version="0.1.5" /></DsScope>);

export function cases(): Record<string, string> {
  return {
    "notes hostile": notes(HOSTILE),
    "notes hostile plain": notes("<script>alert(6)</script>\n<b>no headings</b> javascript:alert(7)"),
    "notes all": notes(ALL),
    "notes empty sections": notes("Important Notices\n\nNew Features\nPerformance Improvements\nBug Fixes\n- only this"),
    "card offer": card(base),
    "card downloading": card({ ...base, state: "downloading", progress: 0.37 }),
    "card verifying": card({ ...base, state: "verifying" }),
    "card failed signature": card({ ...base, state: "failed", error: { code: "signature",
      message: "The update was refused: <script>alert(8)</script>." } }),
    "card ready": card({ ...base, state: "ready", size: null }),
    "card ready relaunch": card({ ...base, state: "ready", size: null, error: { code: "relaunch",
      message: "Version 0.1.5 is installed, but MS Farm Bot could not restart by itself. It closes now." } }),
    "card updated": card({ ...base, ...check, state: "updated", current_version: "0.1.5", updated_from: "0.1.4" }),
    "card rolled back": card({ ...base, ...check, state: "failed", error: { code: "rolled_back",
      message: "The update to version 0.1.5 did not finish starting, so MS Farm Bot went back to version 0.1.4. Your settings, profiles and calibration are kept." } }),
    "card up to date": card({ ...base, ...check, state: "up_to_date" }, true),
  };
}
