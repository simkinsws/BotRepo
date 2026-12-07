/* Test helper (not a test): every existing variant / size / state of the production components in
   src/components/ui, rendered OUTSIDE a DsScope with react-dom/server. Bundled on the fly by render.mjs, once against
   the base files (the committed golden, legacy-golden.json) and once against the current files (the check in
   tests/design-system.test.ts). Only props that existed at the base are used here. The class names passed in are
   ones the production CSS already has: Tailwind also scans this folder, so a new class name here would add an unused
   rule to the production stylesheet. */
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const html = (n: React.ReactElement) => renderToStaticMarkup(n);

export function cases(): Record<string, string> {
  const out: Record<string, string> = {};
  const variants = [undefined, "default", "primary", "success", "danger", "ghost"] as const;
  const sizes = [undefined, "default", "sm", "lg"] as const;
  for (const v of variants) for (const s of sizes) for (const d of [false, true]) {
    out[`Button v=${v ?? "-"} s=${s ?? "-"} disabled=${d}`] = html(<Button variant={v} size={s} disabled={d}>Label</Button>);
  }
  out["Button icon + text, title, type"] = html(<Button type="button" title="Start farming"><Plus className="fill-current" />Start</Button>);
  out["Button className merge (EstopButton form)"] = html(<Button variant="danger" size="sm" className="min-w-0 h-9 shrink-0">Emergency stop</Button>);
  out["Button data and aria attributes (PromptHost form)"] = html(<Button data-key="ok" type="button" size="sm" variant="primary" aria-disabled>OK</Button>);
  out["Button asChild"] = html(<Button asChild variant="ghost"><a href="#x">Link</a></Button>);

  for (const t of [undefined, "info", "ok", "warn", "bad"] as const) out[`Badge tone=${t ?? "-"}`] = html(<Badge tone={t}>Text</Badge>);
  out["Badge className + title"] = html(<Badge tone="ok" className="ml-auto" title="t">On</Badge>);

  out["Card plain"] = html(<Card>Body</Card>);
  out["Card className + props"] = html(<Card className="p-4" id="c1" role="region" aria-label="Area">Body</Card>);

  for (const [name, p] of [["unchecked", {}], ["checked", { checked: true }], ["defaultChecked", { defaultChecked: true }],
    ["disabled", { disabled: true }], ["disabled checked", { disabled: true, checked: true }],
    ["className + aria-label", { className: "mt-1", "aria-label": "Agree" }]] as const) {
    out[`Checkbox ${name}`] = html(<Checkbox {...p} />);
    out[`Switch ${name}`] = html(<Switch {...p} />);
  }

  out["Select full"] = html(
    <Select value="b" onValueChange={() => undefined}>
      <SelectTrigger className="w-[164px]" aria-label="Pick"><SelectValue placeholder="Choose" /></SelectTrigger>
      <SelectContent>
        <SelectItem value="a">Alpha</SelectItem>
        <SelectItem value="b" className="font-bold">Beta</SelectItem>
        <SelectItem value="c" disabled>Gamma</SelectItem>
      </SelectContent>
    </Select>,
  );
  out["Select disabled trigger, content className"] = html(
    <Select disabled>
      <SelectTrigger disabled><SelectValue /></SelectTrigger>
      <SelectContent className="max-h-[170px]"><SelectItem value="x">X</SelectItem></SelectContent>
    </Select>,
  );
  return out;
}
