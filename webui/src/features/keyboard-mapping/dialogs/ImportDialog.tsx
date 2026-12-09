/* "Import keys from the game" (spec revision 3.3, 9.1 / 9.4; C-7 contract "Page"). Prepare, then ONE picture from one
   of two sources: "Use the game window now" (the picture the bot holds) or "Open a screenshot file..." (Python opens its
   own Open dialog: the page has NO file input, no drop and no paste). Then Review (Level 2 suggestions: Found / Check /
   Empty / Not applied, bot keys found only from items that suggest a role, never pre-selected; C-9, not in this
   version) or Level 1 (the picture beside the keyboard, items chosen with the picker). "Apply to keys" changes the
   DRAFT only; Save writes it. Closing the dialog (Cancel, Apply, its own close) drops the picture (keysPageStore). The
   picture is the bot's display copy (a data URL pushed by Python), never read from a file by the page. No recognition
   runs. */
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import {
  ArrowLeft, CircleAlert, CircleCheck, CircleX, Eraser, FileImage, Hourglass, Info, ListChecks, Maximize2, Minimize2, MonitorDot, Search,
  type LucideIcon,
} from "lucide-react";
import { EstopBar, useCtl } from "@/components/controls";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog } from "@/components/ui/dialog";
import { AlertBanner } from "@/components/ui/feedback";
import { cx } from "@/components/ui/ds-context";
import { RESERVED_CODE, checkDraft, codeText, diffKeys, keyViews } from "../state/characterKeys";
import { type CatalogItem, itemsById } from "../state/itemCatalog";
import { KEYS } from "../state/keyboardLayout";
import { type ImportRow, type ImportReview, countLine, countReview, pendingApply, visibleRows } from "../state/keysImport";
import type { ImportPicture, ImportState } from "../state/keysPage";
import { useKeys } from "../state/keysPageStore";
import { type BoardKey, KeyboardBoard } from "../components/KeyboardBoard";
import { ItemPicker } from "../components/ItemPicker";
import { ItemName, KeyCap } from "../components/itemParts";

const STEPS = ["Prepare", "Choose the picture", "Review", "Apply"];
const STATUS_WORD: Record<ImportRow["status"], string> = { found: "Found", check: "Check", empty: "Empty", not_applied: "Not applied" };
const ROLE_WORD = { attack: "the attack key", hp_potion: "the HP potion key" } as const;

function Steps({ at }: { at: number }) {
  return (
    <ol className="km-isteps" aria-label="Import steps">
      {STEPS.map((s, i) => <li key={s} className="km-isteps__item" data-state={i < at ? "done" : i === at ? "current" : "todo"}
        aria-current={i === at ? "step" : undefined}><span className="km-isteps__n">{i + 1}</span>{s}</li>)}
    </ol>
  );
}

/** a CSS-drawn schematic example until the owner's example pictures (A-7): never a game image; its texts are real
    guidance. Large enough to see what makes the picture right or wrong; the verdict is a lit mark on the picture and
    the first word of the caption. */
function Example({ good }: { good: boolean }) {
  const Mark = good ? CircleCheck : CircleX;
  return (
    <figure className="km-example" data-kind={good ? "good" : "bad"}>
      <div className="km-example__pic" aria-hidden="true">
        <div className="km-example__win">
          <span className="km-example__bar" />
          <span className="km-example__grid">{Array.from({ length: 36 }, (_, i) => <span key={i} data-on={[2, 5, 9, 14, 20, 23, 30].includes(i) || undefined} />)}</span>
        </div>
        {!good && <span className="km-example__cover" />}
        <span className="km-example__mark"><Mark /></span>
      </div>
      <figcaption>
        <span className="km-example__verdict">{good ? "Correct" : "Incorrect"}</span>
        {good ? "The whole key settings window, nothing over it" : "Cut off, or covered by another window"}
      </figcaption>
    </figure>
  );
}

/** one of the two picture sources: a large target with its own icon and a one-line description */
function Source({ icon: Icon, title, sub, busyText, busy, disabled, onClick }: {
  icon: LucideIcon; title: string; sub: string; busyText: string; busy: boolean; disabled: boolean; onClick: () => void;
}) {
  return (
    <button type="button" className="km-source" disabled={disabled} aria-busy={busy || undefined} onClick={onClick}>
      <span className="km-source__icon" aria-hidden="true">{busy ? <Hourglass /> : <Icon />}</span>
      <span className="km-source__text">
        <span className="km-source__title">{busy ? busyText : title}</span>
        <span className="km-source__sub">{sub}</span>
      </span>
    </button>
  );
}

