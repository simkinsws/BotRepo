/* The design-system showcase (DEVELOPMENT ONLY; design-system.html). Every shared component of components/ui in each
   variant, size and state, with mock content and local state only: no engine connection, no profiles, no keyboard
   settings, no input. The last section renders the same components OUTSIDE a DsScope, where they keep their legacy
   (production) markup. */
import { useCallback, useRef, useState, type ReactNode } from "react";
import {
  Bell, Boxes, ChevronsLeft, ChevronsRight, CircleCheck, Gauge, Keyboard, Layers, LayoutDashboard, ListChecks, Lock,
  MousePointerClick, Palette, Play, Plus, Save, Settings, ShieldCheck, Sparkles, Square, Trash2, TriangleAlert, Type, X,
} from "lucide-react";
import { DsScope } from "@/components/ui/ds-scope";
import { Badge, StatusBadge, type BadgeTone } from "@/components/ui/badge";
import { Button, IconButton, type ButtonVariant } from "@/components/ui/button";
import { Card, CardHeader, type CardIconTone } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { tip } from "@/components/ui/ds-context";
import { AlertBanner, StickyActionBar, ToastStack, type ToastItem } from "@/components/ui/feedback";
import { Field, Input, SearchInput, Textarea } from "@/components/ui/input";
import { NavItem } from "@/components/ui/nav-item";
import { SelectInput } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, panelDomId, tabDomId, type TabItem } from "@/components/ui/tabs";
import "./showcase.css";

const SECTIONS = [
  { id: "tokens", label: "Tokens", icon: Palette },
  { id: "buttons", label: "Buttons", icon: MousePointerClick },
  { id: "surfaces", label: "Surfaces", icon: Layers },
  { id: "forms", label: "Forms", icon: Type },
  { id: "navigation", label: "Navigation", icon: LayoutDashboard },
  { id: "status", label: "Status", icon: Gauge },
  { id: "overlays", label: "Overlays", icon: Boxes },
  { id: "legacy", label: "Legacy markup", icon: Square },
] as const;

const VARIANTS: ButtonVariant[] = ["primary", "secondary", "success", "warning", "danger", "info", "ghost"];
const SIZES = ["sm", "md", "lg"] as const;
const BADGE_TONES: BadgeTone[] = ["neutral", "accent", "info", "success", "warning", "danger", "stale"];
const ICON_TONES: CardIconTone[] = ["accent", "info", "success", "warning", "danger", "secondary", "primary"];

const SWATCHES: { title: string; tokens: string[] }[] = [
  { title: "Text", tokens: ["--ds-text-primary", "--ds-text-secondary", "--ds-text-muted", "--ds-text-faint", "--ds-text-placeholder", "--ds-disabled-fg"] },
  { title: "Accent and semantic", tokens: ["--ds-accent", "--ds-accent-light", "--ds-info", "--ds-success", "--ds-warning", "--ds-danger", "--ds-conflict", "--ds-stale"] },
  { title: "Action categories (U4: Combat is coral, never the danger red)", tokens: ["--ds-cat-movement", "--ds-cat-combat", "--ds-cat-potions", "--ds-cat-skills", "--ds-cat-app", "--ds-cat-unassigned", "--ds-cat-reserved"] },
  { title: "Surfaces (depth: app, card, inset, popover)", tokens: ["--ds-bg-app", "--ds-card-bg", "--ds-inset-bg", "--ds-popover-bg", "--ds-surface-input", "--ds-disabled-bg"] },
  { title: "Fills", tokens: ["--ds-accent-fill", "--ds-btn-secondary-bg", "--ds-btn-danger-bg", "--ds-alert-danger-bg", "--ds-tooltip-bg", "--ds-backdrop"] },
];
const TYPE = ["--ds-fs-display", "--ds-fs-3xl", "--ds-fs-2xl", "--ds-fs-xl", "--ds-fs-lg", "--ds-fs-md", "--ds-fs-sm", "--ds-fs-xs", "--ds-fs-tiny"];
const RADII = ["--ds-radius-xs", "--ds-radius-sm", "--ds-radius-md", "--ds-radius-lg", "--ds-radius-xl", "--ds-radius-2xl", "--ds-radius-pill"];
const LAYERS: [string, string, string][] = [
  ["--ds-z-below", "-1", "decoration behind content"], ["--ds-z-raised", "1", "a raised element in its card"],
  ["--ds-z-sticky", "10", "sticky action bars"], ["--ds-z-menu", "20", "menus and select lists on the page"],
  ["--ds-z-tooltip", "30", "page tooltips"], ["--ds-z-toast", "40", "toasts"], ["--ds-z-dialog", "50", "dialogs and their backdrop"],
  ["--ds-z-dialog-popover", "60", "select lists and tooltips inside the topmost dialog"],
];
const TABS: TabItem<"overview" | "keys" | "profiles">[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard }, { id: "keys", label: "Keys", icon: Keyboard },
  { id: "profiles", label: "Profiles", icon: Layers },
];
const OPTIONS = [
  { value: "", label: "Choose an option…" }, { value: "one", label: "First option" }, { value: "two", label: "Second option" },
  { value: "three", label: "Not available here", disabled: true },
];

