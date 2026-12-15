"""Bridge commands of the Keyboard Mapping page (C-3, 2026-12-09; spec
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/KEYBOARD_MAPPING_FUNCTIONAL_SPEC.md revision 3.3, sections 5.2-5.4; owner
decisions D-2, D-6 (a), D-7 (c)).

handlers(ctx) -> {"keys.<name>": fn}. Every command needs an open map (the bridge's phase rule) and obeys the open-prompt
rule; then each checks its own arguments. Nothing here presses a key. keys.capture (C-7, below) is the only command
that takes a picture; keys.scan (C-9, below) only reads the held one.

- keys.catalog {}: pushes (channel "keys_catalog") the layout table (ansi104.1: the 103 codes in wire order, F12 never
  a cell), the item catalog, both versions, the backend-name -> code table and the D-7 label rule. The layout table is
  PROVISIONAL; the catalog is C-6's (msbot/assets/keys). Each item carries `art`: its original game icon as a PNG data
  URL from the verified icon pack (character_keys.icon_art, read once per process), or null (no pack, a missing file,
  a wrong hash: the page's generic icon). ONE push: 1,197,853 script characters, 1,010,170 of them art (measured
  2026-12-09; below B64_MAX). Python is the single source the page encodes with.
- keys.state {}: pushes (channel "keys_state") the stored set as read from disk (msbot.character_keys.stored_set: rev 0 /
  -1 / n, roles, items with marks, stamps, calibration_changed), for rev 0 the keys in use today with their source
  (first_from; 0.1.6 key scope P1: and first_from_text, how the page names it - the map's name, display only), whether
  this data folder has a character profile, the role statuses, the allowed / fixed / reserved keys,
  the defaults, the open map's min_hp_pct, whether a run is active and the maps whose saved keys differ (spec 6.2).
- keys.save {target, layout, catalog, base_rev, attack_key, hp_potion_key, hp_potion_pct, items}: synchronous on the Qt
  thread, as onboarding.progress writes its record. Phases P0-P2 (character_keys.save). The reply's text is ALWAYS a
  JSON object with an `outcome`: `verified` is the normal return (ok: true, the values re-read from the file), and
  refused / not_saved / unverified are raised as Rejected(<json>) (ok: false, the command's id kept). The handler's own
  catch-all sits inside; the final raise is outside it.

P0 here (before character_keys.save): the data folder has a character profile (character_profile.enabled), no run is
active (the RUN_LOCKED rule), the exact arguments and versions, the D-7 label rule. The backend's rules on the open map's
configuration as the Start builds it (FarmPanel.window_cfg + the new roles: FarmConfig.validate, session_keys.problems
for combat and HP potions with MP stripped, the session's HP stop) run inside the save, after the stored revision.

Import picture source, Level 1 (C-7; contract C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/KM_IMPORT_C7_CONTRACT.md; spec 9.1,
9.2, 9.4). INV-67 (owner, 2026-12-10): the customer-facing From file source is REMOVED - keys.import_file, its Qt Open
dialog and its farm-start block are gone; the game-window picture is the only customer source. Args exactly {}; the
results travel on ONE push channel "keys_import" (kind + an increasing seq), never in the logged reply:
- keys.capture {}: a COPY of the latest frame the bot holds (worker.latest()), refused while a run is active, without a
  frame or when it is older than MAX_AGE_S. ok: true once the picture is held and pushed (kind "picture", source "game").
- keys.scan {} (C-9, Level 2; owner 2026-12-10: suggestions with explicit confirmation): automatic suggestions for the
  HELD picture (msbot.key_scan, the client's reference data). Refused while a run is active, without a held picture
  and when this client has no reference data. It runs OFF the Qt thread (one daemon thread, the held picture only,
  never changed or copied to disk); the Qt thread polls it (ctx.later) and pushes ONE "scan" message: status "done"
  with the cells, else "not_found" / "cut_off" / "failed" / "cancelled" with a Level 1 notice; `picture` = the seq of
  the picture it read. A newer picture, keys.import_drop, the map closing, another keys.scan and SCAN_MAX_S cancel it;
  a result for a picture no longer held is never pushed. While it runs, a farm start waits (farm_start_blocked, at
  most SCAN_MAX_S + SCAN_GRACE_S). It never applies anything: the page shows a review and Save is unchanged. The
  picture push carries `suggestions` (true: the page may ask keys.scan) and keys.state `suggestions` (this client has
  reference data).
- keys.import_drop {}: drops the held picture; ok: true always; pushes "cleared" (reason "dropped"). The ONE keys command
  the bridge accepts with no map open and while a prompt is open (command_bridge.DROP_ANY_STATE, args exactly {}; lead
  decision): the page sends it when its dialog closes or unmounts and never retries. It reads no controller and can
  only drop.
ONE picture at a time, in RAM only, in every build (release included; no recorder, never may_write_screen_images()):
never written or copied to disk. The page gets a display copy (fit within SHOW_W x SHOW_H, never upscaled; PNG, or JPEG
90 above B64_MAX characters). It is cleared ("cleared") 10 minutes after it was taken (HOLD_MS), on keys.import_drop,
and when the map closes (Change map) or the shell closes (map_closed(), called by the shell). A log line holds the
source, the size, the dimensions and the outcome only: never a path, a file name, pixels or base64.
The file-reading rules (read_file / decode_picture / header_size) stay for the INTERNAL offline tools only
(tools/km_scan_eval.py, the D-4 harness): no command reaches them. A file is read at most MAX_FILE_BYTES + 1 bytes; its
magic bytes (PNG / JPEG / BMP), then the width and height from its header (PNG IHDR; JPEG SOF0-SOF15 except DHT / JPG /
DAC, by walking the segments; BMP, abs(height) for top-down), are checked BEFORE decoding (MIN_W x MIN_H .. MAX_W x
MAX_H); then cv2.imdecode from the bytes in RAM, whose size must equal the header's."""
import base64
import json
import logging
import os
import stat
import threading
import time
from dataclasses import replace
from pathlib import Path

