# M2c — STEP geometry inventory

M2c prepares geometry for manual review. M2a and M2b still use the box model.
This module never infers a physical group, material, mass or spacecraft body frame.

## Run from the repository root

Tested with Python 3.12. Install the optional CAD dependency in a virtual environment.

```bash
python -m pip install -e '.[cad,dev]'
python -m pytest
python -m edtsim.inertia.cad "Assembly 1 (1).step" -o results/m2c-r1 --cache results/cad-cache
```

Use a fresh output directory for each review. Reuse the same cache directory.
The cache key includes source bytes, module bytes, kernel version and schema.
A row checksum protects against accidental edits to cached geometry. Treat caches
as local build products. The original CAD files are separate inputs.

Add `--glb "Assembly 1.glb"` to export the optional GLB 2 scene and node
index. This reads scene metadata only. It never matches nodes to STEP solids,
fills missing geometry or uses mesh triangles for integration.

## Review procedure

1. Check the STEP digest and status counts in summary.json. Compare occurrence
   counts with the export and inspect unexpectedly missing or repeated shapes.
   A part definition can occur more than once. A CAD solid may represent only
   a fraction of a purchased component.
2. Copy review.csv into a working directory. Filter by CAD path and bounds,
   then enter your group keys in the blank group column. Keep the original
   IDs intact. The CSV is a worksheet. M2c does not read it back.
3. Keep every unresolved item visible. A surface could be a cosmetic detail or
   real hardware needing a separate model. Null properties never mean zero mass.
   Review attempted exclusions and group coverage before M2d mass assignment.
4. For the preliminary tether mechanism, reconcile the 20 parts against M2a's
   separate spool hardware, tether material and end mass before assigning any
   rigid bus mass. Do not count the same hardware in two places.
5. Recheck assignments on every export. IDs encode a traversal path within a
   particular import. Neither numeric order nor shared placement proves identity.
   Match a review to both the STEP digest and rows checksum.

## Geometry conventions

inventory.json holds the import key, checksum and rows. Each path retains CAD
occurrence and definition names. Slashes in IDs descend assembly levels and
dots descend compound geometry. pose_3x4 contains the kernel placement [R | t]
with t in metres. A baked-in orientation can have identity placement. Bounds
are axis-aligned minimum and maximum coordinates in metres.

Centroids and tensors are **already expressed in CAD axes**. Applying the
placement again would double-transform the part. For volume V and centroid c,
the geometric tensor is the integral of (r²I − rrᵀ) over volume, where
r = x − c. Units are m⁵. A uniform material of density ρ gives mass ρV and
centroidal inertia ρJ in kg m². No uniform-density assumption is applied to an
electronics assembly here. M2e must establish the body axes and rigid bus COM.

Only solids passing kernel validity, closed-volume integration and tensor checks
receive integrals. Non-solids, invalid geometry, unreliable integrals and errors
remain review items. A passing row cannot establish manufacturing accuracy,
absence of clashes, or completeness of a CAD export. No automatic healing,
union, overlap removal or assignment is performed.

## Verification and limitations

The optional tests cover a box, sphere, cylinder, face, rotated nested assembly
with two instances, STEP names, bad files, cache reuse and invalidation, output
protection and an optional GLB index. Without the CAD dependency these tests
are skipped. A source entry is a BREP label recovered by topology matching.
An empty list means no match was recovered. Labels can be blank or repeated.
The exact shape ID and path remain the review keys.

This extension was prepared against the saved M2b sweeps repository. For a
different checkout, run `git apply --check QSET_M2c.patch` first. If clean,
apply with `git apply QSET_M2c.patch`, then install the extras and run tests
as above. Preserve any newer work in your checkout.
