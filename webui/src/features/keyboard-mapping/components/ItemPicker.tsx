/* The item picker (spec revision 3, 7.3): a popover from "Choose item...", items chosen BY NAME with a search, in the
   groups Game functions / Potions / Skills / Buffs / Other, notes "reference only" and "MP: not used", "No item", and
   the footer that items are labels. It sits under the button that opened it (data-picker-anchor), takes the focus to
   its search field, and gives it back on close (Escape, outside click, a choice). Inside the import dialog it is
   rendered within the dialog, so the dialog's focus guard keeps it. C-6: each entry shows its original game icon when
   the catalog carries one, and entries that share a name carry their skill book (or catalog number) in the note. */
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { Ban, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SearchInput } from "@/components/ui/input";
import { ITEM_CAT, codeText } from "../state/characterKeys";
import { type CatalogItem, itemDistinctions, itemNote, searchItems } from "../state/itemCatalog";
import { useKeys } from "../state/keysPageStore";
import { ItemIcon } from "./icons";

const GAP = 6;
const MARGIN = 8;

export function ItemPicker({ inDialog = false }: { inDialog?: boolean }) {
  const { state, dispatch } = useKeys();
  const p = state.picker!;
  const ref = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const anchorSel = `[data-picker-anchor="${p.target}:${p.code}"]`;

  useLayoutEffect(() => {
    const el = ref.current;
    const anchor = document.querySelector<HTMLElement>(anchorSel);
    if (!el) return;
    const r = anchor?.getBoundingClientRect() ?? new DOMRect(window.innerWidth / 2, window.innerHeight / 3, 0, 0);
    const w = el.offsetWidth, h = el.offsetHeight;
    const below = r.bottom + GAP + h <= window.innerHeight - MARGIN;
    // measured at left 0 / top 0: the origin of the box it is placed in (the viewport, or a dialog that is one)
    const o = el.getBoundingClientRect();
    setPos({
      left: Math.max(MARGIN, Math.min(r.left, window.innerWidth - w - MARGIN)) - o.left,
      top: (below ? r.bottom + GAP : Math.max(MARGIN, r.top - GAP - h)) - o.top,
    });
    search.current?.focus();
    return () => { if (anchor && document.contains(anchor)) anchor.focus(); };
  }, [anchorSel]);

  useEffect(() => {
    const down = (e: PointerEvent) => {
      const t = e.target as Element;
      if (!ref.current?.contains(t) && !t.closest?.(anchorSel)) dispatch({ type: "picker/close" });
    };
    const close = () => dispatch({ type: "picker/close" });
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("resize", close);
    return () => { window.removeEventListener("pointerdown", down, true); window.removeEventListener("resize", close); };
  }, [dispatch, anchorSel]);

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); dispatch({ type: "picker/close" }); }
  };

  const im = state.importing;
  const current = p.target === "draft" ? state.draft.items[p.code] ?? null
    : im?.review ? im.review.rows.find((r) => r.code === p.code)?.item ?? null : im?.items[p.code] ?? null;
  const groups = searchItems(state.received.catalog, p.query, state.page.client);
  const distinct = itemDistinctions(state.received.catalog);
  const choose = (id: string | null) => dispatch({ type: "item", target: p.target, code: p.code, id });
  const k = codeText(p.code);
  return (
    <div ref={ref} className="km-picker" data-in-dialog={inDialog ? "true" : undefined} role="dialog" aria-label={`Choose the item on ${k}`}
      style={pos ?? { left: 0, top: 0, visibility: "hidden" }} onKeyDown={onKeyDown}>
      <div className="km-picker__head">
        <p className="km-picker__q">Your label for <span className="km-cap">{k}</span>: what you use it for in your game</p>
        <SearchInput ref={search} placeholder="Search items by name…" aria-label="Search items by name" value={p.query}
          onChange={(e) => dispatch({ type: "picker/query", query: e.target.value })} />
      </div>
      <div className="km-picker__groups">
        {/* each group in its category colour (the same as the keys on the keyboard): a lit title and icon tiles */}
        {groups.map((g) => (
          <div key={g.key} className="km-picker__group" role="group" aria-label={g.title} data-cat={ITEM_CAT[g.key as CatalogItem["kind"]] ?? "other"}>
            <div className="km-picker__title">{g.title}</div>
            <div className="km-picker__items">
              {g.items.map((x) => {
                const note = [distinct.get(x.id), itemNote(x, state.page.client)].filter(Boolean).join(" · ") || null;
                const on = x.id === current;
                return (
                  <button key={x.id} type="button" className="km-picker__item" aria-pressed={on} onClick={() => choose(x.id)}>
                    <span className="km-picker__icon" aria-hidden="true" data-cat={ITEM_CAT[x.kind]}><ItemIcon item={x} size={20} /></span>
                    <span className="km-picker__name">{x.name}</span>
                    {note && <span className="km-picker__note">{note}</span>}
                    {on && <Check className="km-picker__on" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
        {!groups.length && (
          <p className="km-picker__none">No item matches "{p.query}". Choose Other skill, Other buff or Other potion when your
            item is not in the list.</p>
        )}
      </div>
      <div className="km-picker__foot">
        <Button size="sm" icon={Ban} onClick={() => choose(null)} aria-pressed={current === null}>No item</Button>
        <p>Items are your labels. The bot presses only its attack key, its HP potion key and the fixed movement keys. It does not
          cast skills or buffs on its own, or manage cooldowns or MP.</p>
      </div>
    </div>
  );
}