from .. import character_keys as CK
from .. import client as game_client
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.keys")

ANY_PHASE = False
CATALOG_CHANNEL = "keys_catalog"
STATE_CHANNEL = "keys_state"
IMPORT_CHANNEL = "keys_import"
RESERVED_KEYS = ("F12",)                 # the emergency stop: never assignable; F12 is fixed (S4: farm.input.ESTOP_VK)
COMMANDS = ("catalog", "state", "save", "capture", "scan", "import_drop")
MAP_FROM = "map settings "               # today()'s label of a map's saved keys (keys.json "first_from", unchanged)

# ------------------------------------------------------------------ C-7 import (contract KM_IMPORT_C7_CONTRACT.md)
MAX_AGE_S = 1.0                          # keys.capture: the bot's picture may be at most this old
MAX_FILE_BYTES = 20 * 1024 * 1024        # internal tools: "20 MB", at most this many bytes are read (+ 1 to detect more)
MIN_W, MIN_H, MAX_W, MAX_H = 400, 300, 4096, 4096
SHOW_W, SHOW_H = 1280, 960               # the display copy fits within this, never upscaled
B64_MAX = 3_000_000                      # above this many base64 characters the display copy is a JPEG
JPEG_QUALITY = 90
HOLD_MS = 10 * 60 * 1000                 # the held picture is cleared 10 minutes after it was taken
NOTICE = ("Automatic suggestions are not available yet. Choose each key's item yourself while you look at the "
          "picture.")
NOTICE_CLASSIC = ("Automatic suggestions are not available for Classic yet. Use the picture to choose each key's "
                  "item yourself.")
# the page texts (exact, short, no path, no file name)
SCAN_MAX_S = 20.0                        # keys.scan: given up after this long (the picture stays for Level 1)
SCAN_GRACE_S = 2.0                       # ... and its thread no longer awaited this much later
SCAN_POLL_MS = 50
NO_HELD = "take the picture first"
NO_SUGGESTIONS = "automatic suggestions are not available for this game"
SCANNING = "wait for the key scan to finish (a few seconds)"
SCAN_NOTICES = {
    "not_found": ("The key settings window was not found in the picture. Open it in the game, keep it fully visible "
                  "and uncovered, and take the picture again - or choose each key's item yourself."),
    "cut_off": ("The key settings window is partly outside the picture. Move it fully into the game window and take "
                "the picture again - or choose each key's item yourself."),
    "failed": ("Automatic suggestions could not be made for this picture. Choose each key's item yourself while you "
               "look at the picture."),
    "cancelled": ("The automatic suggestions were stopped. Choose each key's item yourself while you look at the "
                  "picture."),
}
RUNNING = "stop farming first"
NO_PICTURE = "the bot has no current game picture"
TOO_LARGE = "the file is too large (over 20 MB)"
NOT_PICTURE = "not a PNG, JPEG or BMP picture"
BAD_SIZE = "the picture is too small or too large (400 x 300 to 4096 x 4096)"
UNREADABLE = "the picture could not be read"

PNG_MAGIC, JPEG_MAGIC, BMP_MAGIC = b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"BM"
JPEG_SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}       # SOF0-SOF15 except DHT, JPG, DAC


class PictureRefused(Exception):
    """A picture that is refused; str() is one of the page texts above. cause: an exception's TYPE name, never its text
    (which may hold a path)."""

    def __init__(self, reason, cause=None, size=None, dims=None):
        super().__init__(reason)
        self.cause, self.size, self.dims = cause, size, dims

    def log_text(self):
        """For the log: the reason, the bytes read and the header's dimensions when known, the cause's type."""
        parts = [str(self)] + ([f"{self.size} bytes"] if self.size is not None else []) \
            + ([f"{self.dims[0]} x {self.dims[1]}"] if self.dims else []) + ([self.cause] if self.cause else [])
        return "; ".join(parts)