/** What the picture frame shows for a picture without an image: provided by the PREVIEW only (its mock backend holds no
    picture; preview/main.tsx). The app never provides it: a picture without an image shows an empty frame there. */
export interface PictureStandIn {
  /** a note after the frame's name */
  note: string;
  /** the frame's content, from the board's keys (the review's results when there is a review) */
  render: (keys: ReadonlyMap<string, BoardKey>) => ReactNode;
}
export const PictureStandInContext = createContext<PictureStandIn | null>(null);

/** The picture in the existing picture frame (its class names are the page stylesheet's): the bot's display copy as an
    <img> with its alt text and the held picture's width / height (the base stylesheet keeps an image inside its box at
    its own proportions). Not draggable: the picture never leaves the page. "Enlarge" gives it the dialog's whole width
    (the keyboard or the review moves below it). */
function Picture({ picture, keys }: { picture: ImportPicture | null; keys: ReadonlyMap<string, BoardKey> }) {
  const [big, setBig] = useState(false);
  const standIn = useContext(PictureStandInContext);
  const image = picture?.image ?? null;
  const note = !image && standIn ? standIn.note : null;
  return (
    <figure className="km-mock-pic" data-big={big ? "true" : undefined}>
      <div className="km-mock-pic__frame">
        <div className="km-mock-pic__bar">
          <span className="km-mock-pic__name">{note ? <>Key settings <span>{note}</span></> : "Key settings"}</span>
          <Button size="sm" variant="ghost" icon={big ? Minimize2 : Maximize2} aria-pressed={big} onClick={() => setBig(!big)}>
            {big ? "Smaller" : "Enlarge"}
          </Button>
        </div>
        {image ? <img src={image} width={picture!.width} height={picture!.height} alt="Your picture of the game's key settings window" draggable={false} />
          : standIn?.render(keys)}
      </div>
      <figcaption><span className="km-mock-pic__label">{picture?.label ?? ""}</span></figcaption>
    </figure>
  );
}

function pictureKeys(review: ImportReview | null, ids: Map<string, CatalogItem>): Map<string, BoardKey> {
  const rows = new Map(review?.rows.map((r) => [r.code, r]) ?? []);
  return new Map(KEYS.map((k) => {
    const r = rows.get(k.id);
    const x = r?.item ? ids.get(r.item) : undefined;
    const visual = !r || r.status === "empty" ? "unassigned" : r.status === "found" ? "import-found" : r.status === "check" ? "import-check" : "import-na";
    return [k.id, { visual, conflict: false, iconId: x?.icon ?? null, art: x?.art ?? null, artName: x?.name, assigned: !!x,
      tip: r ? `${k.name}: ${STATUS_WORD[r.status]}${x ? ` · ${x.name}` : ""}` : k.name }];
  }));
}

/** a refusal reason as sent ("stop farming first") after its title: "No game picture: stop farming first." */
const reasonText = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);

function SourceStep({ im }: { im: ImportState }) {
  const { picture } = useKeys();
  const busy = im.busy;
  // the owner's menu path (A-6) is not available yet: the text names no path. The two drawings are schematic (no game
  // image, no placeholder or mock wording) until the owner's example pictures (A-7) replace them.
  return (
    <>
      <Steps at={busy || im.cleared ? 1 : 0} />
      <p className="km-import__lead">In the game, open the key settings window. Keep the whole window visible.</p>
      <div className="km-examples">
        <Example good />
        <Example good={false} />
      </div>
      <div className="km-sources" role="group" aria-label="Where the picture comes from">
        <Source icon={MonitorDot} title="Use the game window now" sub="The picture MS Farm Bot already holds" busyText="Taking the picture…"
          busy={busy === "game"} disabled={!!busy} onClick={() => picture("game")} />
        <Source icon={FileImage} title="Open a screenshot file…" sub="PNG, JPEG or BMP, up to 20 MB" busyText="Waiting for the file…"
          busy={busy === "file"} disabled={!!busy} onClick={() => picture("file")} />
      </div>
      {im.cleared && <AlertBanner tone="info" icon={Info} role="status"><span>{im.cleared}</span></AlertBanner>}
      {im.error && (
        <AlertBanner icon={CircleAlert} role="alert">
          <span><span className="km-banner__title">{im.error.source === "game" ? "No game picture" : "File not used"}: </span>{reasonText(im.error.text)}</span>
        </AlertBanner>
      )}
      <p className="km-meta">The picture stays in memory and is dropped when you close this dialog.</p>
    </>
  );
}

