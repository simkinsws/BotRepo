"""Keyboard Mapping C-6 (2026-12-09): build the PRODUCT item catalog and icon pack from the km_catalog outputs.

    python -m tools.km_catalog_export --client cosmic --catalog <km>/catalog/catalog.json --pack <km>/icon_pack
        [--previous msbot/assets/keys/catalog.json] [--out-catalog msbot/assets/keys/catalog.json]
        [--out-icons msbot/assets/keys/icons] [--report <report.json>]

Standard library only. Reads ONLY the files named on the command line (never the game client) and writes only the
product catalog, ONE pack folder <out-icons>/<client>/ and the report. Deterministic: the same inputs give the same
bytes, and a second run over its own output changes nothing (the previous catalog is read before it is replaced).

Rules (owner decisions 2026-12-09; lead brief C-6):
- Offered: every source entry that is `selectable` AND has a name. Entries without a name stay out (listed in the
  report); the 29 owner-named game functions are included as reference labels (suggests null, no role).
- Product item fields: n, id, name, kind (the source's product_kind), icon (a generic fallback glyph by kind, never an
  item-specific one), suggests, clients ([--client]), retired; plus source (the km catalog key), art ("<client>/<key>",
  a file of the pack), job (the in-game skill book title, skills and buffs only) and confirmed (false only for an
  uncertain classification).
- Wire indexes are append-only and never reused: every previous item keeps its n and id. A previous item with a
  `source` follows that source; a previous item without one (the provisional entries) is mapped to the ONE offered
  entry with exactly its name and kind, else kept as `retired` (its name, kind and glyph unchanged). The generic entries
  (other_skill / other_buff / other_potion) stay offered as they are. New entries get n = the previous maximum + 1, ...
  in (source, number) order, and the id "<source>_<number>" ("skill_4001334").
- Items of another client in the previous catalog are carried over untouched; a new id that collides is an error.
- The catalog version items.N is bumped only when the item list changes; the pack version icons.N only when its icon
  table changes. Both record the client and the data they were built from.
- The pack folder holds pack.json and ONLY the PNGs the offered items and their aliases name, copied byte for byte
  (SHA-256 and PNG size checked against the source pack); other files in that one folder are removed.
- Consolidation (owner, 2026-12-10, catalog cleanup): offered items of this client with the SAME customer-facing
  label - name (letter case and extra spaces ignored), kind, suggestion and classification certainty all equal - AND
  evidence that they are the same thing are ONE entry. The evidence (same_item), for every pair of a group: an
  identical picture (the source pack's SHA-256: several jobs' "Haste", every 4th job's "Maple Warrior", two item ids
  named "White Potion"), or a Cygnus skill and the same-named skill of the Explorer class it mirrors (the game's job
  numbers: Night Walker 14xx / thief 4xx "Lucky Seven"). The lowest n stays offered (the canonical entry); every other
  one is kept with its n, id, source, art and job, marked retired, with `alias_of` naming the canonical id. Saved keys
  and Import resolve an alias to its canonical entry. A provisional retired item with exactly one live entry of its
  name, kind and suggestion becomes its alias too. Never merged: different names (even with identical icons), another
  kind or suggestion ("Russellon's Potion" potion / other), a certain with an uncertain classification, another
  client's items, and same-named items without that evidence (the Sniper's and the Arch Mage's "Blizzard", the two
  "Element Composition", Wind Archer / Dawn Warrior "Final Attack", the pirate's "Double Shot", two "Fried Chicken"):
  they stay separate entries, told apart by job.
- Known limitation (catalog cleanup review MINOR-1): if a later source catalog drops a canonical entry, it is retired
  without an alias, so keys saved with it show "no longer available" even when a same-named entry remains. That is the
  safe result: a retired item has no picture, and aliasing it by name alone could pick a different item (Blizzard).
  Re-check saved-key continuity whenever the source catalog changes.
"""
import argparse
import hashlib
import json
import re
import shutil
import struct
import sys
from pathlib import Path

