# M2e · CAD-derived mass properties during tether deployment

**Status:** Software implementation and functional verification complete. The QSET spacecraft mass model is preliminary and awaits independent physical validation.

M2e completes the M2 mass properties workflow by combining the reviewed CAD-derived spacecraft inventory from [M2d](m2d/README.md) with the configuration-dependent tether model from M2a and the M2b sweep runner. The simulator calculates the assembly mass, center of mass (COM), full inertia tensor and principal moments at prescribed deployment configurations.

The CAD inventory provides the distribution of fixed hardware. Tether material is assigned separately or taken from a distinct CAD winding group. As the tether pays out, material transfers from the stowed winding to the deployed geometry while total system mass remains constant within each design.

The calculation requires no STEP reimport, GLB file or additional dependency once the upstream inventory is available. M2e produces static configuration snapshots. It does not integrate the spacecraft's attitude or predict the tether trajectory during deployment.

## 1. Demonstrations

Two examples are provided for different levels of verification.

| Example | Purpose |
| --- | --- |
| `examples/m2e_demo.py` | Standalone numerical example using synthetic rigid blocks. Includes a comparison with the original uniform box model. |
| `examples/m2e_cad_budget.py` | Integration example using the reviewed QSET CAD geometry, 18 named component groups, preliminary subsystem mass assignments and a sensitivity study. |

Run commands from the repository root. If the package and test dependencies are not installed, run `python -m pip install -e ".[dev]"`. Use a fresh output directory for each run.

### 1.1 Standalone numerical example

```bash
python -m pytest tests/test_m2e.py -v
python examples/m2e_demo.py -o results/m2e-demo
```

The synthetic example uses a 3.5 kg hardware assembly and a 10 m, 0.1 kg tether with zero end mass. The total mass remains 3.6 kg. Five straight cases cover 0%, 25%, 50%, 75% and 100% payout. A sixth case bends the fully deployed tether through 90 degrees at its midpoint.

The example generates a synthetic spacecraft model, tether inputs, deployment results, a replayable M2b scenario and a box-model comparison. Use it to check the calculation engine independently of the real CAD inventory.

### 1.2 QSET CAD-based example

The CAD-based demonstration starts with a completed M2d.3 grouping review and the associated M2d.4 worksheet. The reviewed group names must match the budget mapping in the script and each group must support its assigned method. All physical mass assignments in the example are explicitly marked `ESTIMATED`.

```bash
python examples/m2e_cad_budget.py \
  results/m2d4-r3 \
  -o results/m2e-cad-budget-r1
```

Substitute the path to the current M2d.4 directory if different. The demonstration requires its mass worksheet to have no completed assignments so that the illustrative budget is never applied over existing hardware values. It initializes a new demonstration inventory inside the output folder while preserving the original worksheet and CAD and review references. It then executes the M2d.4 mass calculation, M2d.5 static aggregation and M2e deployment calculation.

If a previous run failed after creating its output folder, select a new folder name. The original input inventory remains reusable.

The original constant-mass-per-group experiment is retained as a comparison in the sensitivity study. The main configuration uses subsystem-dependent masses and densities to represent a more plausible distribution of spacecraft hardware without imposing an arbitrary total spacecraft mass.

## 2. Preliminary QSET mass budget

The following budget was evaluated using the available QSET STEP-derived geometry and a reconstructed copy of the 18-group review, with the ADCS group named `ADCS` and the non-solid review group covered by its PCB assignment. The numerical values are reference results for that particular inventory revision. Changes to CAD geometry, group membership or material inputs may change them.

