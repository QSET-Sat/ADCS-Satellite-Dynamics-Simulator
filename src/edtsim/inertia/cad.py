"""M2c. STEP geometry in CAD axes. No physical groups or mass assignments."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from importlib.metadata import version
import numpy as np

SCHEMA = 1


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def measure(shape):
    """Placed shape in mm. Return SI integrals only for valid solids."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box

    row = dict(
        kind=shape.ShapeType().name[7:],
        bounds_m=None,
        volume_m3=None,
        centroid_m=None,
        inertia_centroid_m5=None,
        status="non_solid",
    )
    try:
        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(shape, box, False, False)
        if not box.IsVoid() and not box.IsOpen():
            row["bounds_m"] = (np.array(box.Get()).reshape(2, 3) * 1e-3).tolist()
        if shape.ShapeType() != TopAbs_SOLID:
            return row
        if not BRepCheck_Analyzer(shape).IsValid():
            return dict(row, status="invalid_solid")
        props = GProp_GProps()
        err = BRepGProp.VolumeProperties_s(shape, props, 1e-8, True, False)
        v = props.Mass() * 1e-9
        c = np.array(props.CentreOfMass().Coord()) * 1e-3
        m = props.MatrixOfInertia()
        J = (
            np.array([[m.Value(i, j) for j in range(1, 4)] for i in range(1, 4)])
            * 1e-15
        )
        if not np.isfinite([v, err, *c, *J.flat]).all() or v <= 0 or err > 1e-6:
            return dict(row, status="unreliable_integral")
        a, b, d = np.linalg.eigvalsh(J)
        if a <= 0 or d > (a + b) * (1 + 1e-6):
            return dict(row, status="invalid_tensor")
        row.update(
            status="ok",
            volume_m3=v,
            centroid_m=c.tolist(),
            inertia_centroid_m5=J.tolist(),
        )
    except Exception as exc:
        row.update(status="geometry_error", detail=str(exc))
    return row


def extract(path):
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_LabelSequence, TDF_Label
    from OCP.TDataStd import TDataStd_Name
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool as ST
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS_Iterator
    from OCP.TopAbs import TopAbs_COMPOUND, TopAbs_COMPSOLID

    doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(False)
    reader.SetLayerMode(False)
    reader.SetPropsMode(False)
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise ValueError("Cannot read STEP")
    reader.ChangeReader().SetSystemLengthUnit(1.0)
    if not reader.Transfer(doc):
        raise ValueError("STEP transfer failed")
    roots = TDF_LabelSequence()
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    tool.GetFreeShapes(roots)
    rows = []

    # Recover individual BREP names even for flattened assembly exports.
    from OCP.StepShape import (
        StepShape_ManifoldSolidBrep,
        StepShape_ShellBasedSurfaceModel,
    )

    transfer = reader.Reader().WS().TransferReader()
    process = transfer.TransientProcess()
    from OCP.STEPConstruct import STEPConstruct
    from OCP.TopTools import TopTools_IndexedMapOfShape

    index = TopTools_IndexedMapOfShape()
    names = {}
    for i in range(1, process.NbMapped() + 1):
        ent = process.Mapped(i)
        if isinstance(
            ent, (StepShape_ManifoldSolidBrep, StepShape_ShellBasedSurfaceModel)
        ):
            shape = STEPConstruct.FindShape_s(process, ent)
            if not shape.IsNull():
                names.setdefault(
                    index.Add(shape.Located(TopLoc_Location())), []
                ).append(
                    dict(
                        name=ent.Name().ToCString() if ent.Name() else "",
                    )
                )

    def name(label):
        attr = TDataStd_Name()
        return (
            attr.Get().ToExtString()
            if label.FindAttribute(TDataStd_Name.GetID_s(), attr)
            else ""
        )

    def emit(s, key, trail):
        if s.IsNull():
            raise ValueError("Null shape at " + key)
        if s.ShapeType() in (TopAbs_COMPOUND, TopAbs_COMPSOLID):
            it = TopoDS_Iterator(s)
            n = 0
            while it.More():
                n += 1
                emit(it.Value(), key + "." + str(n), trail)
                it.Next()
            if n:
                return
        t = s.Location().Transformation()
        pose = [
            [t.Value(i, j) * (0.001 if j == 4 else 1) for j in range(1, 5)]
            for i in range(1, 4)
        ]
        rows.append(
            dict(
                id="STEP-" + key,
                path=trail,
                pose_3x4=pose,
                source=names.get(index.FindIndex(s.Located(TopLoc_Location())), []),
                **measure(s),
            )
        )

    def walk(label, parent, key, trail):
        ref = TDF_Label()
        if ST.GetReferredShape_s(label, ref):
            parent = parent.Multiplied(ST.GetLocation_s(label))
        else:
            ref = label
        trail = trail + [dict(occurrence=name(label), definition=name(ref))]
        children = TDF_LabelSequence()
        if ST.GetComponents_s(ref, children, False) and children.Length():
            for i in range(1, children.Length() + 1):
                walk(children.Value(i), parent, key + "/" + str(i), trail)
        else:
            emit(ST.GetShape_s(ref).Moved(parent), key, trail)

    for i in range(1, roots.Length() + 1):
        walk(roots.Value(i), TopLoc_Location(), str(i), [])
    if not rows:
        raise ValueError("Empty STEP assembly")
    return rows


