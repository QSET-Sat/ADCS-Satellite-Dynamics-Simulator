import csv
import hashlib
import json
import pytest
from edtsim.inertia import families, grouping as g
from edtsim.inertia.cad import encode


def part(i, x=0, w=1, branch=1):
    return dict(
        id=f"STEP-1/{branch}.{i}",
        path=[dict(occurrence="root"), dict(occurrence="compound")],
        source=[dict(name="duplicate")],
        kind="SOLID",
        status="ok",
        volume_m3=1,
        inertia_centroid_m5=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        bounds_m=[[x / 1000, 0, 0], [(x + w) / 1000, 0.001, 0.001]],
    )


def data(*rows):
    inv = dict(
        key=dict(schema=1),
        rows=list(rows),
        checksum=hashlib.sha256(encode(rows).encode()).hexdigest(),
    )
    return inv, families.analyze(inv)


def run(*rows, **kw):
    return g.propose(*data(*rows), **kw)


def test_bridge():
    r = run(part(1), part(2, 1), part(3, 9), part(4, 10), part(5, 2, 7))
    assert [p["count"] for p in r["proposals"]] == [2, 2]
    bridge = r["occurrences"][-1]
    assert bridge["reason"] == "bridge" and bridge["proposal"] is None
    assert len(bridge["nearby"]) == 2
    assert len(set(x["family_id"] for x in r["occurrences"])) == 1


def test_growth():
    r = run(part(1), part(2, 1), part(3, 2, 3), part(4, 7))
    assert r["occurrences"][2]["reason"] == "span_sensitive"
    assert r["proposals"][0]["changed_runs"]


def test_gap():
    r = run(part(1), part(2, 1), part(3, 2.4), part(4, 10))
    assert r["proposals"][0]["count"] == 2
    assert len(r["proposals"][0]["changed_runs"]) == 3


def test_hierarchy():
    a, b = part(1), part(2, 100)
    for i, x in enumerate([a, b]):
        x["id"] = f"STEP-1/1/{i}"
        x["path"].append(dict(occurrence="child"))
    r = run(a, b, part(3, branch=2))
    assert r["proposals"][0]["method"] == "cad_hierarchy"
    assert r["proposals"][0]["count"] == 2
    assert r["summary"]["unassigned"] == 1


def test_shells():
    a, b = part(1), part(2)
    for x in [a, b]:
        x.update(kind="SHELL", status="non_solid")
    r = run(a, b, part(3, branch=2))
    assert r["proposals"][0]["method"] == "surface_review"
    assert r["occurrences"][0]["nearby"] == ["STEP-1/2.3"]
    assert all(x["review"] == "PENDING" for x in r["occurrences"])


def test_missing():
    x = part(1)
    x.update(status="invalid_solid", bounds_m=None)
    r = run(x, part(2))
    assert r["occurrences"][0]["reason"] == "missing_bounds"


def test_invalid_bounds():
    with pytest.raises(ValueError):
        run(part(1, w=-1))


@pytest.mark.parametrize(
    "kw",
    [
        dict(gaps_mm=[0]),
        dict(gaps_mm=[-1, 1]),
        dict(span_fractions=[0, 0.4]),
        dict(span_fractions=[0.4, 1.2]),
        dict(gaps_mm=[1, float("nan")]),
    ],
)
def test_settings(kw):
    with pytest.raises(ValueError):
        run(part(1), **kw)


def test_stale():
    i, r = data(part(1))
    r["occurrences"][0]["family_id"] = "F0001"
    with pytest.raises(ValueError, match="Family report"):
        g.propose(i, r)


def test_order():
    rows = [part(1), part(2, 1), part(3, 10)]
    for key in ["proposals", "occurrences", "sweeps"]:
        assert run(*rows)[key] == run(*reversed(rows))[key]


def test_cli(tmp_path):
    inv, rep = data(part(1))
    a, b, o = [tmp_path / k for k in ("a", "b", "out")]
    a.write_text(json.dumps(inv))
    b.write_text(json.dumps(rep))
    args = [str(a), str(b), "-o", str(o)]
    g.main(args)
    assert json.loads((o / "groups.json").read_text())["summary"]["total"] == 1
    with (o / "exceptions.csv").open() as f:
        assert len(list(csv.DictReader(f))) == 1
    with pytest.raises(SystemExit):
        g.main(args)
