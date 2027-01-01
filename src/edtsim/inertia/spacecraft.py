"""M2d.5 | Static spacecraft mass properties in translated CAD axes."""

import argparse
import csv
import json
import math
import re
from pathlib import Path

import numpy as np

from . import mass
from .cad import encode
from .mission import MassComponent
from .primitives import parallel_axis_shift

MODES = {
    "MEASUREMENTS": "Add tether from measurements in M2e (hardware only here)",
    "CAD_STOWED": "Use a separate wound tether group from CAD",
    "NONE": "No tether",
}
QUALITY = re.compile(
    r"^(MEASURED|DATASHEET|CALCULATED|ESTIMATED)(?:\s*[-:–—]\s*|$)", re.I
)


def inventory(path):
    """Use live M2d.4 validation or a compiled, complete M2d.4 snapshot."""
    data = (
        mass.check(path)
        if path.is_dir()
        else json.loads(path.read_text(encoding="utf8"))
    )
    if (
        data["schema"] != 1
        or data["stage"] != "M2d.4"
        or data["frame"] != "CAD"
        or data["pending_review_ids"]
    ):
        raise ValueError(
            "Finish M2d.3 review and supply the corresponding M2d.4 inventory."
        )
    names = [g["name"] for g in data["groups"]] + data["missing_masses"]
    if (
        not names
        or len(set(names)) != len(names)
        or not all(isinstance(n, str) and n.strip() for n in names)
    ):
        raise ValueError("Expected distinct, named groups")
    status = "PENDING" if data["missing_masses"] else "COMPLETE"
    if data["status"] != status or (path.is_file() and status != "COMPLETE"):
        raise ValueError("Use the M2d.4 directory for unfinished mass assignments.")
    return data


def group_names(data):
    return sorted([g["name"] for g in data["groups"]] + data["missing_masses"])


def validate(data, config):
    if config["review_sha256"] != data["review_sha256"] or config["schema"] != 1:
        raise ValueError("Review changed. Run the wizard again.")
    mode = config["tether"]
    if mode not in MODES:
        raise ValueError("Unknown tether option")
    keys = ["reference"]
    if mode != "NONE":
        keys.append("hardware")
    if mode == "CAD_STOWED":
        keys.append("wound")
    if set(config) != set(keys) | {"schema", "review_sha256", "tether"}:
        raise ValueError("Unexpected or missing setup field")
    roles = [config[k] for k in keys]
    if len(set(roles)) != len(roles) or not set(roles) <= set(group_names(data)):
        raise ValueError("Select distinct existing groups for each role.")


def wizard(data):
    names = group_names(data)
    print(
        f"{len(names)} groups | {len(data['missing_masses'])} missing mass assignments"
    )
    print("Body axes follow CAD +X, +Y and +Z. Origin at the reference group COM.")
    available = names.copy()

    def choose(prompt, default=None):
        if default not in available:
            default = None
        if not default:
            print("Groups: " + ", ".join(available))
        while True:
            answer = (
                input(prompt + (f" [{default}]" if default else "") + ": ").strip()
                or default
            )
            if answer in available:
                available.remove(answer)
                return answer
            print("Choose from: " + ", ".join(available))

    cfg = dict(
        schema=1,
        review_sha256=data["review_sha256"],
        reference=choose("Reference group", "ADCS"),
    )
    options = list(MODES)
    for i, key in enumerate(options, 1):
        print(f"  {i}. {MODES[key]}")
    while True:
        answer = input("Tether [1/2/3]: ").strip()
        if answer in ("1", "2", "3"):
            mode = options[int(answer) - 1]
            if len(available) >= int(mode != "NONE") + int(mode == "CAD_STOWED"):
                break
        print("Choose an option with enough separate groups for each role.")
    cfg["tether"] = mode
    if mode != "NONE":
        print("Hardware mass must exclude tether material and any separate end mass.")
        cfg["hardware"] = choose("Deployment hardware group", "Legacy Spool")
    if mode == "CAD_STOWED":
        cfg["wound"] = choose("Wound tether group")
    validate(data, cfg)
    return cfg


