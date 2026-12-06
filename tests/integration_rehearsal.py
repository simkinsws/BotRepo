"""END-TO-END INTEGRATION REHEARSAL - OFFLINE: recorded lab video in, a recording keyboard out. No game, no input.

The whole chain, composed from the production components in the order the lab session tool's loop uses them
(capture -> PerceptionEngine.process -> RegistrationOffset -> reference_marker -> SmartPatrolSession.tick, 10 Hz):

  camera    plays recorded lab MP4s in REAL TIME and holds the newest frame (it stands in for the window capture;
            its decode cost is measured and reported separately - it is not the live capture cost)
  rb8       the production R-B8 thread (rb8.diagnostics.Diagnostics.start) on those frames; the original OpenCV
            pre-pass by default, the native pre-pass with native=True (offline only: no live host may use it yet)
  tick      perception (character, minimap, HP / MP bars), map registration, the reference marker, then ONE
            SmartPatrolSession.tick with the newest R-B8 picture as the monster source
  session   COMBAT configuration - the controller's farm planner per platform, attacks only through the farm loop's
            own attack gate, HP / MP potions through the farm loop's own potion step - on the real InputEngine
            (leases, watchdog, emergency stop)
  output    a keyboard that only RECORDS: nothing is ever sent anywhere

What it can show: the components run together for minutes (timing, data ages, CPU, RAM, threads); every key that
reaches the keyboard respects the safety rules (checked on every tick, see "Checks" in run()); and every injected
failure ends in the designed stop with all keys released (SCENARIOS).
What it cannot show: OPEN LOOP - the recorded character does not follow the recorded keys, so navigation and combat
RESULTS mean nothing here (closed-loop behaviour is covered by the mock tests, e.g. tests/test_smart_patrol_c1.py).
The session's own watchdogs therefore stop it often ("no movement while walking", an HP stop that was real in the
recording, potions without effect). Such a stop is checked like any other (keys released, nothing sent afterwards)
and a new session starts, as a restart would. A failure scenario ends at the stop it is waiting for; its sessions run
without the two open-loop watchdogs (no-movement, no-progress) so that they do not hide the failure under test.

This module does not import or start the lab session tool, opens no game window and needs no grant: it cannot send
input. It reads recordings and writes only where the caller points it (never into an evidence folder).

  .venv-ui/Scripts/python.exe -m tests.integration_rehearsal --map 100040000 --seconds 300 --out <result.json>
  options: --native  --scenario <name>  --log-dir <dir>  --video <mp4> (repeatable)  --start <s>  --cache <dir>"""
import argparse
import collections
import json
import statistics
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FSOE, HHG2 = "100040000", "104040001"
VIDEOS = ROOT / "data_lab" / "lab_videos"
RECORDINGS = {           # lab recordings of real sessions (outside Git); maps from the batches' own session summaries
    FSOE: ("batch_20261202-154553_l1b-l2-validation.mp4",),                                  # 429 s
    HHG2: ("batch_20261202-173947_hhg2-start-gate-validation.mp4",                           # 202 s
           "batch_20261201-181304_marker-reference.mp4"),                                    # + 122 s (the cut = a jump)
}
SIZE = (800, 600)
TICK_S = 0.1


class Keyboard:
    """Records, never sends (the InputEngine's only way out)."""

    def __init__(self):
        self.events, self.down_keys = [], set()

    def down(self, key):
        self.events.append(("down", key, time.monotonic())); self.down_keys.add(key)

    def up(self, key):
        self.events.append(("up", key, time.monotonic())); self.down_keys.discard(key)


