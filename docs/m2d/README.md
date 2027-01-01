# M2d • From a STEP inventory to spacecraft mass properties

![M2d systems architecture. Geometry families and assembly proposals lead to human review, mass assignments, frame setup and static aggregation.](architecture.png)

[Edit the architecture diagram in diagrams.net](architecture.drawio) by downloading the source and opening it in the editor. Green boxes require human decisions. The final M2e box shows the planned handoff.

## Start here if you already have 01_masses.csv

Run these commands from the repository root using the Python environment with this package installed. Replace `results/m2d4-r3` with your actual mass **directory**, which includes `inputs.json` and links to the review and geometry files. Keep those paths intact. The wizard also accepts a completed M2d.4 `mass_inventory.json`.

Try the prompts without writing a file, even if you have yet to enter the masses.

```bash
python -m edtsim.inertia.spacecraft wizard results/m2d4-r3
```

Example session for an ADCS board and a deployment mechanism. Brackets show defaults for group names. Type a number to select a tether option.

```text
18 groups | 18 missing mass assignments
Body axes follow CAD +X, +Y and +Z. Origin at the reference group COM.
Reference group [ADCS]:
  1. Add tether from measurements in M2e (hardware only here)
  2. Use a separate wound tether group from CAD
  3. No tether
Tether [1/2/3]: 1
Hardware mass must exclude tether material and any separate end mass.
Deployment hardware group [Legacy Spool]:
Origin: ADCS | Add tether from measurements in M2e (hardware only here)
Hardware: Legacy Spool
Preview only. No files written.
```

Press Enter, type `1` and press Enter, then press Enter again for this example. If your group is still named `PCB 1`, enter that exact name. You can keep your existing group names.

Save the choices once and check the assignments. Use fresh output paths for new versions.

```bash
python -m edtsim.inertia.spacecraft wizard results/m2d4-r3 -o results/setup.json
python -m edtsim.inertia.spacecraft check results/m2d4-r3 results/setup.json
```

A successful check can still say **Build pending**. Finish the mass rows listed by the check. Once complete, generate the static model.

```bash
python -m edtsim.inertia.spacecraft build results/m2d4-r3 results/setup.json -o results/m2d5-r1
```

Setup remains valid when only mass assignments change. The review fingerprint prevents reuse across changed reviews. Inspect your reference and deployment group choices again when revising the geometry.

## Complete workflow from M2c

Use the [M2c import instructions](../m2c-cad-inventory.md) to create `results/m2c-r1/inventory.json`. No GLB or CAD kernel is required after import. The examples below start a fresh run. Skip stages already completed. Run the tests with `python -m pytest`.

### M2d.1 • Compare geometry

```bash
python -m edtsim.inertia.families results/m2c-r1/inventory.json -o results/m2d1-r1
```

Inspect `families.csv` and `occurrences.csv`. Equal volumes and principal geometric moments suggest similar parts. They cannot establish material or ownership. Occurrence IDs belong to a particular export. CAD instance suffixes can differ from STEP traversal order.

### M2d.2 • Propose assemblies

```bash
python -m edtsim.inertia.grouping results/m2c-r1/inventory.json results/m2d1-r1/families.json -o results/m2d2-r1
```

Inspect `proposals.csv`, `membership.csv`, `exceptions.csv` and `sensitivity.csv`. The engine uses assembly hierarchy and spatial proximity. Check boundary parts, proposed links and components whose assignments change with the gap setting against the CAD assembly.

### M2d.3 • Review membership

```bash
python -m edtsim.inertia.review init results/m2d2-r1/groups.json -o results/m2d3-r1
```

Edit only **Action**, **Group name** and **Reason** in `01_review.csv`. Export comma-separated UTF-8 with the original headers. Use the same exact group name to combine rows. A decision in `02_members.csv` replaces the whole decision for that occurrence. Blank member cells inherit the main row. Keep `source.json` in place.

| Action | When to use | Group name |
|---|---|---|
| GROUP | Valid solids contributing directly | Required |
| COVER | A group's total already accounts for this item. Explain why. | Existing group |
| OVERRIDE | Independent COM, mass and inertia are available. Explain why. | Required |
| EXCLUDE | Deliberately omit geometry. Explain why. | Blank |
| HOLD or blank | Leave pending | Blank |
| REJECT | Explain why a proposal failed and replace every member decision | Blank |

Non-solids and flagged solids cannot use GROUP. A statement that CAD geometry is unreliable does not establish that its physical mass is negligible.

