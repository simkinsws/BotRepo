/* PREVIEW ONLY: the isolated update-card preview (update-preview.html). It renders the production card (view.tsx)
   with one simulated payload (fixtures.ts) chosen by ?state=<id>; without a state it lists them all. The buttons only
   show which action was chosen: nothing is sent, there is no backend. "confirm" opens the app's existing confirmation
   (PromptHost, unchanged) through confirmLocal with the production confirmDialog text; its answer is shown, never
   acted on. */
import { useEffect, useRef, useState } from "react";
import { DsScope } from "@/components/ui/ds-scope";
import { PromptHost } from "@/components/PromptHost";
import { confirmLocal } from "@/bridge/client";
import { usePrompts } from "@/bridge/hooks";
import { confirmDialog, normalizeUpdate, notice, type NoticeAction } from "../model";
import { UpdateCardView } from "../view";
import { FIXTURES } from "./fixtures";
import "./preview.css";

let asked = false;

function Index() {
  return (
    <DsScope className="up-preview" tooltips={false}>
      <h1 className="up-preview__title">Update card preview (FIXTURE DATA, no backend)</h1>
      <ul className="up-preview__list">
        {FIXTURES.map((f) => <li key={f.id}><a className="up-preview__link" href={`?state=${f.id}`}>{f.id}</a> {f.label}</li>)}
      </ul>
    </DsScope>
  );
}

export function PreviewShell() {
  const id = new URLSearchParams(window.location.search).get("state");
  const f = FIXTURES.find((x) => x.id === id);
  const u = f?.u ? normalizeUpdate(f.u) : null;
  const n = notice(u, !!f?.manual);
  const promptOpen = usePrompts().length > 0;
  const root = useRef<HTMLDivElement>(null);
  const [last, setLast] = useState<string>("");

  useEffect(() => {                                    // the confirmation, exactly as Install... opens it
    if (!f?.confirm || asked) return;                  // once per page (StrictMode runs effects twice in dev)
    asked = true;
    const d = confirmDialog(u);
    if (d) void confirmLocal({ title: d.title, text: d.text, confirm: d.confirm })
      .then((ok) => setLast(ok ? "Install (preview: nothing is sent)" : "Cancel"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {                                    // inert under the confirmation, as in the app
    const el = root.current;
    if (!el) return;
    if (promptOpen) el.setAttribute("inert", ""); else el.removeAttribute("inert");
  });

  if (!f) return <Index />;
  const bad = f.u !== null && u === null;
  return (
    <>
      <DsScope className="up-preview up-preview--state" tooltips={false}>
        <p className="up-preview__tag">PREVIEW - simulated update state. FIXTURE DATA: versions, size, dates and release-notes text are examples. No backend.</p>
        <h1 className="up-preview__title">{f.label}</h1>
        {bad && <p className="up-preview__bad">This fixture is not a valid payload (normalizeUpdate refused it).</p>}
        {!bad && (f.note || !n) && <p className="up-preview__note">{f.note ?? "The card shows nothing in this state."}</p>}
        {last && <p className="up-preview__note">Chosen: {last}</p>}
        <p className="up-preview__nav"><a className="up-preview__link" href="?">All states</a></p>
      </DsScope>
      {u && n && <UpdateCardView u={u} n={n} left={f.left ?? null} rootRef={root}
        onAction={(a: NoticeAction) => setLast(`${a} (preview: nothing is sent)`)} />}
      <PromptHost />
    </>
  );
}
