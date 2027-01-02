"""CAD-backed software demonstration; never use its masses as flight estimates."""

import argparse
import csv
import json

from pathlib import Path
from dataclasses import replace
import numpy as np
from edtsim.inertia import mass, spacecraft, deployment, sweeps

# Values are g for MASS and kg/m^3 for DENSITY. All are scenario assumptions.
# Analogues are not identifications of the QSET parts.
BUDGET = {
    "ADCS": (
        "MASS",
        196,
        "ISIS iMTQ analogue https://www.isispace.nl/wp-content/uploads/2016/02/iMTQ-Brochure-v1.pdf",
    ),
    "EPS": (
        "MASS",
        660,
        "Eight cell-sized solids at 70 g plus 100 g for board and supports. Cell analogue maximum https://www.molicel.com/product/inr-21700-p42a/",
    ),
    "Legacy Spool": (
        "MASS",
        350,
        "Retained motor, spool and mounts only. Placeholder swept from 200 to 500 g. Legacy geometry retained.",
    ),
    "UHF body": (
        "MASS",
        65,
        "81 g system split 65 + 16 g by assumption. ISIS analogue https://www.isispace.nl/wp-content/uploads/2019/08/ISIS-Antenna-Systems-Brochure-V2R-web.pdf",
    ),
    "UHF Antennas": (
        "MASS",
        16,
        "Four deployed elements at 4 g each, included in 81 g UHF budget.",
    ),
    **{
        n: (
            "DENSITY",
            2700,
            "Aluminium proxy on summed CAD volumes. Material unconfirmed. https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061A",
        )
        for n in ("Chassis Members", "Exterior walls", "PCB standoffs", "EMI shield")
    },
    **{
        n: (
            "MASS",
            g,
            "Populated assembly allowance including all covered geometry. Unverified.",
        )
        for n, g in [
            ("PCB 2", 45),
            ("PCB 3", 65),
            ("PCB 4 assembly", 80),
            ("PCB 5", 45),
        ]
    },
    **{
        f"Solar Panels Row {i}": (
            "DENSITY",
            1800,
            "Assumed effective panel density including substrate. Check for overlap with walls.",
        )
        for i in range(1, 6)
    },
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path, help="Reviewed M2d.4 directory")
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument(
        "--axis",
        choices=["x", "y", "z"],
        default="y",
        help="Illustrative long axis. Payout follows its negative direction.",
    )
    args = p.parse_args()
    i = "xyz".index(args.axis)
    along = np.eye(3)[i]
    across = np.eye(3)[1 if i == 0 else 0]
    dims = [0.1, 0.1, 0.1]
    dims[i] = 0.3
    src, out = args.inventory.resolve(), args.output.resolve()
    if out.exists() or src in out.parents:
        p.error("Choose a fresh output directory outside the input directory")
    original = spacecraft.inventory(src)
    if original["groups"]:
        p.error(
            "This demo requires a blank mass worksheet; existing assignments are not replaced"
        )
    names = set(original["missing_masses"])
    if not {"ADCS", "Legacy Spool"} <= names:
        p.error("Expected ADCS and Legacy Spool groups")
    with (src / "01_masses.csv").open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields, rows = reader.fieldnames, list(reader)
    if {r["Group"] for r in rows} != names or len(rows) != len(names):
        p.error("Worksheet does not match validated group list")
    if names != set(BUDGET):
        p.error(
            "Review budget mapping first. Unmatched names: "
            + str(sorted(names ^ set(BUDGET)))
        )
    for r in rows:
        method, value, reason = BUDGET[r["Group"]]
        if (
            method not in r["Allowed"].split(" / ")
            or r["Method"].strip()
            or r["Value"].strip()
        ):
            p.error("Expected blank MASS-capable groups only")
        r.update(
            Method=method,
            Value=str(value / 1000 if method == "MASS" else value),
            Source="ESTIMATED - " + reason,
            Notes="Illustrative budget only. Replace before hardware validation.",
        )
    out.mkdir(parents=True)
    work = out / "synthetic_inventory"
    links = json.loads((src / "inputs.json").read_text(encoding="utf8"))
    mass.init(src / links["inventory"], src / links["source"], work)
    with (work / "01_masses.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    data = spacecraft.inventory(work)
    cfg = dict(
        schema=1,
        review_sha256=data["review_sha256"],
        reference="ADCS",
        tether="MEASUREMENTS",
        hardware="Legacy Spool",
    )
    model = spacecraft.calculate(data, cfg)
    spacecraft.export(model, out / "static")
    exit_point = np.array(
        next(r["com_B_m"] for r in model["components"] if r["name"] == "Legacy Spool")
    )
    provenance = dict(
        status="illustrative",
        revision="1",
        source="Synthetic inputs on reviewed CAD geometry; exit assumed at hardware COM, axis illustrative; not flight data",
    )
    params = dict(
        schema=1,
        model_sha256=mass.fingerprint(model),
        length_m=15.0,
        exit_B_m=exit_point.tolist(),
        end_mass_kg=0.0,
        provenance=provenance,
        wire=dict(mass_kg=0.15),
        winding=dict(
            r_inner_m=0.01, r_outer_m=0.03, width_m=0.02, axis_B=along.tolist()
        ),
        sweeps=[
            dict(
                id="straight",
                kind="deployment",
                direction_B=(-along).tolist(),
                fractions=[0, 0.25, 0.5, 0.75, 1],
            ),
            dict(
                id="bent",
                kind="bent_cases",
                provenance=provenance,
                cases=[
                    dict(
                        id="elbow",
                        fraction=1,
                        nodes_B_m=[
                            exit_point.tolist(),
                            (exit_point - 7.5 * along).tolist(),
                            (exit_point - 7.5 * along + 5 * across).tolist(),
                        ],
                        reference_lengths_m=[7.5, 7.5],
                    )
                ],
            ),
        ],
    )
    sc, report = deployment.evaluate(model, params)
    deployment.export(sc, report, out / "deployment")
    bus = dict(mass_kg=sc.model["bus"]["mass_kg"], dimensions_m=dims)
    reference = sweeps.run_sweeps(replace(sc, model={**sc.model, "bus": bus}))
    key = "inertia_about_system_com_B_kgm2"
    if len(report["cases"]) != 6 or len(reference) != 6:
        raise ValueError("Expected six cases")
    comparison = []
    for row, box in zip(report["cases"], reference):
        if not np.isclose(
            row["mass_kg"],
            data["assigned_mass_kg"] + params["wire"]["mass_kg"],
            rtol=1e-12,
            atol=0,
        ):
            raise ValueError("Mass conservation failed")
        comparison.append(
            dict(
                case_id=row["case_id"],
                box_tensor_kgm2=box[key],
                model_minus_box_kgm2=(np.array(row[key]) - np.array(box[key])).tolist(),
            )
        )
    for name, obj in [
        ("tether", params),
        ("comparison", dict(box=bus, cases=comparison)),
    ]:
        (out / (name + ".json")).write_text(
            json.dumps(obj, indent=2, allow_nan=False) + "\n"
        )
    # Recompute the full group distribution with each alternate hardware mass.
    # Temporary worksheets keep the nominal inventory usable.
    from tempfile import TemporaryDirectory

    def alternate(grams):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "variant"
            mass.init(src / links["inventory"], src / links["source"], folder)
            with (folder / mass.SHEET).open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fields)
                w.writeheader()
                for row in rows:
                    if grams is None or grams == "matched":
                        row = dict(
                            row,
                            Method="MASS",
                            Value=str(
                                (3.5 if grams is None else data["assigned_mass_kg"])
                                / len(rows)
                            ),
                            Source="ESTIMATED - equal mass baseline",
                        )
                    elif row["Group"] == "Legacy Spool":
                        row = dict(row, Value=str(grams / 1000))
                    w.writerow(row)
            alt = spacecraft.calculate(spacecraft.inventory(folder), cfg)
            return deployment.evaluate(
                alt, dict(params, model_sha256=mass.fingerprint(alt))
            )[1]

    with (out / "sensitivity.csv").open("x", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "budget",
                "case",
                "mass_kg",
                "com_x_m",
                "com_y_m",
                "com_z_m",
                "J1_kgm2",
                "J2_kgm2",
                "J3_kgm2",
                "alpha_x_rad_s2",
                "alpha_y_rad_s2",
                "alpha_z_rad_s2",
            ]
        )
        for label, run in [
            ("equal", alternate(None)),
            ("equal_matched", alternate("matched")),
            ("spool_200g", alternate(200)),
            ("spool_350g", report),
            ("spool_500g", alternate(500)),
        ]:
            for row in run["cases"]:
                # Instantaneous from rest, frozen rigid geometry, 1 micro-N m about CAD X.
                alpha = np.linalg.solve(row[key], [1e-6, 0, 0])
                w.writerow(
                    [
                        label,
                        row["case_id"],
                        row["mass_kg"],
                        *row["com_from_reference_B_m"],
                        *row["principal_moments_system_com_kgm2"],
                        *alpha,
                    ]
                )
    (out / "ASSUMPTIONS.txt").write_text(
        """Illustrative QSET mass budget. All hardware masses are unconfirmed.
See static/component_properties.csv for group sources. The nominal mechanism is 350 g.
sensitivity.csv compares the original equal allocation with three mechanism masses.
Positions use ADCS COM and CAD axes. J1 to J3 are sorted principal moments about system COM.
Alpha is the instantaneous rigid response from rest to a constant illustrative 1 micro-N m
about CAD +X, calculated using the full system tensor. This is not an orbit propagation,
an actuator prediction, or a flexible tether simulation. All orientations are prescribed.
10 m, 100 g wire, zero end mass, assumed exit at mechanism COM, deployed antennas.
equal_matched uses the nominal hardware total split evenly. equal uses 3.5 kg. Only the three mechanism cases isolate
the effect of changing mechanism mass. The original 3U box is a comparison only.
""",
        encoding="utf8",
    )
    print(
        "Illustrative system mass (kg)", report["cases"][0]["mass_kg"], "Results", out
    )


if __name__ == "__main__":
    main()