GENERIC_IDS = ("other_skill", "other_buff", "other_potion")
KINDS = ("function", "skill", "buff", "potion", "other")
GLYPH = {"function": "hand", "skill": "zap", "buff": "sparkles", "other": "flask"}       # generic by kind
POTION_GLYPH = {"hp_potion": "potion-red", "mp_potion": "potion-blue"}                  # else potion-purple
KEY_RULE = re.compile(r"[a-z][a-z_]{0,15}/[0-9]{1,9}")
CLIENT_RULE = re.compile(r"[a-z][a-z0-9_]{0,23}")
ID_RULE = re.compile(r"[a-z][a-z0-9_]{0,23}")
MAX_N = 9999
MAX_ICON_BYTES = 64 * 1024
PNG_SIG = b"\x89PNG\r\n\x1a\n"
CATALOG_HEAD = ("Keyboard Mapping item catalog (C-6): labels the user gives a key, by name, with the game's original "
                "icon. Generated by tools/km_catalog_export.py; never edited by hand.")
PACK_NOTE = ("original game icons, byte-identical to the source pack; keys = the catalog's `art` without the client "
             "prefix; replace a file and its sha256 / size to swap an icon. Distribution: release_build/decisions.py "
             "GAME_ASSET_DISTRIBUTION_DECISION.")


