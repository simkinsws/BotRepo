/* Test helper (not a test): Keyboard Mapping's final corrections (owner, 2026-12-09) rendered with react-dom/server and
   bundled by tests/design-system/render.mjs (entry "../keyboard-mapping-final/cases.tsx"): the import dialog's
   emergency stop in every step (and latched), the app's shared EstopBar alone for comparison, the item picker open with
   its category row, NavItem expanded and collapsed; and the command the shared emergency-stop button sends when it is
   pressed (its own onClick, called without a DOM: the line the bridge client writes for Python). Static markup only. */
import "../onboarding/window-stub";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Keyboard } from "lucide-react";
import { CtlCtx, EstopBar, EstopButton, type Ctl } from "@/components/controls";
import { DsScope } from "@/components/ui/ds-scope";
import { NavItem } from "@/components/ui/nav-item";
import { KeyboardMappingPage } from "@/features/keyboard-mapping/KeyboardMappingPage";
import { KeysPageProvider } from "@/features/keyboard-mapping/state/keysPageStore";
import { initialKeysState, keysReducer } from "@/features/keyboard-mapping/state/keysPage";
import { realBackend } from "@/features/keyboard-mapping/state/realBindings";
import { MOCK_PAGE, MOCK_RECEIVED, MOCK_SAVED } from "@/features/keyboard-mapping/preview/mockData";

const html = (n: React.ReactElement) => renderToStaticMarkup(n);
const real = realBackend({ send: async () => ({ ok: false, detail: "no reply from the app" }), subscribe: () => () => undefined });
const start = initialKeysState(MOCK_PAGE, MOCK_SAVED, MOCK_RECEIVED);
type Act = Parameters<typeof keysReducer>[1];
const PICTURE: Act = { type: "import/picture", source: "game", label: "Game window, 14:05:09", image: "data:image/png;base64,iVBORw0KGgo=",
  width: 800, height: 600, cells: null, notice: null };
const SCANNED: Act = { ...PICTURE, cells: [{ code: "KeyQ", status: "found", item: "haste" }, { code: "KeyW", status: "check", candidates: ["red_potion"] }] } as Act;
const page = (actions: Act[], latched?: boolean) => {
  const body = <KeysPageProvider initial={actions.reduce(keysReducer, start)} backend={real}><KeyboardMappingPage /></KeysPageProvider>;
  return html(latched === undefined ? body : <CtlCtx.Provider value={{ latched } as Ctl}>{body}</CtlCtx.Provider>);
};
const OPEN: Act = { type: "import/open" } as Act;

/** the command line the shared emergency-stop button writes when pressed (its onClick, as EstopBar renders it) */
function estopLine(): string {
  const bar = EstopBar({ latched: false }) as React.ReactElement<{ children: React.ReactNode[] }>;
  const child = React.Children.toArray(bar.props.children).find((c) => React.isValidElement(c) && c.type === EstopButton) as React.ReactElement;
  const button = EstopButton(child.props as Parameters<typeof EstopButton>[0]) as React.ReactElement<{ onClick: () => void }>;
  const lines: string[] = [];
  const log = console.log;
  console.log = (...a: unknown[]) => { lines.push(a.map(String).join(" ")); };
  try { button.props.onClick(); } finally { console.log = log; }
  // the app's answer, so the command's wait (and its timer) ends at once
  for (const l of lines) {
    const m = l.match(/^MSBOT_CMD (.*)$/);
    if (m) (window as unknown as { __msbotReply: (r: unknown) => void }).__msbotReply({ ...JSON.parse(m[1]), ok: true, detail: "" });
  }
  return JSON.stringify(lines);
}

export function cases(): Record<string, string> {
  return {
    "import, source": page([OPEN]),
    "import, level 1": page([OPEN, PICTURE]),
    "import, review": page([OPEN, SCANNED]),
    "import, source, latched": page([OPEN], true),
    "import, level 1, latched": page([OPEN, PICTURE], true),
    "estop bar": html(<DsScope className="km-editor" tooltips={false}><EstopBar latched={false} /></DsScope>),
    "estop bar, latched": html(<CtlCtx.Provider value={{ latched: true } as Ctl}><DsScope className="km-editor" tooltips={false}><EstopBar latched /></DsScope></CtlCtx.Provider>),
    "picker": page([{ type: "picker/open", target: "draft", code: "KeyQ" } as Act]),
    "picker in import": page([OPEN, PICTURE, { type: "import/select", code: "KeyQ" } as Act, { type: "picker/open", target: "import", code: "KeyQ" } as Act]),
    "board": page([]),
    "nav, expanded": html(<DsScope tooltips={false}><NavItem icon={Keyboard} label="Keyboard Mapping" /></DsScope>),
    "nav, collapsed": html(<DsScope tooltips={false}><NavItem icon={Keyboard} label="Keyboard Mapping" collapsed /></DsScope>),
    "nav, own tip": html(<DsScope tooltips={false}><NavItem icon={Keyboard} label="Keyboard Mapping" tip="Opens the keys" /></DsScope>),
    "estop command": estopLine(),
  };
}
