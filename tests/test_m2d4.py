import csv
import json

import numpy as np
import pytest

from edtsim.inertia import mass as m, review


def setup_case(tmp_path, extra="EXCLUDE", method="GROUP"):
    rows = [
        dict(
            id=str(i),
            status="ok" if i < 2 else "non_solid",
            kind="SOLID",
            centroid_m=[2 * i, 0, 0],
            volume_m3=1,
            inertia_centroid_m5=(np.eye(3) / 6).tolist(),
        )
        for i in range(3)
    ]
    inv = dict(rows=rows, checksum=m.fingerprint(rows), key=dict(schema=1))
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps(inv))
    src = tmp_path / "groups.json"
    data = dict(
        stage="M2d.2",
        schema=1,
        source_key=inv["key"],
        rows_sha256=inv["checksum"],
        summary=dict(total=3),
        proposals=[],
        occurrences=[
            dict(
                id=r["id"],
                source_status=r["status"],
                proposal=None,
                label="Cube",
                family_id=None,
                conflict_id=None,
                nearby=[],
                reason="individual",
            )
            for r in rows
        ],
    )
    src.write_text(json.dumps(data))
    folder = tmp_path / "review"
    review.init(src, folder)
    f = folder / review.MAIN
    with f.open(encoding="utf-8-sig") as handle:
        records = list(csv.DictReader(handle))
    for row in records:
        a = extra if row["Review ID"] == "2" else method
        row.update(
            {
                "Action": a,
                "Reason": "fixture",
                "Group name": "Pair" if a in ["COVER", "GROUP", "OVERRIDE"] else "",
            }
        )
    review._write(f, records)
    out = tmp_path / "mass"
    m.init(path, folder, out)
    return out


def put(out, method="MASS", value="6", **kwargs):
    p = out / m.SHEET
    with p.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    rows[0].update(Method=method, Value=value, Source="fixture")
    rows[0].update(kwargs)
    review._write(p, rows)


@pytest.mark.parametrize("method,v", [("MASS", "6"), ("DENSITY", "3")])
def test_two_cubes(tmp_path, method, v):
    out = setup_case(tmp_path)
    put(out, method, v)
    target = out / "inventory.json"
    cmd = ["build", str(out), "-o", str(target)]
    m.main(cmd)
    data = json.loads(target.read_text())
    assert data["assigned_mass_kg"] == 6 and len(data["excluded"]) == 1
    group = data["groups"][0]
    assert group["com_m"] == [1, 0, 0]
    np.testing.assert_allclose(group["inertia_com_kg_m2"], np.diag([1, 7, 7]))
    with pytest.raises(SystemExit):
        m.main(cmd)


def test_cover(tmp_path):
    out = setup_case(tmp_path, "COVER")
    put(out)
    assert m.check(out)["assigned_mass_kg"] == 6
    put(out, "DENSITY")
    with pytest.raises(ValueError):
        m.check(out)


def test_override(tmp_path):
    out = setup_case(tmp_path, "COVER", "OVERRIDE")
    put(out)
    with pytest.raises(ValueError):
        m.check(out)
    params = dict(zip(m.COM + m.TENSOR, "1 2 3 2 2 2 -0.2 0 0".split()))
    put(out, "CUSTOM", **params)
    group = m.check(out)["groups"][0]
    assert group["inertia_com_kg_m2"][1][0] == -0.2
    assert group["com_m"] == [1, 2, 3]
    params["Izz_kg_m2"] = "9"
    put(out, "CUSTOM", **params)
    with pytest.raises(ValueError):
        m.check(out)


@pytest.mark.parametrize(
    "bad",
    [dict(Value=v) for v in ("nan", "inf", "0", "-1", "abc")]
    + [dict(Key="edited"), dict(Source=""), dict(X_m="2"), dict(Method="UNKNOWN")],
)
def test_bad_input(tmp_path, bad):
    out = setup_case(tmp_path)
    put(out, **bad)
    with pytest.raises(ValueError):
        m.check(out)


def test_pending(tmp_path):
    out = setup_case(tmp_path, "HOLD")
    assert m.check(out)["missing_masses"] == ["Pair"]
    put(out)
    assert m.check(out)["pending_review_ids"] == ["2"]
    with pytest.raises(SystemExit):
        m.main(["build", str(out), "-o", str(out / "result")])
    assert not (out / "result").exists()


def test_refresh(tmp_path):
    out = setup_case(tmp_path)
    put(out)
    source = tmp_path / "review"
    inv = tmp_path / "inventory.json"
    compiled = tmp_path / "reviewed.json"
    review.main(["build", str(source), "-o", str(compiled)])
    m.init(inv, compiled, tmp_path / "same", out)
    assert m.check(tmp_path / "same")["assigned_mass_kg"] == 6
    p = source / review.MAIN
    p.write_text(p.read_text().replace("EXCLUDE,,fixture", "COVER,Pair,fixture"))
    with pytest.raises(ValueError):
        m.check(out)
    m.init(inv, source, tmp_path / "changed", out)
    assert m.check(tmp_path / "changed")["missing_masses"] == ["Pair"]
    inv.write_text(inv.read_text().replace('"volume_m3": 1', '"volume_m3": 2'))
    with pytest.raises(ValueError, match="do not match"):
        m.check(tmp_path / "same")
