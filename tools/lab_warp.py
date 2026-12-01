"""Relocate the lab character with the server's EXISTING GM chat command `!warp <map id>` (user-approved bounded lab
preparation, 2026-12-01: "Request bounded approval for character relocation using the existing GM warp command").
Types ONE fixed line into the private Cosmic lab client - nothing else, no other text, no other command.

Gates (all fail closed, checked before the first key):
  - a valid, unexpired lab grant with `warp: true` covering the target map (tools/lab_grant.py --warp; the grant is
    written only through the approval prompt);
  - the target map is in the geometry catalog (a known map, never an arbitrary id);
  - the lab client's keyboard layout is English (the chat text comes from scan codes);
  - every key-down: the authorized Cosmic lab client is the foreground window (Win32Keyboard's S1 gate, unchanged).
Bot keys are released before and after. Then the minimap must match the target map's geometry (the session gate's
own registration check) - otherwise the warp is reported as NOT verified. Log: data_lab/lab_warp.log.
  python -m tools.lab_warp 104040001"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
LOG = ROOT / "data_lab" / "lab_warp.log"
# scan codes (US layout) for exactly the characters of "!warp <digits>" plus Enter
KEYS = {"enter": (0x1C, False), "shift": (0x2A, False), "space": (0x39, False), "w": (0x11, False),
        "a": (0x1E, False), "r": (0x13, False), "p": (0x19, False),
        **{str(d): (0x02 + (d - 1) % 10, False) for d in range(1, 11)}}
KEYS["0"] = (0x0B, False)


def strokes(map_id):
    """the key strokes of the ONE command line: [(key, with_shift), ...] between the two Enters."""
    out = [("1", True)]                                                  # '!'
    out += [(c, False) for c in "warp"] + [("space", False)] + [(c, False) for c in str(map_id)]
    return out


def _log(line):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def english_layout():
    import ctypes
    u = ctypes.WinDLL("user32")
    return (u.GetKeyboardLayout(u.GetWindowThreadProcessId(u.GetForegroundWindow(), None)) & 0xFF) == 0x09


def make_keyboard():
    """the UNCHANGED Win32Keyboard (SendInput, S1 gate before every key-down); this process only gets the few extra
    scan codes the command line needs - existing entries are never replaced."""
    from msbot.farm import input as I
    for k, v in KEYS.items():
        I.SCAN.setdefault(k, v)
    return I.Win32Keyboard()


def type_command(kb, map_id, pause=0.05, sleep=time.sleep):
    def press(k, shift=False):
        if shift:
            kb.down("shift")
        kb.down(k); sleep(pause); kb.up(k)
        if shift:
            kb.up("shift")
        sleep(pause)
    press("enter"); sleep(0.3)                                          # open the chat input
    for k, sh in strokes(map_id):
        press(k, sh)
    press("enter")                                                      # send


def verify(map_id, frames=8):
    """the registration check of the session gate: the minimap matches the target map's geometry."""
    from msbot import geometry_catalog as GC
    from msbot.capture import WindowSource, enable_dpi_awareness
    from msbot.config import ConfigStore
    from msbot.engine import PerceptionEngine
    from msbot.smart_patrol.localize import FLOOR_OK, RegistrationOffset
    e = GC.Catalog(GC.ROOT).maps[str(map_id)]
    enable_dpi_awareness()
    store = ConfigStore(ROOT / "data_lab"); app = store.load_app(); prof, _ = store.load_profile(app["active_profile"])
    src = WindowSource(app.get("window_title") or "MapleStory"); eng = PerceptionEngine(prof); eng.monster_search = False
    reg = RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"]); ok = 0
    for _ in range(frames):
        f = src.grab(); o = eng.process(f)
        if o.minimap is not None:
            x1, y1, x2, y2 = (int(v) for v in o.minimap.rect); off = reg(f.image[y1:y2, x1:x2])
            ok += bool(off and off[2] >= FLOOR_OK)
    return ok >= 5, ok


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    if len(a) != 1 or not a[0].isdigit():
        print(__doc__); return 2
    map_id = a[0]
    from msbot import geometry_catalog as GC
    from tools import lab_grant as LG
    from tools.lab_batch import release_keys
    why = LG.check_warp(map_id)
    if why is None and not GC.Catalog(GC.ROOT).has(map_id):
        why = f"map {map_id} is not in the geometry catalog"
    if why is None and not english_layout():
        why = "the lab client's keyboard layout is not English (the chat text would be wrong)"
    if why is None:                                     # the S1 start gate, exactly as the session tool applies it
        import os
        os.environ.setdefault("MSBOT_LAB", "1"); os.environ.setdefault("MSBOT_TEST_800X600", "1")
        from msbot.farm.input import _foreground_hwnd, input_blocked_reason
        why = input_blocked_reason(_foreground_hwnd())
    if why:
        print("warp refused: " + why); _log(f"REFUSED {map_id}: {why}"); return 1
    release_keys()
    try:
        type_command(make_keyboard(), map_id)
    except Exception as e:                                              # S1 refused a key-down, SendInput failed, ...
        release_keys(); print(f"warp aborted: {e}"); _log(f"ABORTED {map_id}: {e!r}"); return 1
    release_keys()
    time.sleep(3.0)                                                     # the map change
    ok, n = verify(map_id)
    _log(f"{'VERIFIED' if ok else 'NOT VERIFIED'} warp to {map_id} ({n}/8 registration frames)")
    print(json.dumps(dict(map=map_id, verified=ok, registration_frames=n)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
