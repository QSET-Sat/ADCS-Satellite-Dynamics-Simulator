"""Static M2e invariants, typed inputs, CLI and M2b replay."""

import csv
import json
from pathlib import Path
import runpy

import numpy as np
import pytest
from edtsim.inertia import deployment as d, mass, scenario, sweeps

synthetic = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "examples" / "m2e_demo.py")
)["synthetic"]
J = "inertia_about_system_com_B_kgm2"
JR = "inertia_about_reference_B_kgm2"
C = "com_from_reference_B_m"


def test_independent_straight_reference_and_frame():
    model, p = synthetic()
    sc, report = d.evaluate(model, p)
    np.testing.assert_allclose(
        report["frame"]["bus_com_from_reference_B_m"], [0.01, 0, -0.1]
    )
    np.testing.assert_allclose(sc.model["tether"]["attach_B_m"], [-0.01, 0, -0.22])
    np.testing.assert_allclose(sc.model["wound_geometry"]["com_B_m"], [-0.01, 0, -0.2])
    for row in report["cases"][:5]:
        f = row["deployment_fraction"]
        z = -0.32 - 5 * f
        np.testing.assert_allclose(
            row[C], [0.03 / 3.6, 0, (-0.45 - 0.03 * (1 - f) + 0.1 * f * z) / 3.6]
        )
        # Independent integral of z^2 and radial contributions about the ADCS origin.
        coil = 0.1 * (1 - f)
        rod = 0.1 * f
        expected = np.array(model["fixed_hardware"]["inertia_origin_B_kg_m2"])
        perp = coil * (
            0.3**2 + (0.01**2 + 0.03**2) / 4 + 0.02**2 / 12
        ) + rod * (z * z + (f * 10) ** 2 / 12)
        expected += np.diag([perp, perp, coil * (0.01**2 + 0.03**2) / 2])
        np.testing.assert_allclose(row[JR], expected, atol=1e-14)
        assert "end_mass" not in row["component_masses_kg"]
        assert row["mass_kg"] == pytest.approx(3.6)


def test_wound_cad_stowed_matches_inventory():
    model, p = synthetic("CAD_STOWED")
    _, report = d.evaluate(model, p)
    stowed = report["cases"][0]
    for a, b in [
        (C, "com_B_m"),
        (J, "inertia_com_B_kg_m2"),
        (JR, "inertia_origin_B_kg_m2"),
    ]:
        np.testing.assert_allclose(stowed[a], model["inventory_total"][b], atol=1e-14)
    for row in report["cases"]:
        assert row["mass_kg"] == pytest.approx(3.6)
        assert row["component_masses_kg"].get("wound_tether", 0) == pytest.approx(
            0.1 * (1 - row["deployment_fraction"])
        )
    for key in (C, J, JR):
        np.testing.assert_allclose(
            report["cases"][4][key], d.evaluate(*synthetic())[1]["cases"][4][key]
        )


def test_no_tether(tmp_path):
    model, p = synthetic("NONE")
    assert d.wizard(model) == p
    sc, r = d.evaluate(model, p)
    assert sc is None and len(r["cases"]) == 1
    np.testing.assert_allclose(
        r["cases"][0][JR], model["inventory_total"]["inertia_origin_B_kg_m2"]
    )
    d.export(sc, r, tmp_path / "fixed")
    assert not (tmp_path / "fixed" / "scenario.json").exists()
    with pytest.raises(ValueError):
        d.evaluate(model, dict(p, length_m=10))


@pytest.mark.parametrize("tip", [0, 0.25])
def test_two_unequal_segments_match_straight(tip):
    model, p = synthetic()
    if tip:
        p.update(end_mass_kg=tip, end_stowed_B_m=[0, 0, -0.3])
    case = p["sweeps"][1]["cases"][0]
    case.update(
        nodes_B_m=[[0, 0, -0.32], [0, 0, -2.32], [0, 0, -10.32]],
        reference_lengths_m=[2, 8],
    )
    rows = d.evaluate(model, p)[1]["cases"]
    for k in (C, J, JR):
        np.testing.assert_allclose(rows[-1][k], rows[-2][k], atol=1e-14)
    assert rows[-1]["mass_kg"] == pytest.approx(3.6 + tip)
    assert rows[-1][C][2] == pytest.approx((-0.45 - 0.532 - 10.32 * tip) / (3.6 + tip))
    assert rows[0][C][2] == pytest.approx((-0.48 - 0.30 * tip) / (3.6 + tip))


def test_wire_conversions():
    assert d.mass_per_length(dict(mass_kg=0.1), 10) == pytest.approx(0.01)
    assert d.mass_per_length(dict(linear_density_kg_per_m=0.01), 10) == pytest.approx(
        0.01
    )
    assert d.mass_per_length(
        dict(diameter_m=0.002, density_kg_m3=1000), 10
    ) == pytest.approx(0.001 * np.pi)