def _png_size(b):
    if len(b) < 24 or b[12:16] != b"IHDR" or int.from_bytes(b[8:12], "big") != 13:
        return None
    return int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")


def _jpeg_size(b):
    """Walk the marker segments from the start (bounds-checked) to the first frame header (SOFn): its (width, height);
    None when SOS / EOI / the end comes first or a segment is malformed. A segment's payload is never searched, so bytes
    that look like a SOF inside an APPn / COM / DHT segment are skipped."""
    i, n = 2, len(b)
    while i < n:
        if b[i] != 0xFF:
            return None
        while i < n and b[i] == 0xFF:                        # fill bytes
            i += 1
        if i >= n:
            return None
        m = b[i]
        i += 1
        if m == 0x01 or 0xD0 <= m <= 0xD7:                   # TEM, RSTn: no length
            continue
        if m in (0x00, 0xD8, 0xD9, 0xDA):                    # stuffed byte, SOI again, EOI, SOS: no frame header
            return None
        if i + 2 > n:
            return None
        length = int.from_bytes(b[i:i + 2], "big")
        if length < 2 or i + length > n:
            return None
        if m in JPEG_SOF:
            if length < 8:                                   # length, precision, height, width, components
                return None
            return int.from_bytes(b[i + 5:i + 7], "big"), int.from_bytes(b[i + 3:i + 5], "big")
        i += length
    return None


def _bmp_size(b):
    if len(b) < 26:
        return None
    dib = int.from_bytes(b[14:18], "little")
    if dib == 12:                                            # BITMAPCOREHEADER: unsigned 16-bit
        return int.from_bytes(b[18:20], "little"), int.from_bytes(b[20:22], "little")
    if not 16 <= dib <= 124:
        return None
    w = int.from_bytes(b[18:22], "little", signed=True)
    h = int.from_bytes(b[22:26], "little", signed=True)
    if w <= 0:
        return None
    return w, abs(h)                                         # a negative height = top-down rows


def header_size(data):
    """(kind, width, height) from the magic bytes and the header. Raises PictureRefused: NOT_PICTURE (no PNG / JPEG / BMP
    magic), UNREADABLE (a header that cannot be parsed)."""
    for kind, magic, size in (("png", PNG_MAGIC, _png_size), ("jpeg", JPEG_MAGIC, _jpeg_size),
                              ("bmp", BMP_MAGIC, _bmp_size)):
        if data[:len(magic)] == magic:
            wh = size(data)
            if wh is None:
                raise PictureRefused(UNREADABLE)
            return (kind,) + tuple(wh)
    raise PictureRefused(NOT_PICTURE)


def decode_picture(data):
    """bytes (already bounded by the caller) -> the BGR picture. Refused (PictureRefused) by the size, the magic bytes,
    the header, the dimension limits (BEFORE decoding), a failed decode, or a decoded size other than the header's.
    EXIF orientation is not applied, so the decoded size is the header's."""
    if len(data) > MAX_FILE_BYTES:
        raise PictureRefused(TOO_LARGE, size=len(data))
    _, w, h = header_size(data)
    if not (MIN_W <= w <= MAX_W and MIN_H <= h <= MAX_H):
        raise PictureRefused(BAD_SIZE, size=len(data), dims=(w, h))
    import cv2
    import numpy as np
    err = None
    try:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    except cv2.error:
        img, err = None, "cv2.error"
    if img is None or img.ndim != 3 or img.shape[2] != 3 or img.shape[:2] != (h, w):
        raise PictureRefused(UNREADABLE, cause=err or ("decode failed" if img is None else "decoded size differs"),
                             size=len(data), dims=(w, h))
    return img


def display_copy(img):
    """The page's copy of a held picture: fit within SHOW_W x SHOW_H (INTER_AREA), never upscaled; a PNG data URI, or a
    JPEG (quality JPEG_QUALITY) one when the PNG's base64 text exceeds B64_MAX characters. Raises PictureRefused when it
    cannot be encoded."""
    import cv2
    h, w = img.shape[:2]
    s = min(1.0, SHOW_W / w, SHOW_H / h)
    if s < 1.0:
        size = (min(SHOW_W, max(1, round(w * s))), min(SHOW_H, max(1, round(h * s))))
        img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", img)
    text = base64.b64encode(buf.tobytes()).decode("ascii") if ok else None
    if text is not None and len(text) <= B64_MAX:
        return "data:image/png;base64," + text
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise PictureRefused(UNREADABLE)
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def read_file(path):
    """The picture of a file (INTERNAL offline tools only; no command reads a file since INV-67): the OPEN handle must
    be a regular file (review M2: a device, a pipe or a directory is refused before any read) no larger than
    MAX_FILE_BYTES by its size; then at most MAX_FILE_BYTES + 1 bytes are read into RAM (the backstop: a file that grows
    after the check), then decode_picture. -> (picture, bytes read). Raises PictureRefused; an OS error never carries the path out: only its type name is kept, and the refusal
    is raised outside the handler (no exception chain)."""
    data, err, early = None, None, None
    try:
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                early = PictureRefused(UNREADABLE, cause="not a regular file")
            elif st.st_size > MAX_FILE_BYTES:
                early = PictureRefused(TOO_LARGE, size=st.st_size)
            else:
                data = f.read(MAX_FILE_BYTES + 1)
    except Exception as e:                                   # its text may hold the path: only the type is kept
        err = type(e).__name__
    if err is not None:
        raise PictureRefused(UNREADABLE, cause=err)
    if early is not None:
        raise early
    try:
        return decode_picture(data), len(data)
    except PictureRefused as e:
        if e.size is None:
            e.size = len(data)
        raise


