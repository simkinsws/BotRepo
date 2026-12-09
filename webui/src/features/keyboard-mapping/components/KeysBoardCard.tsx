/* The keyboard card of the one-page editor (spec revision 3, 7.1 / 7.4): the board with one state per key, and the
   legend of its marks. While the bot's data has not arrived, the same board is drawn empty and dimmed (the skeleton). */
import { useMemo } from "react";
import { Bot, Lock } from "lucide-react";
import { Card } from "@/components/ui/card";
import { KEYS } from "../state/keyboardLayout";
import { useKeys } from "../state/keysPageStore";
import { type BoardKey, KeyboardBoard } from "./KeyboardBoard";
import { ActionIcon } from "./icons";

/** The legend lists only the marks the board shows now (an unsaved change, an advisory), so it stays one short line. */
function KeysLegend({ changed, advisory }: { changed: boolean; advisory: boolean }) {
  return (
    <ul className="km-legend km-keys-legend" aria-label="What the key marks mean">
      <li className="km-legend__item"><span className="km-legend-mark km-legend-mark--bot" aria-hidden="true"><Bot /></span>the bot presses it</li>
      <li className="km-legend__item"><span className="km-legend-mark km-legend-mark--icon" aria-hidden="true"><ActionIcon iconId="skill-burst" /></span>your game's item (reference only)</li>
      <li className="km-legend__item"><span className="km-legend-mark km-legend-mark--lock" aria-hidden="true"><Lock /></span>fixed / reserved</li>
      <li className="km-legend__item"><span className="km-legend-mark km-legend-mark--dim" aria-hidden="true">Aa</span>the bot never presses it</li>
      {changed && <li className="km-legend__item"><span className="km-legend-mark km-legend-mark--changed" aria-hidden="true" />unsaved change</li>}
      {advisory && <li className="km-legend__item"><span className="km-legend-mark km-legend-mark--advice" aria-hidden="true" />advisory</li>}
    </ul>
  );
}

const SKELETON: ReadonlyMap<string, BoardKey> = new Map(KEYS.map((k) => [k.id, { visual: "unassigned", conflict: false, tip: "Waiting for the bot's data", assigned: false }]));

export function KeysBoardCard() {
  const { state, dispatch, d } = useKeys();
  const loaded = state.page.loaded;
  const onSelect = useMemo(() => (code: string) => dispatch({ type: "select", code }), [dispatch]);
  const marks = useMemo(() => {
    const v = [...d.views.values()];
    return { changed: loaded && v.some((x) => x.changed), advisory: loaded && v.some((x) => x.advisory && !x.conflict) };
  }, [d.views, loaded]);
  return (
    <Card as="section" className="km-board-card" aria-labelledby="km-board-title" data-loading={loaded ? undefined : "true"}>
      <div className="km-board-card__head">
        <h2 id="km-board-title" className="km-card-label">Keyboard</h2>
        {/* while loading, the page banner alone says so (one message) */}
        {loaded && <span className="km-meta">Select a key: what your game has on it, and what the bot does with it.</span>}
      </div>
      {loaded
        ? <KeyboardBoard keys={d.views} selected={state.selected} onSelect={onSelect} label="Your keyboard: select a key" />
        : <div className="km-board-skeleton" aria-hidden="true"><KeyboardBoard keys={SKELETON} label="Keyboard (loading)" /></div>}
      <KeysLegend changed={marks.changed} advisory={marks.advisory} />
    </Card>
  );
}
