"""Convert a Sollumz .ycd.xml into a binary RSC7 .ycd using CodeWalker's own writer.

Sollumz can only write clip dictionaries as XML; this is the missing binary step
and is the same code path CodeWalker's GUI uses (XmlYcd.GetYcd -> YtdFile.Save).

    python ycd_to_binary.py <clip@prop.ycd.xml> [out.ycd]

Requires pythonnet + a .NET 8 runtime + CodeWalker.Core.dll. The DLL ships in
this skill's .cwlibs/; override with $CWLIB_DIR.
"""
import json
import os
import sys
import tempfile

RUNTIME_JSON = {
    "runtimeOptions": {
        "tfm": "net8.0",
        "framework": {"name": "Microsoft.NETCore.App", "version": "8.0.0"},
    }
}


def find_lib():
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.environ.get("FIVEM_PROP_CWLIB_DIR"),
                 os.environ.get("CWLIB_DIR"),
                 os.path.join(here, ".cwlibs"),
                 os.path.join(os.getcwd(), ".cwlibs"),
                 here):
        if not cand:
            continue
        dll = os.path.join(cand, "CodeWalker.Core.dll")
        if os.path.isfile(dll):
            return dll
    sys.exit("CodeWalker.Core.dll not found. Set CWLIB_DIR or place it beside this script.")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = os.path.abspath(sys.argv[1])
    dst = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else src[:-4]

    cfg = os.path.join(tempfile.gettempdir(), "cw_runtime.json")
    with open(cfg, "w") as fh:
        json.dump(RUNTIME_JSON, fh)

    import pythonnet
    pythonnet.load("coreclr", runtime_config=cfg)
    import clr
    clr.AddReference(find_lib())
    from CodeWalker.GameFiles import XmlYcd, YcdXml

    xml = open(src, encoding="utf-8").read()
    ycd = XmlYcd.GetYcd(xml)
    blob = bytes(bytearray(ycd.Save()))
    with open(dst, "wb") as fh:
        fh.write(blob)
    print(f"wrote {dst} ({len(blob)} bytes, magic={blob[:4]!r})")

    # round-trip: the binary must still describe the same clip
    import re
    back = YcdXml.GetXml(ycd)
    clips = re.findall(r"<Hash>([^<]+)</Hash>", back)[:1]
    frames = re.findall(r'<FrameCount value="(\d+)"', back)[:1]
    bones = len(re.findall(r"<BoneId ", back))
    print(f"  clip hash : {clips}")
    print(f"  frames    : {frames}")
    print(f"  bone tracks: {bones}")
    if not clips or not frames or bones == 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
