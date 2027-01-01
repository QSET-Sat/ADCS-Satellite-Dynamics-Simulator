"""M2d.3. Generate, check and compile human decisions on M2d.2 groups."""

import argparse
import csv
from collections import Counter, defaultdict
import hashlib
import json
import re
from pathlib import Path
from .cad import encode

MAIN = "01_review.csv"
DETAIL = "02_members.csv"
EDIT = ["Action", "Group name", "Reason"]
OPTIONS = {"GROUP", "COVER", "EXCLUDE", "OVERRIDE", "HOLD", "REJECT"}
GUIDE = """M2d.3   |   Assembly review

Start with 01_review.csv. Edit only Action, Group name and Reason.
Each row covers the number of occurrences in Count. Filter 02_members.csv
by Review ID to see the exact parts. CAD names and nearby IDs are clues.
Check the drawing or bill of materials before deciding. No masses are needed.

Action     Group name          What you are confirming
GROUP      Your chosen name    Use these valid solids as one physical group.
COVER      Existing group      Its mass already includes this geometry.
EXCLUDE    Leave blank         Omit this geometry. Explain why.
OVERRIDE   Your chosen name    Supply independent physical properties in M2d.4.
HOLD       Leave blank         Unsure. Leave pending for later.
REJECT     Leave blank         Proposal is wrong. Explain why and regroup.

Use a Reason for COVER, EXCLUDE, OVERRIDE and REJECT. A blank main action
means HOLD. A group name is its key. Reuse the exact same name to merge.
Use distinct names for separate units. Review the resulting group counts
with check. COVER adds no second mass and cannot reference another COVER.
Surface batches and flagged geometry cannot use GROUP. Confirm how each
will be represented. OVERRIDE requires independent data before simulation.

Example only
Two valid brackets sold as a pair   GROUP     Bracket pair
Decorative label already counted    COVER     Bracket pair    Included in weighing
Construction surface                EXCLUDE                   Drawing aid only

02_members.csv is optional for edits. Leave its three editable cells blank
to inherit the main decision. To split a group or move a part, enter a
complete replacement decision on that part's row. To reject a whole proposal
and rebuild it, use REJECT on the main row and replace every member decision.
An explicit HOLD on a member keeps that part unresolved. Failed solids are
separate main decisions even if their original proposal was a larger batch.

Save both files as comma-delimited UTF-8 CSV with the same headers. Sort
whole rows only. Keep source.json in this folder. Never edit reference
columns or delete rows. Use check before build. Build requires every part
to be resolved. The result records membership only. It cannot verify that
a physical assignment or the reason for exclusion is correct.
"""


def _safe(v):
    s = str(v).replace("\r", " ").replace("\n", " ")
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s


