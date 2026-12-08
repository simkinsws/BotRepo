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

const base: UpdateInfo = { state: "available", current_version: "0.1.3", available_version: "0.1.4", notes: HOSTILE,
                           size: 231412345, progress: null, error: null };
const card = (u: UpdateInfo) => renderToStaticMarkup(
  <UpdateCardView u={u} n={notice(u)!} left={null} onAction={() => undefined} />);

export function cases(): Record<string, string> {
  return {
    "notes hostile": renderToStaticMarkup(<DsScope tooltips={false}><ReleaseNotes notes={HOSTILE} version="0.1.4" /></DsScope>),
    "notes hostile plain": renderToStaticMarkup(<DsScope tooltips={false}>
      <ReleaseNotes notes={"<script>alert(6)</script>\n<b>no headings</b> javascript:alert(7)"} version="0.1.4" /></DsScope>),
    "card offer": card(base),
    "card downloading": card({ ...base, state: "downloading", progress: 0.37 }),
    "card verifying": card({ ...base, state: "verifying" }),
    "card failed signature": card({ ...base, state: "failed", error: { code: "signature",
      message: "The update was refused: <script>alert(8)</script>." } }),
    "card ready": card({ ...base, state: "ready", size: null }),
    "card ready relaunch": card({ ...base, state: "ready", size: null, error: { code: "relaunch",
      message: "Version 0.1.4 is installed, but MS Farm Bot could not restart by itself. It closes now." } }),
  };
}
