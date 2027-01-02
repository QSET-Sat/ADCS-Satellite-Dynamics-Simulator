"""M2e. Convert an M2d.5 export to static deployment snapshots and an M2b scenario."""

import argparse
import copy
import csv
import json
import math
from pathlib import Path
import tempfile

import numpy as np

from . import mass, spacecraft, scenario, sweeps
from .mission import MassComponent
from .primitives import parallel_axis_shift
from .scenario import _check_keys, _vector, _tensor, finite_number


def read(path):
    return json.loads(
        path.read_text(encoding="utf8"),
        object_pairs_hook=scenario._no_duplicate_keys,
        parse_constant=scenario._reject_nonfinite,
    )


def verify_export(model):
    """Recompute both M2d.5 subtotals before allocating any tether mass."""
    if model.get("stage") != "M2d.5" or model["schema"] != 1:
        raise ValueError("Expected spacecraft_mass_model.json from M2d.5")
    _vector(model["frame"]["origin_CAD_m"], "CAD origin")
    if not np.array_equal(_tensor(model["frame"]["R_BC"], "R_BC"), np.eye(3)):
        raise ValueError("Expected M2d.5 CAD-aligned axes")
    cfg = model["setup"]
    rows = model["components"]
    parts = {}
    seen = set()
    quality = {}
    for r in rows:
        name = r["name"]
        expected = (
            "deployment_hardware"
            if name == cfg.get("hardware")
            else ("wound_tether" if name == cfg.get("wound") else "fixed")
        )
        if name in parts or r["role"] != expected:
            raise ValueError(f"Duplicate or inconsistent mass ownership for {name}")
        source = r["source"].strip()
        match = spacecraft.QUALITY.match(source)
        label = match.group(1).upper() if match else "UNCLASSIFIED"
        if not source or label != r["quality"]:
            raise ValueError(f"Invalid mass source for {name}")
        quality[label] = quality.get(label, 0.0) + r["mass_kg"]
        membership = r["membership"]
        if not membership["members"]:
            raise ValueError("Empty group")
        for uid in membership["members"] + membership["covered"]:
            if uid in seen:
                raise ValueError("Duplicate occurrence " + uid)
            seen.add(uid)
        parts[name] = MassComponent(
            name,
            finite_number(r["mass_kg"], name, positive=True),
            _vector(r["com_B_m"], name),
            _tensor(r["inertia_com_B_kg_m2"], name),
        )
    if quality != model["mass_by_source_kg"]:
        raise ValueError("Inconsistent mass source totals")
    for r in model["excluded"]:
        if r["id"] in seen:
            raise ValueError("Repeated excluded occurrence")
        seen.add(r["id"])
    spacecraft.validate(
        dict(groups=rows, missing_masses=[], review_sha256=cfg["review_sha256"]), cfg
    )
    if np.any(parts[cfg["reference"]].com_B):
        raise ValueError("Reference group must be at the M2d.5 origin")
    fixed = [p for n, p in parts.items() if n != cfg.get("wound")]
    for key, values in [
        ("fixed_hardware", fixed),
        ("inventory_total", list(parts.values())),
    ]:
        computed = spacecraft.aggregate(values)
        for field in (
            "mass_kg",
            "com_B_m",
            "inertia_com_B_kg_m2",
            "inertia_origin_B_kg_m2",
        ):
            stored = np.asarray(model[key][field])
            if stored.shape != np.shape(computed[field]) or not np.allclose(
                stored, computed[field], rtol=1e-10, atol=1e-13
            ):
                raise ValueError(f"Inconsistent {key} {field}")
    return parts


def _local(x, origin):
    return (_vector(x, "reference-frame position") - origin).tolist()


def _component(p, origin):
    return dict(
        mass_kg=p.mass_kg,
        com_B_m=(p.com_B - origin).tolist(),
        inertia_com_B_kgm2=p.inertia_com_B.tolist(),
    )


def mass_per_length(spec, length):
    if set(spec) == {"mass_kg"}:
        return finite_number(spec["mass_kg"], "tether mass", positive=True) / length
    if set(spec) == {"linear_density_kg_per_m"}:
        return finite_number(
            spec["linear_density_kg_per_m"], "linear density", positive=True
        )
    _check_keys(spec, {"diameter_m", "density_kg_m3"}, set(), "solid round wire")
    radius = finite_number(spec["diameter_m"], "wire diameter", positive=True) / 2
    return (
        math.pi
        * radius**2
        * finite_number(spec["density_kg_m3"], "material density", positive=True)
    )


