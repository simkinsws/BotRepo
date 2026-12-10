"""Shot 6 of the Keyboard Mapping scan evaluation (owner decision O-1 (b), 2026-12-10): ONE read-only development save
of the bot's own game-window picture. INTERNAL OFFLINE DEVELOPMENT AND TESTING ONLY.

    python -m tools.km_save_frame --out <file.png>

What it saves: the game window's client area exactly as the application captures it - per-monitor DPI awareness
first (msbot.modern_app), the application's window title (window_title in the data folder's config.json, the hidden
controller's rule) and msbot.capture.WindowSource.grab, the frame the vision worker hands to keys.capture - as ONE
lossless PNG. It prints the frame size.

What it never does: press or release a key, start the bot, a session, a worker or anything else, or write a setting
(the title is read without ConfigStore: its constructor creates folders and load_app quarantines a broken file). An
existing --out file is never overwritten (exclusive create).

Refused at once when frozen or in the release configuration (msbot.release.may_write_screen_images): customer builds
never write screen images. The application never imports this module, and tools/ is not in the release bundle
(release_build/bundle_manifest.py: EXCLUDED_NAMES and EXCLUDED_MODULES). The owner runs it by hand, with the console
clear of the game's client area; agents never run it against the game."""
import argparse
import json
import sys
from pathlib import Path

DEFAULT_TITLE = "MapleStory"                 # msbot.config.ConfigStore.load_app's default
REFUSED_RELEASE = ("refused: customer / release builds never write screen images "
                   "(msbot.release.may_write_screen_images)")


def allowed(env=None, frozen=None):
    """True only in a development checkout: never frozen, never the release configuration."""
    from msbot import release
    return not release.is_frozen(frozen) and release.may_write_screen_images(env, frozen)


def window_title(folder):
    """The application's game-window title, READ ONLY: config.json's window_title as the hidden controller takes it
    (MainWindow: settings.get('window_title', 'MapleStory'), stripped; empty = 'MapleStory')."""
    try:
        v = json.loads((Path(folder) / "config.json").read_text(encoding="utf-8")).get("window_title", DEFAULT_TITLE)
    except (OSError, ValueError, AttributeError):
        v = DEFAULT_TITLE
    return (v.strip() if isinstance(v, str) else "") or DEFAULT_TITLE


def _app_source():
    """The application's capture source (msbot.modern_app: DPI awareness, then WindowSource with the app's title)."""
    from msbot import maplib
    from msbot.capture import WindowSource, enable_dpi_awareness
    enable_dpi_awareness()
    return WindowSource(window_title(maplib.user_data_dir()))


def save_frame(out, source=None, env=None, frozen=None):
    """-> (exit code, message). 0 = saved; 1 = no usable picture (nothing written); 2 = refused (nothing written)."""
    if not allowed(env, frozen):
        return 2, REFUSED_RELEASE
    out = Path(out)
    if out.suffix.lower() != ".png":
        return 2, f"refused: {out} is not a .png file (the save is lossless PNG)"
    if out.exists():
        return 2, f"refused: {out} exists (never overwritten)"
    if not out.parent.is_dir():
        return 2, f"refused: the folder {out.parent} does not exist"
    import cv2
    import numpy as np
    src = source if source is not None else _app_source()
    try:
        f = src.grab()
    finally:
        src.close()
    if not f.ok:
        return 1, f"no picture ({getattr(f.status, 'name', f.status)}: {f.detail}); nothing saved"
    img = f.image
    if not (isinstance(img, np.ndarray) and img.ndim == 3 and img.shape[2] == 3 and img.dtype == np.uint8):
        return 1, "no picture (not a 3-channel 8-bit frame); nothing saved"
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return 1, "PNG encoding failed; nothing saved"
    try:
        with open(out, "xb") as fh:                                   # exclusive: never overwrites
            try:
                fh.write(buf.tobytes())
            except OSError:
                fh.close(); out.unlink(missing_ok=True)
                raise
    except FileExistsError:
        return 2, f"refused: {out} exists (never overwritten)"
    except OSError as e:
        return 1, f"could not write {out} ({type(e).__name__}); nothing saved"
    h, w = img.shape[:2]
    msg = f"saved {out}: {w} x {h} client area of {f.source or 'the game window'}"
    if f.foreground is False:
        msg += f"\nwarning: {f.detail}"
    return 0, msg


def main(argv=None, source=None):
    ap = argparse.ArgumentParser(prog="python -m tools.km_save_frame", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="the .png file to create (an existing file is never overwritten)")
    a = ap.parse_args(argv)
    code, msg = save_frame(a.out, source=source)
    print(msg)
    return code


if __name__ == "__main__":
    sys.exit(main())
