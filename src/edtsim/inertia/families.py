"""M2d.1 candidate geometric families for M2c inventories.

Equal volume and principal moments cannot establish congruence, material,
mass or assembly ownership. All results require review. No CAD kernel needed.
"""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
from .cad import SCHEMA, encode

DEFAULT_RTOL = 1e-6
SKIPPED = {
    "non_solid",
    "invalid_solid",
    "unreliable_integral",
    "invalid_tensor",
    "geometry_error",
}


def signature(row):
    """Return V [m³] and ascending centroidal geometric moments [m⁵]."""
    v = row["volume_m3"]
    j = np.asarray(row["inertia_centroid_m5"])
    if (
        row["kind"] != "SOLID"
        or type(v) not in (int, float)
        or not np.isfinite(v)
        or v <= 0
        or j.shape != (3, 3)
        or j.dtype.kind not in "fiu"
        or not np.isfinite(j).all()
    ):
        raise ValueError(f"Invalid volume or tensor for {row['id']}")
    j = j.astype(float)
    if np.max(abs(j - j.T)) > 1e-10 * np.max(abs(j)):
        raise ValueError(f"Asymmetric tensor for {row['id']}")
    moments = np.linalg.eigvalsh(j * 0.5 + j.T * 0.5)
    a, b, c = moments
    if not np.isfinite(moments).all() or a <= 0 or c > (a + b) * (1 + 1e-6):
        raise ValueError(f"Invalid moments for {row['id']}")
    return (float(v), *moments.tolist())


def _components(values, tol):
    """Find connected sets with linear scratch space. Bound every pair via extrema."""
    seen = np.zeros(len(values), dtype=bool)
    for seed in range(len(values)):
        if seen[seed]:
            continue
        seen[seed] = True
        indices = [seed]
        # Iterate over a growing queue. Visit each signature once.
        for i in indices:
            others = np.flatnonzero(~seen)
            if not len(others):
                break
            x, y = values[i], values[others]
            near = others[np.all(abs(x - y) <= tol * np.maximum(x, y), axis=1)]
            seen[near] = True
            indices.extend(near.tolist())
        block = values[indices]
        hi = block.max(axis=0)
        span = hi - block.min(axis=0)
        yield sorted(indices), (span / hi).tolist(), bool(np.all(span <= tol * hi))


def analyze(inventory, *, volume_rtol=DEFAULT_RTOL, moment_rtol=DEFAULT_RTOL):
    """Build a deterministic review ledger without changing source records."""
    tol = np.array([volume_rtol] + [moment_rtol] * 3, dtype=float)
    if not np.all((tol >= 0) & (tol < 1)):
        raise ValueError("Relative tolerances must be finite in [0,1)")
    rows = inventory["rows"]
    key = inventory["key"]
    if key["schema"] != SCHEMA or not isinstance(rows, list) or not rows:
        raise ValueError("Expected nonempty M2c inventory")
    digest = hashlib.sha256(encode(rows).encode()).hexdigest()
    if inventory["checksum"] != digest:
        raise ValueError("M2c row checksum mismatch")
    ledger = {}
    valid = []
    for row in sorted(rows, key=lambda r: r["id"]):
        uid = row["id"]
        if not isinstance(uid, str) or not uid.strip() or uid in ledger:
            raise ValueError("Missing or duplicate occurrence ID")
        status = row["status"]
        item = dict(
            id=uid,
            source_status=status,
            branch="/".join(uid.split(".")[0].split("/")[:2]),
            label=" | ".join(s["name"] for s in row.get("source", [])),
            family_id=None,
            conflict_id=None,
            classification="ineligible",
            review="PENDING",
            volume_m3=None,
            moments_m5=None,
        )
        ledger[uid] = item
        if status == "ok":
            sig = signature(row)
            item.update(volume_m3=sig[0], moments_m5=list(sig[1:]))
            valid.append(uid)
        elif status not in SKIPPED:
            raise ValueError(f"Unknown M2c status for {uid}")
    values = np.array(
        [[ledger[k]["volume_m3"], *ledger[k]["moments_m5"]] for k in valid]
    )
    families = []
    conflicts = []
    for idx, spread, complete in _components(values, tol):
        members = [valid[i] for i in idx]
        if len(idx) == 1:
            ledger[members[0]]["classification"] = "singleton"
            continue
        # A~B and B~C do not imply A~C. Withhold the whole chain.
        dest = families if complete else conflicts
        group = ("F" if complete else "X") + f"{len(dest)+1:04d}"
        branches = sorted({ledger[k]["branch"] for k in members})
        dest.append(
            dict(
                id=group,
                members=members,
                count=len(idx),
                branches=branches,
                cross_branch=len(branches) > 1,
                max_relative_volume_difference=spread[0],
                max_relative_moment_differences=spread[1:],
                review="PENDING",
            )
        )
        for k in members:
            ledger[k]["classification"] = "candidate" if complete else "ambiguous"
            ledger[k]["family_id" if complete else "conflict_id"] = group
    counts = Counter(v["classification"] for v in ledger.values())
    return dict(
        schema=1,
        stage="M2d.1",
        source_key=key,
        rows_sha256=digest,
        volume_rtol=float(tol[0]),
        moment_rtol=float(tol[1]),
        summary=dict(
            total=len(rows),
            eligible=len(valid),
            families=len(families),
            cross_branch_families=sum(g["cross_branch"] for g in families),
            conflicts=len(conflicts),
            **{
                k: counts[k]
                for k in ("candidate", "singleton", "ambiguous", "ineligible")
            },
        ),
        families=families,
        conflicts=conflicts,
        occurrences=list(ledger.values()),
    )


def _csv(path, records, columns):
    def cell(v):
        if isinstance(v, list):
            return encode(v)
        if isinstance(v, str) and v.lstrip().startswith(("=", "-", "+", "@")):
            return "'" + v
        return v

    with path.open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows([cell(r[k]) for k in columns] for r in records)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--volume-rtol", type=float, default=DEFAULT_RTOL)
    p.add_argument("--moment-rtol", type=float, default=DEFAULT_RTOL)
    args = p.parse_args(argv)
    out = args.output
    try:
        if out.exists():
            raise ValueError("Choose a fresh output directory")
        result = analyze(
            json.loads(args.inventory.read_text(encoding="utf8")),
            volume_rtol=args.volume_rtol,
            moment_rtol=args.moment_rtol,
        )
        out.mkdir(parents=True)
        (out / "families.json").write_text(encode(result), encoding="utf8")
        _csv(
            out / "occurrences.csv",
            result["occurrences"],
            list(result["occurrences"][0]),
        )
        _csv(
            out / "families.csv",
            result["families"] + result["conflicts"],
            [
                "id",
                "count",
                "branches",
                "cross_branch",
                "max_relative_volume_difference",
                "max_relative_moment_differences",
                "review",
            ],
        )
    except (OSError, ValueError, KeyError, TypeError, np.linalg.LinAlgError) as exc:
        p.error(str(exc))
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
