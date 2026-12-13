"""Force a DXT5 (BC3) DDS fully opaque without touching a single colour bit.

Why this exists: GTA blends a material by the texture's ALPHA channel, while
Blender (and the viewport) shows those texels as their plain RGB. A texture that
is mostly transparent therefore ships as a prop full of see-through holes, even
though the model looks solid in Blender. Measured examples:

    raiden  gltf_embedded_1.dds   alpha 0/255, mean 108   61.1% not opaque
    hutao   boo.dds               alpha 0/255, mean 238    6.8% not opaque
    aura    gold_bright.dds       alpha 255/255            0.0% not opaque

A Minecraft skin atlas is mostly unused space, which is exactly where that alpha
comes from - the transparent texels are not "cut out" detail, they are blank atlas.

BC3 keeps alpha in its own 8-byte block, separate from the colour, so the alpha can
be replaced without re-encoding or disturbing the colour at all:

    bytes 0-1    alpha endpoints a0 = a1 = 255
    bytes 2-7    the 16 3-bit alpha indices, all zero, so every texel selects a0

Everything from byte 8 on (the two RGB565 endpoints and the colour indices) is left
byte for byte as it was, and no re-quantisation happens, so the image is unchanged
apart from no longer being see-through.

    python dds_opaque.py <in.dds> <out.dds>
"""
import os
import struct
import sys


def parse_header(data):
    if data[:4] != b"DDS ":
        raise ValueError("not a DDS file")
    height, width = struct.unpack_from("<II", data, 12)
    four_cc = data[84:88].decode("latin1")
    return width, height, four_cc


def make_opaque(data):
    width, height, four_cc = parse_header(data)
    if four_cc != "DXT5":
        raise ValueError("expected DXT5/BC3 data, got %r" % four_cc)

    out = bytearray(data)
    blocks = (width // 4) * (height // 4)
    offset = 128
    for _ in range(blocks):
        # full alpha: both endpoints 255, and every 3-bit index picks the first
        out[offset] = 255
        out[offset + 1] = 255
        for i in range(offset + 2, offset + 8):
            out[i] = 0
        # bytes offset+8 .. offset+15 are the colour block and stay untouched
        offset += 16
    return bytes(out), width, height, blocks


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    data = open(src, "rb").read()
    opaque, width, height, blocks = make_opaque(data)
    if len(opaque) != len(data):
        raise RuntimeError("size changed: %d -> %d" % (len(data), len(opaque)))
    directory = os.path.dirname(os.path.abspath(dst))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(dst, "wb") as handle:
        handle.write(opaque)
    # the colour block is byte-identical, so prove it rather than claiming it
    colour_same = all(
        data[128 + i * 16 + 8:128 + i * 16 + 16] == opaque[128 + i * 16 + 8:128 + i * 16 + 16]
        for i in range(blocks))
    print("in  %s  %d bytes" % (src, len(data)))
    print("out %s  %d bytes" % (dst, len(opaque)))
    print("size %dx%d  DXT5  blocks %d  colour blocks untouched: %s"
          % (width, height, blocks, colour_same))
    if not colour_same:
        raise RuntimeError("a colour block changed - refusing to write")


if __name__ == "__main__":
    main()
