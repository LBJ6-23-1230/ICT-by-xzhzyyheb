"""Apply the workbench palette to the JSON material chunk of an authored GLB."""
import argparse
import json
import struct
from pathlib import Path


PALETTE = {
    "HullPaint": "23634e",
    "Antifouling": "303d32",
    "Bootstripe": "a8b789",
    "Sheer stripe": "dae2c8",
    "Cabin | warm": "e0e6ce",
    "Cabin and port": "284b4c",
    "Flag | cream": "d6e5b8",
    "Flag | maritime": "40795d",
    "Sails | cream": "ece9d7",
    "Sails | raised": "aeb6a0",
    "Fittings | worked": "b9985d",
}


def linear(channel):
    return channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4


def recolor(data):
    magic, version, length, json_length, chunk_type = struct.unpack_from("<4sIII4s", data)
    if (magic, version, length, chunk_type) != (b"glTF", 2, len(data), b"JSON"):
        raise ValueError("Expected a GLB 2.0 with a leading JSON chunk")
    gltf = json.loads(data[20:20 + json_length])
    for material in gltf["materials"]:
        for name, color in PALETTE.items():
            if material["name"].startswith(name):
                rgb = [linear(int(color[i:i + 2], 16) / 255) for i in (0, 2, 4)]
                material["pbrMetallicRoughness"]["baseColorFactor"] = [*rgb, 1]
    encoded = json.dumps(gltf, separators=(",", ":")).encode()
    encoded += b" " * (-len(encoded) % 4)
    payload = struct.pack("<I4s", len(encoded), b"JSON") + encoded + data[20 + json_length:]
    return struct.pack("<4sII", b"glTF", 2, 12 + len(payload)) + payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        parser.error("Use a separate output path")
    args.output.write_bytes(recolor(args.source.read_bytes()))


if __name__ == "__main__":
    main()
