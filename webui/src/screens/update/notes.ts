/* The release notes' restricted plain-text convention (UP-2 / U-2; authoring: release_build/PUBLISHING.md, "Release
   notes"). Pure (no React): unit-tested in webui/tests/update-notes.test.ts. The notes are the signed manifest's plain
   text (at most 20,000 characters, checked by Python and by normalizeUpdate); this module only splits them into blocks
   of text. Nothing is interpreted beyond these rules - no HTML, no Markdown, no links - and the page renders every
   piece as a React text node (notes-view.tsx), so a tag, a script or a "javascript:" address stays visible text.

   - The FIRST non-blank line may be "Release date: YYYY-MM-DD" (any case, spaces around the parts ignored, a real
     calendar date from 2000 on): the release date, shown with the version ("15 December 2026", fixed English) and
     removed from the text. Any other form, or such a line further down, stays text.
   - A line that is exactly "New Features", "Improvements", "Bug Fixes", "Performance Improvements" or "Important
     Notices" (any case, an optional ":" at the end, spaces around it ignored) starts a section. Sections keep their
     authored order; a heading may repeat. A section without any content is not shown.
   - A line starting with "- ", "* " or "• " (at the start of the line) is a list item. A following line that starts
     with a space or a tab continues that item (joined with one space).
   - Blank lines separate paragraphs. Any other line is paragraph text, kept verbatim (line breaks and spaces kept).
   - Text before the first heading is the introduction.
   - Without any recognised heading the notes are shown as one plain block, as before. Nothing left: no release notes
     (the date, if any, is still shown).
   Backward compatible: the manifest field is unchanged plain text, and builds without this parser (0.1.2 / 0.1.3)
   show the whole notes as plain text in their confirmation, where every line of the convention reads as written. */

export type SectionId = "features" | "improvements" | "fixes" | "performance" | "notices";
export type NoteBlock = { kind: "text"; text: string } | { kind: "list"; items: string[] };
export interface NoteSection { id: SectionId; title: string; blocks: NoteBlock[] }
/** `date`: the release date as shown ("15 December 2026"), or null. */
export type ParsedNotes =
  | { kind: "empty"; date: string | null }
  | { kind: "plain"; text: string; date: string | null }
  | { kind: "sections"; intro: NoteBlock[]; sections: NoteSection[]; date: string | null };

export const SECTION_TITLE: Record<SectionId, string> = {
  features: "New Features", improvements: "Improvements", fixes: "Bug Fixes",
  performance: "Performance Improvements", notices: "Important Notices",
};
const HEADING = new Map<string, SectionId>(
  (Object.entries(SECTION_TITLE) as [SectionId, string][]).map(([id, title]) => [title.toLowerCase(), id]));
const ITEM = /^(?:- |\* |• )/;
const INDENT = /^[ \t]/;

/** The section a line starts, or null. */
export function headingOf(line: string): SectionId | null {
  return HEADING.get(line.trim().replace(/\s*:$/, "").toLowerCase()) ?? null;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"];
const DATE_LINE = /^\s*release date\s*:\s*(\d{4})-(\d{2})-(\d{2})\s*$/i;

/** "15 December 2026" for a "Release date: 2026-12-15" line, or null (another line, or not a real date). */
export function releaseDateOf(line: string): string | null {
  const m = DATE_LINE.exec(line);
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const t = new Date(Date.UTC(y, mo - 1, d));
  if (y < 2000 || t.getUTCFullYear() !== y || t.getUTCMonth() !== mo - 1 || t.getUTCDate() !== d) return null;
  return `${d} ${MONTHS[mo - 1]} ${y}`;
}

/** The notes as the page shows them. */
export function parseNotes(raw: string | null | undefined): ParsedNotes {
  let lines = (raw ?? "").replace(/\r\n?/g, "\n").split("\n");
  const first = lines.findIndex((l) => l.trim() !== "");
  const date = first < 0 ? null : releaseDateOf(lines[first]);
  if (date) lines = lines.slice(first + 1);
  const text = lines.join("\n");
  if (!text.trim()) return { kind: "empty", date };
  if (!lines.some((l) => headingOf(l) !== null)) return { kind: "plain", text: text.trim(), date };

  const intro: NoteBlock[] = [];
  const sections: NoteSection[] = [];
  let blocks = intro;
  let para: { kind: "text"; text: string } | null = null;      // the open paragraph
  let list: { kind: "list"; items: string[] } | null = null;   // the open list
  let inItem = false;                                          // the last line belonged to a list item
  const close = () => { para = null; list = null; inItem = false; };

  for (const line of lines) {
    const h = headingOf(line);
    if (h !== null) {
      close();
      const s: NoteSection = { id: h, title: SECTION_TITLE[h], blocks: [] };
      sections.push(s);
      blocks = s.blocks;
      continue;
    }
    if (!line.trim()) { close(); continue; }
    const m = ITEM.exec(line);
    const item = m ? line.slice(m[0].length).trim() : "";
    if (m && item) {
      para = null;
      if (!list) { list = { kind: "list", items: [] }; blocks.push(list); }
      list.items.push(item);
      inItem = true;
      continue;
    }
    if (inItem && list && INDENT.test(line)) {
      list.items[list.items.length - 1] += ` ${line.trim()}`;
      continue;
    }
    list = null;
    inItem = false;
    if (para) para.text += `\n${line}`;
    else { para = { kind: "text", text: line }; blocks.push(para); }
  }
  const shown = sections.filter((x) => x.blocks.length > 0);            // a heading without content is not shown
  if (!intro.length && !shown.length) return { kind: "empty", date };
  return { kind: "sections", intro, sections: shown, date };
}
