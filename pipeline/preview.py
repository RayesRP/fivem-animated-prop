#!/usr/bin/env python3
"""Downscale a render to a cheap JPEG before letting the agent look at it.

A 900x420 Blender render is ~490 KB on disk. Read directly that is ~456k
context tokens, and it is re-sent on every later turn - two of them end a
session. The same picture as a 512px JPEG is ~9 KB. Never Read a render or a
texture; run this first.

    python preview.py _look/_axis.png           -> _look/_prev.jpg
    python preview.py _look/*.png               -> _look/_sheet.jpg (one grid)

Several images collapse into a single contact sheet, so looking at the whole
batch costs one image instead of five. Prints the path and size of what it
wrote. `img_guard.py` refuses any Read over 80 KB under C:\\proppropan, so the
output has to stay under that: this script walks the JPEG quality down until it
does, and exits non-zero if it cannot.
"""
import argparse
import os
import sys

from PIL import Image, ImageDraw

LIMIT = 80 * 1024                 # keep in step with img_guard.py
QUALITIES = (70, 62, 54, 46, 38)
BACKGROUND = (24, 24, 24)
LABEL = (255, 220, 0)


def _fit(image, box):
    image = image.convert("RGB")
    image.thumbnail((box, box), Image.Resampling.LANCZOS)
    return image


def _tile(path, box):
    thumb = _fit(Image.open(path), box)
    canvas = Image.new("RGB", (box, box), BACKGROUND)
    canvas.paste(thumb, ((box - thumb.width) // 2, (box - thumb.height) // 2))
    ImageDraw.Draw(canvas).text((4, 4), os.path.basename(path), fill=LABEL)
    return canvas


def _compose(paths, box):
    """One image -> itself, downscaled. Many -> a 3-wide contact sheet."""
    if len(paths) == 1:
        return _fit(Image.open(paths[0]), box)
    cols = 3
    rows = -(-len(paths) // cols)
    sheet = Image.new("RGB", (cols * box, rows * box), BACKGROUND)
    for i, path in enumerate(paths):
        sheet.paste(_tile(path, box), ((i % cols) * box, (i // cols) * box))
    return sheet


def _save(image, out):
    """Write the smallest quality that fits the guard's limit."""
    for quality in QUALITIES:
        image.save(out, "JPEG", quality=quality, optimize=True)
        if os.path.getsize(out) <= LIMIT:
            return quality
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("images", nargs="*", help="renders or textures to look at")
    ap.add_argument("--max", type=int, default=512,
                    help="longest side of one image / of a grid tile")
    ap.add_argument("--out", help="output path (default: beside the first input)")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()
    if not args.images:
        ap.error("give at least one image")

    missing = [p for p in args.images if not os.path.isfile(p)]
    if missing:
        sys.exit("no such file: " + ", ".join(missing))

    # a grid of 512px tiles would be far too big; halve them
    box = args.max if len(args.images) == 1 else max(160, args.max // 2)
    out = args.out or os.path.join(
        os.path.dirname(os.path.abspath(args.images[0])),
        "_prev.jpg" if len(args.images) == 1 else "_sheet.jpg")

    quality = _save(_compose(args.images, box), out)
    if quality is None:
        sys.exit(f"preview still over {LIMIT // 1024} KB - lower --max")

    size = os.path.getsize(out)
    with Image.open(out) as im:
        dims = f"{im.width}x{im.height}"
    print(f"{out}  {size // 1024} KB  {dims}  q{quality}  "
          f"~{int(size * 0.93)} tokens  ({len(args.images)} in)")
    return out


def _selftest():
    import tempfile
    d = tempfile.mkdtemp()
    src = os.path.join(d, "big.png")
    Image.new("RGB", (900, 420), (120, 30, 200)).save(src)
    with Image.open(src) as im:
        im.resize((900, 420)).save(src)

    one = main([src, "--max", "512"])
    assert os.path.getsize(one) <= LIMIT, "single preview over the guard limit"

    six = [os.path.join(d, f"f{i}.png") for i in range(6)]
    for i, p in enumerate(six):
        Image.new("RGB", (900, 420), (i * 40, 90, 200 - i * 30)).save(p)
    sheet = main(six)
    assert os.path.getsize(sheet) <= LIMIT, "6-up sheet over the guard limit"
    with Image.open(sheet) as im:
        assert im.width == 3 * 256 and im.height == 2 * 256, im.size
    print("selftest OK")
    return 0


if __name__ == "__main__":
    main()
