/* The release notes on the update card (UP-2): the sections of the plain-text convention (notes.ts), each with a
   heading, an icon and a token colour (never colour alone). Every piece of the notes is a React text node: no
   dangerouslySetInnerHTML, no HTML or Markdown parser, no link and no handler, so literal HTML, a script or a
   "javascript:" address in the notes is shown as text (U-3; tests/update-notes.test.ts). DS1: inside the card's
   DsScope; visual values from the design-system tokens only (update.css). */
import { useId, useMemo } from "react";
import { Bug, Sparkles, TrendingUp, type LucideIcon } from "lucide-react";
import { parseNotes, type NoteBlock, type SectionId } from "./notes";

const SECTION_ICON: Record<SectionId, LucideIcon> = { features: Sparkles, improvements: TrendingUp, fixes: Bug };

function Block({ b }: { b: NoteBlock }) {
  if (b.kind === "text") return <p className="up-notes__text">{b.text}</p>;
  return <ul className="up-notes__list">{b.items.map((t, i) => <li key={i} className="up-notes__item">{t}</li>)}</ul>;
}

/** "What's new in <version>": the parsed notes in a scrolling region (focusable, so the keyboard can scroll it). */
export function ReleaseNotes({ notes, version }: { notes: string | null; version: string }) {
  const parsed = useMemo(() => parseNotes(notes), [notes]);
  const id = useId();
  return (
    <div className="up-notes">
      <h3 className="up-notes__title" id={id}>What's new in {version}</h3>
      <div className="up-notes__body" role="region" aria-labelledby={id} tabIndex={0}>
        {parsed.kind === "empty" && <p className="up-notes__none">No release notes.</p>}
        {parsed.kind === "plain" && <p className="up-notes__text">{parsed.text}</p>}
        {parsed.kind === "sections" && <>
          {parsed.intro.map((b, i) => <Block key={`i${i}`} b={b} />)}
          {parsed.sections.map((s, i) => {
            const Icon = SECTION_ICON[s.id];
            return (
              <section key={`s${i}`} className="up-notes__section" data-section={s.id}>
                <h4 className="up-notes__heading"><Icon aria-hidden="true" />{s.title}</h4>
                {s.blocks.map((b, j) => <Block key={j} b={b} />)}
              </section>
            );
          })}
        </>}
      </div>
    </div>
  );
}