def compile_scenario(model, parts, params, rigid):
    origin = np.asarray(rigid["com_B_m"])
    cfg = model["setup"]
    hardware = parts[cfg["hardware"]]
    length = finite_number(params["length_m"], "length_m", positive=True)
    if cfg["tether"] == "CAD_STOWED":
        coil = parts[cfg["wound"]]
        winding = _component(coil, origin)
        density = coil.mass_kg / length
    else:
        density = mass_per_length(params["wire"], length)
        winding = copy.deepcopy(params["winding"])
        _check_keys(
            winding,
            {"r_inner_m", "r_outer_m", "width_m", "axis_B"},
            {"com_B_m"},
            "winding",
        )
        winding["com_B_m"] = _local(
            winding.get("com_B_m", hardware.com_B.tolist()), origin
        )
    tip = finite_number(params.get("end_mass_kg", 0), "end mass", nonnegative=True)
    if tip:
        if "end_stowed_B_m" not in params:
            raise ValueError("Positive end mass requires end_stowed_B_m")
        stowed = _local(params["end_stowed_B_m"], origin)
    else:
        if "end_stowed_B_m" in params:
            raise ValueError("Remove end_stowed_B_m for zero tip mass")
        stowed = [0.0, 0.0, 0.0]
    raw = dict(
        bus=dict(
            mass_kg=rigid["mass_kg"], inertia_com_B_kgm2=rigid["inertia_com_B_kg_m2"]
        ),
        spool_hardware=_component(hardware, origin),
        wound_geometry=winding,
        tether=dict(
            length_m=length,
            linear_density_kg_per_m=density,
            attach_B_m=_local(params["exit_B_m"], origin),
        ),
        end_mass=dict(mass_kg=tip, stowed_B_m=stowed),
    )
    scenario.validate_model_config(raw)
    runs = copy.deepcopy(params["sweeps"])
    if not isinstance(runs, list) or not runs:
        raise ValueError("Provide at least one sweep")
    ids = set()
    for run in runs:
        sid = run["id"]
        if (
            not isinstance(sid, str)
            or not sid
            or sid in ids
            or not all(x.isalnum() or x in "-_" for x in sid)
        ):
            raise ValueError("Invalid or duplicate sweep ID")
        ids.add(sid)
        if run["kind"] == "bent_cases":
            for case in run["cases"]:
                case["nodes_B_m"] = [_local(x, origin) for x in case["nodes_B_m"]]
        else:
            direction = _vector(run["direction_B"], "direction_B")
            if (
                not math.isfinite(np.linalg.norm(direction))
                or np.linalg.norm(direction) <= 1e-12
            ):
                raise ValueError("Enter a nonzero payout direction")
        if run["kind"] == "design_grid":
            allowed = {"end_mass.mass_kg"}
            if cfg["tether"] == "MEASUREMENTS":
                allowed.update(
                    (
                        "tether.length_m",
                        "tether.linear_density_kg_per_m",
                        "wound_geometry.r_inner_m",
                        "wound_geometry.r_outer_m",
                        "wound_geometry.width_m",
                    )
                )
            if set(run["axes"]) - allowed:
                raise ValueError("Grid changes CAD-owned properties")
            if not tip and any(run["axes"].get("end_mass.mass_kg", [])):
                raise ValueError(
                    "Set a positive baseline tip and its stowed position to sweep tip mass"
                )
    source = scenario.validate_provenance(params["provenance"], "provenance")
    return scenario.Scenario(
        "m2e",
        "Static deployment snapshots in rigid bus COM coordinates",
        source["revision"],
        source,
        {},
        raw,
        tuple(runs),
        "scenario.json",
    )


