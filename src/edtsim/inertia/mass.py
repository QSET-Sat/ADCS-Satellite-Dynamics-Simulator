"""M2d.4. Assign physical properties to reviewed groups in CAD axes."""

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from . import review
from .cad import encode, SCHEMA
from .families import signature
from .primitives import parallel_axis_shift

SHEET = "01_masses.csv"
FIELDS = ["Method", "Value", "Source", "Notes"]
COM = ["X_m", "Y_m", "Z_m"]
TENSOR = [f"I{k}_kg_m2" for k in ("xx", "yy", "zz", "xy", "xz", "yz")]
EDIT = FIELDS + COM + TENSOR
GUIDE = """M2d.4   |   Mass assignments in CAD axes

Open 01_masses.csv. Each row represents ONE entire group.
Fill Method, Value and Source. Notes are optional. Blank Method means pending.
Source identifies the measurement, part specification or estimate and revision.
Use decimal points. Save as comma-separated UTF-8 with the original headers.

Method     Value                  Additional fields
MASS       Total kg               Leave X_m through Iyz_kg_m2 blank
DENSITY    Uniform kg/m^3         Leave X_m through Iyz_kg_m2 blank
CUSTOM     Total kg               Fill all 9 position and inertia fields

MASS spreads the entire mass over direct CAD solids by volume. This assumes
uniform effective density. DENSITY multiplies direct volumes by one density.
Both sum solids without removing overlaps. Check for duplicate volumes.
Covered parts have no additional contribution. Include them in total MASS
or CUSTOM. DENSITY is disabled with covered parts. OVERRIDE needs CUSTOM.
CUSTOM uses CAD coordinates in metres and the symmetric inertia matrix about
the group's own COM in CAD axes (kg m^2). Enter signed matrix entries,
including explicit zeros. Supply independent properties for obsolete geometry.
No body-frame conversion or analytical mission masses are added here.

Keep Group, Direct, Covered, Allowed and Key unchanged. Sort whole rows only.
Run check after export. When membership changes use init with --reuse OLD_FOLDER
and a NEW output folder. Only unchanged groups from the same inventory carry over.
Build requires a completed M2d.3 review and all assignments. Rebuild after edits.
"""


def fingerprint(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def sources(inventory, source):
    inv = json.loads(inventory.read_text(encoding="utf8"))
    d = (
        review.check(source)
        if source.is_dir()
        else json.loads(source.read_text(encoding="utf8"))
    )
    rows = inv["rows"]
    key = inv["key"]
    if (
        key["schema"] != SCHEMA
        or not rows
        or key != d["source_key"]
        or fingerprint(rows) != inv["checksum"]
        or inv["checksum"] != d["rows_sha256"]
    ):
        raise ValueError("M2c inventory and review do not match")
    if (
        d["stage"] != "M2d.3"
        or d["schema"] != 1
        or (source.is_file() and d["status"] != "REVIEWED")
    ):
        raise ValueError("Use an M2d.3 review folder or reviewed_groups.json")
    lookup = {r["id"]: r for r in rows}
    remaining = set(lookup)
    groups = {}
    pending = set()
    for r in d["occurrences"]:
        uid, a, n = r["id"], r["action"], r["group"]
        if uid not in remaining or a not in review.OPTIONS:
            raise ValueError(f"Invalid or repeated occurrence {uid}")
        remaining.remove(uid)
        if a in ("HOLD", "REJECT"):
            pending.add(r["review_id"])
        elif a != "EXCLUDE":
            if not n:
                raise ValueError(f"Missing group for {uid}")
            g = groups.setdefault(n, dict(method=None, members=[], covered=[]))
            if a == "COVER":
                g["covered"].append(uid)
            else:
                if g["method"] not in (None, a) or (
                    a == "GROUP" and lookup[uid]["status"] != "ok"
                ):
                    raise ValueError(f"Invalid geometry or group method for {uid}")
                g["method"] = a
                g["members"].append(uid)
    if (
        remaining
        or len(rows) != len(lookup)
        or groups != d["groups"]
        or not groups
        or sorted(pending) != d["summary"]["pending_review_ids"]
        or d["status"] != ("PENDING" if pending else "REVIEWED")
    ):
        raise ValueError(
            "Incomplete or inconsistent review ledger. Resolve at least one group."
        )
    return d, lookup


def template(d):
    result = {}
    for name, g in sorted(d["groups"].items()):
        allowed = (
            "CUSTOM"
            if g["method"] == "OVERRIDE"
            else ("MASS / CUSTOM" if g["covered"] else "MASS / DENSITY / CUSTOM")
        )
        if not g["members"] or name.strip().startswith(("=", "+", "-", "@")):
            raise ValueError("Invalid group name or membership")
        result[name] = {
            "Group": name,
            "Direct": str(len(g["members"])),
            "Covered": str(len(g["covered"])),
            "Allowed": allowed,
            **dict.fromkeys(EDIT, ""),
            "Key": "G-" + fingerprint([d["source_key"], d["rows_sha256"], name, g]),
        }
    return result


def read_sheet(folder, expected):
    with (folder / SHEET).open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ["Group", "Direct", "Covered", "Allowed", *EDIT, "Key"]:
            raise ValueError("Check CSV headers and comma delimiter")
        result = {}
        for row in reader:
            n = row["Group"]
            if (
                None in row
                or None in row.values()
                or n not in expected
                or n in result
                or any(row[k] != expected[n][k] for k in row if k not in EDIT)
            ):
                raise ValueError(
                    f"Changed, duplicate or stale row {n}. Refresh using init --reuse."
                )
            result[n] = {k: row[k].strip() for k in EDIT}
    if result.keys() != expected.keys():
        raise ValueError("Missing groups. Refresh using init --reuse.")
    return result


def init(inventory, source, folder, reuse=None):
    d, _ = sources(inventory, source)
    expected = template(d)
    copied = 0
    if reuse:
        old = json.loads((reuse / "inputs.json").read_text(encoding="utf8"))["template"]
        edits = read_sheet(reuse, old)
        for n, row in expected.items():
            if old.get(n) == row:
                row.update(edits[n])
                copied += 1
    folder.mkdir(parents=True, exist_ok=False)
    config = dict(
        inventory=os.path.relpath(inventory.resolve(), folder.resolve()),
        source=os.path.relpath(source.resolve(), folder.resolve()),
        template=template(d),
    )
    (folder / "inputs.json").write_text(encode(config), encoding="utf8")
    (folder / "START_HERE.txt").write_text(GUIDE, encoding="utf8")
    with (folder / SHEET).open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(next(iter(expected.values()))))
        writer.writeheader()
        writer.writerows(expected.values())
    print(
        f"{len(expected)} groups | {copied} matching rows reused | edit {folder/SHEET}"
    )