def aggregate(parts):
    """Sum directly about the combined COM to avoid subtracting large origin tensors."""
    total = math.fsum(p.mass_kg for p in parts)
    center = sum((p.mass_kg / total) * p.com_B for p in parts)
    tensor = sum(
        p.inertia_com_B + parallel_axis_shift(p.mass_kg, p.com_B - center)
        for p in parts
    )
    body = MassComponent("aggregate", total, center, tensor)
    moments, axes = np.linalg.eigh(body.inertia_com_B)
    if np.linalg.det(axes) < 0:
        axes[:, 2] *= -1
    return dict(
        mass_kg=total,
        com_B_m=center.tolist(),
        inertia_com_B_kg_m2=tensor.tolist(),
        inertia_origin_B_kg_m2=(tensor + parallel_axis_shift(total, center)).tolist(),
        principal_moments_kg_m2=moments.tolist(),
        principal_axes_B_columns=axes.tolist(),
    )


def calculate(data, cfg):
    validate(data, cfg)
    if data["missing_masses"] or data["status"] != "COMPLETE":
        raise ValueError("Complete M2d.4 assignments before building.")
    groups = {g["name"]: g for g in data["groups"]}
    origin = np.asarray(groups[cfg["reference"]]["com_m"], dtype=float)
    parts = []
    rows = []
    seen = set()
    quality = {}
    for name, g in sorted(groups.items()):
        members = g["membership"]
        method = g["method"]
        if (
            not members["members"]
            or members["method"] not in ("GROUP", "OVERRIDE")
            or method not in ("MASS", "CUSTOM", "DENSITY")
            or (members["method"] == "OVERRIDE" and method != "CUSTOM")
            or (members["covered"] and method == "DENSITY")
        ):
            raise ValueError(f"Invalid mass method or membership for {name}")
        for uid in members["members"] + members["covered"]:
            if uid in seen:
                raise ValueError(f"Repeated occurrence {uid}")
            seen.add(uid)
        if not g["source"].strip():
            raise ValueError(f"Missing source for {name}")
        cad = MassComponent(name, g["mass_kg"], g["com_m"], g["inertia_com_kg_m2"])
        p = MassComponent(name, cad.mass_kg, cad.com_B - origin, cad.inertia_com_B)
        parts.append(p)
        matched = QUALITY.match(g["source"].strip())
        label = matched.group(1).upper() if matched else "UNCLASSIFIED"
        quality[label] = quality.get(label, 0.0) + p.mass_kg
        role = "fixed"
        if name == cfg.get("hardware"):
            role = "deployment_hardware"
        if name == cfg.get("wound"):
            role = "wound_tether"
        rows.append(
            dict(
                name=name,
                role=role,
                mass_kg=p.mass_kg,
                com_B_m=p.com_B.tolist(),
                inertia_com_B_kg_m2=p.inertia_com_B.tolist(),
                quality=label,
                source=g["source"],
                method=method,
                notes=g["notes"],
                membership=members,
            )
        )
    for r in data["excluded"]:
        if r["id"] in seen:
            raise ValueError("Repeated excluded occurrence")
        seen.add(r["id"])
    total = aggregate(parts)
    if not math.isclose(total["mass_kg"], data["assigned_mass_kg"], rel_tol=1e-12):
        raise ValueError("Mass subtotal mismatch")
    fixed = [p for p in parts if p.name != cfg.get("wound")]
    return dict(
        schema=1,
        stage="M2d.5",
        setup=cfg,
        inventory_sha256=mass.fingerprint(data),
        source_key=data["source_key"],
        rows_sha256=data["rows_sha256"],
        frame=dict(origin_CAD_m=origin.tolist(), R_BC=np.eye(3).tolist()),
        components=rows,
        excluded=data["excluded"],
        mass_by_source_kg=quality,
        fixed_hardware=aggregate(fixed),
        inventory_total=total,
    )


def diagnostics(model):
    total = model["inventory_total"]
    j = np.array(total["inertia_com_B_kg_m2"])
    q = np.array(total["principal_axes_B_columns"])
    moments = np.array(total["principal_moments_kg_m2"])
    checks = dict(
        principal_reconstruction=np.allclose(
            j, q @ np.diag(moments) @ q.T, rtol=1e-10, atol=1e-14
        ),
        mass_balance=math.isclose(
            total["mass_kg"],
            math.fsum(model["mass_by_source_kg"].values()),
            rel_tol=1e-12,
        ),
    )
    if not all(checks.values()):
        raise ValueError("Aggregation checks failed")
    warnings = []
    if "UNCLASSIFIED" in model["mass_by_source_kg"]:
        warnings.append("Some sources have no recognized provenance prefix.")
    if model["excluded"]:
        warnings.append(
            f"{len(model['excluded'])} excluded occurrences contribute no separate mass."
        )
    if model["setup"]["tether"] == "MEASUREMENTS":
        warnings.append("Tether material is absent from this subtotal. Add it in M2e.")
    if np.any(np.diff(moments) <= 1e-8 * moments[-1]):
        warnings.append(
            "Repeated or close moments make individual principal axes ambiguous."
        )
    return dict(checks=checks, warnings=warnings)


