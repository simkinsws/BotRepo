"""Step 1 of the map-architecture simplification: link the legacy map packs (maps/<pack>/) to their CLIENT-SCOPED
catalog identity (client, game map id). Writes geometry_catalog/pack_links.json; changes nothing else.

Policy (no fabricated or ambiguous links):
- cosmic: linked only if the pack name + street match EXACTLY ONE id in geometry_catalog/map_names.json (Cosmic v83
  names) AND the pack has Cosmic title evidence (lab_titles/<pack>.png). Level "verified" when that title is also
  byte-identical to the built-in catalog title of the id; otherwise "strong". Everything else: unresolved, with the
  candidates and the reason.
- classic (0.1.7 C3): linked only for a pack in CLASSIC_VERIFIED (identity verified OFFLINE on stored Classic
  recordings: its Classic title on every recorded frame, the catalog geometry of the id aligned on the recorded Classic
  minimaps against every catalog map, name + street) whose Cosmic link names the same id AND whose catalog Classic
  title (titles/classic/<id>.png) is byte-identical to the pack's own Classic title (maps/<pack>/title.png). Every
  other pack: not linked, the reason under "classic_unlinked"; Classic keeps the pack titles as the fallback.
- geometry is reported, never implied: an id may be linked without geometry.
The pack files stay the source of their metadata (monsters, minimap_roi, status, notes) - read through the link.

python tools/link_packs.py [--check]   (--check: exit 1 if the stored file differs from a fresh computation)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAPS, LAB, GEO = ROOT / "maps", ROOT / "lab_titles", ROOT / "geometry_catalog"
OUT = GEO / "pack_links.json"
# The evidence is in the project context folder (poc_readiness/poc_out/v017_classic_compat/README.md, section 6), not in
# the repository; the generated (bundled) file names it without a path: bundled text names no developer path.
EVIDENCE = "0.1.7 Classic compatibility evidence, v017_classic_compat README section 6 (C3)"
# 0.1.7 C3: the Classic identities verified OFFLINE (scripts, logs and numbers: EVIDENCE). pack -> (map id, evidence)
CLASSIC_VERIFIED = {
    "henesys_hunting_ground_1": ("104040000", [
        "Classic title (maps/henesys_hunting_ground_1/title.png) MATCH on every recorded Classic frame with a minimap: "
        "dev_hhg1_omw_stump 148/148, val_hhg1 53/53; no other pack title matched",
        "catalog geometry 104040000 aligns on the recorded Classic minimaps at one offset (-2, 12), as in D49: "
        "floor_on_edge 0.92-0.94, art correlation 0.44-0.52 against at most 0.24 for each of the other 298 valid "
        "catalog maps",
        "name + street Henesys Hunting Ground I / Victoria Road = the Cosmic link's id"]),
    "forest_south_of_ellinia": ("100040000", [
        "Classic title (maps/forest_south_of_ellinia/title.png) MATCH on every recorded Classic frame with a minimap: "
        "val_ellinia_south 58/58; no other pack title matched",
        "catalog geometry 100040000 aligns on the recorded Classic minimaps (offset (-4, -5) on 24 of 30 crops, "
        "(-4, -3) on 6): floor_on_edge 0.86-0.90, art correlation 0.49-0.54. Of the 299 valid catalog maps it is the "
        "only one whose floors fit (floor_on_edge >= 0.80) with an art peak (the other: 0.01); Sleepy Dungeon V "
        "(105040305) has a higher art correlation (0.68) but its floors do not fit (0.23)",
        "name + street The Forest South of Ellinia / Victoria Road = the Cosmic link's id"]),
}


def _bytes(p):
    return p.read_bytes() if p.is_file() else None


def compute():
    names = json.loads((GEO / "map_names.json").read_text(encoding="utf-8"))
    names = names.get("maps", names)
    cat = json.loads((GEO / "catalog.json").read_text(encoding="utf-8")).get("maps", {})
    links, unresolved, classic_unlinked = {}, {}, {}
    for d in sorted(p for p in MAPS.iterdir() if (p / "map.json").is_file()):
        j = json.loads((d / "map.json").read_text(encoding="utf-8"))
        name, street = j.get("name", ""), j.get("region", "")
        by_name = sorted(i for i, v in names.items() if v.get("name") == name)
        exact = [i for i in by_name if names[i].get("street") == street]
        lab = LAB / f"{d.name}.png"
        cands = [{"map_id": i, "street": names[i].get("street"), "geometry": cat.get(i, {}).get("status", "none")}
                 for i in by_name]
        if len(exact) == 1 and lab.is_file():
            mid = exact[0]
            same = _bytes(lab) is not None and _bytes(lab) == _bytes(GEO / "titles" / "cosmic" / f"{mid}.png")
            ev = [f"name + street match exactly one Cosmic id ({name} / {street})",
                  f"Cosmic lab title present (lab_titles/{d.name}.png)"]
            if same:
                ev.append(f"lab title byte-identical to the built-in catalog title titles/cosmic/{mid}.png")
            classic, why = _classic(d, mid, cat)
            links[d.name] = {"cosmic": {"map_id": mid, "level": "verified" if same else "strong", "evidence": ev,
                                        "geometry": cat.get(mid, {}).get("status", "none")},
                             "classic": classic}
            if why:
                classic_unlinked[d.name] = why
            continue
        if not by_name:
            why = "no Cosmic map has this name"
        elif len(exact) > 1:
            why = f"{len(exact)} Cosmic ids have this name and street - ambiguous"
        elif not exact:
            why = (f"street differs: pack '{street}' (Classic data) vs Cosmic "
                   + ", ".join(sorted({c['street'] for c in cands})) + " - likely a different map")
        else:
            why = "name + street match one Cosmic id, but the pack has no Cosmic title evidence (built from Classic data)"
        unresolved[d.name] = {"name": name, "street": street, "cosmic_candidates": cands, "reason": why}
        classic_unlinked[d.name] = (
            f"not verified for Classic: name + street match {exact[0]}, but there is no stored Classic recording of "
            f"this map to verify its title and geometry (owner data needed)" if len(exact) == 1 else
            f"no catalog id: {why} (and no stored Classic recording of this map)")
    return {"schema": 1,
            "about": "Legacy map pack -> client-scoped catalog identity (client, game map id). Generated by "
                     "tools/link_packs.py from maps/, lab_titles/, geometry_catalog/map_names.json and catalog.json; "
                     "never edit by hand. classic (0.1.7 C3): linked only where the identity was verified offline on "
                     "stored Classic recordings (tools/link_packs.py CLASSIC_VERIFIED; " + EVIDENCE + ") and the "
                     "catalog's Classic title is the pack's own; the others are listed under classic_unlinked with "
                     "the reason (pack titles stay the Classic fallback). Pack metadata (monsters, minimap_roi, "
                     "status, notes) stays in maps/<pack>/map.json. A link says nothing about geometry, configuration "
                     "or operational support.",
            "links": links, "unresolved": unresolved, "classic_unlinked": classic_unlinked}


def _classic(d, mid, cat):
    """(the Classic link or None, the reason when None) of pack folder `d` whose Cosmic link is `mid`."""
    v = CLASSIC_VERIFIED.get(d.name)
    if v is None:
        return None, "not verified for Classic: no stored Classic recording of this map (owner data needed)"
    if v[0] != mid:
        return None, f"the verified Classic id {v[0]} is not the Cosmic link's id {mid}"
    title = GEO / "titles" / "classic" / f"{mid}.png"
    if _bytes(title) is None or _bytes(title) != _bytes(d / "title.png"):
        return None, f"titles/classic/{mid}.png is missing or is not the pack's own Classic title"
    return {"map_id": mid, "level": "verified", "geometry": cat.get(mid, {}).get("status", "none"),
            "evidence": v[1] + [f"catalog Classic title titles/classic/{mid}.png byte-identical to the pack's "
                                f"Classic title maps/{d.name}/title.png", "evidence: " + EVIDENCE]}, None


def main(argv):
    data = compute()
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if "--check" in argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print("pack_links.json is up to date" if same else "pack_links.json is STALE - run tools/link_packs.py")
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"linked {len(data['links'])}, unresolved {len(data['unresolved'])} -> {OUT.relative_to(ROOT)}")
    for p, l in data["links"].items():
        print(f"  {p:26s} cosmic {l['cosmic']['map_id']} ({l['cosmic']['level']}, geometry {l['cosmic']['geometry']})"
              + (f"; classic {l['classic']['map_id']} ({l['classic']['level']})" if l["classic"] else ""))
    for p, u in data["unresolved"].items():
        print(f"  {p:26s} UNRESOLVED: {u['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
