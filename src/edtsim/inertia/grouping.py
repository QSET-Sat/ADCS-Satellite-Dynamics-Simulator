"""M2d.2. Pending assembly proposals from M2c geometry and M2d.1 families.

Branch-local bounding box proximity is evidence only. No physical ownership,
mass, or exclusions are inferred. IDs are local to this run.
"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import numpy as np
from . import families
from .cad import encode

GAPS = (0.05, 0.1, 1.0)
FRACTIONS = (0.33, 0.42, 0.67)


def _settings(values, span=False):
    a = sorted(set(map(float, values)))
    if (
        len(a) < 2
        or not np.isfinite(a).all()
        or a[0] < 0
        or (span and (a[0] == 0 or a[-1] > 1))
    ):
        raise ValueError(
            "Use at least two distinct nonnegative gaps and two span fractions in (0,1]"
        )
    return a


def _distance(box, boxes):
    delta = np.maximum(0, np.maximum(box[0] - boxes[:, 1], boxes[:, 0] - box[1]))
    return np.linalg.norm(delta, axis=1)


def _parts(adj, active):
    remaining = active.copy()
    groups = []
    for start in np.flatnonzero(active):
        if not remaining[start]:
            continue
        q = [int(start)]
        remaining[start] = False
        for i in q:
            near = np.flatnonzero(remaining & adj[i])
            remaining[near] = False
            q.extend(near.tolist())
        groups.append(tuple(sorted(q)))
    return sorted(groups, key=lambda g: (-len(g), g))


def _spatial(ids, boxes, gaps, fractions):
    """Sweep a single flattened branch. Memory is quadratic in branch size."""
    span = (boxes[:, 1] - boxes[:, 0]).max(axis=1)
    scale = float((boxes[:, 1].max(axis=0) - boxes[:, 0].min(axis=0)).max())
    dist = np.empty((len(ids), len(ids)))
    for i, box in enumerate(boxes):
        dist[i] = _distance(box, boxes)
    runs = []
    for gap in gaps:
        adj = dist <= gap
        for fraction in fractions + [None]:
            active = (
                span <= scale * fraction
                if fraction is not None
                else np.ones(len(ids), bool)
            )
            parts = _parts(adj, active)
            # Restore one held solid at a time to identify direct bridges.
            owner = np.full(len(ids), -1)
            for j, g in enumerate(parts):
                owner[list(g)] = j
            held = {}
            for i in np.flatnonzero(~active):
                targets = np.unique(owner[active & adj[i]]).tolist()
                held[ids[i]] = targets
            runs.append((gap, fraction, parts, held))
    return scale, runs


def propose(inventory, report, *, gaps_mm=GAPS, span_fractions=FRACTIONS):
    gaps = _settings(gaps_mm)
    fractions = _settings(span_fractions, True)
    # Recheck family membership, source key and checksum before joining by ID.
    expected = families.analyze(
        inventory, volume_rtol=report["volume_rtol"], moment_rtol=report["moment_rtol"]
    )
    if report != expected:
        raise ValueError(
            "Family report differs from this M2c run. Regenerate M2d.1 locally."
        )
    rows = {r["id"]: r for r in inventory["rows"]}
    ledger = {}
    branches = defaultdict(list)
    shells = defaultdict(list)
    boxes = {}
    groups = []
    sweeps = []
    for f in report["occurrences"]:
        uid = f["id"]
        r = rows[uid]
        b = r["bounds_m"]
        if b is not None:
            box = np.asarray(b, dtype=float) * 1000
            if (
                box.shape != (2, 3)
                or not np.isfinite(box).all()
                or np.any(box[0] > box[1])
            ):
                raise ValueError("Malformed bounds for " + uid)
            boxes[uid] = box
        entry = {
            k: f[k]
            for k in (
                "id",
                "branch",
                "family_id",
                "conflict_id",
                "label",
                "source_status",
            )
        }
        entry.update(proposal=None, reason="unresolved", nearby=[], review="PENDING")
        ledger[uid] = entry
        if r["kind"] == "SOLID":
            branches[f["branch"]].append(uid)
        else:
            shells[(f["branch"], r["kind"], f["label"] or uid)].append(uid)

    def add(members, method, name, changes=None):
        gid = f"A{len(groups)+1:04d}"
        for uid in members:
            if ledger[uid]["proposal"]:
                raise ValueError("Duplicate proposal membership")
            ledger[uid].update(proposal=gid, reason=method)
        groups.append(
            dict(
                id=gid,
                method=method,
                name=name,
                count=len(members),
                members=members,
                flagged=sum(
                    rows[k]["status"] not in ("ok", "non_solid") for k in members
                ),
                changed_runs=changes,
                review="PENDING",
            )
        )
        return gid

    for branch, ids in sorted(branches.items()):
        path = rows[ids[0]]["path"]
        name = path[min(len(path) - 1, 1)]["occurrence"]
        if any(len(rows[k]["path"]) > 2 for k in ids):
            add(ids, "cad_hierarchy", name)
            continue
        if len(ids) == 1:
            ledger[ids[0]]["reason"] = "individual"
            continue
        for k in ids:
            if k not in boxes:
                ledger[k]["reason"] = "missing_bounds"
        ids = [k for k in ids if k in boxes]
        if not ids:
            continue
        scale, runs = _spatial(ids, np.array([boxes[k] for k in ids]), gaps, fractions)
        # Smallest gap and fraction form conservative cores. With relaxed
        # thresholds a core can grow or merge, never split.
        base = runs[0][2]
        core_ids = {}
        for g in base:
            if len(g) == 1:
                ledger[ids[g[0]]]["reason"] = "isolated"
                continue
            changed = [
                i
                for i, (_, frac, parts, _) in enumerate(runs)
                if frac is not None and g not in parts
            ]
            gid = add([ids[i] for i in g], "spatial_core", branch, changed)
            for i in g:
                core_ids[i] = gid
        for i, k in enumerate(ids):
            if k not in runs[0][3]:
                continue
            hits = set()
            bridge = False
            for _, _, parts, held in runs:
                if k in held:
                    bridge |= len(held[k]) >= 2
                    for j in held[k]:
                        hits.update(core_ids.get(t, ids[t]) for t in parts[j])
            ledger[k].update(
                reason=(
                    "bridge"
                    if bridge
                    else (
                        "span_sensitive"
                        if any(
                            k not in h and frac is not None for _, frac, _, h in runs
                        )
                        else "long_span"
                    )
                ),
                nearby=sorted(hits),
            )
        # Retain exact partitions compactly. Member indices refer to this branch.
        partitions = []
        settings = []
        for gap, frac, parts, held in runs:
            if parts not in partitions:
                partitions.append(parts)
            settings.append(
                dict(
                    gap_mm=gap,
                    span_fraction=frac,
                    partition=partitions.index(parts),
                    held_targets=held,
                )
            )
        sweeps.append(
            dict(
                branch=branch,
                scale_mm=scale,
                ids=ids,
                settings=settings,
                partitions=partitions,
            )
        )

    # Shell batches remain separate even when next to a solid group.
    solid_ids = [k for k in boxes if rows[k]["kind"] == "SOLID"]
    solid_boxes = np.array([boxes[k] for k in solid_ids])
    for (_, kind, label), ids in sorted(shells.items()):
        add(
            ids,
            "surface_review" if kind in ("SHELL", "FACE") else "other_review",
            label,
        )
        for k in ids:
            if k in boxes and solid_ids:
                near = np.flatnonzero(_distance(boxes[k], solid_boxes) <= gaps[0])
                ledger[k]["nearby"] = sorted(
                    {ledger[solid_ids[i]]["proposal"] or solid_ids[i] for i in near}
                )
    summary = dict(
        total=len(rows),
        proposals=len(groups),
        methods=Counter(g["method"] for g in groups),
        reasons=Counter(e["reason"] for e in ledger.values()),
        unassigned=sum(e["proposal"] is None for e in ledger.values()),
    )
    return dict(
        schema=1,
        stage="M2d.2",
        source_key=inventory["key"],
        rows_sha256=inventory["checksum"],
        volume_rtol=report["volume_rtol"],
        moment_rtol=report["moment_rtol"],
        gaps_mm=gaps,
        span_fractions=fractions,
        summary=summary,
        proposals=groups,
        occurrences=list(ledger.values()),
        sweeps=sweeps,
    )


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path)
    p.add_argument("families", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--gaps-mm", type=float, nargs="+", default=GAPS)
    p.add_argument("--span-fractions", type=float, nargs="+", default=FRACTIONS)
    args = p.parse_args(argv)
    try:
        out = args.output
        if out.exists():
            raise ValueError("Choose a fresh output directory")
        result = propose(
            json.loads(args.inventory.read_text(encoding="utf8")),
            json.loads(args.families.read_text(encoding="utf8")),
            gaps_mm=args.gaps_mm,
            span_fractions=args.span_fractions,
        )
        out.mkdir(parents=True)
        sensitivity = []
        for sweep in result["sweeps"]:
            for index, setting in enumerate(sweep["settings"]):
                parts = sweep["partitions"][setting["partition"]]
                fraction = setting["span_fraction"]
                sensitivity.append(
                    dict(
                        branch=sweep["branch"],
                        run=index,
                        gap_mm=setting["gap_mm"],
                        max_span_mm=(
                            sweep["scale_mm"] * fraction
                            if fraction is not None
                            else "unfiltered"
                        ),
                        components=len(parts),
                        largest=max(map(len, parts), default=0),
                        held=len(setting["held_targets"]),
                        changed_proposals=(
                            [
                                p["id"]
                                for p in result["proposals"]
                                if p["method"] == "spatial_core"
                                and p["name"] == sweep["branch"]
                                and index in p["changed_runs"]
                            ]
                            if fraction is not None
                            else "diagnostic only"
                        ),
                    )
                )
        families._csv(
            out / "sensitivity.csv",
            sensitivity,
            [
                "branch",
                "run",
                "gap_mm",
                "max_span_mm",
                "components",
                "largest",
                "held",
                "changed_proposals",
            ],
        )
        (out / "groups.json").write_text(encode(result), encoding="utf8")
        families._csv(
            out / "proposals.csv",
            result["proposals"],
            ["id", "method", "name", "count", "flagged", "changed_runs", "review"],
        )
        families._csv(
            out / "membership.csv",
            result["occurrences"],
            list(result["occurrences"][0]),
        )
        families._csv(
            out / "exceptions.csv",
            [
                x
                for x in result["occurrences"]
                if not x["proposal"]
                or x["conflict_id"]
                or x["source_status"] not in ("ok", "non_solid")
            ],
            list(result["occurrences"][0]),
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        p.error(str(exc))
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