def _write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def sheets(data):
    if data["stage"] != "M2d.2" or data["schema"] != 1:
        raise ValueError("Expected M2d.2 groups.json")
    rows = data["occurrences"]
    byid = {x["id"]: x for x in rows}
    if not rows or len(byid) != len(rows) or len(rows) != data["summary"]["total"]:
        raise ValueError("Incomplete or duplicate occurrence ledger")
    groups = {g["id"]: g for g in data["proposals"]}
    if len(groups) != len(data["proposals"]):
        raise ValueError("Duplicate proposal")
    assigned = {}
    for g in groups.values():
        if not g["members"] or len(g["members"]) != g["count"]:
            raise ValueError("Invalid proposal count")
        for i in g["members"]:
            if i in assigned or i not in byid:
                raise ValueError("Duplicate or unknown member " + i)
            assigned[i] = g["id"]
    batches = defaultdict(list)
    for x in rows:
        if assigned.get(x["id"]) != x["proposal"]:
            raise ValueError("Proposal mismatch " + x["id"])
        separate = x["source_status"] not in ("ok", "non_solid") or x["conflict_id"]
        rid = x["id"] if separate or not x["proposal"] else x["proposal"]
        batches[rid].append(x)
    token = "R-" + hashlib.sha256(encode(data).encode()).hexdigest()[:16]
    main = []
    detail = []
    empty = dict.fromkeys(EDIT, "")

    def order(rid):
        x = batches[rid][0]
        priority = (
            0
            if rid in groups
            and groups[rid]["method"] in ("cad_hierarchy", "spatial_core")
            else (
                1
                if x["source_status"] not in ("ok", "non_solid") or x["conflict_id"]
                else (
                    2
                    if x["reason"] in ("bridge", "span_sensitive", "isolated")
                    else 3 if rid not in groups else 4
                )
            )
        )
        return priority, [int(n) for n in re.findall(r"\d+", rid)]

    for rid in sorted(batches, key=order):
        items = batches[rid]
        g = groups.get(rid)
        x = items[0]
        category = x["reason"]
        if x["source_status"] not in ("ok", "non_solid"):
            category = x["source_status"]
        elif x["conflict_id"]:
            category = "family conflict"
        names = Counter(i["label"] for i in items if i["label"])
        title = (
            g["name"]
            if g and g["method"] == "cad_hierarchy"
            else " / ".join(k for k, _ in names.most_common(3))
        )
        prompt = {
            "cad_hierarchy": "Confirm CAD assembly",
            "spatial_core": "Check these parts belong together",
            "bridge": "Check which assembly owns this link",
            "span_sensitive": "Belongs to nearby group or separate?",
            "isolated": "Identify isolated part",
            "individual": "Name part or merge into group",
            "surface_review": "Which mass includes these surfaces?",
        }.get(category, "Check geometry or family conflict")
        if g and g["changed_runs"]:
            prompt = "Verify boundary parts in 02_members"
        if g and g["flagged"] and g["method"] in ("cad_hierarchy", "spatial_core"):
            prompt += f" ({g['flagged']} flagged separately)"
        if x["source_status"] != "ok":
            prompt = "Choose COVER, OVERRIDE, EXCLUDE or HOLD"
        ids = " ".join(x["nearby"]) if not g else ""
        main.append(
            {
                "Review ID": rid,
                "CAD name or examples": _safe(title or rid),
                "Count": str(len(items)),
                **empty,
                "Please check": prompt,
                "Basis": category,
                "Original proposal": x["proposal"] or "",
                "Nearby": _safe(ids),
                "Run": token,
            }
        )
        for i in items:
            detail.append(
                {
                    "Review ID": rid,
                    "Occurrence": i["id"],
                    "CAD label": _safe(i["label"]),
                    **empty,
                    "Geometry": i["source_status"],
                    "Family": i["family_id"] or "",
                    "Conflict": i["conflict_id"] or "",
                    "Nearby": _safe(" ".join(i["nearby"])),
                    "Run": token,
                }
            )
    return main, detail


def init(source, folder):
    data = json.loads(source.read_text(encoding="utf8"))
    main, detail = sheets(data)
    folder.mkdir(parents=True)
    (folder / "source.json").write_text(encode(data), encoding="utf8")
    (folder / "START_HERE.txt").write_text(GUIDE, encoding="utf8")
    _write(folder / MAIN, main)
    _write(folder / DETAIL, detail)
    return dict(decisions=len(main), occurrences=len(detail))