def properties(name, g, rows, e):
    method = e["Method"].upper()
    v = float(e["Value"])
    if not math.isfinite(v) or v <= 0 or not e["Source"]:
        raise ValueError("Enter a positive finite Value and a Source")
    if method == "CUSTOM":
        center = np.array([float(e[k]) for k in COM])
        a, b, c, x, y, z = (float(e[k]) for k in TENSOR)
        j = np.array([[a, x, y], [x, b, z], [y, z, c]])
        mass = v
    else:
        if any(e[k] for k in COM + TENSOR):
            raise ValueError("Only CUSTOM accepts COM and inertia fields")
        parts = [rows[i] for i in g["members"]]
        volumes = np.array([signature(p)[0] for p in parts])
        centers = np.array([p["centroid_m"] for p in parts], dtype=float)
        if centers.shape != (len(parts), 3):
            raise ValueError("Invalid centroid")
        volume = math.fsum(volumes)
        rho = v / volume if method == "MASS" else v
        mass = v if method == "MASS" else volume * rho
        center = (volumes / volume) @ centers
        j = sum(
            rho * np.asarray(p["inertia_centroid_m5"])
            + parallel_axis_shift(rho * w, r - center)
            for p, w, r in zip(parts, volumes, centers)
        )
        j = j * 0.5 + j.T * 0.5
    if not (
        math.isfinite(mass)
        and mass > 0
        and np.isfinite(center).all()
        and np.isfinite(j).all()
    ):
        raise ValueError("Nonfinite or invalid mass properties")
    a, b, c = np.linalg.eigvalsh(j)
    if not np.isfinite([a, b, c]).all() or a < 0 or c > (a + b) * (1 + 1e-6):
        raise ValueError("Unphysical principal moments")
    return dict(
        name=name,
        method=method,
        value=v,
        source=e["Source"],
        notes=e["Notes"],
        mass_kg=mass,
        com_m=center.tolist(),
        inertia_com_kg_m2=j.tolist(),
        membership=g,
    )


def check(folder):
    config = json.loads((folder / "inputs.json").read_text(encoding="utf8"))
    d, rows = sources(folder / config["inventory"], folder / config["source"])
    expected = template(d)
    edits = read_sheet(folder, expected)
    groups = []
    missing = []
    for n, row in expected.items():
        e = edits[n]
        if not e["Method"]:
            missing.append(n)
            continue
        try:
            if e["Method"].upper() not in row["Allowed"].split(" / "):
                raise ValueError("Allowed methods are " + row["Allowed"])
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                groups.append(properties(n, d["groups"][n], rows, e))
        except (
            ValueError,
            OverflowError,
            FloatingPointError,
            np.linalg.LinAlgError,
        ) as exc:
            raise ValueError(f"{n} in {SHEET} — {exc}") from exc
    pending = d["summary"]["pending_review_ids"]
    return dict(
        schema=1,
        stage="M2d.4",
        frame="CAD",
        source_key=d["source_key"],
        rows_sha256=d["rows_sha256"],
        review_sha256=fingerprint(d),
        status="PENDING" if pending or missing else "COMPLETE",
        pending_review_ids=pending,
        missing_masses=missing,
        groups=groups,
        excluded=[r for r in d["occurrences"] if r["action"] == "EXCLUDE"],
        assigned_mass_kg=math.fsum(g["mass_kg"] for g in groups),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init")
    p.add_argument("inventory", type=Path)
    p.add_argument("review", type=Path, help="M2d.3 folder or reviewed_groups.json")
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--reuse", type=Path)
    for cmd in ("check", "build"):
        p = sub.add_parser(cmd)
        p.add_argument("folder", type=Path)
        if cmd == "build":
            p.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return init(args.inventory, args.review, args.output, args.reuse)
        result = check(args.folder)
        print(
            f"{len(result['pending_review_ids'])} open review IDs | {len(result['missing_masses'])} unassigned groups"
        )
        for n in result["missing_masses"]:
            print("Pending ", n)
        for g in result["groups"]:
            print(g["name"], g["method"], g["mass_kg"], "kg")
        print("Assigned subtotal (kg)", result["assigned_mass_kg"])
        if args.command == "build":
            if result["status"] != "COMPLETE":
                raise ValueError("Complete review and mass assignments before building")
            payload = encode(result)
            with args.output.open("x", encoding="utf8") as f:
                f.write(payload)
            print("Saved", args.output)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
