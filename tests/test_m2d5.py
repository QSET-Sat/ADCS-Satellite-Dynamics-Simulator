"""Independent static checks in SI units plus the M2d.5 CLI contract."""

import json
import numpy as np
import pytest

from edtsim.inertia import spacecraft as s


@pytest.fixture
def data():
    def part(name, mass, xyz, source):
        return dict(
            name=name,
            mass_kg=mass,
            com_m=xyz,
            inertia_com_kg_m2=np.zeros((3, 3)).tolist(),
            method="CUSTOM",
            source=source,
            notes="",
            membership=dict(method="OVERRIDE", members=[name], covered=[]),
        )

    return dict(
        schema=1,
        stage="M2d.4",
        frame="CAD",
        status="COMPLETE",
        source_key={},
        review_sha256="review",
        rows_sha256="abc",
        pending_review_ids=[],
        missing_masses=[],
        excluded=[],
        assigned_mass_kg=4.0,
        groups=[
            part("ADCS", 2.0, [5, 2, 1], "MEASURED - scale"),
            part("Legacy Spool", 1.0, [7, 2, 1], "estimated: proxy"),
            part("Wire", 1.0, [5, 4, 1], "supplier"),
        ],
    )


@pytest.fixture
def cfg():
    return dict(
        schema=1,
        review_sha256="review",
        reference="ADCS",
        hardware="Legacy Spool",
        tether="CAD_STOWED",
        wound="Wire",
    )


def test_off_axis_points(data, cfg):
    model = s.calculate(data, cfg)
    total = model["inventory_total"]
    assert model["frame"]["origin_CAD_m"] == [5, 2, 1]
    assert model["components"][0]["com_B_m"] == [0, 0, 0]
    assert total["com_B_m"] == [0.5, 0.5, 0]
    np.testing.assert_allclose(total["inertia_origin_B_kg_m2"], np.diag([4, 4, 8]))
    np.testing.assert_allclose(
        total["inertia_com_B_kg_m2"], [[3, 1, 0], [1, 3, 0], [0, 0, 6]]
    )
    np.testing.assert_allclose(total["principal_moments_kg_m2"], [2, 4, 6])
    q = np.array(total["principal_axes_B_columns"])
    assert np.linalg.det(q) == pytest.approx(1)
    np.testing.assert_allclose(q.T @ q, np.eye(3), atol=1e-14)
    assert model["fixed_hardware"]["mass_kg"] == 3
    assert model["mass_by_source_kg"] == {
        "MEASURED": 2,
        "ESTIMATED": 1,
        "UNCLASSIFIED": 1,
    }
    assert all(s.diagnostics(model)["checks"].values())


def test_intrinsic_and_origin_invariance(data, cfg):
    data["groups"][1]["inertia_com_kg_m2"] = [[2, 0.25, 0], [0.25, 2, 0], [0, 0, 3]]
    original = s.calculate(data, cfg)["inventory_total"]
    assert original["inertia_com_B_kg_m2"][0][1] == 1.25
    for part in data["groups"]:
        part["com_m"] = (np.array(part["com_m"]) + 1e6).tolist()
    assert s.calculate(data, cfg)["inventory_total"] == original


@pytest.mark.parametrize(
    "bad",
    [
        dict(hardware="ADCS"),
        dict(wound="Legacy Spool"),
        dict(reference="wrong"),
        dict(review_sha256="stale"),
        dict(tether="NONE"),
        dict(tether="unknown"),
    ],
)
def test_wrong_setup(data, cfg, bad):
    with pytest.raises(ValueError):
        s.calculate(data, {**cfg, **bad})


@pytest.mark.parametrize(
    "field,bad",
    [
        ("mass_kg", -1),
        ("mass_kg", 2.5),
        ("com_m", [1, 2]),
        ("inertia_com_kg_m2", np.diag([1, 1, 4]).tolist()),
        ("source", ""),
    ],
)
def test_invalid_group(data, cfg, field, bad):
    data["groups"][0][field] = bad
    with pytest.raises(ValueError):
        s.calculate(data, cfg)


def test_duplicate(data, cfg):
    data["groups"][2]["membership"]["members"] = ["ADCS"]
    with pytest.raises(ValueError, match="Repeated"):
        s.calculate(data, cfg)


@pytest.mark.parametrize(
    "answers,mode",
    [
        (["", "1", ""], "MEASUREMENTS"),
        (["", "2", "", "Wire"], "CAD_STOWED"),
        (["bad", "", "4", "3"], "NONE"),
    ],
)
def test_wizard(monkeypatch, data, answers, mode):
    it = iter(answers)
    monkeypatch.setattr("builtins.input", lambda p: next(it))
    cfg = s.wizard(data)
    assert cfg["tether"] == mode
    assert ("hardware" in cfg) == (mode != "NONE")
    if mode != "CAD_STOWED":
        assert s.calculate(data, cfg)["fixed_hardware"]["mass_kg"] == 4


def test_unassigned_folder(data, tmp_path, monkeypatch, capsys):
    data.update(
        status="PENDING",
        missing_masses=[g["name"] for g in data["groups"]],
        groups=[],
        assigned_mass_kg=0,
    )
    monkeypatch.setattr(s.mass, "check", lambda folder: data)
    monkeypatch.setattr("builtins.input", lambda p: "3" if "Tether" in p else "")
    s.main(["wizard", str(tmp_path)])
    assert list(tmp_path.iterdir()) == []
    setup = str(tmp_path / "setup.json")
    s.main(["wizard", str(tmp_path), "-o", setup])
    s.main(["check", str(tmp_path), setup])
    assert "Build pending" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        s.main(["build", str(tmp_path), setup, "-o", str(tmp_path / "result")])
    assert not (tmp_path / "result").exists()


def test_cli(tmp_path, data, cfg):
    a = tmp_path / "mass.json"
    a.write_text(json.dumps(data))
    b = tmp_path / "setup.json"
    b.write_text(json.dumps(cfg))
    result = tmp_path / "result"
    cmd = ["build", str(a), str(b), "-o", str(result)]
    s.main(cmd)
    assert {p.name for p in result.iterdir()} == {
        "spacecraft_mass_model.json",
        "validation.json",
        "component_properties.csv",
        "mass_properties_report.md",
    }
    with pytest.raises(SystemExit):
        s.main(cmd)
    data["pending_review_ids"] = ["A0001"]
    a.write_text(json.dumps(data))
    with pytest.raises(SystemExit):
        s.main(["check", str(a), str(b)])