def _read(path, expected, key):
    lookup = {r[key]: r for r in expected}
    edits = {}
    with path.open(encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        if reader.fieldnames != list(expected[0]):
            raise ValueError(
                f"{path.name} headers changed. Save as comma-separated UTF-8."
            )
        for line, r in enumerate(reader, 2):
            ref = r[key]
            where = f"{path.name} row {line} ({ref})"
            if None in r or None in r.values() or ref not in lookup or ref in edits:
                raise ValueError(where + " malformed, unknown or duplicate row")
            for k in r:
                if k not in EDIT and r[k] != lookup[ref][k]:
                    raise ValueError(where + " changed reference field " + k)
            a, name, reason = (r[k].strip() for k in EDIT)
            a = a.upper()
            if not any((a, name, reason)):
                edits[ref] = None
                continue
            if a not in OPTIONS:
                raise ValueError(where + " choose an Action from START_HERE.txt")
            if bool(name) != (a in ("GROUP", "COVER", "OVERRIDE")):
                raise ValueError(where + " check Group name for " + a)
            if a in ("EXCLUDE", "COVER", "REJECT", "OVERRIDE") and not reason:
                raise ValueError(where + " enter a Reason")
            if name.startswith(("=", "+", "-", "@")):
                raise ValueError(where + " unsafe group name")
            edits[ref] = dict(action=a, group=name, reason=reason)
    missing = lookup.keys() - edits.keys()
    if missing:
        raise ValueError(f"{path.name} missing {min(missing)}")
    return edits


def check(folder):
    data = json.loads((folder / "source.json").read_text(encoding="utf8"))
    main, detail = sheets(data)
    defaults = _read(folder / MAIN, main, "Review ID")
    changes = _read(folder / DETAIL, detail, "Occurrence")
    ledger = []
    groups = {}
    pending = set()
    spelling = {}
    for row in detail:
        i = row["Occurrence"]
        rid = row["Review ID"]
        decision = (
            changes[i] or defaults[rid] or dict(action="HOLD", group="", reason="")
        )
        a = decision["action"]
        name = decision["group"]
        if name and spelling.setdefault(name.casefold(), name) != name:
            raise ValueError(f"{rid} inconsistent capitalization of {name}")
        if a == "GROUP" and row["Geometry"] != "ok":
            raise ValueError(
                f'{rid} / {i} cannot use GROUP for {row["Geometry"]}. Use COVER, EXCLUDE, OVERRIDE or HOLD.'
            )
        if a in ("HOLD", "REJECT"):
            pending.add(rid)
        if a in ("GROUP", "OVERRIDE"):
            g = groups.setdefault(name, dict(method=a, members=[], covered=[]))
            if g["method"] != a:
                raise ValueError("Conflicting methods for " + name)
            g["members"].append(i)
        ledger.append(
            dict(id=i, review_id=rid, member_edit=bool(changes[i]), **decision)
        )
    for r in ledger:
        if r["action"] == "COVER":
            if r["group"] not in groups:
                raise ValueError(
                    f"{r['review_id']} COVER needs an existing GROUP or OVERRIDE named {r['group']}"
                )
            groups[r["group"]]["covered"].append(r["id"])
    if not pending and not groups:
        raise ValueError("No physical groups remain")
    summary = dict(
        occurrences=len(ledger),
        actions=Counter(r["action"] for r in ledger),
        pending_review_ids=sorted(pending),
        groups={
            n: dict(
                method=g["method"], members=len(g["members"]), covered=len(g["covered"])
            )
            for n, g in groups.items()
        },
    )
    return dict(
        schema=1,
        stage="M2d.3",
        status="PENDING" if pending else "REVIEWED",
        source_key=data["source_key"],
        rows_sha256=data["rows_sha256"],
        groups_sha256=hashlib.sha256(encode(data).encode()).hexdigest(),
        summary=summary,
        groups=groups,
        occurrences=ledger,
        main_decisions=defaults,
    )


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for command in ("init", "check", "build"):
        s = sub.add_parser(command)
        s.add_argument("source" if command == "init" else "folder", type=Path)
        if command != "check":
            s.add_argument("-o", "--output", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        if args.command == "init":
            print(json.dumps(init(args.source, args.output), indent=2))
            return
        result = check(args.folder)
        summary = result["summary"]
        left = summary["pending_review_ids"]
        print(
            f"{len(left)} review rows still open | {len(result['main_decisions'])} total"
        )
        if left:
            print("Next IDs to review  " + "  ".join(left[:8]))
        print(
            "Occurrence totals  "
            + "  ".join(f"{k} {v}" for k, v in sorted(summary["actions"].items()))
        )
        for name, group in summary["groups"].items():
            print(
                f"{name}  {group['method']}  {group['members']} direct, {group['covered']} covered"
            )
        if args.command == "check" and not left:
            print("Review complete. Check group totals before running build.")
        if args.command == "build":
            if result["status"] != "REVIEWED":
                raise ValueError("Resolve pending review IDs before building")
            with args.output.open("x", encoding="utf8") as f:
                f.write(encode(result))
            print(f"Saved {args.output}")
    except (OSError, KeyError, ValueError, TypeError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
