"""Bridge commands of the Keyboard Mapping page (C-3, 2026-12-09; spec
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/KEYBOARD_MAPPING_FUNCTIONAL_SPEC.md revision 3.3, sections 5.2-5.4; owner
decisions D-2, D-6 (a), D-7 (c)).

handlers(ctx) -> {"keys.<name>": fn}. Every command needs an open map (the bridge's phase rule) and obeys the open-prompt
rule; then each checks its own arguments. Nothing here presses a key. The import picture sources (C-7, below) are the
only commands that take a picture or open a dialog; keys.scan (C-9, D-4) is NOT part of this package.

- keys.catalog {}: pushes (channel "keys_catalog") the layout table (ansi104.1: the 103 codes in wire order, F12 never
  a cell), the item catalog, both versions, the backend-name -> code table and the D-7 label rule. The layout table is
  PROVISIONAL; the catalog is C-6's (msbot/assets/keys). Each item carries `art`: its original game icon as a PNG data
  URL from the verified icon pack (character_keys.icon_art, read once per process), or null (no pack, a missing file,
  a wrong hash: the page's generic icon). ONE push: 1,197,853 script characters, 1,010,170 of them art (measured
  2026-12-09; below B64_MAX). Python is the single source the page encodes with.
- keys.state {}: pushes (channel "keys_state") the stored set as read from disk (msbot.character_keys.stored_set: rev 0 /
  -1 / n, roles, items with marks, stamps, calibration_changed), for rev 0 the keys in use today with their source
  (first_from), whether this data folder has a character profile, the role statuses, the allowed / fixed / reserved keys,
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

Import picture sources, Level 1 (C-7; owner Option A, D-3 (b); contract
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/KM_IMPORT_C7_CONTRACT.md; spec 9.1, 9.2, 9.4). Args exactly {}; the results travel
on ONE push channel "keys_import" (kind + an increasing seq), never in the logged reply:
- keys.capture {}: a COPY of the latest frame the bot holds (worker.latest()), refused while a run is active, without a
  frame or when it is older than MAX_AGE_S. ok: true once the picture is held and pushed (kind "picture", source "game").
- keys.import_file {}: ok: true = ONE Qt (non-native) Open dialog will open AFTER the reply (ctx.later), owned by the
  React shell window, modal, read-only; refused while a run is active, a prompt is open or this dialog is already asked
  for. The state is checked again when the dialog opens and when it returns. While it is asked for or open,
  farm_start_blocked() refuses a farm start ("close the file dialog first", the shell's existing hook). The outcome is
  pushed: "picture" (source "file"), "cancelled" or "refused" (+ the reason).
- keys.import_drop {}: drops the held picture; ok: true always; pushes "cleared" (reason "dropped"). A file dialog still
  open is abandoned: its result is never read ("cancelled"). The ONE keys command the bridge accepts with no map open
  and while a prompt is open (command_bridge.DROP_ANY_STATE, args exactly {}; lead decision): the page sends it when
  its dialog closes or unmounts and never retries. It reads no controller and can only drop.
ONE picture at a time, in RAM only, in every build (release included; no recorder, never may_write_screen_images()):
never written or copied to disk. The page gets a display copy (fit within SHOW_W x SHOW_H, never upscaled; PNG, or JPEG
90 above B64_MAX characters). It is cleared ("cleared") 10 minutes after it was taken (HOLD_MS), on keys.import_drop,
and when the map closes (Change map) or the shell closes (map_closed(), called by the shell). A log line holds the
source, the size, the dimensions and the outcome only: never a path, a file name, pixels or base64.
A file is read at most MAX_FILE_BYTES + 1 bytes; its magic bytes (PNG / JPEG / BMP), then the width and height from its
header (PNG IHDR; JPEG SOF0-SOF15 except DHT / JPG / DAC, by walking the segments; BMP, abs(height) for top-down), are
checked BEFORE decoding (MIN_W x MIN_H .. MAX_W x MAX_H); then cv2.imdecode from the bytes in RAM, whose size must equal
the header's."""
import base64
import json
import logging
import os
import stat
import time
from dataclasses import replace
from pathlib import Path

from .. import character_keys as CK
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.keys")

ANY_PHASE = False
CATALOG_CHANNEL = "keys_catalog"
STATE_CHANNEL = "keys_state"
IMPORT_CHANNEL = "keys_import"
RESERVED_KEYS = ("F12",)                 # the emergency stop: never assignable; F12 is fixed (S4: farm.input.ESTOP_VK)
COMMANDS = ("catalog", "state", "save", "capture", "import_file", "import_drop")

