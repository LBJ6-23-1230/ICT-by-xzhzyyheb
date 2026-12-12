"""The enhanced renderer ships entirely with the workbench, not through a CDN."""
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_workbench_loads_bundled_ark_renderer():
    static = ROOT / "app" / "static"
    yacht = (static / "ark-yacht.js").read_text(encoding="utf-8")
    assert 'import("./ark-model/renderer.js")' in yacht
    assert (static / "ark-model" / "renderer.js").is_file()
    assert "MIT License" in (static / "ark-model" / "THREE-LICENSE.txt").read_text()
    # The original accessible canvas and its independent knowledge-point overlay stay in place.
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert '<canvas id="arkVessel" tabindex="0"' in page
    assert '<ul id="arkSeaPoints"' in page
    assert 'id="arkPodium" class="ark-podium" aria-label="累计方舟币排名前三位"' in page


def test_default_hull_is_jade_and_geometry_is_bundled():
    model = ROOT / "app" / "static" / "ark-model" / "jade-ark.glb"
    data = model.read_bytes()
    magic, version, length, json_length = struct.unpack_from("<4sIII", data)
    assert (magic, version, length) == (b"glTF", 2, len(data))
    gltf = json.loads(data[20:20 + json_length])
    assert all("uri" not in buffer for buffer in gltf["buffers"])
    assert all("uri" not in image for image in gltf.get("images", []))
    assert {n["name"] for n in gltf["nodes"]} == {
        "HULL_WEB", "DECK_AND_CABIN_WEB", "RIGGING_AND_HARDWARE_WEB",
        "SAILS_WEB", "FLAG_WEB", "LAMPS_WEB",
    }
    paint = next(m for m in gltf["materials"] if m["name"].startswith("HullPaint"))
    r, g, b, _ = paint["pbrMetallicRoughness"]["baseColorFactor"]
    assert g > b > r
    assert len(data) < 2_500_000