function RowView({ row, ids }: { row: ImportRow; ids: Map<string, CatalogItem> }) {
  const { dispatch } = useKeys();
  const x = row.item ? ids.get(row.item) : undefined;
  const now = row.current ? ids.get(row.current) : undefined;
  const same = !!row.item && row.item === row.current;
  const locked = row.status === "not_applied" || (row.status === "check" && !row.item) || same;
  const k = codeText(row.code);
  const what = row.status === "empty" ? `Clear ${k}` : `${k}: ${x?.name ?? "no choice yet"}`;
  return (
    <li className="km-irow" data-status={row.status} data-ticked={row.ticked || undefined}>
      <Checkbox checked={row.ticked} disabled={locked} aria-label={`Apply ${what}`}
        onCheckedChange={(v) => dispatch({ type: "import/tick", code: row.code, on: v === true })} />
      <KeyCap code={row.code} />
      <span className="km-irow__main">
        {row.status === "empty" ? <span>Empty in the picture{now && <>: tick to clear <span className="km-muted">({now.name})</span></>}</span>
          : x ? <ItemName item={x} />
            : row.status === "check" ? (
              row.candidates.length
                ? <span className="km-irow__cands">Which one?{row.candidates.map((id) => {
                    const c = ids.get(id);
                    return c && <button key={id} type="button" className="km-irow__cand" onClick={() => dispatch({ type: "item", target: "import", code: row.code, id })}>{c.name}</button>;
                  })}</span>
                : <span className="km-muted">An icon the catalog does not know</span>)
              : null}
        {row.note && <span className="km-irow__note">{row.note}</span>}
        {same && <span className="km-irow__note">Already on this page.</span>}
        {!same && now && row.status !== "empty" && row.status !== "not_applied" && <span className="km-irow__note">Now: {now.name}</span>}
      </span>
      <span className="km-irow__status" data-status={row.status}>{STATUS_WORD[row.status]}</span>
      {(row.status === "check" || row.status === "found") && (
        <Button size="sm" variant="ghost" icon={Search} data-picker-anchor={`import:${row.code}`}
          onClick={() => dispatch({ type: "picker/open", target: "import", code: row.code })}>{row.status === "check" ? "Choose…" : "Change…"}</Button>
      )}
    </li>
  );
}

