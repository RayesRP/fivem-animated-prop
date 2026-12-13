"""Encode a PNG/JPEG into a real DXT5 (BC3) DDS, in pure Python.

Needed for AI-generated models: a Tripo/Meshy export ships PBR textures as PNG, and
nothing on this machine will turn one into a compressed DDS - Blender 5.1 removed
DDS from its writable formats, Pillow writes DDS uncompressed (4x the size, and not
what a drawable wants), and Sollumz has no compressor; it embeds the file's bytes
verbatim and rejects anything without a DDS header.

The encoder is deliberately simple rather than optimal: per 4x4 block it takes the
alpha min/max as the two alpha endpoints, the luminance min/max colours as the two
RGB565 endpoints, and assigns every texel to the nearest entry of the resulting
palette. That is the classic "range fit" and it is plenty for a game prop.

    python dds_encode.py <in.png> <out.dds> [max_size]

`max_size` downsamples the source if it is larger, so a 2048x2048 Tripo texture can
become a 512x512 map; the UVs are unaffected because they live in 0-1 space.
"""
import os
import struct
import sys


def rgb565(r, g, b):
    r5 = max(0, min(31, int(round(r / 255.0 * 31))))
    g6 = max(0, min(63, int(round(g / 255.0 * 63))))
    b5 = max(0, min(31, int(round(b / 255.0 * 31))))
    return (r5 << 11) | (g6 << 5) | b5


def unpack565(value):
    return (((value >> 11) & 0x1F) * 255 // 31,
            ((value >> 5) & 0x3F) * 255 // 63,
            (value & 0x1F) * 255 // 31)


def dds_header(width, height, four_cc=b"DXT5"):
    blocks = max(1, (width + 3) // 4) * max(1, (height + 3) // 4)
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x80000
    head = bytearray()
    head += b"DDS "
    head += struct.pack("<I", 124)
    head += struct.pack("<I", flags)
    head += struct.pack("<I", height)
    head += struct.pack("<I", width)
    head += struct.pack("<I", blocks * 16)
    head += struct.pack("<I", 0)
    head += struct.pack("<I", 0)
    head += b"\x00" * 44
    head += struct.pack("<I", 32)
    head += struct.pack("<I", 0x4)
    head += four_cc
    head += struct.pack("<I", 0) * 5
    head += struct.pack("<I", 0x1000)
    head += struct.pack("<I", 0) * 4
    assert len(head) == 128, len(head)
    return bytes(head)


def encode_block(texels):
    """16 (r, g, b, a) tuples, row major, -> one 16-byte BC3 block."""
    # ---- alpha: 8-entry interpolation between the min and max
    alphas = [t[3] for t in texels]
    a0, a1 = max(alphas), min(alphas)
    if a0 == a1:
        alpha_part = bytes([a0, a1]) + b"\x00" * 6
    else:
        table = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
        bits = 0
        for i, a in enumerate(alphas):
            best = min(range(8), key=lambda k: abs(table[k] - a))
            bits |= best << (3 * i)
        alpha_part = bytes([a0, a1]) + bits.to_bytes(6, "little")

    # ---- colour: 4-entry interpolation between the luminance extremes
    cols = [(t[0], t[1], t[2]) for t in texels]
    lum = [(0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2], c) for c in cols]
    c0 = rgb565(*max(lum)[1])
    c1 = rgb565(*min(lum)[1])
    if c0 == c1:
        colour_part = struct.pack("<HH", c0, c1) + b"\x00" * 4
    else:
        if c0 < c1:
            c0, c1 = c1, c0                       # 4-colour mode needs c0 > c1
        p0, p1 = unpack565(c0), unpack565(c1)
        palette = [p0, p1,
                   tuple((2 * p0[k] + p1[k]) // 3 for k in range(3)),
                   tuple((p0[k] + 2 * p1[k]) // 3 for k in range(3))]
        bits = 0
        for i, c in enumerate(cols):
            best = min(range(4),
                       key=lambda k: sum((palette[k][j] - c[j]) ** 2 for j in range(3)))
            bits |= best << (2 * i)
        colour_part = struct.pack("<HH", c0, c1) + bits.to_bytes(4, "little")

    block = alpha_part + colour_part
    assert len(block) == 16, len(block)
    return block


def encode(image, width, height):
    px = image.load()
    out = bytearray(dds_header(width, height))
    for by in range(0, height, 4):
        for bx in range(0, width, 4):
            texels = []
            for y in range(by, by + 4):
                for x in range(bx, bx + 4):
                    sx = min(x, width - 1)
                    sy = min(y, height - 1)
                    texels.append(px[sx, sy][:4] if len(px[sx, sy]) > 3
                                  else px[sx, sy] + (255,))
            out += encode_block(texels)
    return bytes(out)


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    from PIL import Image
    src, dst = sys.argv[1], sys.argv[2]
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else 512

    image = Image.open(src).convert("RGBA")
    source_size = image.size
    if max(image.size) > limit:
        scale = limit / float(max(image.size))
        size = (max(4, int(image.size[0] * scale) // 4 * 4),
                max(4, int(image.size[1] * scale) // 4 * 4))
        image = image.resize(size, Image.LANCZOS)
    width, height = image.size

    data = encode(image, width, height)
    folder = os.path.dirname(os.path.abspath(dst))
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(dst, "wb") as handle:
        handle.write(data)

    opaque = image.getchannel("A").getextrema()
    print("in  %s %s" % (src, source_size))
    print("out %s %dx%d DXT5, %d bytes (%d payload + 128 header)"
          % (dst, width, height, len(data), len(data) - 128))
    print("  alpha range %s%s" % (opaque, "  (fully opaque)"
                                  if opaque == (255, 255) else "  (has transparency)"))


if __name__ == "__main__":
    main()