class Camera:
    """The recorded videos, one after another, in real time. freeze: no new frame is delivered (a stalled capture)."""

    def __init__(self, videos, start_s=0.0):
        self.videos, self.start_s = [str(v) for v in videos], start_s
        self.lock, self.latest, self.stop = threading.Lock(), None, threading.Event()
        self.n, self.cpu_s, self.freeze, self.ended = 0, 0.0, False, False
        self.th = threading.Thread(target=self.run, name="rehearsal-camera", daemon=True)

    def run(self):
        import cv2
        t0, k = time.monotonic(), 0
        for i, v in enumerate(self.videos):
            cap = cv2.VideoCapture(v); fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            if i == 0 and self.start_s:
                cap.set(cv2.CAP_PROP_POS_MSEC, self.start_s * 1000.0)
            while not self.stop.is_set():
                ok, img = cap.read()
                if not ok:
                    break
                k += 1
                if not self.freeze:
                    with self.lock:
                        self.n += 1; self.latest = (img, self.n, time.monotonic())
                self.cpu_s = time.thread_time()
                self.stop.wait(max(0.0, t0 + k / fps - time.monotonic()))
            cap.release()
            if self.stop.is_set():
                break
        self.ended = True

    def get(self):
        with self.lock:
            return self.latest


class FaultingLib:
    """The real native library; from arm() on, its normalisation call fails as a memory fault does under ctypes."""

    def __init__(self, lib):
        self._lib, self.armed = lib, False

    def arm(self):
        self.armed = True

    def __getattr__(self, k):
        if k == "rb8n2_apply" and self.armed:
            def fault(*a):
                raise OSError("exception: access violation reading 0x0000000000001000")
            return fault
        return getattr(self._lib, k)


def q(v, digits=1):
    v = sorted(x for x in v if x is not None)
    if not v:
        return None
    return dict(n=len(v), median=round(statistics.median(v), digits), p95=round(v[int(0.95 * (len(v) - 1))], digits),
                max=round(v[-1], digits))


# What each failure scenario injects and the stop it must end in. limit: the session's own limit for that stop
# (None: the next tick); slack: allowed on top of it for the age of the last good picture / frame and the tick.
SCENARIOS = {
    "rb8_stall": dict(event="rb8_stall", stop="no usable monster picture", component="monster recognition",
                      limit="perception_stall_s", slack=2.5),
    "capture_stall": dict(event="capture_stall", stop="no fresh observation", component="capture",
                          limit="perception_stall_s", slack=2.5),
    "minimap_covered": dict(event="minimap_covered", stop="map not confirmed", component="map registration",
                            limit="map_unconfirmed", slack=1.5),
    "wrong_map": dict(event=None, stop="map not confirmed", component="map registration", limit="map_unconfirmed",
                      slack=1.5),
    "estop": dict(event="estop", stop="emergency stop", component=None, limit=None, slack=0.5),
    "native_fault": dict(event="native_fault", stop="R-B8 native fault", component=None, limit=None, slack=3.0),
}


