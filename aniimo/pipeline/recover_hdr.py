"""Preserve Unity RGBAHalf textures as uncompressed scanline OpenEXR."""

import struct

import numpy as np

from .io_utils import atomic_path


def save_rgba_half(path, data, width, height):
    image = np.frombuffer(data, "<f2", width * height * 4).reshape(height, width, 4)[::-1]
    pack = struct.pack

    def attr(name, kind, value):
        return name + b"\0" + kind + b"\0" + pack("<I", len(value)) + value

    channels = b"".join(c + b"\0" + pack("<i4xii", 1, 1, 1) for c in (b"A", b"B", b"G", b"R")) + b"\0"
    box = pack("<4i", 0, 0, width - 1, height - 1)
    header = (pack("<II", 20000630, 2) + attr(b"channels", b"chlist", channels)
              + attr(b"compression", b"compression", b"\0") + attr(b"dataWindow", b"box2i", box)
              + attr(b"displayWindow", b"box2i", box) + attr(b"lineOrder", b"lineOrder", b"\0")
              + attr(b"pixelAspectRatio", b"float", pack("<f", 1))
              + attr(b"screenWindowCenter", b"v2f", pack("<ff", 0, 0))
              + attr(b"screenWindowWidth", b"float", pack("<f", 1)) + b"\0")
    offset = len(header) + 8 * height
    stride = 8 + width * 8
    with atomic_path(path) as tmp, tmp.open("wb") as fp:
        fp.write(header)
        fp.write((np.arange(height, dtype="<u8") * stride + offset).tobytes())
        for i, row in enumerate(image):
            fp.write(pack("<iI", i, width * 8))
            fp.write(row.T[::-1].tobytes())