def evaluate(model, params, max_cases=2000):
    parts = verify_export(model)
    cfg = model["setup"]
    mode = cfg["tether"]
    required = {"schema", "model_sha256"}
    optional = set()
    if mode != "NONE":
        required.update(("length_m", "exit_B_m", "sweeps", "provenance"))
        optional.update(("end_mass_kg", "end_stowed_B_m"))
        if mode == "MEASUREMENTS":
            required.update(("wire", "winding"))
    _check_keys(params, required, optional, "mission inputs")
    if (
        type(params["schema"]) is not int
        or params["schema"] != 1
        or params["model_sha256"] != mass.fingerprint(model)
    ):
        raise ValueError("Spacecraft changed. Run the M2e wizard again.")
    frame = dict(
        reference=cfg["reference"],
        axes="CAD",
        reference_origin_CAD_m=model["frame"]["origin_CAD_m"],
    )
    rigid = spacecraft.aggregate(
        [
            p
            for n, p in parts.items()
            if n not in (cfg.get("hardware"), cfg.get("wound"))
        ]
    )
    origin = np.array(rigid["com_B_m"])
    frame["bus_com_from_reference_B_m"] = origin.tolist()
    if mode == "NONE":
        sc = None
        records = [
            dict(
                case_id="fixed",
                deployment_fraction=0.0,
                mass_kg=rigid["mass_kg"],
                component_masses_kg={n: p.mass_kg for n, p in parts.items()},
                com_B_m=[0.0, 0.0, 0.0],
                inertia_about_bus_com_B_kgm2=rigid["inertia_com_B_kg_m2"],
                inertia_about_system_com_B_kgm2=rigid["inertia_com_B_kg_m2"],
                principal_moments_system_com_kgm2=rigid["principal_moments_kg_m2"],
            )
        ]
    else:
        sc = compile_scenario(model, parts, params, rigid)
        records = sweeps.run_sweeps(sc, max_cases)
    for row in records:
        expected = model["fixed_hardware"]["mass_kg"]
        if sc:
            inputs = row["input_model"]
            t = inputs["tether"]
            wire = t["length_m"] * t["linear_density_kg_per_m"]
            expected += wire + inputs["end_mass"]["mass_kg"]
            if mode == "CAD_STOWED" and not math.isclose(
                wire, parts[cfg["wound"]].mass_kg, rel_tol=1e-12
            ):
                raise ValueError("CAD tether mass mismatch")
        if not math.isclose(row["mass_kg"], expected, rel_tol=1e-12):
            raise ValueError("Inventory mass balance failed")
        center = np.asarray(row["com_B_m"]) + origin
        row["com_from_reference_B_m"] = center.tolist()
        row["deployed_length_m"] = (
            row["deployment_fraction"] * inputs["tether"]["length_m"] if sc else 0.0
        )
        j = np.asarray(row["inertia_about_system_com_B_kgm2"])
        row["inertia_about_reference_B_kgm2"] = (
            j + parallel_axis_shift(expected, center)
        ).tolist()
    return sc, dict(
        stage="M2e",
        schema=1,
        frame=frame,
        setup=cfg,
        inputs=params,
        inventory_sha256=model["inventory_sha256"],
        source_mass_kg=model["mass_by_source_kg"],
        fixed_hardware=model["fixed_hardware"],
        cases=records,
    )


def ask(prompt, count=1, default=None, positive=False):
    while True:
        value = input(
            prompt + (" [" + str(default) + "]" if default is not None else "") + ": "
        ).strip()
        if not value and default is not None:
            return default
        try:
            nums = [float(x) for x in value.replace(",", " ").split()]
            if len(nums) == count and all(
                math.isfinite(x) and (not positive or x > 0) for x in nums
            ):
                return nums[0] if count == 1 else nums
        except ValueError:
            pass
        print(
            f"Enter {count} finite numbers" + (" greater than zero" if positive else "")
        )


def wizard(model):
    parts = verify_export(model)
    cfg = model["setup"]
    result = dict(schema=1, model_sha256=mass.fingerprint(model))
    if cfg["tether"] == "NONE":
        print("Fixed hardware only.")
        return result
    print(
        "Positions in metres from", cfg["reference"], "COM along CAD axes. Enter x y z."
    )
    center = parts[cfg["hardware"]].com_B.tolist()
    print("Hardware COM:", center)
    result["length_m"] = ask("Full tether length (m)", positive=True)
    if cfg["tether"] == "MEASUREMENTS":
        print("Hardware must exclude wire and any separate end mass.")
        how = (
            input(
                "Wire input [1 total kg / 2 kg per metre / 3 solid round wire] (1): "
            ).strip()
            or "1"
        )
        if how == "1":
            result["wire"] = dict(mass_kg=ask("Full tether mass (kg)", positive=True))
        elif how == "2":
            result["wire"] = dict(
                linear_density_kg_per_m=ask("Linear density (kg/m)", positive=True)
            )
        elif how == "3":
            result["wire"] = dict(
                diameter_m=ask("Wire diameter (m)", positive=True),
                density_kg_m3=ask("Material density (kg/m³)", positive=True),
            )
        else:
            raise ValueError("Choose 1, 2 or 3")
        ri, ro, w = ask("Winding inner radius, outer radius and width (m)", 3)
        result["winding"] = dict(
            r_inner_m=ri,
            r_outer_m=ro,
            width_m=w,
            axis_B=ask("Winding axis", 3),
            com_B_m=ask("Wound tether COM (Enter for hardware COM)", 3, center),
        )
    else:
        print("Using the CAD winding mass, center and tensor from", cfg["wound"])
    result["exit_B_m"] = ask("Tether exit point (m)", 3)
    direction = ask("Straight payout direction", 3)
    tip = ask("Separate end mass (kg)", default=0.0)
    result["end_mass_kg"] = tip
    if tip > 0:
        result["end_stowed_B_m"] = ask("Stowed end position (m)", 3)
    result["sweeps"] = [
        dict(
            kind="deployment",
            id="straight",
            fractions=[0, 0.25, 0.5, 0.75, 1],
            direction_B=direction,
        )
    ]
    result["provenance"] = dict(
        status="preliminary",
        revision="1",
        source=input("Source of tether inputs: ").strip(),
    )
    return result