function ReviewStep({ im }: { im: ImportState }) {
  const { state, dispatch } = useKeys();
  const ids = useMemo(() => itemsById(state.received.catalog), [state.received.catalog]);
  const review = im.review!;
  const keys = useMemo(() => pictureKeys(review, ids), [review, ids]);
  return (
    <>
      <Steps at={2} />
      <p className="km-import__count"><ListChecks aria-hidden="true" />{countLine(countReview(review))}</p>
      <div className="km-import__review">
        <Picture picture={im.picture} keys={keys} />
        <div className="km-import__rows">
          {review.roles.length > 0 && (
            <section className="km-isec" aria-labelledby="km-isec-roles">
              <h3 id="km-isec-roles">Bot keys found</h3>
              <p className="km-meta">Never selected for you. A skill or a buff is never offered as a bot key.</p>
              <ul className="km-irows">
                {review.roles.map((r, i) => {
                  const x = ids.get(r.item);
                  return (
                    <li key={`${r.role}:${r.code}`} className="km-irow km-irow--role" data-already={r.already || undefined}>
                      {r.already ? <CircleCheck className="km-irow__ok" aria-hidden="true" />
                        : <Checkbox checked={r.use} aria-label={`Use ${codeText(r.code)} as ${ROLE_WORD[r.role]}`}
                            onCheckedChange={(v) => dispatch({ type: "import/role", index: i, on: v === true })} />}
                      <KeyCap code={r.code} />
                      <span className="km-irow__main">
                        {x ? <ItemName item={x} kind={false} /> : <span>{r.item}</span>}
                        <span className="km-irow__note">{r.already ? `Already ${ROLE_WORD[r.role]}` : `Use as ${ROLE_WORD[r.role]}`}</span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          <section className="km-isec" aria-labelledby="km-isec-keys">
            <h3 id="km-isec-keys">Keys</h3>
            <ul className="km-irows">{visibleRows(review).map((row) => <RowView key={row.code} row={row} ids={ids} />)}</ul>
          </section>
        </div>
      </div>
      {state.picker?.target === "import" && <ItemPicker inDialog />}
    </>
  );
}

function Level1Step({ im }: { im: ImportState }) {
  const { state, dispatch } = useKeys();
  const { draft, page, received } = state;
  const ids = useMemo(() => itemsById(received.catalog), [received.catalog]);
  const next = useMemo(() => ({ ...draft, items: im.items }), [draft, im.items]);
  const views = useMemo(() => keyViews(next, draft, page.rules, received.catalog, checkDraft(next, page.rules, received.catalog)),
    [next, draft, page.rules, received.catalog]);
  const plain = useMemo(() => pictureKeys(null, ids), [ids]);
  const sel = im.selected;
  const x = sel ? ids.get(im.items[sel] ?? "") : undefined;
  return (
    <>
      <Steps at={2} />
      <AlertBanner tone="info" icon={Info} role="status">
        <span>{im.notice ?? "Suggestions are not available for this picture."} Select a key, then choose what the picture shows on it.</span>
      </AlertBanner>
      {/* the picture beside the keyboard's main block; the navigation keys and the keypad open on request (the shared
          expandable sections), so the dialog's footer stays in view */}
      <div className="km-import__level1">
        <Picture picture={im.picture} keys={plain} />
        <div className="km-import__board">
          <KeyboardBoard keys={views} selected={sel} onSelect={(code) => dispatch({ type: "import/select", code })} label="Keys: select one to choose its item" />
          <div className="km-import__pick">
            {!sel ? <span className="km-meta">Select a key on the keyboard.</span>
              : sel === RESERVED_CODE ? <><KeyCap code={sel} /><span className="km-muted">F12 is the bot's emergency stop; it never has a label.</span></>
                : <>
                  <KeyCap code={sel} />
                  {x ? <ItemName item={x} /> : <span className="km-muted">no item</span>}
                  <span className="km-spacer" />
                  <Button size="sm" icon={Search} data-picker-anchor={`import:${sel}`}
                    onClick={() => dispatch({ type: "picker/open", target: "import", code: sel })}>Choose item…</Button>
                  <Button size="sm" icon={Eraser} disabled={!x} onClick={() => dispatch({ type: "item", target: "import", code: sel, id: null })}>Clear</Button>
                </>}
          </div>
        </div>
      </div>
      {state.picker?.target === "import" && <ItemPicker inDialog />}
    </>
  );
}

export function ImportDialog() {
  const { state, dispatch, closeImport } = useKeys();
  const latched = !!useCtl()?.latched;
  const im = state.importing!;
  const pending = im.step === "review" && im.review ? pendingApply(state.draft, im.review)
    : im.step === "level1" ? diffKeys(state.draft, { ...state.draft, items: im.items }).length : 0;
  const cancel = () => closeImport(false);
  let body: ReactNode;
  let foot: ReactNode;
  const apply = (
    <Button variant="primary" icon={CircleCheck} disabled={pending === 0} tip={pending ? "Changes this page only; Save writes them." : "Nothing to apply yet."}
      onClick={() => closeImport(true)}>{pending ? `Apply to keys (${pending})` : "Apply to keys"}</Button>
  );
  const back = <Button icon={ArrowLeft} className="km-import__back" onClick={() => dispatch({ type: "import/back" })}>Choose another picture</Button>;
  // the emergency stop stays reachable while the dialog is open (owner, 2026-12-09): the app's shared control (the header's
  // EstopBar: "F12 stops everything" and Emergency stop, or Reset e-stop when latched; the same estop.trigger /
  // estop.reset commands), first in the footer of every step. The dialog never gives it the first focus (a danger
  // action); Tab reaches it. The picker keeps out of it (data-estop-zone).
  const estop = <div className="km-import__estop" data-estop-zone=""><EstopBar latched={latched} /></div>;
  if (im.step === "source") { body = <SourceStep im={im} />; foot = <>{estop}<Button onClick={cancel}>Cancel</Button></>; }
  else if (im.step === "review") { body = <ReviewStep im={im} />; foot = <>{estop}{back}<Button onClick={cancel}>Cancel</Button>{apply}</>; }
  else { body = <Level1Step im={im} />; foot = <>{estop}{back}<Button onClick={cancel}>Cancel</Button>{apply}</>; }
  return (
    <Dialog title="Import keys from the game" onClose={cancel} footer={foot} className={cx("km-import", `km-import--${im.step}`)}
      description={im.step === "source" ? "Nothing changes until you review the result and apply it. The bot never presses a key in the game for this."
        : "Nothing changes until you apply. A picture never sets a bot key by itself, never changes F12 or the fixed keys."}>
      {body}
    </Dialog>
  );
}
