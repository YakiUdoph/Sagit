"""List everything the connected Box account shows to this Sprite, and compare it with the approved demo files.

Usage: python inventory.py [--rules]      (SAGIT_BOX_URL must be set)
Exits with an error if there is anything except the "Sagit demo" folder and its approved files: other files, other folders,
changed files, older versions, or files in Box's Trash, where deleted files stay for 30 days.
"Refused" means that this Sprite can't open that list. It does not mean that the list is empty: look in Box itself for that.
--rules: after a clean result, also print the exact paths the connection needs, for its access policy.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "sagit"))
from box import BoxStore  # noqa: E402
from project import ProjectError  # noqa: E402

FOLDER = "Sagit demo"


def entries(box, path, fields):
    rows, total = [], 1
    while len(rows) < total:
        page = json.loads(box._get(f"{path}?fields={fields}&limit=1000&offset={len(rows)}")[2])
        rows, total = rows + page["entries"], page["total_count"]
        if not page["entries"]:
            break
    return rows


def inventory(box, approved):
    """Returns (what was found, line by line; everything that should not be there; the paths Sagit needs)."""
    lines, wrong, seen, rules = [], [], {}, ["/2.0/folders/0/items"]
    todo = [("0", "")]
    while todo:
        folder, name = todo.pop(0)
        for e in entries(box, f"/2.0/folders/{folder}/items", "type,id,name,size,sha1"):
            path = f"{name}/{e['name']}" if name else e["name"]
            lines.append(f"{e['type']:8} {e.get('size') or 0:>12} {e.get('sha1') or '':40} {path}")
            if e["type"] == "folder":
                todo.append((e["id"], path))
                rules.append(f"/2.0/folders/{e['id']}/items")
                if path != FOLDER and not any(f"{FOLDER}/{f}".startswith(path + "/") for f in approved):
                    wrong.append(f"folder that is not part of the demo: {path}")
                continue
            want = approved.get(path.removeprefix(FOLDER + "/")) if e["type"] == "file" and path.startswith(FOLDER + "/") else None
            if want is None:
                wrong.append(f"{e['type']} that is not part of the demo: {path}")
            elif (e["size"], e["sha1"]) != (want["size"], want["sha1"]):
                wrong.append(f"file that differs from the approved one: {path}")
            seen[path] = e
            rules.append(f"/2.0/files/{e['id']}/content")
            if e["type"] == "file":
                old = attempt(box, f"/2.0/files/{e['id']}/versions", "id,name,size,sha1", lines, f"older versions of {path}")
                wrong += [f"older version of {path}: {v['name']}, {v['size']} bytes" for v in old or []]
    wrong += [f"approved file that is missing: {f}" for f in approved if f"{FOLDER}/{f}" not in seen]
    trash = attempt(box, "/2.0/folders/trash/items", "type,id,name,size", lines, "Trash")
    if trash is not None:
        wrong += [f"{e['type']} in the Trash: {e['name']}" for e in trash]
        lines.append(f"Trash: {len(trash)} items")
    return lines, wrong, rules


def attempt(box, path, fields, lines, what):
    """None if refused: this Sprite can't see the list, whatever is in it. Any other failure must not pass as 'nothing there'."""
    try:
        return entries(box, path, fields)
    except ProjectError as e:
        if e.code != "box-access":
            raise
        lines.append(f"{what}: refused")
        return None


def main():
    approved = json.loads((HERE / "files.json").read_text(encoding="utf-8"))["files"]
    lines, wrong, rules = inventory(BoxStore(folder="1"), approved)
    print("\n".join(lines))
    if wrong:
        print("\nSTOP. This account shows more, or something else, than the approved demo files:\n- " + "\n- ".join(wrong))
        return 1
    print(f"\nOK. Only the folder \"{FOLDER}\" and its {len(approved)} approved files.")
    if "--rules" in sys.argv:
        print(json.dumps(rules))
    return 0


if __name__ == "__main__":
    sys.exit(main())
