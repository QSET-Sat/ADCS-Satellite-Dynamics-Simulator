import csv, json
import pytest
from edtsim.inertia import review as r


@pytest.fixture
def folder(tmp_path):
    source = tmp_path / "groups.json"
    rows = []
    for i in range(5):
        rows.append(
            dict(
                id=f"STEP-1/{i}",
                proposal="A1" if i < 3 else None,
                source_status=["ok", "ok", "invalid_solid", "ok", "non_solid"][i],
                label="=unsafe" if i == 0 else "test",
                family_id=None,
                conflict_id=None,
                nearby=[],
                reason="spatial_core" if i < 3 else "individual",
            )
        )
    d = dict(
        stage="M2d.2",
        schema=1,
        summary=dict(total=5),
        source_key={},
        rows_sha256="src",
        occurrences=rows,
        proposals=[
            dict(
                id="A1",
                members=[x["id"] for x in rows[:3]],
                count=3,
                method="spatial_core",
                flagged=1,
                changed_runs=[],
            )
        ],
    )
    source.write_text(json.dumps(d))
    path = tmp_path / "review"
    r.init(source, path)
    return path


def edit(path, fn, change):
    with (path / fn).open(encoding="utf-8-sig", newline="") as fp:
        rows = list(csv.DictReader(fp))
    change(rows)
    r._write(path / fn, rows)


def complete(path):
    def fill(rows):
        for x in rows:
            x["Action"] = "GROUP" if x["Review ID"] in ("A1", "STEP-1/3") else "COVER"
            x["Group name"] = "Board"
            x["Reason"] = "Weighed together"

    edit(path, r.MAIN, fill)


def test_draft(folder):
    result = r.check(folder)
    assert len(result["summary"]["pending_review_ids"]) == 4
    assert result["status"] == "PENDING"
    assert "'=unsafe" in (folder / r.DETAIL).read_text()
    with pytest.raises(SystemExit):
        r.main(["build", str(folder), "-o", str(folder / "out")])
    assert not (folder / "out").exists()


def test_merge_split(folder):
    complete(folder)
    assert len(r.check(folder)["groups"]["Board"]["members"]) == 3
    edit(
        folder,
        r.DETAIL,
        lambda rows: rows[0].update({"Action": "GROUP", "Group name": "Rail"}),
    )
    edit(folder, r.MAIN, lambda rows: rows.reverse())
    result = r.check(folder)
    assert result["status"] == "REVIEWED"
    assert result["groups"]["Rail"]["members"] == ["STEP-1/0"]
    assert len(result["groups"]["Board"]["covered"]) == 2


@pytest.mark.parametrize("action", ["HOLD", "REJECT"])
def test_pending(folder, action):
    complete(folder)
    edit(folder, r.DETAIL, lambda rows: rows[1].update(Action=action, Reason="Verify"))
    assert r.check(folder)["summary"]["pending_review_ids"] == ["A1"]


@pytest.mark.parametrize(
    "change",
    [
        lambda a: a.pop(),
        lambda a: a.append(a[0]),
        lambda a: a[0].update(Count="8"),
        lambda a: a[0].update(Run="old"),
        lambda a: a[0].update(Action="APPROVE"),
        lambda a: a[0].update(Action="GROUP"),
        lambda a: a[0].update(Action="EXCLUDE"),
        lambda a: a[0].update(
            {"Action": "COVER", "Group name": "missing", "Reason": "source"}
        ),
    ],
)
def test_reject(folder, change):
    edit(folder, r.MAIN, change)
    with pytest.raises(ValueError):
        r.check(folder)


@pytest.mark.parametrize("index", [1, 3])
def test_invalid_geometry(folder, index):
    complete(folder)
    edit(folder, r.MAIN, lambda a: a[index].update(Action="GROUP"))
    with pytest.raises(ValueError, match="cannot use"):
        r.check(folder)


def test_exclude_override(folder):
    complete(folder)

    def modify(a):
        a[1].update({"Action": "OVERRIDE", "Group name": "Tip", "Reason": "Measured"})
        a[3].update({"Action": "EXCLUDE", "Group name": "", "Reason": "Cosmetic"})

    edit(folder, r.MAIN, modify)
    r.main(["check", str(folder)])
    args = ["build", str(folder), "-o", str(folder / "output.json")]
    r.main(args)
    assert (
        json.loads((folder / "output.json").read_text())["groups"]["Tip"]["method"]
        == "OVERRIDE"
    )
    with pytest.raises(SystemExit):
        r.main(args)