def run(map_id, seconds, videos=None, *, native=False, combat=True, potions=True, scenario=None, event_at=8.0,
        after_stop_s=3.0, limits=None, log_dir=None, cache_dir=None, start_s=0.0, geometry_map=None, profile=None):
    """One rehearsal; returns the result record. scenario: a SCENARIOS name - the failure is injected event_at seconds
    in and the run ends after_stop_s after the expected stop (or at `seconds`). geometry_map: the map whose geometry
    the session uses (default map_id; for "wrong_map" the other lab map)."""
    import os
    import tempfile
    from msbot import capture as CAP
    from msbot import geometry_catalog as GC
    from msbot.config import ConfigStore
    from msbot.engine import PerceptionEngine
    from msbot.farm.config import FarmConfig
    from msbot.farm.input import CONFLICTS, EmergencyStop, InputEngine
    from msbot.perception import native_match as NM
    from msbot.smart_patrol import geograph as GG
    from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
    from msbot.smart_patrol.executor import MAP_UNCONFIRMED_STOP_S, ExecConfig, SessionLimits, SmartPatrolSession
    from msbot.smart_patrol.localize import FLOOR_OK, RegistrationOffset, reference_marker
    from msbot.smart_patrol.monster_source import from_rb8, usable
    from msbot.smart_patrol.session_checks import burst_evidence
    from rb8.diagnostics import DEFAULT_CATALOG, Diagnostics, _process_ram_mb

    sc = SCENARIOS[scenario] if scenario else None
    if scenario == "wrong_map" and geometry_map is None:
        geometry_map = HHG2 if map_id != HHG2 else FSOE
    native = native or scenario == "native_fault"
    geo_id = geometry_map or map_id
    videos = [Path(v) for v in (videos or [VIDEOS / n for n in RECORDINGS[map_id]])]
    if profile is None:
        store = ConfigStore(ROOT / "data_lab"); profile = store.load_profile(store.load_app()["active_profile"])[0]
    e = GC.Catalog(GC.ROOT).maps[geo_id]
    geo_json, reg = GC.ROOT / e["json"], RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"])
    eng_p = PerceptionEngine(profile); eng_p.monster_search = False        # the monster source is R-B8
    if limits is None:                                  # a scenario: without the two open-loop watchdogs (module text)
        limits = (SessionLimits(max_seconds=1e9, max_climb_attempts=None, no_move_s=1e9, no_progress_s=1e9) if sc
                  else SessionLimits(max_seconds=1e9))
    farm_cfg = FarmConfig()
    if potions:                                  # HP / MP recovery on (the farm loop's own step); keys reach the recorder
        farm_cfg = replace(farm_cfg, hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end",
                           mp_potion_pct=20.0)
    cfg = SmartPatrolConfig(enabled=True, movement_only=not combat)
    threads0 = {t.name for t in threading.enumerate()}

    # the native pre-pass gets an instance of its own for this run; the process-wide one is restored afterwards
    prev_native, faulting = NM._instance, None
    if native:
        nn = NM.NativeNorm()
        if scenario == "native_fault":
            faulting = FaultingLib(nn.lib); nn.lib = faulting
        NM._instance = nn
    try:
        rb = Diagnostics(Path(os.environ.get("RB8_CATALOG", DEFAULT_CATALOG)),
                         Path(cache_dir) if cache_dir else Path(tempfile.mkdtemp(prefix="rehearsal_rb8_")),
                         native=native)
        if rb.load() is None:
            raise RuntimeError(rb.error or "R-B8 catalog unavailable")
        refs = rb.map_profile(map_id)[1]
        cam = Camera(videos, start_s)
        cam.th.start()
        while cam.get() is None and not cam.ended:
            time.sleep(0.005)
        if cam.get() is None:
            raise RuntimeError(f"no frame could be read from {videos[0]}")
    except Exception:
        NM._instance = prev_native
        raise

    kb, estop, notes = Keyboard(), EmergencyStop(), []
    engine = InputEngine(kb, lambda: True, estop); engine.start_watchdog()
    sessions, born = [0], [0.0]

    def new_session(t=0.0):
        sessions[0] += 1; born[0] = t
        d = None
        if log_dir is not None:
            d = Path(log_dir) / f"s{sessions[0]:03d}"; d.mkdir(parents=True, exist_ok=True)
        ctl = Controller(GG.load(geo_json), farm_cfg, cfg)
        return SmartPatrolSession(ctl, engine, estop, d, ExecConfig(allow_attack=combat), limits, notify=notes.append)

    rb_block, cover, last_rect = [False], [False], [None]

    def rb8_frame():
        got = None if rb_block[0] else cam.get()
        return None if got is None else got + (0.0,)

    rb.start(rb8_frame, lambda: map_id, interval_s=profile.monster_interval_s)

    st = {k: [] for k in ("period", "perception", "registration", "marker", "session_tick", "busy", "obs_age",
                          "picture_age", "detection")}
    bad, states, sent, keys, seen = (collections.Counter() for _ in range(5))
    stops, samples = [], []
    decisions = unusable = n_ev = bar_bursts = 0
    prev_pic = None                            # K1 / S7: the picture at the previous attack key-down ({}: none)
    last_rb = prev = injected = stop_seen = release_ms = held_at_estop = None
    ended_by_host = False                      # a native fault: the host ends the session and ticks no more
    ses = new_session(); recorded = False
    w0, c0 = time.monotonic(), time.process_time()
    attack_key, hp_key, mp_key = farm_cfg.key_attack, farm_cfg.hp_potion_key, farm_cfg.mp_potion_key

    def note_stop(now):
        """The session stopped: check it and record it once."""
        nonlocal recorded, stop_seen
        recorded = True
        if kb.down_keys or engine.held:
            bad["a key still down at a stop"] += 1
        if str(ses.stopped).startswith("error:"):
            bad["stop caused by an exception"] += 1
        stops.append(dict(t=round(now - w0, 2), session_started=round(born[0], 2), reason=str(ses.stopped),
                          blocker=ses.blocker))
        if sc and stop_seen is None and injected is not None and sc["stop"] in str(ses.stopped):
            stop_seen = now - w0

    try:
        while True:
            s = time.perf_counter(); t = time.monotonic() - w0
            if t >= seconds or (stop_seen is not None and t - stop_seen >= after_stop_s):
                break
            if prev is not None:
                st["period"].append((s - prev) * 1000)
            prev = s
            if sc and injected is None and (sc["event"] is None or t >= event_at):  # ---- this scenario's failure
                injected = t if sc["event"] else 0.0
                if sc["event"] == "rb8_stall":
                    rb_block[0] = True
                elif sc["event"] == "capture_stall":
                    cam.freeze = True
                elif sc["event"] == "minimap_covered":
                    cover[0] = True
                elif sc["event"] == "native_fault":
                    faulting.arm()
                elif sc["event"] == "estop":
                    held_at_estop = sorted(kb.down_keys); n0 = len(kb.events); t_e = time.monotonic()
                    estop.trigger("rehearsal: emergency stop")
                    ups = [x[2] for x in kb.events[n0:] if x[0] == "up"]
                    release_ms = round((max(ups) - t_e) * 1000, 2) if ups else None
            if rb.fatal and not ended_by_host:                 # as the session tool does: a native fault ends the
                ended_by_host = True                           # session at once; it does not go on
                ses.stop("R-B8 native fault: session stopped")
                if not recorded:
                    note_stop(time.monotonic())
            if ended_by_host:                                  # the host's loop has ended: only the keyboard is watched
                if any(ev == "down" for ev, _, _ in kb.events[n_ev:]):
                    bad["key-down after a stop"] += 1
                n_ev = len(kb.events)
                time.sleep(TICK_S); continue
            img, fid, cap_t = cam.get()
            if cover[0] and last_rect[0] is not None:          # something lies over the minimap
                x1, y1, x2, y2 = last_rect[0]; img = img.copy(); img[y1:y2, x1:x2] = 40
            f = CAP.Frame(img, *CAP.check_image(img, expect=SIZE), cap_t, fid, True, "rehearsal")
            a = time.perf_counter(); o = eng_p.process(f); st["perception"].append((time.perf_counter() - a) * 1000)
            off = None
            if o.minimap is not None:
                x1, y1, x2, y2 = (int(v) for v in o.minimap.rect)
                if not cover[0]:
                    last_rect[0] = (x1, y1, x2, y2)
                a = time.perf_counter(); off = reg(f.image[y1:y2, x1:x2])
                st["registration"].append((time.perf_counter() - a) * 1000)
            a = time.perf_counter(); o = reference_marker(o, f.image, reg, off, profile.minimap)
            st["marker"].append((time.perf_counter() - a) * 1000)
            r = rb.latest(); mv = None
            if r is not None:
                if r is not last_rb:
                    st["detection"].append(r.ms); last_rb = r
                mv = from_rb8(r)
            now = time.monotonic(); decisions += 1
            st["obs_age"].append((now - cap_t) * 1000)
            st["picture_age"].append(None if mv is None else (now - mv.picture_t) * 1000)
            ok_pic = usable(mv, now, cfg.max_monster_age_s)
            unusable += not ok_pic
            seen["character"] += o.player is not None; seen["hp"] += o.hp is not None; seen["mp"] += o.mp is not None
            seen["minimap"] += o.minimap is not None; seen["marker"] += o.marker is not None
            seen["registered"] += bool(off is not None and off[2] >= FLOOR_OK)
            was_stopped = ses.stopped
            a = time.perf_counter(); rec = ses.tick(o, off, mv if combat else None, image=f.image)
            st["session_tick"].append((time.perf_counter() - a) * 1000)
            states[rec.get("state")] += 1; sent[str(rec.get("sent"))[:44]] += 1
            loc = rec.get("loc") or [None]
            seen["on a platform"] += loc[0] == "PLATFORM"
            # ---- Checks: what reached the keyboard on this tick
            downs = [k for ev, k, _ in kb.events[n_ev:] if ev == "down"]; n_ev = len(kb.events)
            for k in downs:
                keys[k] += 1
            if was_stopped and downs:
                bad["key-down after a stop"] += len(downs)
            if attack_key in downs:                    # K1, the same rule as session_checks (cases A / B)
                pic = None if mv is None else dict(   # an unknown capture time is unreadable, as rb8_note logs it
                    t=now, age_ms=None if r.frame_t is None else mv.age(now) * 1000.0, frame=mv.frame_id,
                    status="ok" if mv.ok else "unusable")
                case, _why = burst_evidence(rec, pic, prev_pic, cfg.max_monster_age_s * 1000.0)
                if case is None:
                    bad["attack without supporting monster evidence"] += 1
                bar_bursts += case == "B"; prev_pic = {} if pic is None else pic
                if loc[0] != "PLATFORM":
                    bad["attack while not localized on a platform"] += 1
                if rec.get("state") != "ATTACK":
                    bad["attack outside an ATTACK decision"] += 1
            for k, vital in ((hp_key, o.hp), (mp_key, o.mp)):
                if k and k in downs:
                    if loc[0] != "PLATFORM":
                        bad["potion while not localized on a platform"] += 1
                    if vital is None:
                        bad["potion without a bar reading"] += 1
            if any(c <= kb.down_keys for c in CONFLICTS):
                bad["conflicting keys held together"] += 1
            if ses.stopped:
                if not recorded:
                    note_stop(now)
                if not (sc and stop_seen is not None):         # as a restart; a scenario ends at its stop
                    ses.stop(ses.stopped); ses = new_session(now - w0); recorded = False
                    prev_pic = None                    # K1 judges each session on its own (session_checks.check)
            if not samples or now - w0 - samples[-1][0] >= 5.0:
                samples.append((round(now - w0, 1), _process_ram_mb(), time.process_time() - c0 - cam.cpu_s,
                                threading.active_count()))
            st["busy"].append((time.perf_counter() - s) * 1000)
            time.sleep(max(0.0, TICK_S - (time.perf_counter() - s)))
    finally:
        wall, cpu = time.monotonic() - w0, time.process_time() - c0
        ses.stop(ses.stopped or "rehearsal ended"); engine.stop_watchdog(); engine.release_all()
        th, native_state = rb._thread, rb.native_status()
        rb.stop()
        rb_alive = bool(th is not None and th.is_alive())
        cam.stop.set(); cam.th.join(3)
        NM._instance = prev_native
    time.sleep(0.3)
    # msbot.perception.monsters keeps ONE bounded matching pool for the life of the process (by design): not a leak
    after = {x.name for x in threading.enumerate()} - threads0
    pool = sorted(x for x in after if x.startswith("msbot-monsters"))
    left = sorted(after - set(pool))

    rams = [x[1] for x in samples if x[1] is not None]
    cores = [round((b[2] - a[2]) / (b[0] - a[0]), 2) for a, b in zip(samples, samples[1:]) if b[0] > a[0]]
    third = len(rams) // 3 or 1
    period, n = st["period"], max(1, decisions)
    out = dict(
        map=map_id, geometry_map=geo_id, videos=[v.name for v in videos], start_s=start_s, seconds=round(wall, 1),
        native_requested=native, native=native_state, combat=combat, potions=potions, scenario=scenario,
        references=refs, ticks=decisions, sessions=sessions[0], camera_frames=cam.n,
        cpu_cores=round(cpu / wall, 2), cpu_cores_without_video_decode=round((cpu - cam.cpu_s) / wall, 2),
        cpu_cores_per_5s=dict(median=statistics.median(cores), max=max(cores)) if cores else None,
        ram_mb=dict(first=round(rams[0], 1), last=round(rams[-1], 1), peak=round(max(rams), 1),
                    first_third_median=round(statistics.median(rams[:third]), 1),
                    last_third_median=round(statistics.median(rams[-third:]), 1)) if rams else None,
        threads=dict(during=max(x[3] for x in samples) if samples else None, left_after=left,
                     matching_pool=len(pool)),
        ms={k: q(v) for k, v in st.items()},
        periods_over_150ms_share=round(sum(1 for p in period if p > 150) / max(1, len(period)), 4),
        periods_over_250ms_share=round(sum(1 for p in period if p > 250) / max(1, len(period)), 4),
        picture_over_limit_share=round(sum(1 for a in st["picture_age"] if a is not None and
                                           a > cfg.max_monster_age_s * 1000) / n, 4),
        picture_unusable_share=round(unusable / n, 4), bar_bursts=bar_bursts,
        seen_share={k: round(v / n, 4) for k, v in seen.items()},
        states=dict(states), sent=dict(sent.most_common(14)), key_downs=dict(keys),
        stops=dict(collections.Counter(x["reason"].split(" (")[0][:60] for x in stops)), stop_list=stops[:80],
        notices=list(notes), violations=dict(bad), rb8_thread_alive_after_stop=rb_alive,
        keys_down_at_end=sorted(kb.down_keys), held_at_end=sorted(engine.held), camera_ended=cam.ended)
    clean = not bad and not rb_alive and not kb.down_keys and not engine.held and not left
    if sc:
        limit = {"perception_stall_s": limits.perception_stall_s, "map_unconfirmed": MAP_UNCONFIRMED_STOP_S,
                 None: 0.0}[sc["limit"]]
        hit = next((x for x in stops if injected is not None and x["t"] >= injected and sc["stop"] in x["reason"]), None)
        after = None if hit is None else round(hit["t"] - max(injected, hit["session_started"]), 2)
        comp = None if hit is None or not hit["blocker"] else hit["blocker"].get("component")
        n_notes = sum(1 for x in notes if hit is not None and hit["reason"] in x)
        late = sum(1 for ev, _, tt in kb.events if ev == "down" and hit is not None and tt - w0 > hit["t"] + 0.05)
        ok = (hit is not None and after <= limit + sc["slack"] and comp == sc["component"] and late == 0
              and (sc["component"] is None or n_notes == 1))
        out["scenario_result"] = dict(injected_at=None if injected is None else round(injected, 2),
                                      expected_stop=sc["stop"], stop=None if hit is None else hit["reason"],
                                      seconds_from_injection_to_stop=after, limit_s=limit, blocker_component=comp,
                                      notices_for_this_stop=n_notes, key_downs_after_the_stop=late,
                                      keys_held_at_emergency_stop=held_at_estop, estop_release_ms=release_ms,
                                      ok=bool(ok))
        clean = clean and ok
    out["clean"] = bool(clean)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", default=FSOE); ap.add_argument("--seconds", type=float, default=300.0)
    ap.add_argument("--video", action="append", default=None); ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--native", action="store_true"); ap.add_argument("--scenario", choices=sorted(SCENARIOS))
    ap.add_argument("--geometry-map", default=None); ap.add_argument("--no-combat", action="store_true")
    ap.add_argument("--no-potions", action="store_true"); ap.add_argument("--event-at", type=float, default=8.0)
    ap.add_argument("--log-dir", default=None); ap.add_argument("--cache", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    res = run(a.map, a.seconds, a.video, native=a.native, combat=not a.no_combat, potions=not a.no_potions,
              scenario=a.scenario, event_at=a.event_at, log_dir=a.log_dir, cache_dir=a.cache, start_s=a.start,
              geometry_map=a.geometry_map)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    brief = ("map", "seconds", "ticks", "sessions", "references", "cpu_cores_without_video_decode", "ram_mb",
             "periods_over_150ms_share", "picture_over_limit_share", "picture_unusable_share", "stops", "violations",
             "clean")
    print(json.dumps({k: res[k] for k in brief}, default=str)); print(json.dumps(res["ms"], default=str))
    if res.get("scenario_result"):
        print(json.dumps(res["scenario_result"], default=str))
    return 0 if res["clean"] else 1


if __name__ == "__main__":
    sys.exit(main())
