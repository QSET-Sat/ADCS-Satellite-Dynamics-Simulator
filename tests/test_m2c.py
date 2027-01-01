import pytest
import numpy as np
from edtsim.inertia import cad

pytest.importorskip("OCP")
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakeSphere,
)
from OCP.gp import gp_Trsf, gp_Ax1, gp_Pnt, gp_Dir, gp_Vec
from OCP.TopLoc import TopLoc_Location
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.IFSelect import IFSelect_RetDone


@pytest.mark.parametrize(
    "builder,volume,diag",
    [
        (
            lambda: BRepPrimAPI_MakeBox(10, 20, 30),
            6000,
            np.array([1300, 1000, 500]) / 12,
        ),
        (lambda: BRepPrimAPI_MakeCylinder(10, 30), 3000 * np.pi, [100, 100, 50]),
        (lambda: BRepPrimAPI_MakeSphere(10), 4000 * np.pi / 3, [40] * 3),
    ],
)
def test_integrals(builder, volume, diag):
    r = cad.measure(builder().Shape())
    assert r["status"] == "ok"
    np.testing.assert_allclose(r["volume_m3"], volume * 1e-9, rtol=1e-7)
    np.testing.assert_allclose(
        r["inertia_centroid_m5"], np.diag(diag) * volume * 1e-15, rtol=1e-6, atol=1e-20
    )


def test_face():
    box = BRepPrimAPI_MakeBox(10, 20, 30)
    r = cad.measure(box.TopFace())
    assert r["status"] == "non_solid" and r["volume_m3"] is None


def assembly(path):
    doc = TDocStd_Document(TCollection_ExtendedString("BinXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    root = tool.NewShape()
    unit = tool.NewShape()
    part = tool.AddShape(BRepPrimAPI_MakeBox(10, 20, 30).Shape(), False)
    for x in [0, 50]:
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(x, 0, 0))
        tool.AddComponent(unit, part, TopLoc_Location(t))
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(0, 0, 1)), np.pi / 4)
    t.SetTranslationPart(gp_Vec(100, 0, 0))
    tool.AddComponent(root, unit, TopLoc_Location(t))
    tool.UpdateAssemblies()
    w = STEPCAFControl_Writer()
    assert w.Transfer(doc)
    assert w.Write(str(path)) == IFSelect_RetDone


def test_nested_repeated(tmp_path):
    path = tmp_path / "pair.step"
    assembly(path)
    rows = cad.extract(path)
    assert len(rows) == len(set(r["id"] for r in rows)) == 2
    h = 2**-0.5
    R = np.array([[h, -h, 0], [h, h, 0], [0, 0, 1]])
    for x, row in zip([0, 50], sorted(rows, key=lambda r: r["centroid_m"][0])):
        np.testing.assert_allclose(
            row["centroid_m"], (R @ [x + 5, 10, 15] + [100, 0, 0]) * 1e-3
        )
        np.testing.assert_allclose(
            row["inertia_centroid_m5"],
            R @ np.diag([1300, 1000, 500]) @ R.T * 500e-15,
            atol=1e-19,
        )
        np.testing.assert_allclose(np.array(row["pose_3x4"])[:, :3], R, atol=1e-10)
        assert len(row["path"]) == 3


def test_cache(tmp_path, monkeypatch):
    path = tmp_path / "pair.step"
    assembly(path)
    first = cad.inventory(path, tmp_path)
    monkeypatch.setattr(cad, "extract", lambda p: pytest.fail("unexpected reimport"))
    assert first == cad.inventory(path, tmp_path)


def test_bad_input(tmp_path):
    path = tmp_path / "bad.step"
    path.write_bytes(b"invalid")
    with pytest.raises(ValueError):
        cad.extract(path)
    with pytest.raises(ValueError):
        cad.glb_index(path)


def test_review_and_optional_glb(tmp_path):
    import csv, json, struct

    path = tmp_path / "model.step"
    assembly(path)
    out = tmp_path / "first"
    cache = tmp_path / "cache"
    cad.main([str(path), "-o", str(out), "--cache", str(cache)])
    with (out / "review.csv").open() as f:
        rows = list(csv.DictReader(f))
    inv = json.loads((out / "inventory.json").read_text())
    assert [r["id"] for r in rows] == [r["id"] for r in inv["rows"]]
    assert all(r["group"] == "" for r in rows)
    assert not (out / "glb_index.json").exists()
    with pytest.raises(SystemExit):
        cad.main([str(path), "-o", str(out)])
    glb = tmp_path / "scene.glb"
    data = json.dumps(
        dict(asset=dict(version="2.0"), nodes=[dict(name="test")])
    ).encode()
    data += b" " * (-len(data) % 4)
    glb.write_bytes(
        struct.pack("<4sIII4s", b"glTF", 2, 20 + len(data), len(data), b"JSON") + data
    )
    second = tmp_path / "second"
    cad.main([str(path), "-o", str(second), "--cache", str(cache), "--glb", str(glb)])
    assert (second / "inventory.json").read_bytes() == (
        out / "inventory.json"
    ).read_bytes()
    assert (
        json.loads((second / "glb_index.json").read_text())["nodes"][0]["name"]
        == "test"
    )


def test_corrupted_cache_and_revision(tmp_path):
    path = tmp_path / "model.step"
    assembly(path)
    first = cad.inventory(path, tmp_path)
    cache = next(tmp_path.glob("*.json"))
    cache.write_text('{"key":null}')
    assert cad.inventory(path, tmp_path) == first
    path.write_bytes(path.read_bytes() + b"\n")
    assert cad.inventory(path, tmp_path)["key"] != first["key"]


def test_brep_label_is_not_a_group(tmp_path):
    path = tmp_path / "labelled.step"
    assembly(path)
    raw = path.read_bytes()
    path.write_bytes(
        raw.replace(b"MANIFOLD_SOLID_BREP('',", b"MANIFOLD_SOLID_BREP('bracket',")
    )
    rows = cad.extract(path)
    assert all(r["source"] == [{"name": "bracket"}] for r in rows)
    assert len(set(r["id"] for r in rows)) == 2