```bash
python -m edtsim.inertia.review check results/m2d3-r1
python -m edtsim.inertia.review build results/m2d3-r1 -o results/m2d3-r1/reviewed_groups.json
```

Build requires zero pending decisions. Review the group counts and exclusions before proceeding.

### M2d.4 • Assign mass properties

```bash
python -m edtsim.inertia.mass init results/m2c-r1/inventory.json results/m2d3-r1/reviewed_groups.json -o results/m2d4-r1
```

For a draft before review finishes, substitute the live review directory for the JSON file. To carry unchanged entries forward, run init with `--reuse results/m2d4-r1` and a new output directory. Changes in group name, method or membership can invalidate prior assignments.

Edit `01_masses.csv`. Each row represents a whole group. Fill **Method**, **Value** and **Source**. Notes are optional.

| Method | Value | Distribution |
|---|---|---|
| MASS | Total kg including covered parts | Uniform effective density over direct solids |
| DENSITY | Uniform kg/m³ | Direct volumes only. Disabled with covered parts |
| CUSTOM | Total kg including covered parts | Enter COM in CAD metres and six signed symmetric matrix entries about that COM in CAD axes, kg m² |

OVERRIDE requires CUSTOM. Enter explicit zeros where appropriate. MASS and DENSITY sum volumes without removing overlaps. A measured PCB mass can still give an inaccurate inertia when components have different densities. COVER adds no separate geometry or mass.

Start Source with `MEASURED - `, `DATASHEET - `, `CALCULATED - ` or `ESTIMATED - ` and give a traceable reference. Unrecognized sources stay visible as UNCLASSIFIED. For DENSITY, this describes the density input. A source label does not quantify uncertainty.

```bash
python -m edtsim.inertia.mass check results/m2d4-r1
python -m edtsim.inertia.mass build results/m2d4-r1 -o results/m2d4-r1/mass_inventory.json
```

### M2d.5 • Frame, ownership and static aggregation

Follow the wizard at the top, substituting the directory from M2d.4. Review must be complete. A mass assignment is required for every group before aggregation.

| Tether option | What enters the static inventory |
|---|---|
| Add tether from measurements | The fixed hardware, including the deployment mechanism. M2e will need tether inputs later. |
| Use a separate wound tether group from CAD | Hardware and one distinct stowed tether group. The latter is omitted from the fixed hardware subtotal. |
| No tether | Every group is fixed. Choose this only when the inventory contains no tether material. |

Count each physical mass once. A legacy assembly that contains an obsolete end mass needs a hardware-only replacement estimate. Choose CUSTOM if the old shape also misrepresents where the replacement mass sits. Separate the wound tether from the mechanism before choosing option 2. A mechanism COM alone cannot locate the tether exit. This stage records ownership without adding tether material, simulating deployment or changing M2a.

**Coordinate convention.** The reference group's assigned COM is the local origin. The body axes are the exported CAD axes, so the CAD-to-body rotation is the identity. A new export with rotated axes rotates this frame. Confirm axis alignment before using sensor or actuator data. No board orientation is inferred. Updating the reference group's COM shifts all reported positions. The old mission model uses a bus COM origin, so M2e must explicitly reconcile those origins.

For CAD centroids cᵢ, compute rᵢ = cᵢ − cᵣₑ𝒻. Then M = Σmᵢ and r̄ = Σmᵢrᵢ / M. With dᵢ = rᵢ − r̄, the combined centroidal inertia is Σ[Jᵢ + mᵢ((dᵢ·dᵢ)I − dᵢdᵢᵀ)]. Each Jᵢ is about the group's own COM. The origin tensor adds the parallel-axis shift from the combined COM to the reference origin. All tensors use kg m².

| Output | Contents |
|---|---|
| `spacecraft_mass_model.json` | Source identifiers, frame, components, excluded occurrences, fixed hardware and total inventory properties |
| `component_properties.csv` | Group roles, masses, body positions, methods and source labels |
| `mass_properties_report.md` | Inventory summary, inertia, principal moments, source breakdown and warnings |
| `validation.json` | Mass and eigensystem consistency checks plus warnings |

The two totals overlap. Never add them together. Principal axis columns correspond to ascending principal moments. Sign choices and axes within repeated eigenspaces are nonunique. Numerical consistency checks cannot establish physical completeness. Compare results against measured mass and independent COM or inertia estimates before flight use.