@pytest.mark.parametrize(
    "fault",
    [
        "stale",
        "duplicate",
        "wrong_role",
        "subtotal",
        "source",
        "direction",
        "negative_tip",
        "tip_without_position",
        "wire_twice",
        "winding_tensor",
        "exit",
        "segment",
        "oversize",
        "winding_axis",
    ],
)
def test_invalid_inputs(fault):
    model, p = synthetic()
    a = model["components"][0]
    if fault == "stale":
        p["model_sha256"] = "old"
    if fault == "duplicate":
        a["membership"]["covered"] = ["ADCS"]
    if fault == "wrong_role":
        a["role"] = "wound_tether"
    if fault == "subtotal":
        model["fixed_hardware"]["mass_kg"] += 1
    if fault == "source":
        model["mass_by_source_kg"] = {}
    if fault == "direction":
        p["sweeps"][0]["direction_B"] = [0, 0, 0]
    if fault == "negative_tip":
        p["end_mass_kg"] = -1
    if fault == "tip_without_position":
        p["end_mass_kg"] = 0.1
    if fault == "wire_twice":
        p["wire"]["linear_density_kg_per_m"] = 0.01
    if fault == "winding_tensor":
        p["winding"]["inertia_com_B_kgm2"] = np.eye(3).tolist()
    if fault == "exit":
        p["exit_B_m"] = [0, 0, 0]
    if fault == "segment":
        p["sweeps"][1]["cases"][0]["reference_lengths_m"] = [1, 1]
    if fault == "winding_axis":
        p["winding"]["axis_B"] = [0, 0, 0]
    if fault != "stale":
        p["model_sha256"] = mass.fingerprint(model)
    with pytest.raises(ValueError):
        d.evaluate(model, p, max_cases=5 if fault == "oversize" else 2000)


def test_grid_rebuilds_wire_and_locks_hardware():
    model, p = synthetic()
    grid = dict(
        id="study",
        kind="design_grid",
        axes={"tether.length_m": [10, 20]},
        fractions=[0, 1],
        direction_B=[1, 0, 0],
        provenance=p["provenance"],
    )
    p["sweeps"] = [grid]
    rows = d.evaluate(model, p)[1]["cases"]
    assert [r["mass_kg"] for r in rows] == pytest.approx([3.6, 3.6, 3.7, 3.7])
    grid["axes"] = {"spool_hardware.mass_kg": [2]}
    with pytest.raises(ValueError, match="CAD-owned"):
        d.evaluate(model, p)


def test_cad_cannot_add_second_wire():
    model, p = synthetic("CAD_STOWED")
    p["wire"] = dict(mass_kg=0.1)
    with pytest.raises(ValueError, match="unexpected"):
        d.evaluate(model, p)


@pytest.mark.parametrize("mode", ["MEASUREMENTS", "CAD_STOWED"])
def test_wizard_round_trip(mode, tmp_path, monkeypatch):
    model, _ = synthetic(mode)
    values = ["10"]
    if mode == "MEASUREMENTS":
        values += ["", ".1", ".01 .03 .02", "0 0 1", ""]
    answers = iter(values + ["0 0 -.32", "0 0 -1", "", "synthetic test"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    src = tmp_path / "in.json"
    src.write_text(json.dumps(model))
    params = tmp_path / "params.json"
    out = tmp_path / "result"
    d.main(["wizard", str(src), "-o", str(params)])
    d.main(["check", str(src), str(params)])
    assert not out.exists()
    d.main(["build", str(src), str(params), "-o", str(out)])
    with (out / "deployment.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 5
    assert float(rows[-1]["deployed_kg"]) == pytest.approx(0.1)
    assert float(rows[-1]["deployed_length_m"]) == 10
    assert float(rows[0]["wound_kg"]) == pytest.approx(0.1)
    with pytest.raises(SystemExit):
        d.main(["build", str(src), str(params), "-o", str(out)])


def test_replay_and_bent_csv(tmp_path):
    sc, r = d.evaluate(*synthetic())
    out = tmp_path / "replay"
    d.export(sc, r, out)
    replay = sweeps.run_sweeps(scenario.load_scenario(out / "scenario.json"))
    for row, case in zip(r["cases"], replay):
        np.testing.assert_allclose(row[J], case[J])
        np.testing.assert_allclose(row["com_B_m"], case["com_B_m"])
    with (out / "deployment.csv").open() as f:
        assert float(list(csv.DictReader(f))[-1]["deployed_kg"]) == pytest.approx(0.1)
    np.testing.assert_allclose(
        r["cases"][-1][C],
        [(0.03 + 0.125) / 3.6, 0, (-0.45 - 0.05 * (2.82 + 5.32)) / 3.6],
    )
