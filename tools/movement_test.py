"""Gate B live test (supervised): 3 RIGHT + 3 LEFT movement pulses, each verified on the minimap. No attacks.

Sends input ONLY while MapleStory is the foreground window and the character is recognised. F12 stops at once.
Writes live_runs/movement_<timestamp>/report.json (+ report.txt). Must run elevated if the game runs elevated.
Usage (from an administrator prompt, or via run_admin style elevation):
    .venv\\Scripts\\python.exe tools\\movement_test.py"""
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot.capture import WindowSource, enable_dpi_awareness  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.engine import PerceptionEngine  # noqa: E402
from msbot.farm.config import load_farm  # noqa: E402
from msbot.farm.input import ESTOP_VK, EmergencyStop, InputEngine, Win32Keyboard, input_blocked_reason  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "live_runs" / f"movement_{time.strftime('%Y%m%d-%H%M%S')}"
PLAN = ["right", "right", "right", "left", "left", "left"]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rep = dict(started=time.strftime("%H:%M:%S"), pulses=[], result="", notes=[])
    log = lambda m: (rep["notes"].append(f"{time.strftime('%H:%M:%S')} {m}"), print(m, flush=True))
    enable_dpi_awareness()
    st = ConfigStore(); app = st.load_app()
    prof, _ = st.load_profile(app.get("active_profile", "perion_live")); cfg = load_farm(st.profiles_dir / prof.name)
    src = WindowSource(app.get("window_title", "MapleStory")); eng = PerceptionEngine(prof)
    es = EmergencyStop(); es.start_hotkey(ESTOP_VK)          # S4: always F12 (never a setting)
    inp = None
    try:
        f = src.grab()
        blocked = input_blocked_reason(src.hwnd)
        if blocked:
            rep["result"] = "NOT RUN: " + blocked; log(blocked); return rep
        fg = lambda: src.hwnd is not None and src.api.is_foreground(src.hwnd)
        inp = InputEngine(Win32Keyboard(), fg, es)

        def obs():
            for _ in range(3):                                   # minimap lock needs a few frames
                o = eng.process(src.grab())
            return o
        log("waiting up to 120 s for the game window to be in front (click into MapleStory)...")
        end = time.monotonic() + 120
        while not fg() and time.monotonic() < end and not es.latched:
            time.sleep(0.1)
        if not fg():
            rep["result"] = "NOT RUN: the game window never came to the front"; log(rep["result"]); return rep
        time.sleep(1.0)                                          # let the click settle
        for key in PLAN:
            if es.latched:
                rep["result"] = f"STOPPED by emergency stop ({es.reason})"; break
            if es.watch_lost:                                    # INV-65: F12 no longer watched: no more input
                rep["result"] = "STOPPED: F12 emergency stop watch lost"; break
            o = obs()
            if o.player is None or o.marker is None:
                log(f"skip {key}: character {o.player_status.value} / marker {o.marker_status.value}"); continue
            mx0, px0, t_obs = o.marker[0], o.player.x, o.t
            r = inp.pulse(key, cfg.move_pulse_s)
            rec = dict(key=key, sent=r.sent, reason=r.reason, marker_before=mx0, obs_to_keydown_ms=None,
                       first_visible_move_ms=None, marker_after=None)
            if r.sent:
                rec["obs_to_keydown_ms"] = round((r.t_down - t_obs) * 1000, 1)
                t_end = time.monotonic() + 1.5
                while time.monotonic() < t_end:                  # watch frames until the marker moves (or 1.5 s)
                    o2 = eng.process(src.grab())
                    if o2.marker is not None and abs(o2.marker[0] - mx0) >= cfg.min_move_px:
                        rec["first_visible_move_ms"] = round((o2.t - r.t_down) * 1000, 1)
                        break
                time.sleep(0.4)
                o3 = obs()
                rec["marker_after"] = o3.marker[0] if o3.marker else None
                moved = (rec["marker_after"] - mx0) if rec["marker_after"] is not None else None
                rec["marker_moved"] = moved
                rec["confirmed"] = moved is not None and (moved >= cfg.min_move_px if key == "right" else moved <= -cfg.min_move_px)
            rep["pulses"].append(rec); log(json.dumps(rec))
        n_ok = sum(p.get("confirmed") for p in rep["pulses"])
        if not rep["result"]:
            rep["result"] = f"{n_ok}/{len(rep['pulses'])} pulses confirmed by the minimap"
        log(rep["result"])
    except Exception as e:
        rep["result"] = f"ERROR {type(e).__name__}: {e}"; rep["traceback"] = traceback.format_exc()
    finally:
        if inp is not None:
            inp.release_all()
        es.stop_hotkey()
        rep["held_after"] = sorted(inp.held) if inp else []
        (OUT / "report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
        (OUT / "report.txt").write_text(rep["result"] + "\n" + "\n".join(rep["notes"]), encoding="utf-8")
    return rep


if __name__ == "__main__":
    main()