def report(model, validation):
    total = model["inventory_total"]
    lines = [
        "# M2d.5 static inventory",
        "",
        MODES[model["setup"]["tether"]],
        "",
        f"Body origin at {model['setup']['reference']} COM in CAD metres {model['frame']['origin_CAD_m']}. Axes follow CAD.",
        "",
        f"Fixed hardware including deployment hardware {model['fixed_hardware']['mass_kg']:.10g} kg.",
        f"Inventory total {total['mass_kg']:.10g} kg. COM in body metres {total['com_B_m']}.",
        "",
        "## Inertia about inventory COM in body axes (kg m²)",
        "",
        "```",
        np.array2string(np.asarray(total["inertia_com_B_kg_m2"]), precision=10),
        "```",
        "",
        f"Principal moments (kg m²) {total['principal_moments_kg_m2']}.",
        "Principal directions are columns in spacecraft_mass_model.json.",
        "",
        "## Mass by source",
        "",
    ]
    for k, v in sorted(model["mass_by_source_kg"].items()):
        lines.append(f"- {k}  {v:.8g} kg ({v/total['mass_kg']:.1%})")
    lines += [
        "",
        "## Validation",
        "",
        "Mass balance and principal reconstruction passed.",
    ]
    lines.extend("- " + w for w in validation["warnings"])
    return "\n".join(lines) + "\n"


def export(model, out):
    validation = diagnostics(model)
    files = {
        "spacecraft_mass_model.json": encode(model),
        "validation.json": encode(validation),
        "mass_properties_report.md": report(model, validation),
    }
    out.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        (out / name).write_text(content, encoding="utf8")
    with (out / "component_properties.csv").open(
        "x", encoding="utf-8-sig", newline=""
    ) as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "Group",
                "Role",
                "Mass_kg",
                "X_B_m",
                "Y_B_m",
                "Z_B_m",
                "Method",
                "Quality",
                "Source",
            ]
        )
        for r in model["components"]:
            source = r["source"]
            if source.lstrip().startswith(("=", "+", "-", "@")):
                source = "'" + source
            writer.writerow(
                [
                    r["name"],
                    r["role"],
                    r["mass_kg"],
                    *r["com_B_m"],
                    r["method"],
                    r["quality"],
                    source,
                ]
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("wizard", "check", "build"):
        p = sub.add_parser(cmd)
        p.add_argument(
            "inventory", type=Path, help="M2d.4 folder or compiled mass_inventory.json"
        )
        if cmd != "wizard":
            p.add_argument("setup", type=Path)
        if cmd != "check":
            p.add_argument(
                "-o",
                "--output",
                type=Path,
                required=cmd == "build",
                help="Omit for wizard preview",
            )
    args = parser.parse_args(argv)
    try:
        data = inventory(args.inventory)
        if args.command == "wizard":
            cfg = wizard(data)
            print("Origin:", cfg["reference"], "|", MODES[cfg["tether"]])
            if "hardware" in cfg:
                print("Hardware:", cfg["hardware"])
            if "wound" in cfg:
                print("Wound tether:", cfg["wound"])
            if args.output:
                with args.output.open("x", encoding="utf8") as f:
                    f.write(encode(cfg))
                print("Saved", args.output)
            else:
                print("Preview only. No files written.")
            return
        cfg = json.loads(args.setup.read_text(encoding="utf8"))
        validate(data, cfg)
        print(
            len(group_names(data)),
            "groups |",
            len(data["missing_masses"]),
            "missing assignments",
        )
        if data["missing_masses"]:
            print("Pending:", ", ".join(data["missing_masses"]))
            if args.command == "check":
                print("Setup valid. Build pending.")
                return
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            model = calculate(data, cfg)
            if args.command == "build":
                export(model, args.output)
                print("Saved", args.output)
            else:
                print(report(model, diagnostics(model)))
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        EOFError,
        OverflowError,
        FloatingPointError,
        csv.Error,
        np.linalg.LinAlgError,
    ) as exc:
        parser.error(str(exc) or "Input ended before setup was complete.")


if __name__ == "__main__":
    main()