class ExportError(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def png_size(data):
    """(width, height) from a PNG's IHDR, or None."""
    if len(data) < 24 or not data.startswith(PNG_SIG) or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def load_json(path):
    try:
        return json.loads(Path(path).read_bytes().decode("utf-8"))
    except (OSError, ValueError) as e:
        raise ExportError(f"{path}: {e}") from None


def _version(prev, what):
    m = re.fullmatch(what + r"\.([0-9]+)", str(prev or ""))
    return int(m.group(1)) if m else 0


def offered_entries(src):
    """{key: entry} of the selectable, named source entries, and the excluded [(key, reason)]."""
    keep, out = {}, []
    for e in src["entries"]:
        key = e.get("key")
        if not isinstance(key, str) or not KEY_RULE.fullmatch(key):
            raise ExportError(f"source entry key {key!r} is not <source>/<number>")
        name = e.get("name")
        if not e.get("selectable"):
            out.append((key, "not selectable: " + str(e.get("excluded_reason") or "no reason given")))
        elif not isinstance(name, str) or not name.strip():
            out.append((key, "no name"))
        elif e.get("product_kind") not in KINDS:
            raise ExportError(f"{key}: unknown product kind {e.get('product_kind')!r}")
        else:
            keep[key] = e
    return keep, out


def new_item(n, e, client):
    key, kind = e["key"], e["product_kind"]
    x = {"n": n, "id": key.replace("/", "_"), "name": e["name"], "kind": kind,
         "icon": POTION_GLYPH.get(e.get("suggests"), "potion-purple") if kind == "potion" else GLYPH[kind],
         "suggests": e.get("suggests"), "clients": [client], "retired": False}
    return refresh(x, e, client)


def refresh(x, e, client):
    """An offered item's fields from its source entry (n, id and glyph stay)."""
    x = dict(x, name=e["name"], kind=e["product_kind"], suggests=e.get("suggests"), retired=False, source=e["key"],
             art=f"{client}/{e['icon_key']}")
    job = e.get("job")
    x.pop("job", None); x.pop("confirmed", None); x.pop("alias_of", None)      # consolidate() decides aliases again
    if isinstance(job, dict) and isinstance(job.get("book"), str) and job["book"].strip():
        x["job"] = job["book"]
    if e.get("confidence") != "certain":
        x["confirmed"] = False
    return x


def retire(x):
    x = dict(x, retired=True)
    x.pop("art", None); x.pop("alias_of", None)
    return x


def name_key(name):
    """A name as the customer reads it: letter case and runs of white space do not make another name ("Triple Throw" /
    "Triple throw" in the game's data); the same rule as the D-4 harness's name matching (tools/km_scan_eval.norm)."""
    return re.sub(r"\s+", " ", name).strip().casefold()


def label(x):
    """The customer-facing label of an item: equal labels are one entry (consolidate)."""
    return (name_key(x["name"]), x["kind"], x.get("suggests"), x.get("confirmed", True))


def picture(x, icons, client):
    """The SHA-256 of an item's icon in the source pack (the same bytes = the same picture), or None."""
    art = x.get("art")
    r = icons.get(art[len(client) + 1:]) if isinstance(art, str) and art.startswith(client + "/") else None
    return r.get("sha256") if isinstance(r, dict) else None


def class_line(x):
    """(family, class line) of a skill from its game id (job = id // 10000, the client's job numbers): Cygnus jobs
    1100-1599 by line (1 warrior, 2 magician, 3 bowman, 4 thief, 5 pirate), and the Explorer jobs a Cygnus line mirrors:
    the line's 1st job (L00) and its FIRST branch (L10-L12: Fighter, F/P, Hunter, Assassin, Brawler). None for anything
    else (other Explorer branches, beginner jobs, Aran, items)."""
    s = x.get("source") or ""
    if not s.startswith("skill/") or not s[6:].isdigit():
        return None
    j = int(s[6:]) // 10000
    if 100 <= j < 600 and (j % 100 == 0 or 10 <= j % 100 <= 12):
        return ("explorer", j // 100)
    if 1100 <= j < 1600:
        return ("cygnus", (j // 100) % 10)
    return None


def same_item(a, b, icons, client):
    """Evidence that two items of one label are the same thing: an identical picture, or a Cygnus skill and the
    Explorer skill of the class line it mirrors."""
    pa = picture(a, icons, client)
    if pa is not None and pa == picture(b, icons, client):
        return "picture"
    la, lb = class_line(a), class_line(b)
    if la and lb and {la[0], lb[0]} == {"explorer", "cygnus"} and la[1] == lb[1]:
        return "counterpart"
    return None


def consolidate(items, client, icons):
    """(items, rows): this client's offered items of one label are clustered in n order - an item joins the first
    cluster whose EVERY member is the same item (same_item; never a chain through one member) - and each cluster becomes
    one entry: the lowest n stays offered, the others are retired aliases that keep n, id, source, art and job
    (`alias_of` = the canonical id). Then a provisional retired item (no source) whose name, kind and suggestion name
    exactly one live entry becomes its alias. Other clients' items are never touched."""
    items = [dict(x) for x in items]
    groups = {}
    for x in items:
        if client in x["clients"] and not x.get("retired") and x.get("source"):
            groups.setdefault((tuple(x["clients"]),) + label(x), []).append(x)
    rows = []
    for key, g in groups.items():
        clusters = []
        for x in sorted(g, key=lambda x: x["n"]):
            c = next((c for c in clusters if all(same_item(x, y, icons, client) for y in c)), None)
            if c is None:
                clusters.append([x])
            else:
                c.append(x)
        for c in clusters:
            if len(c) < 2:
                continue
            for x in c[1:]:
                x["retired"], x["alias_of"] = True, c[0]["id"]
            rows.append({"canonical": c[0]["id"], "name": c[0]["name"], "kind": c[0]["kind"],
                         "aliases": [x["id"] for x in c[1:]], "jobs": [x.get("job") for x in c],
                         "evidence": [same_item(x, c[0], icons, client) for x in c[1:]]})
        if len(clusters) > 1:
            rows.append({"kept_apart": [[x["id"] for x in c] for c in clusters], "name": g[0]["name"],
                         "kind": g[0]["kind"], "jobs": [[x.get("job") for x in c] for c in clusters]})
    live = {}
    for x in items:
        if client in x["clients"] and not x.get("retired"):
            live.setdefault((tuple(x["clients"]), name_key(x["name"]), x["kind"], x.get("suggests"),
                             x.get("confirmed", True)), []).append(x)
    for x in items:
        if (client in x["clients"] and x.get("retired") and not x.get("source") and not x.get("alias_of")
                and x["id"] not in GENERIC_IDS):
            same = live.get((tuple(x["clients"]), name_key(x["name"]), x["kind"], x.get("suggests"),
                             x.get("confirmed", True)), [])
            if len(same) == 1:
                x["alias_of"] = same[0]["id"]
                rows.append({"canonical": same[0]["id"], "name": x["name"], "kind": x["kind"], "aliases": [x["id"]],
                             "jobs": [], "provisional": True})
    return items, rows


def build_items(prev_items, offered, client):
    """(items in n order, mapping report rows). Raises ExportError on any inconsistency."""
    items, rows, claimed = {}, [], set()
    mine = [x for x in prev_items if client in x.get("clients", [])]
    others = [x for x in prev_items if client not in x.get("clients", [])]
    for x in others:                                         # another client's items: carried over untouched
        items[x["n"]] = dict(x)
    for x in sorted(mine, key=lambda x: x["n"]):             # first the items that already name their source
        s = x.get("source")
        if s is None:
            continue
        if s in offered:
            items[x["n"]] = refresh(x, offered[s], client); claimed.add(s)
            rows.append({"n": x["n"], "id": x["id"], "outcome": "kept", "source": s})
        else:
            items[x["n"]] = retire(x)
            rows.append({"n": x["n"], "id": x["id"], "outcome": "retired", "source": s,
                         "reason": "its source entry is no longer offered"})
    for x in sorted(mine, key=lambda x: x["n"]):             # then the provisional items (no source)
        if x.get("source") is not None:
            continue
        if x["id"] in GENERIC_IDS:
            items[x["n"]] = dict(x, retired=False)
            rows.append({"n": x["n"], "id": x["id"], "outcome": "kept (generic entry, no art)"})
            continue
        same = sorted(k for k, e in offered.items() if e["name"] == x["name"] and e["product_kind"] == x["kind"])
        named = sorted(f"{k} ({e['product_kind']})" for k, e in offered.items() if e["name"] == x["name"])
        if len(same) == 1 and same[0] not in claimed:
            items[x["n"]] = refresh(x, offered[same[0]], client); claimed.add(same[0])
            rows.append({"n": x["n"], "id": x["id"], "outcome": "mapped" + (" (was retired)" if x.get("retired") else ""),
                         "source": same[0]})
        else:
            items[x["n"]] = retire(x)
            why = (f"{len(same)} entries named {x['name']!r} with kind {x['kind']}" if len(same) > 1
                   else f"already claimed by n {[n for n, y in items.items() if y.get('source') == same[0]]}" if same
                   else f"no entry named {x['name']!r} with kind {x['kind']}")
            rows.append({"n": x["n"], "id": x["id"], "outcome": "retired", "reason": why, "same_name": named})
    n = max([x["n"] for x in prev_items], default=0)
    ids = {x["id"] for x in items.values()}
    for key in sorted(set(offered) - claimed, key=lambda k: (k.split("/")[0], int(k.split("/")[1]))):
        n += 1
        if n > MAX_N:
            raise ExportError(f"the wire index range 1..{MAX_N} is exhausted")
        x = new_item(n, offered[key], client)
        if x["id"] in ids or not ID_RULE.fullmatch(x["id"]):
            raise ExportError(f"new id {x['id']!r} collides or is not a slug")
        ids.add(x["id"]); items[n] = x
    order = sorted(items)
    if len({items[k]["id"] for k in order}) != len(order):
        raise ExportError("duplicate ids")
    return [items[k] for k in order], rows


def check_icons(items, src_pack, pack_dir, client):
    """{key: (bytes, record)} of every offered item's and alias's art from the source pack, each checked."""
    out = {}
    icons = src_pack.get("icons")
    if not isinstance(icons, dict):
        raise ExportError("the source pack has no icon table")
    for x in items:
        if (x.get("retired") and not x.get("alias_of")) or not x.get("art"):
            continue
        key = x["art"][len(client) + 1:]
        r = icons.get(key)
        if not isinstance(r, dict):
            raise ExportError(f"{x['id']}: the source pack has no icon {key}")
        f = Path(pack_dir) / r["file"]
        try:
            data = f.read_bytes()
        except OSError as e:
            raise ExportError(f"{x['id']}: {e}") from None
        if sha256(data) != r.get("sha256"):
            raise ExportError(f"{key}: SHA-256 differs from the source pack")
        if png_size(data) != (r.get("width"), r.get("height")) or len(data) > MAX_ICON_BYTES:
            raise ExportError(f"{key}: not a PNG of the recorded size (or larger than {MAX_ICON_BYTES} bytes)")
        out[key] = (data, r)
    return out


FIELDS = ("n", "id", "name", "kind", "icon", "suggests", "clients", "retired", "source", "art", "job", "confirmed",
          "alias_of")


def dump_catalog(doc):
    """One item per line (diff-friendly) in a fixed field order, ASCII, LF."""
    head = {k: v for k, v in doc.items() if k != "items"}
    lines = ["{"] + [f" {json.dumps(k)}: {json.dumps(v, sort_keys=True)}," for k, v in head.items()]
    lines.append(' "items": [')
    rows = [{k: x[k] for k in FIELDS if k in x} | {k: v for k, v in x.items() if k not in FIELDS} for x in doc["items"]]
    lines += ["  " + json.dumps(x) + ("," if i < len(rows) - 1 else "") for i, x in enumerate(rows)]
    lines += [" ]", "}", ""]
    return "\n".join(lines).encode("ascii")


def plan(args):
    """Everything export() writes, computed and checked, nothing written: (catalog bytes, pack.json bytes, the pack
    folder, {key: (PNG bytes, file name)}, the report without the removed-file list)."""
    client = args.client
    if not CLIENT_RULE.fullmatch(client):
        raise ExportError(f"client {client!r} is not a slug")
    src = load_json(args.catalog)
    pack_dir = Path(args.pack)
    src_pack = load_json(pack_dir / "pack.json")
    if not str(src.get("client", "")).lower().startswith(client):
        raise ExportError(f"the source catalog is for {src.get('client')!r}, not {client!r}")
    if src_pack.get("catalog_version") != src.get("version"):
        raise ExportError("the source pack was built for another catalog version")
    out_catalog, out_icons = Path(args.out_catalog), Path(args.out_icons)
    prev_path = Path(args.previous) if args.previous else out_catalog
    prev = load_json(prev_path) if prev_path.exists() else {"version": "items.0", "items": []}
    offered, excluded = offered_entries(src)
    items, rows = build_items(prev.get("items", []), offered, client)
    items, merged = consolidate(items, client, src_pack.get("icons") if isinstance(src_pack.get("icons"), dict) else {})
    icons = check_icons(items, src_pack, pack_dir, client)
    for x in items:                                          # every offered art key is in this pack
        if not x.get("retired") and x.get("art") and x["art"].split("/", 1)[0] == client:
            assert x["art"][len(client) + 1:] in icons
    built_from = dict(prev.get("built_from") or {})
    built_from[client] = {"game": src.get("client"), "source_catalog": src.get("version"),
                          "source_catalog_sha256": sha256(Path(args.catalog).read_bytes()),
                          "generator": src.get("generator"), "wz_versions": src_pack.get("wz_versions"),
                          "pack": f"icons/{client}"}
    same = prev.get("items") == items
    version = prev.get("version") if same and prev.get("version") else f"items.{_version(prev.get('version'), 'items') + 1}"
    doc = {"version": version, "about": CATALOG_HEAD, "built_from": built_from, "items": items}
    cat_bytes = dump_catalog(doc)

    pdir = out_icons / client
    old_pack = load_json(pdir / "pack.json") if (pdir / "pack.json").exists() else {}
    table = {k: {"file": r["file"].split("/", 1)[1] if r["file"].startswith("icons/") else r["file"],
                 "sha256": r["sha256"], "width": r["width"], "height": r["height"]} for k, (_, r) in sorted(icons.items())}
    for k, t in table.items():
        if not re.fullmatch(r"[a-z_]+/[0-9]+\.png", t["file"]):
            raise ExportError(f"{k}: unexpected file name {t['file']!r}")
    pver = old_pack.get("version") if old_pack.get("icons") == table and old_pack.get("version") else \
        f"icons.{_version(old_pack.get('version'), 'icons') + 1}"
    pack = {"version": pver, "client": client, "note": PACK_NOTE,
            "built_from": {"game": src.get("client"), "source_pack": src_pack.get("pack_version"),
                           "source_catalog": src_pack.get("catalog_version"),
                           "source_pack_sha256": sha256((pack_dir / "pack.json").read_bytes()),
                           "reader": src_pack.get("reader"), "wz_versions": src_pack.get("wz_versions")},
            "icons": table}
    pack_bytes = (json.dumps(pack, indent=1, sort_keys=True) + "\n").encode("ascii")
    active = [x for x in items if not x.get("retired") and client in x["clients"]]
    count = lambda f: {k: sum(1 for x in active if f(x) == k) for k in sorted({f(x) for x in active}, key=str)}
    report = {
        "client": client, "catalog_version": version, "catalog_changed": not same, "pack_version": pver,
        "source_catalog": src.get("version"), "source_pack": src_pack.get("pack_version"),
        "offered": len(active), "offered_by_kind": count(lambda x: x["kind"]),
        "offered_by_source": count(lambda x: x.get("source", "generic/").split("/")[0]),
        "unconfirmed": sum(1 for x in active if x.get("confirmed") is False),
        "with_art": sum(1 for x in active if x.get("art")), "retired": sum(1 for x in items if x.get("retired")),
        "aliases": sum(1 for x in items if x.get("alias_of")),
        "consolidated": [r for r in merged if "kept_apart" not in r], "kept_apart": [r for r in merged if "kept_apart" in r],
        "new_n": [min((x["n"] for x in items if x["n"] > max([y["n"] for y in prev.get("items", [])], default=0)),
                      default=None), max(x["n"] for x in items)],
        "icon_files": len(icons), "icon_bytes": sum(len(d) for d, _ in icons.values()),
        "icon_base64_chars": sum(4 * ((len(d) + 2) // 3) for d, _ in icons.values()),
        "excluded": [{"key": k, "reason": r} for k, r in excluded], "provisional_mapping": rows,
        "outputs_sha256": {"catalog": sha256(cat_bytes), "pack.json": sha256(pack_bytes)},
    }
    return cat_bytes, pack_bytes, pdir, {k: (d, table[k]["file"]) for k, (d, _) in icons.items()}, report


def export(args):
    """plan(), then write: the catalog, the pack's PNGs (byte for byte), pack.json; then remove from the pack's own
    folder every file it no longer names. Returns the report (also written to args.report when given)."""
    cat_bytes, pack_bytes, pdir, icons, report = plan(args)
    out_catalog = Path(args.out_catalog)
    out_catalog.parent.mkdir(parents=True, exist_ok=True)
    out_catalog.write_bytes(cat_bytes)
    want = set()
    for k, (data, name) in icons.items():
        dest = pdir / name
        want.add(dest.resolve())
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or dest.read_bytes() != data:
            dest.write_bytes(data)
        if dest.read_bytes() != data:
            raise ExportError(f"{dest}: written bytes differ")
    (pdir / "pack.json").write_bytes(pack_bytes)
    removed = []
    for f in sorted(pdir.rglob("*")):
        if f.is_file() and f.name != "pack.json" and f.resolve() not in want:
            removed.append(str(f.relative_to(pdir)).replace("\\", "/")); f.unlink()
    for d in sorted((d for d in pdir.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)):
        if not any(d.iterdir()):
            d.rmdir()
    report = dict(report, removed_files=removed)
    if args.report:
        Path(args.report).write_bytes((json.dumps(report, indent=1) + "\n").encode("ascii"))
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--client", required=True, help="the game client the source data was built from (cosmic)")
    p.add_argument("--catalog", required=True, help="the km catalog's catalog.json")
    p.add_argument("--pack", required=True, help="the km icon pack folder (pack.json and icons/)")
    p.add_argument("--previous", help="the current product catalog (default: --out-catalog)")
    p.add_argument("--out-catalog", default="msbot/assets/keys/catalog.json")
    p.add_argument("--out-icons", default="msbot/assets/keys/icons")
    p.add_argument("--report", help="where to write the export report (JSON)")
    args = p.parse_args(argv)
    try:
        r = export(args)
    except ExportError as e:
        print(f"km_catalog_export: {e}", file=sys.stderr)
        return 2
    print(json.dumps({k: r[k] for k in ("catalog_version", "catalog_changed", "pack_version", "offered",
                                         "offered_by_kind", "unconfirmed", "with_art", "retired", "icon_files",
                                         "icon_bytes", "new_n")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