function Section({ id, title, intro, children }: { id: string; title: string; intro: ReactNode; children: ReactNode }) {
  return (
    <section className="sc-section" id={`sc-${id}`} aria-labelledby={`sc-${id}-title`}>
      <h2 className="sc-section__title" id={`sc-${id}-title`}>{title}</h2>
      <p className="sc-section__intro">{intro}</p>
      {children}
    </section>
  );
}

function Sub({ title, children }: { title: string; children: ReactNode }) {
  return <div className="sc-sub"><h3 className="sc-sub__title">{title}</h3>{children}</div>;
}

export function Showcase() {
  const [active, setActive] = useState<string>("tokens");
  const [collapsed, setCollapsed] = useState(false);
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("overview");
  const [select, setSelect] = useState("");
  const [iconSelect, setIconSelect] = useState("one");
  const [on, setOn] = useState(true);
  const [checked, setChecked] = useState(true);
  const [name, setName] = useState("");
  const [dialog, setDialog] = useState<null | "form" | "confirm">(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const next = useRef(1);
  const toast = (kind: ToastItem["kind"], text: string) => setToasts((t) => [...t, { id: next.current++, kind, text }]);
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);

  return (
    <div className="sc-app">
      <DsScope className="sc-shell" data-collapsed={collapsed || undefined}>
        <nav className="sc-nav" aria-label="Showcase sections">
          <div className="sc-nav__logo"><Sparkles aria-hidden="true" /><span className="sc-nav__logo-text">Design system</span></div>
          {SECTIONS.map((s) => (
            <NavItem key={s.id} icon={s.icon} label={s.label} href={`#sc-${s.id}`} active={active === s.id} collapsed={collapsed}
              onClick={() => setActive(s.id)} />
          ))}
          <NavItem icon={Bell} label="Not navigable" disabled collapsed={collapsed}
            tip="A disabled navigation item: aria-disabled, the same look as the reference screenshots (the prototype's other pages)" />
          <span className="sc-nav__spacer" />
          <NavItem icon={collapsed ? ChevronsRight : ChevronsLeft} label={collapsed ? "Expand" : "Collapse"} collapsed={collapsed}
            aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)} />
        </nav>

        <main className="sc-main">
          <header className="sc-head">
            <h1>Design system</h1>
            <p>The shared components of <code>components/ui</code> inside a <code>DsScope</code>, with the one token source. Mock
              content only. Use Tab to see the focus ring, hover to see the tooltips.</p>
          </header>

          <Section id="tokens" title="Tokens" intro="One source: src/design-system/tokens.css (every name starts with --ds-).">
            {SWATCHES.map((g) => (
              <Sub key={g.title} title={g.title}>
                <ul className="sc-swatches">
                  {g.tokens.map((t) => (
                    <li key={t}><span className="sc-swatch" style={{ background: `var(${t})` }} aria-hidden="true" /><code>{t}</code></li>
                  ))}
                </ul>
              </Sub>
            ))}
            <Sub title="Type scale (10px only at the four documented keyboard places)">
              <ul className="sc-type">
                {TYPE.map((t) => <li key={t} style={{ fontSize: `var(${t})` }}><code>{t}</code> The quick brown fox</li>)}
              </ul>
            </Sub>
            <Sub title="Radii and control heights">
              <div className="sc-row">
                {RADII.map((r) => <span key={r} className="sc-radius" style={{ borderRadius: `var(${r})` }} {...tip(r)}>{r.replace("--ds-radius-", "")}</span>)}
              </div>
              <div className="sc-row">
                {(["--ds-control-sm", "--ds-control-md", "--ds-control-lg"] as const).map((h) => (
                  <span key={h} className="sc-height" style={{ height: `var(${h})` }}><code>{h}</code></span>
                ))}
              </div>
            </Sub>
            <Sub title="Layer scale">
              <table className="sc-table">
                <thead><tr><th scope="col">Token</th><th scope="col">Value</th><th scope="col">Use</th></tr></thead>
                <tbody>{LAYERS.map(([t, v, u]) => <tr key={t}><td><code>{t}</code></td><td>{v}</td><td>{u}</td></tr>)}</tbody>
              </table>
            </Sub>
          </Section>

          <Section id="buttons" title="Buttons" intro="Seven variants, three sizes, one height per size. The primary button, the active tab and the active navigation item share the one accent fill.">
            <table className="sc-table sc-table--grid">
              <thead><tr><th scope="col">Variant</th>{SIZES.map((s) => <th key={s} scope="col">{s}</th>)}<th scope="col">Disabled</th></tr></thead>
              <tbody>
                {VARIANTS.map((v) => (
                  <tr key={v}>
                    <th scope="row"><code>{v}</code></th>
                    {SIZES.map((s) => <td key={s}><Button variant={v} size={s} icon={v === "danger" ? Trash2 : v === "success" ? Play : Save}>Label</Button></td>)}
                    <td><Button variant={v} disabled tip={`Why this ${v} action is not available`}>Label</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Sub title="Icon buttons (the label is the accessible name and the tooltip)">
              <div className="sc-row">
                <IconButton icon={Save} label="Save" />
                <IconButton icon={Plus} label="Add" variant="primary" />
                <IconButton icon={Trash2} label="Delete" variant="danger" />
                <IconButton icon={X} label="Close" variant="ghost" size="sm" />
                <IconButton icon={Settings} label="Settings (disabled)" disabled />
              </div>
            </Sub>
          </Section>

          <Section id="surfaces" title="Surfaces" intro="Three depths: card (1), inset (2) and popover (3).">
            <div className="sc-grid">
              <Card as="section" aria-labelledby="sc-card-a">
                <CardHeader icon={ShieldCheck} id="sc-card-a" title="Card" description="Depth 1, the default card." actions={<Badge tone="success">Ready</Badge>} />
                <Card variant="inset"><p className="sc-text">An inset panel inside the card: depth 2.</p></Card>
              </Card>
              <Card as="section" aria-labelledby="sc-card-b">
                <CardHeader icon={Layers} id="sc-card-b" title="Header icon tones" description="CardHeader iconTone" />
                <div className="sc-row">
                  {ICON_TONES.map((t) => <span key={t} className="sc-tone"><CircleCheck className={`ds-tone-${t}`} aria-hidden="true" />{t}</span>)}
                </div>
              </Card>
              <div className="sc-depth-popover" role="note"><strong>Popover</strong> depth 3: select lists, menus and tooltips.</div>
            </div>
          </Section>

          <Section id="forms" title="Forms" intro="Inputs, text areas, search, the Radix select, switches and checkboxes.">
            <div className="sc-grid">
              <Field label="Profile name" required htmlFor="sc-name" error={name.length > 20 ? "Use at most 20 characters." : null} hint="At most 20 characters.">
                <Input id="sc-name" value={name} placeholder="Type a name" onChange={(e) => setName(e.target.value)} aria-invalid={name.length > 20 || undefined} />
              </Field>
              <Field label="Disabled input" htmlFor="sc-disabled">
                <Input id="sc-disabled" value="Read-only value" disabled readOnly />
              </Field>
              <Field label="Description" htmlFor="sc-desc"><Textarea id="sc-desc" rows={2} placeholder="Optional description" /></Field>
              <Field label="Search" htmlFor="sc-search"><SearchInput id="sc-search" placeholder="Search…" /></Field>
              <Field label="Select" htmlFor="sc-select"><SelectInput id="sc-select" label="Select" value={select} onChange={setSelect} options={OPTIONS} /></Field>
              <Field label="Select with an icon" htmlFor="sc-select2">
                <SelectInput id="sc-select2" label="Select with an icon" icon={Keyboard} value={iconSelect} onChange={setIconSelect} options={OPTIONS.slice(1)} />
              </Field>
              <Field label="Disabled select" htmlFor="sc-select3">
                <SelectInput id="sc-select3" label="Disabled select" value="one" onChange={() => undefined} options={OPTIONS.slice(1)} disabled />
              </Field>
              <div className="sc-stack">
                <label className="sc-control"><Switch checked={on} onCheckedChange={setOn} aria-label="Switch" /> Switch ({on ? "on" : "off"})</label>
                <label className="sc-control"><Switch checked={false} disabled aria-label="Disabled switch" /> Disabled switch</label>
                <label className="sc-control"><Checkbox checked={checked} onCheckedChange={(v) => setChecked(v === true)} aria-label="Checkbox" /> Checkbox</label>
                <label className="sc-control"><Checkbox checked disabled aria-label="Disabled checkbox" /> Disabled checkbox</label>
              </div>
            </div>
          </Section>

          <Section id="navigation" title="Navigation" intro="Tabs (Left / Right / Home / End move) and navigation items (see the sidebar: active, normal, disabled, collapsed).">
            <Tabs items={TABS} value={tab} onChange={setTab} label="Showcase tabs" idPrefix="sc" />
            <div className="sc-panel" role="tabpanel" id={panelDomId("sc", tab)} aria-labelledby={tabDomId("sc", tab)}>
              <p className="sc-text">Panel of the “{TABS.find((t) => t.id === tab)?.label}” tab.</p>
            </div>
          </Section>

          <Section id="status" title="Status" intro="Badges and banners: tone, icon and words, never colour alone. Stale data is neutral grey with a clock and the word Stale (U3).">
            <Sub title="Badges (md and sm)">
              <div className="sc-row">{BADGE_TONES.map((t) => <Badge key={t} tone={t}>{t}</Badge>)}</div>
              <div className="sc-row">{BADGE_TONES.map((t) => <Badge key={t} tone={t} size="sm" icon={Lock}>{t}</Badge>)}</div>
            </Sub>
            <Sub title="Status badges">
              <div className="sc-row">
                <StatusBadge tone="success">Connected</StatusBadge>
                <StatusBadge tone="warning">Paused</StatusBadge>
                <StatusBadge tone="danger">Stopped</StatusBadge>
                <StatusBadge tone="info">Checking</StatusBadge>
                <StatusBadge tone="stale" tip="No update for 12 s">Stale · 12 s</StatusBadge>
              </div>
            </Sub>
            <Sub title="Alert banners">
              <div className="sc-stack">
                <AlertBanner icon={TriangleAlert} role="note"><span><strong>Danger:</strong> conflicts, errors and safety stops.</span></AlertBanner>
                <AlertBanner tone="warning" icon={TriangleAlert} role="note"><span><strong>Warning:</strong> needs attention.</span></AlertBanner>
                <AlertBanner tone="info" icon={ShieldCheck} role="note"><span><strong>Info:</strong> a neutral note.</span></AlertBanner>
                <AlertBanner tone="accent" icon={Sparkles} role="note"><span><strong>Accent:</strong> a highlighted note.</span></AlertBanner>
              </div>
            </Sub>
          </Section>

          <Section id="overlays" title="Overlays" intro="Tooltips, dialogs, toasts and the sticky action bar. A click outside a dialog never closes it; Escape cancels; focus is trapped and returns to the opener.">
            <div className="sc-row">
              <Button icon={Layers} onClick={() => setDialog("form")}>Open a dialog</Button>
              <Button variant="danger" icon={Trash2} onClick={() => setDialog("confirm")}>Delete (confirmation)</Button>
              <Button variant="success" icon={CircleCheck} onClick={() => toast("success", "Saved (mock).")}>Success toast</Button>
              <Button variant="warning" icon={TriangleAlert} onClick={() => toast("warning", "Check the bindings (mock).")}>Warning toast</Button>
              <Button variant="danger" onClick={() => toast("error", "Something failed (mock).")}>Error toast</Button>
              <Button variant="info" onClick={() => toast("info", "For your information (mock).")}>Info toast</Button>
              <span className="sc-tip-target" tabIndex={0} {...tip("A tooltip on any element: tip(text)")}>Hover or focus me</span>
            </div>
            <Sub title="Sticky action bar (at the bottom of its scrolling panel)">
              <div className="sc-scrollbox">
                <p className="sc-text">Scroll this panel: the bar stays at the bottom.</p>
                {Array.from({ length: 6 }, (_, i) => <p key={i} className="sc-text sc-muted">Row {i + 1} of mock content.</p>)}
                <StickyActionBar note={<><ListChecks aria-hidden="true" />A note on the left; it is dropped in short compact windows.</>}>
                  <Button variant="primary" size="lg" icon={Save}>Save</Button>
                  <Button size="lg" disabled tip="There are no changes to discard.">Discard</Button>
                </StickyActionBar>
              </div>
              <div className="sc-scrollbox sc-scrollbox--short">
                <StickyActionBar fill>
                  <Button variant="primary" size="lg" icon={Save}>Save</Button>
                  <Button size="lg">Reset</Button>
                  <Button variant="info" size="lg" icon={ShieldCheck}>Validate</Button>
                </StickyActionBar>
              </div>
            </Sub>
          </Section>
        </main>

        {dialog === "form" && (
          <Dialog title="A dialog" description="Mock content. Cancel has the first safe focus." onClose={() => setDialog(null)}
            footer={<>
              <Button onClick={() => setDialog(null)}>Cancel</Button>
              <Button variant="primary" icon={Save} onClick={() => { setDialog(null); toast("success", "Dialog confirmed (mock)."); }}>Save</Button>
            </>}>
            <Field label="Name" htmlFor="sc-dlg-name"><Input id="sc-dlg-name" placeholder="A name" /></Field>
            <Field label="A select inside the dialog (its list uses the in-dialog layer)" htmlFor="sc-dlg-select">
              <SelectInput id="sc-dlg-select" label="A select inside the dialog" value={select} onChange={setSelect} options={OPTIONS} />
            </Field>
            <span className="sc-tip-target" tabIndex={0} {...tip("A tooltip of a control in the topmost dialog")}>A tooltip inside the dialog</span>
          </Dialog>
        )}
        {dialog === "confirm" && (
          <ConfirmDialog title="Delete the profile?" destructive confirmLabel="Delete" confirmIcon={Trash2}
            onConfirm={() => { setDialog(null); toast("info", "Deleted (mock)."); }} onCancel={() => setDialog(null)}>
            <p className="sc-text">Cancel has the first focus; an outside click never deletes; a held Enter does not confirm.</p>
          </ConfirmDialog>
        )}
        <ToastStack items={toasts} onDismiss={dismiss} />
      </DsScope>

      <section className="sc-legacy" id="sc-legacy" aria-labelledby="sc-legacy-title">
        <h2 id="sc-legacy-title">Legacy markup (outside a DsScope)</h2>
        <p>The same components outside a DsScope render exactly their production markup and Tailwind classes.</p>
        <div className="sc-legacy__row">
          <Button variant="primary">Primary</Button>
          <Button>Default</Button>
          <Button variant="success">Success</Button>
          <Button variant="danger">Danger</Button>
          <Button variant="ghost">Ghost</Button>
          <Button disabled>Disabled</Button>
          <Badge tone="info">info</Badge>
          <Badge tone="ok">ok</Badge>
          <Badge tone="warn">warn</Badge>
          <Badge tone="bad">bad</Badge>
          <Switch checked aria-label="Legacy switch" />
          <Checkbox checked aria-label="Legacy checkbox" />
        </div>
      </section>
    </div>
  );
}
