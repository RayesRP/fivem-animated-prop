"""Derive a normal map for the venom diffuse so it can ship with normal.sps.

The YDR the user supplied carries only a DiffuseSampler, so a normal.sps material
has no BumpSampler to bind. Rather than borrowing the rush map (whose details do
not match the green scale pattern at all) this builds one from the diffuse:
luminance is treated as height, a Sobel gradient turns it into a tangent-space
normal, and the result is written as a DXT5 DDS - the format Sollumz embeds.

    python make_normal_from_diffuse.py <in.dds> <out.dds> [strength]
"""
import struct
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, r"C:\proppropan")
from dds_encode import encode  # the pure-python BC3 encoder already in the repo


def make_normal(diffuse, strength=2.0):
    a = np.asarray(diffuse.convert("RGB"), dtype=np.float32) / 255.0
    # perceptual height, then a light blur so the gradient follows the scales
    # rather than every single texel of compression noise
    height = 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]
    h = height
    for _ in range(2):
        h = (h + np.roll(h, 1, 0) + np.roll(h, -1, 0)
             + np.roll(h, 1, 1) + np.roll(h, -1, 1)) / 5.0

    # Sobel
    kx = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], dtype=np.float32) / 8.0
    ky = kx.T
    dx = sum(kx[i, j] * np.roll(h, (1 - i, j - 1), axis=(0, 1))
             for i in range(3) for j in range(3))
    dy = sum(ky[i, j] * np.roll(h, (1 - i, j - 1), axis=(0, 1))
             for i in range(3) for j in range(3))

    dx *= strength
    dy *= strength
    nz = np.ones_like(dx)
    length = np.sqrt(dx * dx + dy * dy + nz * nz)
    nx = -dx / length
    ny = -dy / length
    nzz = nz / length

    out = np.stack([nx * 0.5 + 0.5, ny * 0.5 + 0.5, nzz * 0.5 + 0.5], axis=-1)
    return Image.fromarray((out.clip(0, 1) * 255).astype("uint8"))


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    strength = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
    image = Image.open(src)
    normal = make_normal(image, strength)
    data = encode(normal.convert("RGBA"), normal.size[0], normal.size[1])
    with open(dst, "wb") as fh:
        fh.write(data)
    print(f"wrote {dst} {normal.size[0]}x{normal.size[1]} {len(data)} bytes")


if __name__ == "__main__":
    main()
