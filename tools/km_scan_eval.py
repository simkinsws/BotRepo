"""INTERNAL offline D-4 harness for Keyboard Mapping Import Level 2 (C-9; spec revision 3.3, 9.3; owner decision D-4,
2026-12-09: an INITIAL OFFLINE FEASIBILITY GATE only, never proof of general recognition). Development checkout only:
never part of the customer UI or the release bundle (release_build excludes `tools`). It reads the owner's labelled
pictures, runs msbot.key_scan on each and scores G1-G4. It writes ONE JSON report (no picture, no crop, no path of a
picture inside it) and prints a summary. No game, no window, no input, no capture.

    .venv-ui\\Scripts\\python.exe -m tools.km_scan_eval <manifest.json> [--client cosmic] [--data <scan folder>]
        [--out <report.json>] [--any-size]

Manifest (the owner's, kept beside the pictures, outside the repository):
    {"schema": "km-eval.1", "shots": [{"id": "shot1", "set": "T", "file": "shot1.png", "notes": "shot1.txt"}, ...]}
  set: T (template source: the anchor / empty reference were cut from it; reported, NEVER gated), E (evaluation),
  N (negative: no key settings window; no notes). Paths are relative to the manifest.
  Pictures are CLIENT-AREA pictures, as keys.capture holds them (owner O-1 (b): shot 6 is one read-only development
  save of the bot's own game-window picture): the client size (Cosmic 800 x 600) is required; --any-size scores other
  sizes but marks the report NOT REPRESENTATIVE. This tool has NO save path; how shot 6 is saved is outside it.
Notes: one line per key, "<key>: <item name>" | "<key>: empty" | "<key>: ?" (an icon the owner cannot name); '#'
  starts a comment. <key> = a layout code (KeyQ, Digit1, ControlLeft, F12, ...) or an alias in KEY_ALIASES; anything
  else is an error (never guessed). Keys the notes do not name are not scored; a key the notes name but the scan data
  has no cell for is scored as not reported (not covered / not Empty).
An E or N picture identical (SHA-256) to a T picture of the manifest or to a T picture the data was cut from (scan.json
  `sources`) stops the run: the template source is never evaluated as if unseen.

PRE-REGISTERED rules (fixed before any owner picture is seen; RULES_VERSION):
- an item name matches the catalog's non-retired items of the client by exact name after case folding and collapsing
  white space; several items with that name = a set (a Found of any member is right); none = UNCATALOGUED;
- C = cells whose truth is a catalogued item; FC = Found with an item of the truth set; FW = any other Found (a wrong
  item, or a Found on an empty, uncatalogued or "?" cell); every Check and Empty on C is not covered;
- G1: FW = 0 over all E; G2: FC / C >= 0.80 pooled over E and >= 0.60 on every E picture with C > 0;
  G3: >= 95 % of the empty cells of E reported Empty (Check counts as not Empty);
  G4: the window located on every E picture (>= 4) and on none of the N pictures (>= 2);
  all-unknown is never success (G2); fewer than 4 E or 2 N pictures = INSUFFICIENT, never PASS.
- also reported (not gated): the Check rate, coverage per item kind, uncatalogued / "?" cells not reported Check, scan
  time per picture, the picture format (JPEG is lossy: the customer path holds a lossless frame).
"""
import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

