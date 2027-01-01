import csv
import json
import hashlib
import numpy as np
import pytest
from edtsim.inertia import families as f


def solid(i, v=1.0, j=None):
    return dict(
        id=f"STEP-1/{i}",
        volume_m3=v,
        kind="SOLID",
        status="ok",
        inertia_centroid_m5=(
            np.diag([2.0, 3.0, 4.0]) if j is None else np.array(j)
        ).tolist(),
    )


def source(*rows):
    return dict(
        key={"schema": 1},
        rows=list(rows),
        checksum=hashlib.sha256(f.encode(list(rows)).encode()).hexdigest(),
    )


def test_rotation_translation_and_branch():
    q = np.array([[0.6, -0.8, 0], [0.8, 0.6, 0], [0, 0, 1.0]])
    a = solid(1)
    b = solid(2, j=q @ np.diag([2.0, 3.0, 4.0]) @ q.T)
    b.update(centroid_m=[1, 2, 3])
    report = f.analyze(source(a, b))
    assert report["summary"]["cross_branch_families"] == 1
    assert report["families"][0]["review"] == "PENDING"
    assert all(x["classification"] == "candidate" for x in report["occurrences"])


def test_chain():
    rows = [solid(i, v) for i, v in enumerate([1.0, 1.009, 1.018])]
    r = f.analyze(source(*rows), volume_rtol=0.01)
    assert not r["families"] and r["summary"]["ambiguous"] == 3
    assert all(x["family_id"] is None for x in r["occurrences"])
    assert r["conflicts"][0]["max_relative_volume_difference"] > 0.01


def test_distinct_moments_equal_volume():
    assert (
        f.analyze(source(solid(1), solid(2, j=np.diag([2.1, 3, 4]))))["summary"][
            "singleton"
        ]
        == 2
    )


def test_order():
    rows = [solid(i, v) for i, v in enumerate([1.0, 2.0, 1.0, 2.0, 3.0])]
    a, b = [f.analyze(source(*seq)) for seq in (rows, rows[::-1])]
    assert a["families"] == b["families"] and a["occurrences"] == b["occurrences"]
    assert len(a["families"]) == 2


def test_boundary():
    data = source(solid(1, 0.75), solid(2))
    assert f.analyze(data, volume_rtol=0.25)["summary"]["candidate"] == 2
    assert f.analyze(data, volume_rtol=0.249)["summary"]["candidate"] == 0


@pytest.mark.parametrize("t", [-1, 1, float("inf"), float("nan")])
def test_bad_tolerance(t):
    with pytest.raises(ValueError):
        f.analyze(source(solid(1)), moment_rtol=t)


def test_skipped():
    rows = [dict(id=str(i), status=s) for i, s in enumerate(sorted(f.SKIPPED))]
    r = f.analyze(source(*rows))
    assert r["summary"]["ineligible"] == len(rows)
    assert all(x["family_id"] is None for x in r["occurrences"])


@pytest.mark.parametrize(
    "j",
    [
        np.diag([1, 2, 4]),
        np.diag([0, 2, 2]),
        np.eye(2),
        [[1, 1, 0], [0, 1, 0], [0, 0, 1]],
    ],
)
def test_bad_tensor(j):
    with pytest.raises(ValueError):
        f.analyze(source(solid(1, j=j)))


def test_bad_volume():
    with pytest.raises(ValueError):
        f.analyze(source(solid(1, 0)))


def test_duplicate():
    with pytest.raises(ValueError, match="duplicate"):
        f.analyze(source(solid(1), solid(1)))


def test_checksum():
    data = source(solid(1))
    data["rows"][0]["volume_m3"] = 2
    with pytest.raises(ValueError, match="checksum"):
        f.analyze(data)


def test_cli(tmp_path):
    path = tmp_path / "inventory.json"
    a = solid(1)
    a["source"] = [dict(name="=unsafe")]
    path.write_text(json.dumps(source(a, solid(2))))
    out = tmp_path / "out"
    argv = [str(path), "-o", str(out)]
    f.main(argv)
    assert json.loads((out / "families.json").read_text())["summary"]["families"] == 1
    with (out / "occurrences.csv").open() as fp:
        assert next(csv.DictReader(fp))["label"] == "'=unsafe"
    assert (out / "families.csv").is_file()
    with pytest.raises(SystemExit):
        f.main(argv)
