"""Map-name catalog tool (descriptive metadata only, not map identity).

  python tools/map_names.py import [Map.img.xml]   regenerate geometry_catalog/map_names.json from the stored source
                                                   (default geometry_catalog/names_source/Map.img.xml; checked against
                                                   the SHA-256 in names_source/SOURCE.json)
  python tools/map_names.py search <text>          search by map name, street name or id
After an import, run `python tools/geometry_catalog.py build` (or switch the geometry toggle on) to join the names."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot import map_names as MN  # noqa: E402


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "import":
        d = MN.import_xml(argv[2]) if len(argv) > 2 else MN.import_xml()
        print(f"map_names.json: {d['summary']['unique_ids']} unique ids, categories {d['summary']['categories']}")
        for k, v in d["report"].items():
            if v:
                print(f"  report {k}: {v}")
        return 0
    if cmd == "search" and len(argv) > 2:
        for mid, e in MN.search(" ".join(argv[2:])):
            print(f"{mid}  {e.get('name') or '(no name)'}  |  {e.get('street') or '-'}  [{e['category']}]")
        return 0
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