RULES_VERSION = "km-eval-rules.1"
SCHEMA = "km-eval.1"
G2_POOLED, G2_EACH, G3_EMPTY, MIN_E, MIN_N = 0.80, 0.60, 0.95, 4, 2
CLIENT_SIZES = {"cosmic": (800, 600), "classic": (1366, 768)}
KEY_ALIASES = {**{c: f"Key{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}, **{d: f"Digit{d}" for d in "0123456789"},
               "CTRL": "ControlLeft", "SHIFT": "ShiftLeft", "ALT": "AltLeft", "SPACE": "Space", "INS": "Insert",
               "INSERT": "Insert", "DEL": "Delete", "DELETE": "Delete", "HOME": "Home", "END": "End", "PGUP": "PageUp",
               "PAGEUP": "PageUp", "PGDN": "PageDown", "PAGEDOWN": "PageDown", "ESC": "Escape", "TAB": "Tab",
               "ENTER": "Enter", "`": "Backquote", "-": "Minus", "=": "Equal", "[": "BracketLeft", "]": "BracketRight",
               ";": "Semicolon", "'": "Quote", ",": "Comma", ".": "Period", "/": "Slash", "\\": "Backslash",
               **{f"F{i}": f"F{i}" for i in range(1, 13)}}


class EvalError(ValueError):
    """The manifest, a notes file or a picture cannot be used: the run stops (never a partial score)."""


def norm(name):
    return re.sub(r"\s+", " ", str(name)).strip().casefold()


def key_code(text, codes):
    t = text.strip()
    if t in codes:
        return t
    code = KEY_ALIASES.get(t.upper())
    if code is None or code not in codes:
        raise EvalError(f"unknown key name {t!r}: use a layout code")
    return code


def read_notes(path, codes):
    """{code: ("item", name) | ("empty", None) | ("unknown", None)}."""
    out = {}
    try:
        lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    except OSError as e:
        raise EvalError(f"notes {Path(path).name}: cannot be read ({type(e).__name__})") from None
    for n, line in enumerate(lines, 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise EvalError(f"notes {Path(path).name} line {n}: expected '<key>: <item name>'")
        k, v = (x.strip() for x in line.split(":", 1))
        code = key_code(k, codes)
        if code in out:
            raise EvalError(f"notes {Path(path).name} line {n}: {code} twice")
        out[code] = ("empty", None) if v.casefold() == "empty" else ("unknown", None) if v == "?" else ("item", v)
    return out


def names_index(catalog, client):
    idx = {}
    for x in catalog.items:
        if not x.retired and client in x.clients:
            idx.setdefault(norm(x.name), set()).add(x.id)
    return idx


def score(result, notes, idx, kinds):
    """Per-picture counts of one E / T picture."""
    got = {c["code"]: c for c in result.cells} if result.status == "done" else {}
    s = {"C": 0, "FC": 0, "FW": 0, "check": 0, "cells": 0, "empty": 0, "empty_ok": 0, "uncatalogued": 0,
         "unsure_not_check": 0, "not_in_data": 0, "by_kind": {}, "wrong": []}
    for code, (what, name) in sorted(notes.items()):
        cell = got.get(code)
        if result.status == "done" and cell is None:
            s["not_in_data"] += 1                             # named, but no cell for it: counted, never covered
        s["cells"] += 1
        status = cell["status"] if cell else "none"
        s["check"] += status == "check"
        truth = idx.get(norm(name), set()) if what == "item" else set()
        if what == "item" and truth:
            s["C"] += 1
            kind = sorted({kinds[i] for i in truth})[0]
            k = s["by_kind"].setdefault(kind, {"C": 0, "FC": 0})
            k["C"] += 1
            if status == "found" and cell["item"] in truth:
                s["FC"] += 1
                k["FC"] += 1
        if status == "found" and not (what == "item" and cell["item"] in truth):
            s["FW"] += 1
            s["wrong"].append({"code": code, "found": cell["item"], "truth": what if what != "item" else name})
        if what == "empty":
            s["empty"] += 1
            s["empty_ok"] += status == "empty"
        if (what == "item" and not truth) or what == "unknown":
            s["uncatalogued"] += what == "item"
            s["unsure_not_check"] += status != "check"
    return s


def ratio(a, b):
    return None if b == 0 else round(a / b, 4)


def gates(shots):
    e = [x for x in shots if x["set"] == "E"]
    n = [x for x in shots if x["set"] == "N"]
    C = sum(x["score"]["C"] for x in e)
    FC = sum(x["score"]["FC"] for x in e)
    empty = sum(x["score"]["empty"] for x in e)
    out = {
        "G1": {"FW": sum(x["score"]["FW"] for x in e), "pass": all(x["score"]["FW"] == 0 for x in e)},
        "G2": {"pooled": ratio(FC, C), "each": {x["id"]: ratio(x["score"]["FC"], x["score"]["C"]) for x in e},
               "pass": C > 0 and FC / C >= G2_POOLED
               and all(x["score"]["FC"] / x["score"]["C"] >= G2_EACH for x in e if x["score"]["C"] > 0)},
        "G3": {"empty": empty, "reported_empty": sum(x["score"]["empty_ok"] for x in e),
               "rate": ratio(sum(x["score"]["empty_ok"] for x in e), empty),
               "pass": empty > 0 and sum(x["score"]["empty_ok"] for x in e) / empty >= G3_EMPTY},
        "G4": {"E_located": sum(x["status"] == "done" for x in e), "E": len(e),
               "N_located": sum(x["status"] in ("done", "cut_off") for x in n), "N": len(n),
               "pass": all(x["status"] == "done" for x in e) and not any(x["status"] in ("done", "cut_off") for x in n)},
    }
    enough = len(e) >= MIN_E and len(n) >= MIN_N
    out["verdict"] = ("INSUFFICIENT" if not enough else
                      "PASS" if all(out[g]["pass"] for g in ("G1", "G2", "G3", "G4")) else "FAIL")
    return out


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def data_hashes(folder):
    """({file name: SHA-256} of a scan data folder's scan.json and every picture in it that it names (anchor, empty,
    mask), {the SHA-256 of each T picture the data was cut from (scan.json `sources`)})."""
    folder = Path(folder)
    doc = json.loads((folder / "scan.json").read_bytes().decode("utf-8"))
    out = {"scan.json": sha256(folder / "scan.json")}
    for k in ("anchor", "empty", "mask"):
        rec = doc.get(k)
        if isinstance(rec, dict) and isinstance(rec.get("file"), str) and (folder / rec["file"]).is_file():
            out[rec["file"]] = sha256(folder / rec["file"])
    src = doc.get("sources") if isinstance(doc.get("sources"), list) else []
    return out, {r["sha256"] for r in src if isinstance(r, dict) and isinstance(r.get("sha256"), str)}


def evaluate(manifest, data, codes, catalog, tp=None, any_size=False, client=None, clock=time.perf_counter,
             folder=None, inputs=None):
    """The report dict for a manifest file (module docstring). data: msbot.key_scan.ScanData; tp: the item pictures
    (default: key_scan.templates of the data's pack); folder: the data's folder (its files are hashed into the report);
    inputs: {"catalog": file, "pack": file} the catalog and the icon pack's pack.json used (default: the bundled ones),
    hashed into the report (M-4, review; pack.json pins every picture's SHA-256), as is each notes file."""
    from msbot import key_scan as KS
    from msbot.ui import keys_commands as KC
    manifest = Path(manifest)
    try:
        doc = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except Exception as e:
        raise EvalError(f"the manifest is not readable JSON ({type(e).__name__})") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA or not isinstance(doc.get("shots"), list) \
            or not doc["shots"]:
        raise EvalError(f"the manifest is not {SCHEMA} with shots")
    client = client or data.client
    want = CLIENT_SIZES.get(client)
    idx = names_index(catalog, client)
    kinds = {x.id: x.kind for x in catalog.items}
    if tp is None:
        tp = KS.templates(data.pack, data.thresholds["mask_alpha"], data.client)
    files, sources = data_hashes(folder) if folder is not None else ({}, set())
    if inputs is None:
        from msbot import release
        inputs = {"catalog": release.resource_path("msbot/assets/keys/catalog.json"),
                  "pack": release.resource_path("msbot/assets/keys/icons") / data.pack / "pack.json"}
    used = {k: sha256(v) if v is not None and Path(v).is_file() else None for k, v in sorted(inputs.items())}
    t_hashes = {sha256(manifest.parent / s["file"]) for s in doc["shots"]
                if isinstance(s, dict) and s.get("set") == "T" and isinstance(s.get("file"), str)
                and (manifest.parent / s["file"]).is_file()}
    t_hashes |= sources
    ids, shots, representative = set(), [], True
    for i, s in enumerate(doc["shots"]):
        if not isinstance(s, dict) or not isinstance(s.get("id"), str) or s.get("set") not in ("T", "E", "N") \
                or not isinstance(s.get("file"), str):
            raise EvalError(f"shot {i}: id, set (T / E / N) and file are needed")
        if s["id"] in ids:
            raise EvalError(f"shot {s['id']}: twice")
        ids.add(s["id"])
        if (s["set"] == "N") == isinstance(s.get("notes"), str):
            raise EvalError(f"shot {s['id']}: notes are needed for T and E and not allowed for N")
        path = manifest.parent / s["file"]
        if s["set"] != "T" and path.is_file() and sha256(path) in t_hashes:
            raise EvalError(f"shot {s['id']}: the same file as a T picture (the template source is never evaluated)")
        try:
            pic, size = KC.read_file(path)
        except KC.PictureRefused as e:
            raise EvalError(f"shot {s['id']}: {e.log_text()}") from None
        h, w = pic.shape[:2]
        if want is not None and (w, h) != want:
            if not any_size:
                raise EvalError(f"shot {s['id']}: {w} x {h} is not a client-area picture ({want[0]} x {want[1]}); "
                                "use the game window's own picture (keys.capture's) or --any-size")
            representative = False
        notes = read_notes(manifest.parent / s["notes"], codes) if s["set"] != "N" else {}
        t0 = clock()
        r = KS.scan(pic, data, tp)
        ms = int((clock() - t0) * 1000)
        head = path.read_bytes()[:4]
        shots.append({"id": s["id"], "set": s["set"], "status": r.status, "window": r.window,
                      "anchor_score": round(r.anchor_score, 4), "ms": ms, "size": [w, h],
                      "format": "jpeg (lossy)" if head[:2] == b"\xff\xd8" else "png" if head == b"\x89PNG" else "bmp",
                      "sha256": sha256(path), "counts": r.counts() if r.status == "done" else None,
                      "notes_sha256": sha256(manifest.parent / s["notes"]) if s["set"] != "N" else None,
                      "score": score(r, notes, idx, kinds) if s["set"] != "N" else None})
    for x in shots:
        if x["score"] is not None:
            sc = x["score"]
            sc["coverage"] = ratio(sc["FC"], sc["C"])
            sc["check_rate"] = ratio(sc["check"], sc["cells"])
    e = [x for x in shots if x["set"] == "E"]
    by_kind = {}
    for x in e:
        for k, v in x["score"]["by_kind"].items():
            t = by_kind.setdefault(k, {"C": 0, "FC": 0})
            t["C"] += v["C"]
            t["FC"] += v["FC"]
    report = {
        "rules": RULES_VERSION, "client": client, "data": {"client": data.client, "version": data.version,
                                                         "pack": data.pack, "provisional": data.provisional,
                                                         "thresholds": data.thresholds},
        "representative": representative, "shots": shots, "gates": gates(shots),
        "by_kind": {k: dict(v, coverage=ratio(v["FC"], v["C"])) for k, v in sorted(by_kind.items())},
        "not_gated": {"T": [x["id"] for x in shots if x["set"] == "T"]},
        "hashes": {"harness": sha256(__file__), "key_scan": sha256(KS.__file__), "manifest": sha256(manifest),
                   "data": files, "T": {x["id"]: x["sha256"] for x in shots if x["set"] == "T"}, **used,
                   "notes": {x["id"]: x["notes_sha256"] for x in shots if x["notes_sha256"] is not None}},
    }
    if not representative:
        report["gates"]["verdict"] = "NOT REPRESENTATIVE (" + report["gates"]["verdict"] + ")"
    return report


def summary(r):
    g = r["gates"]
    lines = [f"D-4 feasibility gate ({r['rules']}, {r['data']['client']} data {r['data']['version']}): "
             f"{g['verdict']}  [initial offline gate only; thresholds PROVISIONAL]",
             f"  G1 wrong found: {g['G1']['FW']} ({'pass' if g['G1']['pass'] else 'FAIL'})",
             f"  G2 coverage pooled {g['G2']['pooled']} per picture {g['G2']['each']} "
             f"({'pass' if g['G2']['pass'] else 'FAIL'})",
             f"  G3 empty {g['G3']['reported_empty']}/{g['G3']['empty']} ({'pass' if g['G3']['pass'] else 'FAIL'})",
             f"  G4 window E {g['G4']['E_located']}/{g['G4']['E']}, N {g['G4']['N_located']}/{g['G4']['N']} "
             f"({'pass' if g['G4']['pass'] else 'FAIL'})"]
    for x in r["shots"]:
        sc = x["score"] or {}
        lines.append(f"  {x['id']} [{x['set']}] {x['status']} {x['ms']} ms {x['format']} "
                     + (f"C {sc.get('C')} FC {sc.get('FC')} FW {sc.get('FW')} check {sc.get('check')}" if sc else ""))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("manifest")
    ap.add_argument("--client", default="cosmic")
    ap.add_argument("--data", help="a scan data folder (default: msbot/assets/keys/scan/<client>)")
    ap.add_argument("--out", help="write the JSON report here")
    ap.add_argument("--any-size", action="store_true", help="score non-client-area pictures (NOT REPRESENTATIVE)")
    a = ap.parse_args(argv)
    from msbot import character_keys as CK
    from msbot import key_scan as KS
    codes = set(CK.layout().codes) | {KS.RESERVED}
    folder = Path(a.data) if a.data else KS.data_folder(a.client)
    try:
        data = KS.load_from(folder, codes)
        r = evaluate(a.manifest, data, codes, CK.catalog(), any_size=a.any_size, client=a.client, folder=folder)
    except (EvalError, KS.ScanDataError) as e:
        print(f"km_scan_eval: {e}", file=sys.stderr)
        return 2
    if a.out:
        Path(a.out).write_text(json.dumps(r, indent=1), encoding="utf-8")
    print(summary(r))
    return 0 if r["gates"]["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
