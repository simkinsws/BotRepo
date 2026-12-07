/* Test helper (not a test): design-system markup of a few components INSIDE a DsScope, rendered with react-dom/server
   and bundled by render.mjs (entry "ds-cases.tsx"). Checked in tests/design-system.test.ts, section (d). Tailwind
   also scans this folder: no class names here, and only plain words in the texts. */
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Plus } from "lucide-react";
import { DsScope } from "@/components/ui/ds-scope";
import { Button, IconButton } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { NavItem } from "@/components/ui/nav-item";

const html = (n: React.ReactElement) => renderToStaticMarkup(<DsScope tooltips={false}>{n}</DsScope>);

export function cases(): Record<string, string> {
  return {
    "Button reason": html(<Button variant="primary" disabled tip="Reason one" onClick={() => undefined}>Save</Button>),
    "Button reason, enabled": html(<Button variant="primary" tip="Reason one" onClick={() => undefined}>Save</Button>),
    "Button disabled": html(<Button disabled>Save</Button>),
    "IconButton": html(<IconButton icon={Plus} label="Add" />),
    "IconButton reason": html(<IconButton icon={Plus} label="Add" disabled tip="Reason one" />),
    "NavItem active": html(<NavItem icon={Plus} label="Home" active onClick={() => undefined} />),
    "NavItem disabled link": html(<NavItem icon={Plus} label="Home" href="#x" disabled tip="Reason one" onClick={() => undefined} />),
    "NavItem link": html(<NavItem icon={Plus} label="Home" href="#x" />),
    "NavItem collapsed": html(<NavItem icon={Plus} label="Home" collapsed />),
    "Badge stale": html(<Badge tone="stale">Old</Badge>),
    "Badge stale, own icon": html(<Badge tone="stale" icon={Plus}>Old</Badge>),
  };
}
