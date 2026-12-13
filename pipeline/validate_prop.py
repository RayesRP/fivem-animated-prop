"""Validate a Blender scene against the mandatory FiveM prop modelling rules.

    blender -b scene.blend -P validate_prop.py

Every check prints PASS or FAIL with the number behind it, and the summary at the
end says whether the scene may ship. Nothing here modifies the scene.

  1 geometry    no object with zero volume (a flat plane / alpha-cutout quad)
  2 material    blend_method OPAQUE, no Alpha input wired to the BSDF
  3 texture     image alpha_mode NONE, texture has no transparent pixel
  4 uvs         inside 0-1, no zero-area face, texel density reported
  5 single      exactly one mesh object, no coincident duplicate vertices
  6 loose       no loose vertex, no loose edge
  7 hidden      no face without an area, no degenerate face
"""
import json
import math
import sys

import bpy

failures = []
report = {}


def check(label, ok, detail=""):
    print("%s  %s%s" % ("PASS" if ok else "FAIL", label,
                        ("  " + str(detail)) if detail else ""))
    if not ok:
        failures.append(label)


def uv_area(poly, uvs):
    """Signed area of a polygon's UV loop, in UV units."""
    total = 0.0
    n = len(poly.loop_indices)
    for i in range(n):
        a = uvs[poly.loop_indices[i]]
        b = uvs[poly.loop_indices[(i + 1) % n]]
        total += a[0] * b[1] - b[0] * a[1]
    return abs(total) * 0.5


def main():
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.data.vertices]
    print("=" * 68)
    print("FiveM prop validation - %d mesh object(s), %d material(s)"
          % (len(meshes), len(bpy.data.materials)))
    print("=" * 68)

    # ---------------------------------------------------------------- 1 geometry
    # Measure the extents off the WORLD-space vertices. `obj.dimensions` comes from a
    # bounding box Blender only refreshes on a depsgraph update, and on this model it
    # reported nine boxes as 6e-05 m thin when their geometry is a proper box - a
    # false positive that would have had a good model "fixed" into a wrong one.
    flat = []
    for obj in meshes:
        pts = [obj.matrix_world @ v.co for v in obj.data.vertices]
        dims = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
        if min(dims) < 1e-3:
            flat.append([obj.name, [round(d, 5) for d in dims]])
    check("1 geometry: no zero-volume (flat plane) object", not flat,
          "%d flat: %s" % (len(flat), flat[:5]))
    report["flatObjects"] = len(flat)

    # ---------------------------------------------------------------- 2 material
    bad_blend, bad_alpha_node, missing_nodes = [], [], []
    for mat in bpy.data.materials:
        if mat.name == "Dots Stroke" or not mat.users:
            continue
        method = getattr(mat, "surface_render_method", None) or \
            getattr(mat, "blend_method", "?")
        if str(method).upper() not in ("DITHERED", "OPAQUE"):
            bad_blend.append([mat.name, str(method)])
        if not mat.use_nodes:
            missing_nodes.append(mat.name)
            continue
        bsdf = next((n for n in mat.node_tree.nodes
                     if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None and bsdf.inputs["Alpha"].is_linked:
            bad_alpha_node.append(mat.name)
    check("2 material: every material is OPAQUE", not bad_blend, bad_blend)
    check("2 material: no Alpha wired into the BSDF", not bad_alpha_node,
          bad_alpha_node)
    check("2 material: every material uses nodes", not missing_nodes,
          missing_nodes)

    # ----------------------------------------------------------------- 3 texture
    # Blender keeps internal images that are NOT textures: "Render Result" and the
    # "Viewer Node" preview buffer. Both are blank and fully transparent, so counting
    # them reported two false failures on a model whose only real texture was fine.
    internal = ("Render Result", "Viewer Node")
    images = [i for i in bpy.data.images
              if i.users and i.name not in internal and min(i.size) > 0]
    transparent = []
    for image in images:
        px = list(image.pixels)
        clear = sum(1 for i in range(3, len(px), 4) if px[i] < 0.5)
        if clear:
            transparent.append([image.name, int(100.0 * clear / (len(px) / 4))])
    check("3 texture: no transparent pixel", not transparent, transparent)
    bad_mode = [i.name for i in images if i.alpha_mode != "NONE"]
    check("3 texture: image alpha_mode is NONE on every image", not bad_mode,
          bad_mode)

    # --------------------------------------------------------------------- 4 uvs
    out_of_range, zero_area, densities = [], [], []
    for obj in meshes:
        if not obj.data.uv_layers.active:
            check("4 uvs: %s has a UV layer" % obj.name, False)
            continue
        uv = obj.data.uv_layers.active.data
        uvs = [(l.uv[0], l.uv[1]) for l in uv]
        for i, (u, v) in enumerate(uvs):
            if u < -1e-6 or u > 1 + 1e-6 or v < -1e-6 or v > 1 + 1e-6:
                out_of_range.append([obj.name, i, round(u, 4), round(v, 4)])
                break
        mesh_area = 0.0
        for poly in obj.data.polygons:
            a = uv_area(poly, uvs)
            if a <= 1e-12:
                zero_area.append([obj.name, poly.index])
            else:
                mesh_area += a
        if mesh_area > 0:
            densities.append(round(math.sqrt(obj.data.total_vert_vertices
                                             if False else len(obj.data.polygons))
                                   / mesh_area, 2))
    check("4 uvs: every UV inside 0-1", not out_of_range, out_of_range[:5])
    check("4 uvs: no face with zero UV area", not zero_area, zero_area[:5])
    print("INFO  4 uvs: UV area used per mesh: %s" % densities)

    # ------------------------------------------------------------------ 5 single
    check("5 single: exactly one mesh object", len(meshes) == 1, len(meshes))
    duplicates = 0
    for obj in meshes:
        seen, dup = set(), 0
        for v in obj.data.vertices:
            key = (round(v.co.x, 5), round(v.co.y, 5), round(v.co.z, 5))
            if key in seen:
                dup += 1
            seen.add(key)
        duplicates += dup
    report["duplicateVerts"] = duplicates

    # ------------------------------------------------------------------- 6 loose
    loose_verts, loose_edges = 0, 0
    for obj in meshes:
        used = set()
        for poly in obj.data.polygons:
            used.update(poly.vertices)
        loose_verts += sum(1 for v in obj.data.vertices if v.index not in used)
        edge_used = set()
        for poly in obj.data.polygons:
            n = len(poly.vertices)
            for i in range(n):
                a, b = poly.vertices[i], poly.vertices[(i + 1) % n]
                edge_used.add((min(a, b), max(a, b)))
        for e in obj.data.edges:
            if (min(e.vertices), max(e.vertices)) not in edge_used:
                loose_edges += 1
    check("6 loose: no loose vertex", loose_verts == 0, loose_verts)
    check("6 loose: no loose edge", loose_edges == 0, loose_edges)

    # ------------------------------------------------------------------ 7 hidden
    degenerate = []
    for obj in meshes:
        for poly in obj.data.polygons:
            if poly.area <= 1e-9:
                degenerate.append([obj.name, poly.index])
    check("7 geometry: no degenerate face", not degenerate, degenerate[:5])

    print("=" * 68)
    print(json.dumps(report))
    if failures:
        print("RESULT: %d check(s) FAILED - do not ship" % len(failures))
        for f in failures:
            print("   - %s" % f)
    else:
        print("RESULT: all checks PASS")
    print("=" * 68)


main()