def _no_args(a):
    if a != {}:
        raise Rejected("expected no arguments")


def _running(c):
    loop = getattr(getattr(c, "farm", None), "loop", None)
    return bool(loop is not None and loop.snapshot().running)


class KeysCommands:
    def __init__(self, ctx, clock=time.monotonic):
        self.ctx = ctx
        self.seq = 0
        # C-7 import: the ONE held picture (RAM only), its generation (a timer of an older picture does nothing), the
        # keys_import seq and the clock the frames' obs.t use
        self.picture, self.held, self.import_seq = None, 0, 0
        self.clock = clock
        # C-9 scan: the running job (at most one), the seq of the held picture's push, how a scan thread starts
        self.job, self.picture_seq = None, 0
        self.start_thread = lambda target: threading.Thread(target=target, daemon=True, name="keys-scan").start()

    # ------------------------------------------------------------------ sources
    def controller(self):
        c = self.ctx.controller
        if c is None:
            raise Rejected("open a map first")
        return c

    @staticmethod
    def today(c):
        """(attack key, HP potion key, HP potion level, label) the keys in use before the first save (spec 6.2): the
        Smart Patrol map's saved keys, else the window map's, else the defaults."""
        from .. import map_settings as MS
        f, cands = c.farm, []
        try:
            mid, _ = f.smart_patrol_map()
            if mid:
                cands.append(str(mid))
        except Exception:
            log.exception("keys: Smart Patrol map unknown")
        wid = getattr(c, "map_id", None)
        if wid and str(wid) not in cands:
            cands.append(str(wid))
        for m in cands:
            try:
                if MS.exists(c.store, m):
                    cfg = MS.load(c.store, m)[0]
                    if cfg.key_attack in CK.ATTACK_KEYS:
                        return cfg.key_attack, cfg.hp_potion_key, float(cfg.hp_potion_pct), f"{MAP_FROM}{m}"
            except Exception as e:
                log.warning("keys: the saved settings of map %s are unreadable (%s)", m, type(e).__name__)
        d = CK.DEFAULTS
        return d["attack_key"], d["hp_potion_key"], d["hp_potion_pct"], "defaults"

    @staticmethod
    def from_text(c, label):
        """0.1.6 key scope P1 (display only): where the keys before the first save come from, as the page names it -
        "the settings of <map name> (<id>)" for today()'s "map settings <id>" (the map's name as the Farming page shows
        it, FarmPanel._map_label; the id alone where it has none); round 4 N-k: "the default keys" for "defaults"; None
        for any other label (the page then shows the label). keys.json's first_from keeps today()'s label unchanged."""
        if label == "defaults":
            return "the default keys"
        if not isinstance(label, str) or not label.startswith(MAP_FROM):
            return None
        return f"the settings of {KeysCommands.map_label(c, label[len(MAP_FROM):])}"

    @staticmethod
    def map_label(c, m):
        """A map folder's name as the Farming page shows it (FarmPanel._map_label: "<name> (<id>)"); the id alone where
        the panel has no label (display only: from_text, round 4 R3-m5's list of maps whose keys differ)."""
        name = getattr(c.farm, "_map_label", None)
        try:
            return name(m) if callable(name) else m
        except Exception:                                   # display only: never breaks the page's state
            log.exception("keys: no label for map %s", m)
            return m

    @staticmethod
    def per_map(c):
        """The saved keys of every map setting and set-up of this data folder (session_keys._farm_files)."""
        from ..smart_patrol import session_keys as SK
        out = []
        for fp in SK._farm_files(c.store.root):
            try:
                v = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(v, dict):
                continue
            pct = v.get("hp_potion_pct", CK.DEFAULTS["hp_potion_pct"])
            kind = "map" if fp.parent.parent.name == "map_settings" else "setup"
            out.append({"map": fp.parent.name, "kind": kind,               # round 4 R3-m5: the page shows "label"
                        "label": KeysCommands.map_label(c, fp.parent.name) if kind == "map" else fp.parent.name,
                        "attack_key": v.get("key_attack", CK.DEFAULTS["attack_key"]),
                        "hp_potion_key": v.get("hp_potion_key", ""),
                        "hp_potion_pct": float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool)
                        else None})
        return out

    NO_INPUT = "not used now: not available in this version (Smart Patrol presses game keys only in authorized testing)"

    @staticmethod
    def _no_game_input(c):
        """Review INV-55 m-2 (display only): True where game input is not available IN THIS VERSION - the case the
        Dashboard / Farming capability rows read "On - not available in this version" (readiness.CAP_NO_INPUT):
        FarmPanel.sp_game_input() refuses WITHOUT the game window (V0-V1, S1's environment). A refusal by the window
        checks (minimized, the client size, ...), by the account (V2-E: readiness.GAME_INPUT_ACCOUNT, e.g. an expired
        trial) or "no window yet" changes nothing here, exactly as in readiness.
        A failed check never lets the page claim the key is pressed (fails closed). Nothing is begun, armed or sent."""
        probe = getattr(c.farm, "sp_game_input", None)
        if probe is None:
            return True
        try:
            ok = probe()[0]
        except Exception:
            log.exception("keys: the game input check failed")
            return True
        return ok is False

    @classmethod
    def statuses(cls, c, hp_key=None):
        """When each role is used, from the session settings, the app approvals (spec 3) and whether this version can
        send game input at all (review INV-55 m-2: never claim an execution capability the build lacks).
        0.1.6 key scope P1 (display only; replaces the fixed "not_authorized"): the MP potion follows the Farming page's
        capability state - app_config.mp_live() (the live constant AND the run authorization naming MP potions): without
        it "not_enabled" (app_config.mp_text's "not enabled in this build"); with it, "off" while the saved MP potion
        switch is off (skill.mp_switched_on, fail closed), else the HP potion's own state (a run drinks MP potions only
        with HP potions on, assembly.combat_extras): "hp_off" (HP potions switched off), "not_approved" or "no_input";
        round 4 MINOR-2: "on" only under the run's remaining conditions too - hp_key (the HP potion key in force) set,
        else "no_hp_key" (app_config.resolve refuses HP potions without one), and exactly ONE MP potion key in Keyboard
        Mapping (skill.resolve_mp_potion, the run's own lookup), else "no_mp_key"."""
        from ..smart_patrol import app_config as AC
        s = c.settings_model
        combat = getattr(s, "sp_combat", False) and AC.approved("APP_COMBAT_APPROVED")
        potions = getattr(s, "sp_hp_potions", False) and AC.approved("APP_POTIONS_APPROVED")
        no_input = (combat or potions) and cls._no_game_input(c)
        if not getattr(s, "sp_combat", False):
            attack = {"status": "off", "when": "not used now: Combat is Off (Farming)"}
        elif not AC.approved("APP_COMBAT_APPROVED"):
            attack = {"status": "not_approved", "when": "not used: combat is not approved in this version"}
        elif no_input:
            attack = {"status": "no_input", "when": cls.NO_INPUT}
        else:
            attack = {"status": "on", "when": "pressed in bursts while Combat is On"}
        if not getattr(s, "sp_hp_potions", False):
            hp = {"status": "off", "when": "not used now: HP potions are Off (Farming)"}
        elif not AC.approved("APP_POTIONS_APPROVED"):
            hp = {"status": "not_approved", "when": "not used: HP potions are not approved in this version"}
        elif no_input:
            hp = {"status": "no_input", "when": cls.NO_INPUT}
        else:
            hp = {"status": "on", "when": "pressed once when HP is below the level (no key: not used)"}
        return {"attack": attack, "hp_potion": hp, "mp_potion": cls._mp_status(c, hp, hp_key)}

    @staticmethod
    def _mp_status(c, hp, hp_key):
        """statuses' MP potion role (0.1.6 key scope P1, display only; round 4 MINOR-2: "on" only as a run uses it)."""
        from ..smart_patrol import app_config as AC
        from ..smart_patrol import skill as SKILL
        if not AC.mp_live():
            return {"status": "not_enabled", "when": AC.mp_text()}       # "not enabled in this build"
        if not SKILL.mp_switched_on(c.store.root):
            return {"status": "off", "when": "not used now: MP potions are Off (Farming)"}
        if hp["status"] != "on":
            return {"status": "hp_off" if hp["status"] == "off" else hp["status"], "when": hp["when"]}
        if not hp_key:
            return {"status": "no_hp_key", "when": "not used now: no HP potion key"}
        if not SKILL.resolve_mp_potion(c.store.root)[0]:                 # none, or on more than one key
            return {"status": "no_mp_key", "when": "not used now: put your MP potion on one key"}
        return {"status": "on", "when": "pressed once when MP is below the MP potion level (Farming)"}

    def state(self):
        from .. import character_profile as CP
        from ..smart_patrol.executor import ExecConfig
        from ..smart_patrol.session_keys import executor_keys
        from ..farm.config import POTION_KEY_NAMES
        from ..farm.input import SCAN
        c = self.controller()
        root, lay, cat = Path(c.store.root), CK.layout(), CK.catalog()
        s = CK.stored_set(root, lay, cat)
        detail = s.pop("detail")
        if detail:
            log.warning("keys: the keys file is unreadable (%s)", detail)
        if s["rev"] == 0:
            a, h, p, label = self.today(c)
            s.update(attack_key=a, hp_potion_key=h, hp_potion_pct=p, first_from=label,
                     first_from_text=self.from_text(c, label))          # 0.1.6 key scope P1: the map's name (display)
        x = ExecConfig()
        current = (s["attack_key"], s["hp_potion_key"], s["hp_potion_pct"])
        maps = self.per_map(c)
        self.seq += 1
        s.update(seq=self.seq, profile=CP.enabled(c.store), error=CK.UNREADABLE_TEXT if s["rev"] == -1 else None,
                 roles=self.statuses(c, s.get("hp_potion_key")),   # the HP key in force (rev -1: none, no MP use)
                 allowed={"attack": [k for k in CK.ATTACK_KEYS if k not in executor_keys(x)],
                          "hp_potion": list(POTION_KEY_NAMES)},
                 fixed={"left": x.key_left, "right": x.key_right, "up": x.key_up, "down": x.key_down,
                        "jump": x.key_jump},
                 reserved=list(RESERVED_KEYS), pressable=list(SCAN), codes=dict(CK.BACKEND_CODE),
                 defaults=dict(CK.DEFAULTS), min_hp_pct=float(c.farm.window_cfg().min_hp_pct), max_hp_pct=CK.MAX_PCT,
                 running=_running(c), maps=maps, suggestions=self._scan_data()[0] is not None,
                 differs=[] if s["rev"] == -1 else
                 [m["map"] for m in maps if (m["attack_key"], m["hp_potion_key"], m["hp_potion_pct"]) != current])
        return s

    def _push_state(self):
        try:
            self.ctx.push(STATE_CHANNEL, self.state())
        except Exception:
            log.exception("keys: the state could not be sent to the page")

    def check(self, c, r):
        """The backend's own rules on the open map's configuration with Roles r, as the Start builds it (K-4): None, or
        (code, reason)."""
        from ..smart_patrol import session_keys as SK
        from ..smart_patrol.executor import ExecConfig, SessionLimits
        cfg = CK.apply(c.farm.window_cfg(), r)
        try:
            cfg.validate()
        except ValueError as e:
            return "configuration", str(e)
        x, plain = ExecConfig(allow_attack=True, key_attack=r.attack_key), replace(cfg, mp_potion_key="")
        why = SK.problems(x, plain, combat=True)
        if r.hp_potion_key:
            why += [w for w in SK.problems(x, plain, potions=True) if w not in why]
            if r.hp_potion_pct <= SessionLimits().min_hp_pct:
                why.append(f"the HP potion level ({r.hp_potion_pct:.0f} %) is at or below the HP safety stop "
                           f"({SessionLimits().min_hp_pct:.0f} %)")
        return ("configuration", "; ".join(why)) if why else None

    def _save(self, a):
        """P0 up to the call of character_keys.save (which never raises). Every exit is an outcome dict."""
        from .. import character_profile as CP
        try:
            c = self.ctx.controller
            if c is None:
                return CK.refused("no_map", "open a map first")
            if not CP.enabled(c.store):
                return CK.refused("no_profile", "This data folder has no character profile")
            if _running(c):
                return CK.refused("running", "stop farming first")
            lay, cat = CK.layout(), CK.catalog()
            req = CK.check_args(a, lay, cat)
            first = self.today(c)[3]
        except CK.Refusal as e:
            return e.reply()
        except Exception as e:
            log.exception("keys.save: the check failed")
            return CK.refused("internal", f"internal error {type(e).__name__}; nothing was written")
        return CK.save(Path(c.store.root), req, lay, cat, check=lambda r: self.check(c, r), first_from=first)

    # ------------------------------------------------------------------ commands
    def keys_catalog(self, a):
        _no_args(a)
        lay, cat, art = CK.layout(), CK.catalog(), CK.icon_art()
        items = [dict(x.to_json(), art=art.get(x.art) if x.art else None) for x in cat.items]
        self.ctx.push(CATALOG_CHANNEL, {
            "layout": {"version": lay.version, "codes": list(lay.codes)},
            "catalog": {"version": cat.version, "items": items},
            "codes": dict(CK.BACKEND_CODE), "reserved": list(RESERVED_KEYS),
            "attack_label": {"functions": sorted(CK.ATTACK_LABEL_FUNCTIONS), "kinds": sorted(CK.ATTACK_LABEL_KINDS),
                             "skill_advisory": CK.ATTACK_SKILL_ADVISORY},
            "provisional": bool(cat.provisional)})
        return f"catalog sent ({lay.version}, {cat.version}, {sum(1 for x in items if x['art'])} icons)"

    def keys_state(self, a):
        _no_args(a)
        self.ctx.push(STATE_CHANNEL, self.state())
        return "state sent"

    def keys_save(self, a):
        out = self._save(a)
        if out.get("outcome") == "verified":
            log.info("keys.save: verified, rev %s", out.get("rev"))
            self._push_state()
            return json.dumps(out)
        log.warning("keys.save: %s (%s)", out.get("outcome"), out.get("reason"))
        raise Rejected(json.dumps(out))

    # ------------------------------------------------------------------ C-7 import: state
    def map_closed(self):
        """The shell's hook when the open map closes (Change map) or the shell closes: the held picture goes ("cleared",
        reason "map")."""
        self._clear("map")

    def farm_start_blocked(self):
        """The shell's Start check (host.farm_block_reason): a running key scan holds the Start for at most SCAN_MAX_S +
        SCAN_GRACE_S (then the poll gives it up)."""
        return SCANNING if self.job is not None else None

    @staticmethod
    def _scan_data():
        """(ScanData, None) or (None, reason) for the client the bot identified (msbot.client)."""
        try:
            from .. import key_scan as KS                      # numpy / OpenCV: only once the page asks
            return KS.load(game_client.client())
        except Exception as e:                                  # load never raises; this is belt and braces
            log.warning("keys scan: the reference data check failed (%s)", type(e).__name__)
            return None, type(e).__name__

    def _push_import(self, kind, **fields):
        self.import_seq += 1
        self.ctx.push(IMPORT_CHANNEL, dict({"kind": kind, "seq": self.import_seq}, **fields))

    def _hold(self, img, source, label):
        """img becomes THE held picture (replacing any other) and its display copy is pushed; its 10-minute clear is
        scheduled. Raises when the copy cannot be made or pushed: then no picture is held."""
        h, w = img.shape[:2]
        uri = display_copy(img)
        self._cancel_scan()
        suggest = self._scan_data()[0] is not None
        notice = NOTICE_CLASSIC if game_client.client() == game_client.CLASSIC else NOTICE
        self.held += 1
        self.picture, gen = img, self.held
        try:
            self._push_import("picture", source=source, label=label, width=w, height=h, image=uri,
                              notice=None if suggest else notice, suggestions=suggest)
        except Exception:
            self.picture = None
            self.held += 1
            raise
        self.picture_seq = self.import_seq
        self.ctx.later(HOLD_MS, lambda: self._expire(gen))      # holds the generation only, never the picture

    def _clear(self, reason, always=False):
        """Drop the held picture; push "cleared" when one was held (always: keys.import_drop)."""
        self._cancel_scan()
        had = self.picture is not None
        self.picture = None
        self.held += 1
        if had:
            log.info("keys import: picture cleared (%s)", reason)
        if had or always:
            try:
                self._push_import("cleared", reason=reason)
            except Exception as e:
                log.warning("keys import: the clear could not be sent to the page (%s)", type(e).__name__)

    def _expire(self, gen):
        if gen == self.held and self.picture is not None:     # an older picture's timer does nothing
            self._clear("timeout")

    # ------------------------------------------------------------------ C-7 import: commands
    def keys_capture(self, a):
        """The latest frame the bot holds, COPIED, if at most MAX_AGE_S old and no run is active."""
        _no_args(a)
        import numpy as np
        c = self.controller()
        if _running(c):
            log.warning("keys import: game, refused (%s)", RUNNING)
            raise Rejected(RUNNING)
        w = getattr(c, "worker", None)
        try:
            r = w.latest() if w is not None else None
        except Exception as e:
            log.warning("keys import: the bot's picture could not be read (%s)", type(e).__name__)
            r = None
        img, t = getattr(r, "image", None), getattr(getattr(r, "obs", None), "t", None)
        age = self.clock() - t if isinstance(t, (int, float)) and not isinstance(t, bool) else None
        if not (isinstance(img, np.ndarray) and img.ndim == 3 and img.shape[2] == 3 and img.dtype == np.uint8
                and img.size and age is not None and age <= MAX_AGE_S):
            log.warning("keys import: game, refused (%s)", NO_PICTURE)
            raise Rejected(NO_PICTURE)
        pic = img.copy()                                      # a COPY: the bot's own frame is never held or changed
        stamp = time.strftime("%H:%M:%S", time.localtime(time.time() - max(0.0, age)))
        failed = None
        try:
            self._hold(pic, "game", f"Game window, {stamp}")
        except Exception as e:
            failed = type(e).__name__
        if failed is not None:
            log.warning("keys import: game, %d bytes, %d x %d, refused (%s; %s)", pic.nbytes, pic.shape[1],
                        pic.shape[0], UNREADABLE, failed)
            raise Rejected(UNREADABLE)
        log.info("keys import: game, %d bytes, %d x %d, held", pic.nbytes, pic.shape[1], pic.shape[0])
        return "picture taken"

    def keys_scan(self, a):
        """Start automatic suggestions for the held picture (module docstring); ok: true once started."""
        _no_args(a)
        c = self.controller()
        if _running(c):
            log.warning("keys scan: refused (%s)", RUNNING)
            raise Rejected(RUNNING)
        if self.picture is None:
            raise Rejected(NO_HELD)
        data, why = self._scan_data()
        if data is None:
            log.info("keys scan: refused (no reference data: %s)", why)
            raise Rejected(NO_SUGGESTIONS)
        self._cancel_scan()
        job = _ScanJob(self.held, self.picture_seq, self.clock() + SCAN_MAX_S)
        picture, clock = self.picture, self.clock
        self.job = job
        try:
            self.ctx.later(SCAN_POLL_MS, lambda: self._poll(job))      # first: a started job always has its poll
            self.start_thread(lambda: job.run(picture, data, clock))
        except Exception as e:
            self.job = None                                            # a queued poll then finds another job: no-op
            job.stop.set()
            log.warning("keys scan: could not start (%s)", type(e).__name__)
            raise Rejected("the scan could not start") from None
        log.info("keys scan: started (%s data %s)", data.client, data.version)
        return "scan started"

    def _poll(self, job):
        """Qt thread: the job's result, once, for the picture it read; never for a superseded or dropped one."""
        if job is not self.job:
            return
        c = self.ctx.controller
        if not job.done.is_set() and c is not None and _running(c):     # a run began: stop the scan at once
            job.stop.set()
            self.job = None
            log.info("keys scan: stopped (a run is active)")
            self._push_scan(job, "cancelled")
            return
        if not job.done.is_set():
            if self.clock() <= job.deadline + SCAN_GRACE_S:
                self.ctx.later(SCAN_POLL_MS, lambda: self._poll(job))
                return
            job.stop.set()
            self.job = None
            log.warning("keys scan: given up (no result %.0f s after it started)", SCAN_MAX_S + SCAN_GRACE_S)
            self._push_scan(job, "failed")
            return
        self.job = None
        if job.gen != self.held or self.picture is None:
            return
        if c is not None and _running(c):
            self._push_scan(job, "cancelled")
        elif job.error is not None:
            log.warning("keys scan: no result (%s)", job.error)
            self._push_scan(job, "failed")
        elif job.result.status == "done":
            n = job.result.counts()
            log.info("keys scan: done, %d found, %d to check, %d empty, %d ms", n["found"], n["check"], n["empty"],
                     job.result.ms)
            self._push_scan(job, "done", cells=[dict(x) for x in job.result.cells], ms=job.result.ms)
        else:
            log.info("keys scan: %s (anchor %.2f), %d ms", job.result.status, job.result.anchor_score, job.result.ms)
            self._push_scan(job, job.result.status, ms=job.result.ms)

    def _push_scan(self, job, status, cells=None, ms=None):
        try:
            self._push_import("scan", picture=job.picture_seq, status=status, cells=cells,
                              notice=None if status == "done" else SCAN_NOTICES[status], ms=ms)
        except Exception as e:
            log.warning("keys scan: the result could not be sent to the page (%s)", type(e).__name__)

    def _cancel_scan(self):
        """Stop the running scan (if any) and tell the page: a newer picture, a drop, the map closing, a new scan."""
        job, self.job = self.job, None
        if job is not None:
            job.stop.set()
            log.info("keys scan: cancelled")
            self._push_scan(job, "cancelled")

    def keys_import_drop(self, a):
        """Drop the held picture (Cancel, Apply, leaving the page); always pushes "cleared"."""
        _no_args(a)
        self._clear("dropped", always=True)
        return "picture dropped"


class _ScanJob:
    """One keys.scan run: its thread writes result / error and sets done; the Qt thread reads them after done."""

    def __init__(self, gen, picture_seq, deadline):
        self.gen, self.picture_seq, self.deadline = gen, picture_seq, deadline
        self.stop, self.done = threading.Event(), threading.Event()
        self.result = self.error = None

    def run(self, picture, data, clock):
        from .. import key_scan as KS
        try:
            self.result = KS.scan(picture, data, cancel=lambda: self.stop.is_set() or clock() > self.deadline)
        except KS.Cancelled:
            self.error = "stopped" if self.stop.is_set() else "time limit"
        except Exception as e:
            self.error = type(e).__name__
        finally:
            self.done.set()


def handlers(ctx):
    """The keys.* commands for CommandBridge.extend (one KeysCommands per shell; the handlers are its bound methods)."""
    k = KeysCommands(ctx)
    return {f"keys.{n}": getattr(k, f"keys_{n}") for n in COMMANDS}