def glb_index(path):
    """Optional independent scene index. No STEP correspondence implied."""
    import struct

    with path.open("rb") as f:
        header = f.read(20)
        if len(header) != 20:
            raise ValueError("Truncated GLB")
        magic, v, size, n, kind = struct.unpack("<4sIII4s", header)
        if (
            (magic, v, kind) != (b"glTF", 2, b"JSON")
            or size != path.stat().st_size
            or n > size - 20
        ):
            raise ValueError("Invalid GLB 2 header")
        data = json.loads(f.read(n).decode("utf8"))
    return dict(
        sha256=digest(path),
        scenes=data.get("scenes", []),
        nodes=[
            {
                k: node[k]
                for k in (
                    "name",
                    "children",
                    "mesh",
                    "translation",
                    "rotation",
                    "scale",
                    "matrix",
                )
                if k in node
            }
            for node in data.get("nodes", [])
        ],
    )


def encode(obj):
    return json.dumps(obj, allow_nan=False, sort_keys=True, separators=(",", ":"))


def inventory(path, cache=None):
    path = Path(path)
    key = dict(
        schema=SCHEMA,
        step_sha256=digest(path),
        kernel=version("cadquery-ocp"),
        importer_sha256=digest(Path(__file__)),
    )
    if cache is not None:
        cache = Path(cache)
        cache.mkdir(parents=True, exist_ok=True)
        target = cache / (hashlib.sha256(encode(key).encode()).hexdigest() + ".json")
        if target.exists():
            try:
                saved = json.loads(target.read_text(encoding="utf8"))
                if (
                    saved["key"] == key
                    and saved["checksum"]
                    == hashlib.sha256(encode(saved["rows"]).encode()).hexdigest()
                ):
                    return saved
            except (ValueError, KeyError, TypeError):
                pass
    rows = extract(path)
    if digest(path) != key["step_sha256"]:
        raise ValueError("STEP changed during import")
    result = dict(
        key=key, rows=rows, checksum=hashlib.sha256(encode(rows).encode()).hexdigest()
    )
    if cache is not None:
        from tempfile import NamedTemporaryFile

        with NamedTemporaryFile("w", dir=cache, delete=False, encoding="utf8") as tmp:
            tmp.write(encode(result))
        Path(tmp.name).replace(target)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--cache", type=Path)
    p.add_argument("--glb", type=Path)
    args = p.parse_args(argv)
    out = args.output
    if out.exists():
        p.error("Choose a new output directory to protect previous reviews")
    result = inventory(args.step, args.cache)
    rows = result["rows"]
    scene = glb_index(args.glb) if args.glb else None
    out.mkdir(parents=True)
    if scene is not None:
        (out / "glb_index.json").write_text(encode(scene), encoding="utf8")
    summary = dict(
        result["key"],
        frame="CAD",
        count=len(rows),
        statuses=dict(Counter(r["status"] for r in rows)),
        rows_sha256=result["checksum"],
    )
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    (out / "inventory.json").write_text(encode(result), encoding="utf8")
    with (out / "review.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "group",
                "kind",
                "status",
                "volume_m3",
                "cx_m",
                "cy_m",
                "cz_m",
                "bounds_m",
                "cad_path",
                "source",
            ]
        )
        for r in rows:
            w.writerow(
                [
                    r["id"],
                    "",
                    r["kind"],
                    r["status"],
                    r["volume_m3"],
                    *(r["centroid_m"] or [None] * 3),
                    encode(r["bounds_m"]),
                    encode(r["path"]),
                    encode(r["source"]),
                ]
            )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
