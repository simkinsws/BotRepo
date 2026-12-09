/* The item picker (spec revision 3, 7.3): a popover from "Choose item...", items chosen BY NAME with a search and a
   category filter (All / Skills / Potions / Buffs / Functions, from each entry's kind), in the groups Game functions /
   Potions / Skills / Buffs / Other, notes "reference only" and "MP: not used", "No item", and the footer that items
   are labels. It sits under (or over) the button that opened it (data-picker-anchor), takes the focus to its search
   field once it is shown, and gives it back on close (Escape, outside click, a choice). It never covers an emergency-
   stop region ([data-estop-zone]: the app header's Emergency stop and F12 notice, the import dialog's own emergency
   stop): its height is limited to the room between that region and its button. Inside the import dialog it is
   rendered within the dialog, so the dialog's focus guard keeps it. C-6: each entry shows its original game icon when
   the catalog carries one, and entries that share a name carry their skill book (or catalog number) in the note. */
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { Ban, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SearchInput } from "@/components/ui/input";
import { ITEM_CAT, codeText } from "../state/characterKeys";
import { type CatalogItem, PICKER_CATEGORIES, type PickerCategory, itemDistinctions, itemNote, searchItems } from "../state/itemCatalog";
import { useKeys } from "../state/keysPageStore";
import { ItemIcon } from "./icons";
import { MARGIN, placePopover, popoverBand } from "./placement";

export function ItemPicker({ inDialog = false }: { inDialog?: boolean }) {
  const { state, dispatch } = useKeys();
  const p = state.picker!;
  const ref = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number; maxHeight: number } | null>(null);
  const [category, setCategory] = useState<PickerCategory>("all");
  const anchorSel = `[data-picker-anchor="${p.target}:${p.code}"]`;

  useLayoutEffect(() => {
    const el = ref.current;
    const anchor = document.querySelector<HTMLElement>(anchorSel);
    if (!el) return;
    const r = anchor?.getBoundingClientRect() ?? new DOMRect(window.innerWidth / 2, window.innerHeight / 3, 0, 0);
    const w = el.offsetWidth, h = el.offsetHeight;
    // the emergency-stop regions of its own layer: the page's outside a dialog; inside a dialog, that dialog's
    const layer = el.closest(".ds-dialog");
    const zones = [...document.querySelectorAll<HTMLElement>("[data-estop-zone]")]
      .filter((z) => (layer ? layer.contains(z) : !z.closest(".ds-dialog")) && z.getClientRects().length > 0)
      .map((z) => z.getBoundingClientRect());
    const cap = parseFloat(getComputedStyle(el).maxHeight);
    const at = placePopover(r, h, popoverBand(r, zones, window.innerHeight), Number.isFinite(cap) ? cap : h);
    // measured at left 0 / top 0: the origin of the box it is placed in (the viewport, or a dialog that is one)
    const o = el.getBoundingClientRect();
    setPos({ left: Math.max(MARGIN, Math.min(r.left, window.innerWidth - w - MARGIN)) - o.left, top: at.top - o.top, maxHeight: at.maxHeight });
    return () => { if (anchor && document.contains(anchor)) anchor.focus(); };
  }, [anchorSel]);

  // the search field takes the focus once the picker is placed and shown (a hidden field cannot take it), so the user
  // types at once
  const shown = pos !== null;
  useLayoutEffect(() => { if (shown) search.current?.focus(); }, [shown]);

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
  const groups = searchItems(state.received.catalog, p.query, state.page.client, category);
  const distinct = itemDistinctions(state.received.catalog);
  const choose = (id: string | null) => dispatch({ type: "item", target: p.target, code: p.code, id });
  const pick = (c: PickerCategory) => { setCategory(c); if (list.current) list.current.scrollTop = 0; };
  const k = codeText(p.code);
  const catLabel = PICKER_CATEGORIES.find((c) => c.key === category)!.label;
  return (
    <div ref={ref} className="km-picker" data-in-dialog={inDialog ? "true" : undefined} role="dialog" aria-label={`Choose the item on ${k}`}
      style={pos ?? { left: 0, top: 0, visibility: "hidden" }} onKeyDown={onKeyDown}>
      <div className="km-picker__head">
        <p className="km-picker__q">Your label for <span className="km-cap">{k}</span>: what you use it for in your game</p>
        <SearchInput ref={search} placeholder="Search items by name…" aria-label="Search items by name" value={p.query}
          onChange={(e) => dispatch({ type: "picker/query", query: e.target.value })} />
        <div className="km-picker__cats" role="group" aria-label="Item category">
          {PICKER_CATEGORIES.map((c) => (
            <button key={c.key} type="button" className="km-chip" aria-pressed={category === c.key} onClick={() => pick(c.key)}>{c.label}</button>
          ))}
        </div>
      </div>
      <div ref={list} className="km-picker__groups">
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
          <p className="km-picker__none">{p.query.trim() ? `No item matches "${p.query}"${category === "all" ? "" : ` in ${catLabel}`}.`
            : `No item in ${catLabel}.`} Choose Other skill, Other buff or Other potion when your item is not in the list.</p>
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
