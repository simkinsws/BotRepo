"""Bridge command of the Farming page's "Combat skill" control (0.1.6 Combat & Job Support, package C1 = M6.1;
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V016_COMBAT_JOB_SUPPORT_PROPOSAL.md, revision 3).

handlers(ctx) -> {"combat.save": fn}. Like keys.save (msbot/ui/keys_commands.py): it needs an open map (the bridge's
phase rule) and obeys the open-prompt rule; it runs synchronously on the Qt thread.
- combat.save {skill, enabled, passive_level}: P0 here - the data folder has a character profile
  (character_profile.enabled), no run is active (the RUN_LOCKED rule), the exact arguments (combat_config.check_args:
  the skill an attack skill of the combat profile, stored by its canonical catalog id; a passive level only for a skill
  with a passive, 0..its maximum). Then combat_config.save writes combat.json atomically and reads it back. The reply's
  text is ALWAYS a JSON object with an `outcome`: `verified` is the normal return (ok: true, the four values re-read from
  the file), and refused / not_saved / unverified are raised as Rejected(<json>) (ok: false). The page's data (pages
  channel, page_data.farming "combat_skill") follows the file by its stamp.
Nothing here presses a key; no run reads combat.json in C1."""
import json
import logging
from pathlib import Path

from .. import character_keys as CK
from .. import combat_config as CC
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.combat")

ANY_PHASE = False
COMMANDS = ("save",)


def _running(c):
    loop = getattr(getattr(c, "farm", None), "loop", None)
    return bool(loop is not None and loop.snapshot().running)


class CombatCommands:
    def __init__(self, ctx):
        self.ctx = ctx

    def _save(self, a):
        """P0 up to the call of combat_config.save (which never raises). Every exit is an outcome dict."""
        from .. import character_profile as CPF
        from .. import combat_profile as P
        try:
            c = self.ctx.controller
            if c is None:
                return CK.refused("no_map", "open a map first")
            if not CPF.enabled(c.store):
                return CK.refused("no_profile", "This data folder has no character profile")
            if _running(c):
                return CK.refused("running", "stop farming first")
            cfg = CC.check_args(a, P.profile(), CK.catalog())
        except CK.Refusal as e:
            return e.reply()
        except Exception as e:
            log.exception("combat.save: the check failed")
            return CK.refused("internal", f"internal error {type(e).__name__}; nothing was written")
        return CC.save(Path(c.store.root), cfg)

    def combat_save(self, a):
        out = self._save(a)
        if out.get("outcome") == "verified":
            log.info("combat.save: verified (%s, %s, %s)", out.get("skill"), out.get("enabled"), out.get("passive_level"))
            return json.dumps(out)
        log.warning("combat.save: %s (%s)", out.get("outcome"), out.get("reason"))
        raise Rejected(json.dumps(out))


def handlers(ctx):
    """The combat.* commands for CommandBridge.extend (one CombatCommands per shell)."""
    k = CombatCommands(ctx)
    return {f"combat.{n}": getattr(k, f"combat_{n}") for n in COMMANDS}
