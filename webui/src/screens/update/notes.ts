/* The release notes' restricted plain-text convention (UP-2 / U-2; authoring: release_build/PUBLISHING.md, "Release
   notes"). Pure (no React): unit-tested in webui/tests/update-notes.test.ts. The notes are the signed manifest's plain
   text (at most 20,000 characters, checked by Python and by normalizeUpdate); this module only splits them into blocks
   of text. Nothing is interpreted beyond these rules - no HTML, no Markdown, no links - and the page renders every
   piece as a React text node (notes-view.tsx), so a tag, a script or a "javascript:" address stays visible text.

   - A line that is exactly "New Features", "Improvements" or "Bug Fixes" (any case, an optional ":" at the end,
     spaces around it ignored) starts a section. Sections keep their authored order; a heading may repeat.
   - A line starting with "- ", "* " or "• " (at the start of the line) is a list item. A following line that starts
     with a space or a tab continues that item (joined with one space).
   - Blank lines separate paragraphs. Any other line is paragraph text, kept verbatim (line breaks and spaces kept).
   - Text before the first heading is the introduction.
   - Without any recognised heading the notes are shown as one plain block, as before. */

export type SectionId = "features" | "improvements" | "fixes";
export type NoteBlock = { kind: "text"; text: string } | { kind: "list"; items: string[] };
export interface NoteSection { id: SectionId; title: string; blocks: NoteBlock[] }
export type ParsedNotes =
  | { kind: "empty" }
  | { kind: "plain"; text: string }
  | { kind: "sections"; intro: NoteBlock[]; sections: NoteSection[] };

export const SECTION_TITLE: Record<SectionId, string> = {
  features: "New Features", improvements: "Improvements", fixes: "Bug Fixes",
};
const HEADING = new Map<string, SectionId>([["new features", "features"], ["improvements", "improvements"], ["bug fixes", "fixes"]]);
const ITEM = /^(?:- |\* |• )/;
const INDENT = /^[ \t]/;

/** The section a line starts, or null. */
export function headingOf(line: string): SectionId | null {
  return HEADING.get(line.trim().replace(/\s*:$/, "").toLowerCase()) ?? null;
}

/** The notes as the page shows them. */
export function parseNotes(raw: string | null | undefined): ParsedNotes {
  const text = (raw ?? "").replace(/\r\n?/g, "\n");
  if (!text.trim()) return { kind: "empty" };
  const lines = text.split("\n");
  if (!lines.some((l) => headingOf(l) !== null)) return { kind: "plain", text: text.trim() };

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
  return { kind: "sections", intro, sections };
}
