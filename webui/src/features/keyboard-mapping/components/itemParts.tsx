/* Small parts of the one-page editor: an item's icon and name, a key cap pill from a backend key name, and a note line
   with its tone (danger, warning, muted). Presentation only. */
import type { ReactNode } from "react";
import { CircleAlert, TriangleAlert } from "lucide-react";
import { cx, tip } from "@/components/ui/ds-context";
import { type CatalogItem, type GameClient, KIND_WORD, clientLabel } from "../state/itemCatalog";
import { ITEM_CAT, UNAVAILABLE_ICON, codeText, keyText } from "../state/characterKeys";
import { ActionIcon, ItemIcon } from "./icons";

/** "[icon] Lucky Seven (skill)", "[icon] Power Guard (buff) (Classic)"; `kind` false drops the kind word. The icon is
    drawn in its kind's colour, as on the key. An item of the other client carries its client label (spec 7.4). */
export function ItemName({ item, kind = true, client, className }: { item: CatalogItem; kind?: boolean; client?: GameClient; className?: string }) {
  const other = client ? clientLabel(item, client) : null;
  return (
    <span className={cx("km-iname", className)}>
      <span className="km-iname__icon" data-cat={ITEM_CAT[item.kind]} aria-hidden="true"><ItemIcon item={item} size={20} /></span>
      <span className="km-iname__name">{item.name}{kind && <span className="km-iname__kind"> ({KIND_WORD[item.kind]})</span>}
        {other && <span className="km-iname__kind"> {other}</span>}</span>
    </span>
  );
}

/** "[neutral icon] Double Stab - no longer available" (spec 7.4): a stored item the catalog no longer offers or does
    not know (its bare id then) */
export function GoneItemName({ name }: { name: string }) {
  return (
    <span className="km-iname" data-gone="true">
      <span className="km-iname__icon" data-cat="unavailable" aria-hidden="true"><ActionIcon iconId={UNAVAILABLE_ICON} /></span>
      <span className="km-iname__name">{name}<span className="km-iname__kind"> - no longer available</span></span>
    </span>
  );
}

/** a key cap from a layout code ("KeyA") or a backend name ("ctrl"); "none" for no key */
export function KeyCap({ code, name, tone, title }: { code?: string | null; name?: string; tone?: "bot" | "conflict" | "empty"; title?: string }) {
  const text = code !== undefined ? codeText(code ?? null) : keyText(name ?? "");
  const empty = !text || text === "none";
  return (
    <span className="km-cap" data-tone={empty ? "empty" : tone} {...tip(title)}>{empty ? "none" : text}</span>
  );
}

export function Note({ tone = "muted", children, id }: { tone?: "danger" | "warning" | "muted" | "plain"; children: ReactNode; id?: string }) {
  const Icon = tone === "danger" ? CircleAlert : tone === "warning" ? TriangleAlert : null;
  return (
    <p className="km-note" data-tone={tone} id={id} role={tone === "danger" ? "alert" : undefined}>
      {Icon && <Icon aria-hidden="true" />}<span>{children}</span>
    </p>
  );
}