# ------------------------------------------------------------------ C-7 import (contract KM_IMPORT_C7_CONTRACT.md)
MAX_AGE_S = 1.0                          # keys.capture: the bot's picture may be at most this old
MAX_FILE_BYTES = 20 * 1024 * 1024        # "20 MB": at most this many bytes are read (+ 1 to detect a larger file)
MIN_W, MIN_H, MAX_W, MAX_H = 400, 300, 4096, 4096
SHOW_W, SHOW_H = 1280, 960               # the display copy fits within this, never upscaled
B64_MAX = 3_000_000                      # above this many base64 characters the display copy is a JPEG
JPEG_QUALITY = 90
HOLD_MS = 10 * 60 * 1000                 # the held picture is cleared 10 minutes after it was taken
DIALOG_TITLE = "Choose a screenshot of the game's key settings"
DIALOG_FILTER = "Pictures (*.png *.jpg *.jpeg *.bmp)"
NOTICE = ("Automatic suggestions are not available yet. Choose each key's item yourself while you look at the "
          "picture.")
# the page texts (exact, short, no path, no file name)
RUNNING = "stop farming first"
NO_PICTURE = "the bot has no current game picture"
DIALOG_OPEN = "another file dialog is open"
PROMPT_OPEN = "answer the open question first"
TOO_LARGE = "the file is too large (over 20 MB)"
NOT_PICTURE = "not a PNG, JPEG or BMP picture"
BAD_SIZE = "the picture is too small or too large (400 x 300 to 4096 x 4096)"
UNREADABLE = "the picture could not be read"
DIALOG_BLOCK = "close the file dialog first"         # farm_start_blocked() while the file dialog is asked for / open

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
    """The picture of a file the user chose: the OPEN handle must be a regular file (review M2: a device, a pipe or a
    directory is refused before any read) no larger than MAX_FILE_BYTES by its size; then at most MAX_FILE_BYTES + 1
    bytes are read into RAM (the backstop: a file that grows after the check), then decode_picture. -> (picture, bytes
    read). Raises PictureRefused; an OS error never carries the path out: only its type name is kept, and the refusal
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


def pictures_folder():
    """The file dialog's start folder: the user's Pictures folder (QStandardPaths), else the home folder."""
    from PySide6.QtCore import QDir, QStandardPaths
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation) or QDir.homePath()


_ICONS = []                              # the ONE no-icon provider (review M1): created once, never freed


def icon_provider():
    """The file dialog's icon provider (review M1, spec 9.4 MINOR-8): every icon is empty, so the widget dialog never
    asks Windows for a file's icon (SHGetFileInfo), and no shell icon or overlay handler is loaded. A SUBCLASS: Qt's
    plain QAbstractFileIconProvider still asks the platform theme for each file's own icon [measured, Qt 6.12.1]. Created
    on first use (PySide6 is imported only then) and kept for the process: the dialog does not own it."""
    if not _ICONS:
        from PySide6.QtGui import QAbstractFileIconProvider, QIcon

        class NoFileIcons(QAbstractFileIconProvider):
            def icon(self, _what):
                return QIcon()

        _ICONS.append(NoFileIcons())
    return _ICONS[0]


def make_dialog(parent, start):
    """THE file dialog (D-3 (b)): Qt's own widget dialog (DontUseNativeDialog, set first, as Qt requires) with no file
    icons (icon_provider) and symbolic links / shortcuts not resolved, read-only (no new folder, rename or delete), modal,
    owned by `parent` (the React shell window), one existing picture file, the start folder `start`, no history."""
    from PySide6.QtWidgets import QFileDialog
    d = QFileDialog(parent)
    d.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    d.setIconProvider(icon_provider())
    d.setOption(QFileDialog.Option.DontResolveSymlinks, True)
    d.setOption(QFileDialog.Option.ReadOnly, True)
    d.setWindowTitle(DIALOG_TITLE)
    d.setNameFilter(DIALOG_FILTER)
    d.setFileMode(QFileDialog.FileMode.ExistingFile)
    d.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
    d.setModal(True)
    d.setDirectory(start)
    d.setHistory([])
    return d


def forget_dialog(d, start, sidebar):
    """Before the dialog goes: Qt's widget dialog writes its own settings (the folders visited, the last folder, the
    sidebar) to the user's QtProject settings when it is destroyed - no Qt option turns that off. Leave nothing the
    user chose there: the start folder, the sidebar it opened with, no history. Then delete it."""
    d.setDirectory(start)
    d.setSidebarUrls(sidebar)
    d.setHistory([])
    d.deleteLater()


def run_dialog(parent):
    """Open the dialog (modal: a nested event loop) and return the ONE chosen file's path, or None (closed without a
    file). The path stays in RAM: never logged, never sent to the page."""
    from PySide6.QtWidgets import QFileDialog
    start = pictures_folder()
    d = make_dialog(parent, start)
    sidebar = d.sidebarUrls()
    try:
        ok = d.exec() == QFileDialog.DialogCode.Accepted
        files = list(d.selectedFiles()) if ok else []
    finally:
        forget_dialog(d, start, sidebar)
    return files[0] if len(files) == 1 else None


class _Dialog:
    """The one file dialog asked for: the controller it was asked for, and whether the page dropped it since."""

    def __init__(self, controller):
        self.controller, self.abandoned, self.open = controller, False, False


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
        # keys_import seq, the one file dialog asked for (None: none), the dialog runner (tests: a fake) and the clock
        # the frames' obs.t use
        self.picture, self.held, self.import_seq, self.dialog = None, 0, 0, None
        self.run_dialog, self.clock = run_dialog, clock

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
                        return cfg.key_attack, cfg.hp_potion_key, float(cfg.hp_potion_pct), f"map settings {m}"
            except Exception as e:
                log.warning("keys: the saved settings of map %s are unreadable (%s)", m, type(e).__name__)
        d = CK.DEFAULTS
        return d["attack_key"], d["hp_potion_key"], d["hp_potion_pct"], "defaults"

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
            out.append({"map": fp.parent.name, "kind": "map" if fp.parent.parent.name == "map_settings" else "setup",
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
        FarmPanel.sp_game_input() refuses WITHOUT the game window (V0-V2, S1's environment). A refusal by the window
        checks (minimized, the client size, ...) or "no window yet" changes nothing here, exactly as in readiness.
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
    def statuses(cls, c):
        """When each role is used, from the session settings, the app approvals (spec 3) and whether this version can
        send game input at all (review INV-55 m-2: never claim an execution capability the build lacks)."""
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
        return {"attack": attack, "hp_potion": hp,
                "mp_potion": {"status": "not_authorized", "when": "MP potions are not authorized"}}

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
            s.update(attack_key=a, hp_potion_key=h, hp_potion_pct=p, first_from=label)
        x = ExecConfig()
        current = (s["attack_key"], s["hp_potion_key"], s["hp_potion_pct"])
        maps = self.per_map(c)
        self.seq += 1
        s.update(seq=self.seq, profile=CP.enabled(c.store), error=CK.UNREADABLE_TEXT if s["rev"] == -1 else None,
                 roles=self.statuses(c),
                 allowed={"attack": [k for k in CK.ATTACK_KEYS if k not in executor_keys(x)],
                          "hp_potion": list(POTION_KEY_NAMES)},
                 fixed={"left": x.key_left, "right": x.key_right, "up": x.key_up, "down": x.key_down,
                        "jump": x.key_jump},
                 reserved=list(RESERVED_KEYS), pressable=list(SCAN), codes=dict(CK.BACKEND_CODE),
                 defaults=dict(CK.DEFAULTS), min_hp_pct=float(c.farm.window_cfg().min_hp_pct), max_hp_pct=CK.MAX_PCT,
                 running=_running(c), maps=maps,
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
    def farm_start_blocked(self):
        """The shell's farm-start hook (host.farm_block_reason): refused from keys.import_file's reply until its dialog
        has returned (fails closed: the shell refuses when this raises)."""
        return DIALOG_BLOCK if self.dialog is not None else None

    def map_closed(self):
        """The shell's hook when the open map closes (Change map) or the shell closes: the held picture goes ("cleared",
        reason "map"); a file dialog still open is abandoned (its file is never read)."""
        if self.dialog is not None:
            self.dialog.abandoned = True
        self._clear("map")

    def _prompt_open(self):
        try:
            return getattr(self.ctx.prompts.active(), "pending", None) is not None
        except Exception as e:
            log.error("keys import: the open question could not be checked (%s)", type(e).__name__)
            return True                                       # fail closed

    def _state_refusal(self, c):
        """When the file dialog opens and returns: a run is active, or a prompt is open -> the page text; else None."""
        if _running(c):
            return RUNNING
        if self._prompt_open():
            return PROMPT_OPEN
        return None

    def _push_import(self, kind, **fields):
        self.import_seq += 1
        self.ctx.push(IMPORT_CHANNEL, dict({"kind": kind, "seq": self.import_seq}, **fields))

    def _hold(self, img, source, label):
        """img becomes THE held picture (replacing any other) and its display copy is pushed; its 10-minute clear is
        scheduled. Raises when the copy cannot be made or pushed: then no picture is held."""
        h, w = img.shape[:2]
        uri = display_copy(img)
        self.held += 1
        self.picture, gen = img, self.held
        try:
            self._push_import("picture", source=source, label=label, width=w, height=h, image=uri, notice=NOTICE)
        except Exception:
            self.picture = None
            self.held += 1
            raise
        self.ctx.later(HOLD_MS, lambda: self._expire(gen))      # holds the generation only, never the picture

    def _clear(self, reason, always=False):
        """Drop the held picture; push "cleared" when one was held (always: keys.import_drop)."""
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

    def keys_import_file(self, a):
        """ok = the ONE file dialog will open after this reply (ctx.later); the outcome is pushed."""
        _no_args(a)
        c = self.controller()
        why = RUNNING if _running(c) else DIALOG_OPEN if self.dialog is not None else \
            PROMPT_OPEN if self._prompt_open() else None
        if why:
            log.warning("keys import: file, refused (%s)", why)
            raise Rejected(why)
        self.dialog = _Dialog(c)                              # from here on a farm start is refused
        try:
            self.ctx.later(self._file_flow)
        except Exception:
            self.dialog = None
            raise
        log.info("keys import: file, dialog asked for")
        return "the file dialog will open"

    def keys_import_drop(self, a):
        """Drop the held picture (Cancel, Apply, leaving the page); always pushes "cleared". A file dialog still open is
        abandoned: its file is never read."""
        _no_args(a)
        if self.dialog is not None:
            self.dialog.abandoned = True
        self._clear("dropped", always=True)
        return "picture dropped"

    def _file_flow(self):
        """keys.import_file after its reply: the dialog, the checks, the file. Never raises (no exception text, which
        may hold a path, reaches a log). The dialog is released - the farm start no longer refused - before the
        outcome is pushed."""
        d = self.dialog
        try:
            kind, value = self._file_steps(d)
        except Exception as e:
            log.error("keys import: file, failed (%s)", type(e).__name__)
            kind, value = "refused", UNREADABLE
        finally:
            self.dialog = None
        if kind == "picture":
            img, n = value
            h, w = img.shape[:2]
            failed = None
            try:
                self._hold(img, "file", f"Screenshot file, {w} x {h}")
            except Exception as e:
                failed = type(e).__name__
            if failed is None:
                log.info("keys import: file, %d bytes, %d x %d, held", n, w, h)
                return
            log.warning("keys import: file, %d bytes, %d x %d, refused (%s; %s)", n, w, h, UNREADABLE, failed)
            kind, value = "refused", UNREADABLE
        try:
            if kind == "cancelled":
                self._push_import("cancelled")
            else:
                self._push_import("refused", source="file", error=value)
        except Exception as e:
            log.warning("keys import: the outcome could not be sent to the page (%s)", type(e).__name__)

    def _file_steps(self, d):
        """-> ("picture", (img, bytes read)) | ("cancelled", None) | ("refused", page text). The state is checked when
        the dialog opens and when it returns; an abandoned dialog (keys.import_drop, the map closed) is never read."""
        if d is None or d.abandoned or self.ctx.controller is not d.controller:
            log.info("keys import: file, dialog abandoned before it opened")
            return "cancelled", None
        why = self._state_refusal(d.controller)
        if why:
            log.warning("keys import: file, refused when the dialog opens (%s)", why)
            return "refused", why
        d.open = True
        try:
            path = self.run_dialog(self.ctx.window)
        finally:
            d.open = False
        if path is None or d.abandoned or self.ctx.controller is not d.controller:
            log.info("keys import: file, %s", "no file chosen" if path is None else "dialog abandoned")
            return "cancelled", None
        why = self._state_refusal(d.controller)
        if why:
            log.warning("keys import: file, refused when the dialog returns (%s)", why)
            return "refused", why
        try:
            return "picture", read_file(path)
        except PictureRefused as e:
            log.warning("keys import: file, refused (%s)", e.log_text())
            return "refused", str(e)


def handlers(ctx):
    """The keys.* commands for CommandBridge.extend (one KeysCommands per shell; the handlers are its bound methods)."""
    k = KeysCommands(ctx)
    return {f"keys.{n}": getattr(k, f"keys_{n}") for n in COMMANDS}