| Group | Method | Assigned input | Resulting mass (g) | Basis |
| --- | --- | --- | ---: | --- |
| ADCS | MASS | 0.196 kg | 196.0 | Comparable iMTQ assembly [1] |
| Chassis Members | DENSITY | 2700 kg/m³ | 200.9 | CAD solid volumes, assumed aluminium [2] |
| EMI shield | DENSITY | 2700 kg/m³ | 118.3 | Assumed aluminium [2] |
| EPS | MASS | 0.660 kg | 660.0 | Eight cell-sized solids at 70 g each and 100 g for board and supports [3] |
| Exterior walls | DENSITY | 2700 kg/m³ | 423.8 | CAD solid volumes, assumed aluminium [2] |
| Legacy Spool | MASS | 0.350 kg | 350.0 | Illustrative retained deployment hardware |
| PCB 2 | MASS | 0.045 kg | 45.0 | Populated board allowance |
| PCB 3 | MASS | 0.065 kg | 65.0 | Populated assembly allowance, including covered occurrences |
| PCB 4 assembly | MASS | 0.080 kg | 80.0 | Populated assembly allowance |
| PCB 5 | MASS | 0.045 kg | 45.0 | Populated board allowance |
| PCB standoffs | DENSITY | 2700 kg/m³ | 13.7 | CAD solid volumes, assumed aluminium [2] |
| Solar Panels Row 1 | DENSITY | 1800 kg/m³ | 48.2 | Assumed effective panel density |
| Solar Panels Row 2 | DENSITY | 1800 kg/m³ | 48.2 | Assumed effective panel density |
| Solar Panels Row 3 | DENSITY | 1800 kg/m³ | 48.2 | Assumed effective panel density |
| Solar Panels Row 4 | DENSITY | 1800 kg/m³ | 48.2 | Assumed effective panel density |
| Solar Panels Row 5 | DENSITY | 1800 kg/m³ | 33.8 | Same assumed density, smaller CAD volume |
| UHF Antennas | MASS | 0.016 kg | 16.0 | Four elements, assumed split of antenna-system mass [4] |
| UHF body | MASS | 0.065 kg | 65.0 | Remaining antenna-system mass [4] |
| **Fixed hardware** | | | **2505.4** | Includes retained deployment hardware |
| Tether (10 m reference case) | Separate M2e input | 0.100 kg | 100.0 | Illustrative tether, 0.010 kg/m |
| Separate end mass | Separate M2e input | 0 kg | 0.0 | Motor-driven concept |
| **Complete system (10 m)** | | | **2605.4** | |

Mass totals are computed before rounding. The sum of displayed row masses may differ slightly from the subtotal.

The references support analogous products or material properties. They do not establish the identity, composition or mass of the actual QSET hardware. The deployment hardware, solar panels and PCB allowances are unverified assumptions. In particular, the EPS model contains eight solids sized similarly to 21700 cells, but the actual cell count and type must be confirmed for the current design.

The `MASS` method uses total group mass with a uniform effective density across the direct CAD solids. Covered occurrences contribute no additional independent mass. The `DENSITY` method multiplies summed CAD volume by the assumed material density. Neither method removes geometric overlaps or resolves the internal distribution of different materials within an assembly. Use `CUSTOM` values when independent COM and inertia estimates are more representative than the available geometry.

### 2.1 References for the preliminary budget

