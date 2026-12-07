/* A wizard text with its <b> / <br> shown; everything else is plain text (React escapes it; no innerHTML). */
import { Fragment } from "react";
import { richParts } from "./model";

export function Rich({ text }: { text: string | null | undefined }) {
  if (!text) return null;
  return <>{richParts(text).map((p, i) => "br" in p ? <br key={i} />
    : p.bold ? <b key={i} className="font-semibold text-foreground">{p.text}</b> : <Fragment key={i}>{p.text}</Fragment>)}</>;
}