def export(sc, report, out):
    if out.exists():
        raise ValueError("Choose a fresh output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "result"
        stage.mkdir()
        if sc:
            raw = dict(
                schema_version=1,
                id=sc.identifier,
                revision=sc.revision,
                description=sc.description,
                model=sc.model,
                sweeps=sc.sweeps,
                provenance=sc.provenance,
            )
            (stage / "scenario.json").write_text(
                json.dumps(raw, indent=2, allow_nan=False) + "\n", encoding="utf8"
            )
        (stage / "deployment.json").write_text(mass.encode(report), encoding="utf8")
        with (stage / "deployment.csv").open("w", newline="", encoding="utf8") as f:
            w = csv.writer(f)
            fields = [
                "case_id",
                "fraction",
                "deployed_length_m",
                "mass_kg",
                "wound_kg",
                "deployed_kg",
                "end_mass_kg",
            ]
            fields += [
                f"com_from_{origin}_{axis}_m"
                for origin in ("bus", "reference")
                for axis in "xyz"
            ]
            fields += [
                f"I_{name}_{i}{j}_kgm2"
                for name in ("system", "bus", "reference")
                for i in "xyz"
                for j in "xyz"
            ]
            w.writerow(fields)
            for r in report["cases"]:
                m = r["component_masses_kg"] if sc else {}
                paid = math.fsum(
                    v for k, v in m.items() if k.startswith("deployed_tether")
                )
                w.writerow(
                    [
                        r["case_id"],
                        r["deployment_fraction"],
                        r["deployed_length_m"],
                        r["mass_kg"],
                        m.get("wound_tether", 0),
                        paid,
                        m.get("end_mass", 0),
                        *r["com_B_m"],
                        *r["com_from_reference_B_m"],
                        *np.ravel(r["inertia_about_system_com_B_kgm2"]),
                        *np.ravel(r["inertia_about_bus_com_B_kgm2"]),
                        *np.ravel(r["inertia_about_reference_B_kgm2"]),
                    ]
                )
        stage.rename(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("wizard", "check", "build"):
        p = sub.add_parser(cmd)
        p.add_argument("spacecraft", type=Path)
        if cmd != "wizard":
            p.add_argument("inputs", type=Path)
        if cmd != "check":
            p.add_argument("-o", "--output", type=Path, required=cmd == "build")
    args = parser.parse_args(argv)
    try:
        model = read(args.spacecraft)
        params = wizard(model) if args.command == "wizard" else read(args.inputs)
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            sc, result = evaluate(model, params)
        for row in result["cases"][:10]:
            print(
                f"{row['case_id']}  f={row['deployment_fraction']:.4g}  {row['mass_kg']:.8g} kg"
            )
        print(len(result["cases"]), "static cases passed mass balance.")
        if args.command == "wizard":
            if args.output:
                args.output.parent.mkdir(exist_ok=True, parents=True)
                with args.output.open("x", encoding="utf8") as f:
                    f.write(json.dumps(params, indent=2, allow_nan=False) + "\n")
            else:
                print(json.dumps(params, indent=2))
        if args.command == "build":
            export(sc, result, args.output)
        if getattr(args, "output", None):
            print("Saved", args.output)
    except (
        ValueError,
        OSError,
        EOFError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        FloatingPointError,
        np.linalg.LinAlgError,
    ) as exc:
        parser.error(str(exc) or "Incomplete input")


if __name__ == "__main__":
    main()
