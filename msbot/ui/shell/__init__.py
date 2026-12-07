"""The React shell: the customer interface (V1 React UI, user-approved 2026-12-07). No QFluentWidgets and no
msbot.ui.modern import anywhere in this package.

- host.py: the window (Qt WebEngine, hardened) and its phases; ExtensionContext for extension commands.
- session.py: the launcher flow (start-up map check, chooser, Change map) with the shell as the only window.
- facade.py: AppFacade, the Dashboard's non-visual logic (start / stop / session end / map text), shared with the
  developer window.
- presenter.py: ReactPresenter, msbot.ui.prompts answered in the page (fail closed).
- status_view.py: the status model (moved from msbot.ui.modern.status).

BRIDGE CONTRACT v1 (the page: webui/, see webui/README.md)

Python -> page: window.__msbotPush(channel, payload), plus the existing globals __msbotSnapshot, __msbotMap,
__msbotPages, __msbotReply, __msbotCatalogMap, __msbotLogHistory.
- "app": {phase: "choose_map" | "main", title, version, lab, release,
          maps: [{id, name, region, draft, picture: data URI | null, detected,
                  monsters: [{id, name, picture: data URI | null, checked}]}]     (choose_map only; [] in main),
          current_map: map id | null,        (choose_map: the last or the detected map; main: the open map)
          note: text | null}                 (choose_map: why the chooser opened, e.g. the map was not recognised)
- "prompt": {id, kind: info | warning | error | confirm | choice | text, title, text (plain text, never HTML),
             buttons: [{key, label, role: primary | secondary | destructive | cancel}], default_key,
             input: null | {label, value, max_len}, timeout_s: seconds | null}
- "prompt_closed": {id, state: answered | cancelled | timeout | closed | error | undelivered}
- "notify": {level: info | success | warning | error, title, text}
- extension channels (e.g. "calib", "monster"): ExtensionContext.push.

Page -> Python: one console line MSBOT_CMD {"id": n, "cmd": ..., "args": {...}} (msbot/ui/command_bridge.py):
- prompt.answer {id: int, key: string | null, text?: string (<= 200, only with a key)}
- map.monsters {id: chooser map id, checked: [monster ids of that map]}      (choose_map; the Qt chooser's ticks)
- map.detect {}                       (choose_map; "Find my map": the result on "app" (detected, current_map) + "notify")
- map.choose {id: chooser map id}     (choose_map; "Open the bot": at least one monster ticked)
- map.change {}                       (main; the Change map flow asks Save / Discard / Cancel when needed)
- app.quit {}
- the existing bot, log, alert, diagnostics and settings commands; ui.open_dialog {name: "startup_checks"} (development
  only also "choose_file", and in the lab "map_title_wizard"); ui.show is removed.
- extension commands: CommandBridge.extend(prefix, handlers), registered by the shell from
  msbot.ui.calibration_commands.handlers(ctx) (see host.ExtensionContext).

Developer switch: MSBOT_LEGACY_QT_UI=1 runs the former QFluentWidgets window (msbot.modern_app) from source; it is
ignored in a release build and never part of the customer build."""
