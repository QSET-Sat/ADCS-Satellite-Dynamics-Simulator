"""A synthetic M2d.5 export and M2e run. No QSET measurements are used."""

import argparse
from dataclasses import replace
from pathlib import Path
import json

import numpy as np

from edtsim.inertia import deployment, mass, spacecraft, sweeps
from edtsim.inertia.primitives import box_inertia_about_com


def synthetic(mode="MEASUREMENTS"):
    def block(name, kg, center, dimensions):
        return dict(
            name=name,
            mass_kg=kg,
            com_m=center,
            inertia_com_kg_m2=box_inertia_about_com(kg, *dimensions).tolist(),
            method="CUSTOM",
            source="ESTIMATED - synthetic example",
            notes="",
            membership=dict(method="OVERRIDE", members=[name], covered=[]),
        )

    groups = [
        block("ADCS", 1.0, [0, 0, 0], [0.08, 0.08, 0.02]),
        block("Structure", 2.0, [0.015, 0, -0.15], [0.1, 0.1, 0.24]),
        block("Legacy Spool", 0.5, [0, 0, -0.30], [0.08, 0.08, 0.04]),
    ]
    cfg = dict(schema=1, review_sha256="demo", reference="ADCS", tether=mode)
    if mode != "NONE":
        cfg["hardware"] = "Legacy Spool"
    if mode == "CAD_STOWED":
        groups.append(block("Wire", 0.1, [0, 0, -0.3], [0.04, 0.04, 0.02]))
        cfg["wound"] = "Wire"
    data = dict(
        schema=1,
        stage="M2d.4",
        frame="CAD",
        status="COMPLETE",
        source_key={},
        review_sha256="demo",
        rows_sha256="demo",
        pending_review_ids=[],
        missing_masses=[],
        excluded=[],
        assigned_mass_kg=sum(g["mass_kg"] for g in groups),
        groups=groups,
    )
    model = spacecraft.calculate(data, cfg)
    params = dict(schema=1, model_sha256=mass.fingerprint(model))
    if mode != "NONE":
        source = dict(
            status="illustrative", revision="1", source="Synthetic M2e example"
        )
        params.update(
            length_m=10.0,
            exit_B_m=[0, 0, -0.32],
            end_mass_kg=0,
            provenance=source,
            sweeps=[
                dict(
                    id="straight",
                    kind="deployment",
                    direction_B=[0, 0, -1],
                    fractions=[0, 0.25, 0.5, 0.75, 1],
                ),
                dict(
                    id="bent",
                    kind="bent_cases",
                    provenance=source,
                    cases=[
                        dict(
                            id="elbow",
                            fraction=1,
                            nodes_B_m=[[0, 0, -0.32], [0, 0, -5.32], [5, 0, -5.32]],
                            reference_lengths_m=[5, 5],
                        )
                    ],
                ),
            ],
        )
    if mode == "MEASUREMENTS":
        params.update(
            wire=dict(mass_kg=0.1),
            winding=dict(
                r_inner_m=0.01, r_outer_m=0.03, width_m=0.02, axis_B=[0, 0, 1]
            ),
        )
    return model, params


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, required=True)
    out = parser.parse_args().output
    model, params = synthetic()
    sc, report = deployment.evaluate(model, params)
    bus = dict(mass_kg=sc.model["bus"]["mass_kg"], dimensions_m=[0.1, 0.1, 0.3])
    reference = sweeps.run_sweeps(replace(sc, model={**sc.model, "bus": bus}))
    comparison = []
    key = "inertia_about_system_com_B_kgm2"
    for row, box in zip(report["cases"], reference):
        difference = np.array(row[key]) - np.array(box[key])
        comparison.append(
            dict(
                case_id=row["case_id"],
                box_tensor_kgm2=box[key],
                model_minus_box_kgm2=difference.tolist(),
            )
        )
    deployment.export(sc, report, out)
    for fname, obj in [
        ("spacecraft_mass_model", model),
        ("tether", params),
        ("comparison", dict(box=bus, cases=comparison)),
    ]:
        (out / (fname + ".json")).write_text(
            json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf8"
        )
    print("SYNTHETIC example only. Outputs in", out)
    for row in report["cases"]:
        print(
            row["case_id"],
            row["mass_kg"],
            "kg, COM relative to ADCS (m)",
            np.round(row["com_from_reference_B_m"], 6),
        )


if __name__ == "__main__":
    main()