1. ISISPACE, [Magnetorquer Board (iMTQ) brochure](https://www.isispace.nl/wp-content/uploads/2016/02/iMTQ-Brochure-v1.pdf). Reference board mass of 196 g.
2. ASM / MatWeb, [Aluminium 6061A material data](https://asm.matweb.com/search/SpecificMaterial.asp?bassnum=MA6061A). Nominal density of 2700 kg/m³ used as an aluminium proxy.
3. Molicel, [INR-21700-P42A](https://www.molicel.com/product/inr-21700-p42a/). Maximum cell mass of 70 g used as a size-compatible battery analogue.
4. ISISPACE, [Antenna Systems brochure](https://www.isispace.nl/wp-content/uploads/2019/08/ISIS-Antenna-Systems-Brochure-V2R-web.pdf). Comparable antenna assembly mass of 77–85 g. The illustrative 81 g allocation is split between body and antenna elements.

## 3. Tether geometry and configuration changes

The QSET reference example uses the following assumptions.

| Parameter | Original 10 m reference | Alternative 15 m example |
| --- | ---: | ---: |
| Full tether length (m) | 10 | 15 |
| Tether linear density (kg/m) | 0.010 | 0.010 |
| Total wire mass (kg) | 0.100 | 0.150 |
| Inner winding radius (m) | 0.010 | 0.010 |
| Outer winding radius (m) | 0.030 | 0.030 |
| Winding width (m) | 0.020 | 0.020 |
| Separate end mass (kg) | 0 | 0 |
| Straight payout direction | CAD −Y | CAD −Y |
| Fully deployed bent segment lengths (m) | 5 + 5 | 7.5 + 7.5 |
| Nominal complete system mass (kg) | 2.605389 | 2.655389 |

Both cases are illustrative. The negative CAD Y direction follows the approximate longitudinal direction from ADCS to Legacy Spool in the reviewed geometry. The demo approximates the tether exit point and winding center using the deployment hardware COM. The actual payout direction, exit position and winding dimensions must be confirmed. Retaining the winding dimensions for the longer tether is a modelling convenience and does not verify that the wire fits on the spool.

### 3.1 Changing tether length in the CAD demo

The original `m2e_cad_budget.py` uses a 10 m tether. To reproduce the 15 m example while maintaining the same linear mass density, update the existing `params` entries:

```python
length_m=15.0,
wire=dict(mass_kg=0.15),
```

In the fully deployed bent case, update the prescribed nodes and unstretched lengths together:

```python
nodes_B_m=[
    exit_point.tolist(),
    (exit_point - 7.5 * along).tolist(),
    (exit_point - 7.5 * along + 7.5 * across).tolist(),
],
reference_lengths_m=[7.5, 7.5],
```

The sum of the segment reference lengths must equal the fraction of full tether length that has been paid out. For the fully deployed case, 5 + 5 m is invalid when the nominal tether is 15 m. M2e raises `Rest lengths must sum to paid-out tether length.` if this invariant fails.

Also update the hardcoded tether description in the script's generated `ASSUMPTIONS.txt` text to 15 m and 150 g. Keep the winding dimensions documented as assumptions. For future edits, define the tether length, linear density and half-length once and derive the wire mass, segment reference lengths and node offsets from those variables.

Rerun the example with a fresh output folder, such as `results/m2e-cad-budget-r2`. The other four mass budgets in the sensitivity study use the same tether inputs as the nominal case.

## 4. Results and sensitivity study

### 4.1 Nominal CAD configuration

The following results are from the archived preliminary budget run using the 10 m tether. COM positions are referenced to the ADCS group COM along CAD axes. The inertia values are the sorted principal moments about the instantaneous assembly COM.

| Payout (%) | COM Y (m) | J1 (kg·m²) | J2 (kg·m²) | J3 (kg·m²) |
| ---: | ---: | ---: | ---: | ---: |
| 0 | -0.14425 | 0.005345 | 0.025419 | 0.026082 |
| 25 | -0.15624 | 0.005335 | 0.085355 | 0.086017 |
| 50 | -0.19222 | 0.005323 | 0.469014 | 0.469675 |
| 75 | -0.25220 | 0.005310 | 1.475401 | 1.476063 |
| 100 | -0.33616 | 0.005297 | 3.394528 | 3.395190 |
| 100, bent | -0.28818 | 0.168249 | 1.984446 | 2.146748 |

The total assembly mass remains 2.605389 kg in all six cases. The long straight tether produces a substantial increase in transverse inertia. Bending the tether redistributes that inertia among the three principal moments.

Changing the archived model to 15 m at constant linear density produces the following reference values, independently of any locally edited demonstration file.

| Configuration | Total mass (kg) | COM Y (m) | J3 (kg·m²) |
| --- | ---: | ---: | ---: |
| Fully stowed, 15 m | 2.655389 | -0.14673 | 0.026947 |
| Fully extended, 15 m | 2.655389 | -0.57039 | 11.091155 |
| Fully extended, bent, 15 m | 2.655389 | -0.46448 | 6.975935 |

These are static inertia predictions for the stated geometry and assumed mass distribution. They establish the configuration dependence of the model and do not establish actual orbital behaviour.

### 4.2 Mass budget comparisons

The CAD budget demo evaluates five separate mass allocations, with six geometry cases per allocation, producing 30 rows in `sensitivity.csv`.

- `equal` — original allocation of 3.5 kg evenly across the 18 hardware groups.
- `equal_matched` — nominal hardware total divided equally across the same groups.
- `spool_200g` — nominal budget with a 200 g deployment mechanism.
- `spool_350g` — nominal budget with a 350 g deployment mechanism.
- `spool_500g` — nominal budget with a 500 g deployment mechanism.

The following table uses the fully stowed 10 m reference configuration. The equal-matched case controls for total hardware mass. The three spool cases vary only the hardware mass assignment, preserving the legacy mechanism geometry.

| Budget | Total mass (kg) | COM Y relative to ADCS (mm) | Largest principal moment (kg·m²) | Initial X angular acceleration (rad/s²) |
| --- | ---: | ---: | ---: | ---: |
| Original equal | 3.600 | -122.80 | 0.040068 | 2.524e-5 |
| Equal, mass-matched | 2.605 | -124.47 | 0.029348 | 3.444e-5 |
| 200 g mechanism | 2.455 | -136.20 | 0.023120 | 4.330e-5 |
| 350 g mechanism | 2.605 | -144.25 | 0.026082 | 3.837e-5 |
| 500 g mechanism | 2.755 | -151.42 | 0.028745 | 3.480e-5 |

The initial angular acceleration is computed from the complete system tensor about its COM, using a prescribed torque vector of [1e-6, 0, 0] N·m in CAD axes at zero angular velocity, with the geometry frozen:

```text
alpha_B = solve(I_system, torque_B)
```

The calculation includes the products of inertia. It is an instantaneous rigid-body diagnostic, without motor torque, magnetic field restrictions, deployment kinematics or flexible-body angular momentum. The prescribed torque is illustrative and does not represent a confirmed actuator capability.

At matched total mass, changing the allocation moves the stowed COM approximately 19.78 mm along negative Y and increases the example initial X angular acceleration by 11.4%. These differences demonstrate sensitivity to the placement of subsystem masses.

### 4.3 Original uniform box comparison

In addition to the mass budget comparison, `comparison.json` compares the nominal CAD-derived bus inertia against a uniform box of the same rigid bus mass and COM. The example uses dimensions 0.1 × 0.3 × 0.1 m along CAD X, Y and Z. The separate deployment hardware, tether mass, exit point and prescribed configurations are held fixed.

The file stores the box-based full assembly tensor and the CAD-based tensor minus the box-based tensor. Both are evaluated about the common instantaneous system COM in the same axes. This comparison isolates the effect of replacing the fixed bus inertia. It is a controlled comparison, not an independent measurement of accuracy. The legacy box path remains available for reproduction of earlier studies.

## 5. Running M2e with user-assigned mass properties

The CAD demonstration is useful while actual component masses are unavailable. For a physical or independently estimated inventory, use the standard M2d.4–M2e workflow.

Begin with the reviewed groups and fill the original M2d.4 `01_masses.csv` using the appropriate method and traceable source. Use the prefixes `MEASURED`, `DATASHEET`, `CALCULATED` or `ESTIMATED` to describe the source of the input. Retain the other inventory columns unchanged.

```bash
massdir=results/m2d4-r3
python -m edtsim.inertia.mass check "$massdir"
python -m edtsim.inertia.mass build "$massdir" \
  -o "$massdir/mass_inventory-physical.json"

python -m edtsim.inertia.spacecraft wizard \
  "$massdir/mass_inventory-physical.json" -o results/setup-physical.json

python -m edtsim.inertia.spacecraft check \
  "$massdir/mass_inventory-physical.json" results/setup-physical.json

python -m edtsim.inertia.spacecraft build \
  "$massdir/mass_inventory-physical.json" results/setup-physical.json \
  -o results/m2d5-physical-r1
```

The mass check must report zero open review IDs and zero unassigned groups before the build. Enter `ADCS` for the reference group in the M2d.5 wizard. For the current QSET conceptual design, select option 1 (add tether from measurements) and `Legacy Spool` for the retained deployment hardware. The same interface supports other reviewed CAD models and group names.

### 5.1 Tether ownership

| M2d.5 option | M2e treatment |
| --- | --- |
| Add tether from measurements | Add wire mass once using total mass, linear density, or diameter and material density for solid circular wire. Supply winding inner and outer radii, width, axis and COM. |
| Use a separate wound tether group from CAD | Take winding mass, COM and inertia from the separate CAD group. Supply full tether length to calculate the mass per metre. Transfer the paid-out mass from the winding between configurations. |
| No tether | Keep all groups fixed. Generate one static snapshot without deployment inputs or a sweep scenario. |

Assign Legacy Spool the retained hardware mass only. Exclude separately modelled tether material and end mass. If the obsolete spring-driven geometry misrepresents the replacement motor-driven mechanism, use a documented `CUSTOM` assignment or a revised CAD model. The simulator checks membership and mass balance but cannot detect double counting hidden inside a user-entered mass.

### 5.2 Build deployment inputs and results

```bash
model=results/m2d5-physical-r1/spacecraft_mass_model.json
python -m edtsim.inertia.deployment wizard "$model" -o results/tether-physical.json
python -m edtsim.inertia.deployment check "$model" results/tether-physical.json
python -m edtsim.inertia.deployment build "$model" results/tether-physical.json \
  -o results/m2e-physical-r1
```

Omit `-o` in the wizard to preview. Check evaluates configurations without writing files. Build requires a fresh output directory. If the M2d.5 spacecraft export changes, generate a new tether input file so that its fingerprint and reference positions match.

Enter winding and exit positions in metres from the reference group COM along CAD axes. To convert a point from absolute CAD metres, subtract `frame.origin_CAD_m`. Enter directions as three numbers separated by spaces. The hardware COM offered as the winding center is a convenience. Enter the actual exit point independently.

Press Enter for zero separate end mass when appropriate. A positive point mass requires its stowed location and moves to the free end for every nonzero payout fraction. The resulting instantaneous change in location near zero payout is a modelling approximation.

For braided, porous or composite tether, prefer total mass or linear density. For a solid circular wire, linear density is the material density multiplied by π times diameter squared divided by four. Document the source of all inputs. Input validation cannot certify winding capacity, geometry clearances or measurement accuracy.

### 5.3 Additional configuration sweeps

Edit the saved tether input and rerun check and build. Each sweep must have a unique ID. The default straight sweep covers 0%, 25%, 50%, 75% and 100% payout. Change the fractions or add a sweep with a different nonzero payout direction. The run is limited to 2,000 cases by default.

Bent cases require nodes in order starting at the exit point. Supply one positive unstretched reference length per segment, with a sum equal to the deployment fraction multiplied by total tether length. If omitted, the simulator assigns equal material mass to each segment, regardless of the differences between their instantaneous lengths. The bent fraction must be positive.

For the externally added tether option, the following example can be appended to the tether input's `sweeps` array to compare lengths at fixed linear density. The direction corresponds to the illustrative QSET axis convention.

```json
{
  "id": "lengths",
  "kind": "design_grid",
  "axes": {"tether.length_m": [5, 10, 15]},
  "fractions": [0, 0.5, 1],
  "direction_B": [0, -1, 0],
  "provenance": {
    "status": "illustrative",
    "source": "Example lengths",
    "revision": "1"
  }
}
```

This grid changes total tether mass across design lengths. Externally added tether grids can also vary linear density, winding radii and width. A tip-mass grid with positive values requires a positive baseline and stowed position. Rebuild upstream for changes to CAD-owned properties.

## 6. Reference frames and generated files

Three reference points are distinguished throughout M2e.

| Tensor | Origin |
| --- | --- |
| `I_system_*` | Instantaneous complete-system COM |
| `I_bus_*` | Rigid bus COM, excluding the separately represented spool hardware and tether |
| `I_reference_*` | Reference group COM, typically ADCS |

All three tensors use the same axes, following the exported CAD axes. A change of origin is a translation. The CAD-to-body rotation in the current workflow is the identity. Verify that this axis convention agrees with the ADCS sensor and actuator definitions before using the tensors in an attitude model.

The M2d.5 fixed hardware subtotal includes retained deployment hardware. M2e separates that hardware from the rigid bus for the mission model. The two contributions are combined once when calculating system properties.

For each component with mass m_i, center c_i and centroidal inertia J_i, the total tensor about the system COM c is calculated using the parallel-axis theorem:

```text
M = sum(m_i)
c = sum(m_i * c_i) / M
d_i = c_i - c
J_system = sum(J_i + m_i * ((d_i · d_i) * identity - outer(d_i, d_i)))
```

M2e translates reference-relative input positions into rigid bus COM coordinates for the existing M2b engine. The output offset `frame.bus_com_from_reference_B_m` is the position of the bus COM relative to the selected reference. Adding this offset to `com_B_m` recovers `com_from_reference_B_m`. Off-diagonal inertia entries are signed matrix entries.

### 6.1 CAD demonstration output

```text
results/m2e-cad-budget-r1/
├── synthetic_inventory/
│   ├── 01_masses.csv
│   ├── inputs.json
│   └── START_HERE.txt
├── static/
│   ├── spacecraft_mass_model.json
│   ├── component_properties.csv
│   ├── mass_properties_report.md
│   └── validation.json
├── deployment/
│   ├── deployment.csv
│   ├── deployment.json
│   └── scenario.json
├── tether.json
├── comparison.json
├── sensitivity.csv
└── ASSUMPTIONS.txt
```

| File | Contents |
| --- | --- |
| `synthetic_inventory/01_masses.csv` | Assigned demonstration mass inputs, including densities and source notes |
| `static/spacecraft_mass_model.json` | Nominal M2d.5 export, component geometry properties, mass sources and frame |
| `static/component_properties.csv` | Individual group masses, positions, roles and mass sources |
| `static/mass_properties_report.md` | Static assembly properties and validation warnings |
| `static/validation.json` | Static mass and inertia consistency checks |
| `deployment/deployment.csv` | Payout fraction, unstretched deployed length, constituent masses, COM positions and all nine entries of each inertia tensor in kg·m² |
| `deployment/deployment.json` | Detailed frame, input provenance, mass subtotals, principal moments and case records |
| `deployment/scenario.json` | Replayable M2b scenario in rigid bus COM coordinates |
| `tether.json` | M2e configuration inputs relative to the selected reference group |
| `comparison.json` | Uniform box comparison tensor and difference for each nominal configuration |
| `sensitivity.csv` | Mass, reference-relative COM, sorted principal moments and illustrative initial angular acceleration for all 30 configurations |
| `ASSUMPTIONS.txt` | Main illustrative model choices and scope limitations |

Standalone M2d.5 and M2e runs produce their respective static and deployment files directly in the specified output folders. A no-tether run does not write `scenario.json`.

The scenario's positions and the detailed case `input_model` and `geometry` values use bus COM coordinates. The separate tether input uses the reference-group origin. Do not apply the translation twice. The recorded inventory mass-by-source subtotals cover the original M2d.5 groups. Tether inputs have separate provenance.

For a CAD demonstration, replay the nominal scenario using:

```bash
python scripts/sweep_mass_properties.py \
  results/m2e-cad-budget-r1/deployment/scenario.json \
  -o results/m2e-replay-r1
```

## 7. Verification and milestone completion

The verification results recorded during M2e development and local integration are:

| Verification activity | Result |
| --- | --- |
| M2e-specific tests | 25 passed |
| Full local regression suite after M2e patch | 361 passed, 9 skipped |
| Standalone synthetic example | Six configurations executed |
| CAD budget integration | 18 groups and six nominal configurations |
| CAD sensitivity study | 30 configurations across five budgets |
| Conservation of mass | Passed within each reference design |
| CAD bus to legacy box comparison | Executed |
| 15 m reference input | Re-evaluated with consistent straight and bent geometry |

The numerical checks cover CAD export consistency, zero end mass, separate CAD winding, the reference-frame transformation, straight and segmented tether equivalence, the parallel-axis calculation, invalid input rejection and M2b scenario replay. The CAD-based run was also completed locally and its generated files reviewed. The 15 m table above is a reference recalculation using the archived budget. Compare subsequent runs against their own saved configuration inputs.

The reported regression counts are from the project checkout following application of the M2e patch. For later runs, use:

```bash
python -m pytest tests/test_m2e.py -v
python -m pytest -rs
```

The `-rs` option reports skip reasons. Review any skips and unexpected changes in test counts before merging or releasing changes. The nine skip reasons were not recorded in this report.

Numerical validation and functional integration are complete for the present model and available inputs. A physically valid inertia tensor must be symmetric, have nonnegative principal moments and satisfy the principal moment triangle inequalities. These checks and mass conservation are necessary for meaningful results, but cannot independently validate the assigned spacecraft mass distribution.

## 8. Limitations and remaining physical validation

The current QSET model is intended as a preliminary analysis configuration while the hardware design evolves. The remaining work is to replace the illustrative assumptions with controlled physical inputs and verify the resulting properties.

| Outstanding item | Required follow-up |
| --- | --- |
| Component masses | Measure or obtain confirmed specifications for each assembly. Maintain traceable mass sources and uncertainties. |
| CAD revision | Confirm grouping completeness, materials, overlaps, wiring, fasteners, mounting hardware and any newly introduced components. |
| Deployment hardware | Replace the outdated spring-driven deployment geometry and its retained-hardware mass proxy with the motor-driven design. |
| Tether | Confirm material, linear density, length, winding geometry, payout direction, exit point and any separate end mass. |
| Body axes | Verify the CAD axes against actual ADCS sensor, actuator and body-frame definitions. |
| Assembly mass and COM | Compare with an independent mass budget and a representative assembled-spacecraft measurement. |
| Inertia tensor | Compare against independently derived inertia estimates or a representative physical measurement. Define acceptance tolerances using uncertainty and mission requirements. |

The remaining winding is represented using a fixed spatial distribution with mass scaled by the undeployed fraction. The deployed tether is a slender zero-radius rod or sequence of rods. The model does not verify spool packing or clearances, simulate layer-by-layer unwinding, determine motor loads or solve flexible dynamics. Antennas are represented in the configuration shown in the available CAD export.

When coupling M2 to the attitude and mechanical tether models, preserve the frame conventions and ownership of each mass contribution. If a flexible tether solver already represents tether nodes, mass and angular momentum separately, also using the full system tensor as the rigid bus inertia would double count that contribution. Use consistent mass properties and state definitions for the integrated solver.

**M2 is complete as a software milestone. Physical model validation remains an engineering task as representative hardware data become available.** The interfaces allow those updates without reconstructing the core mass properties calculation.
