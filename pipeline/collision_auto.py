"""AutoCol-style automatic collision generator for Sollumz props (headless).

Port of ScarfaceMLO/auto_box_collider (part-based / K-means multi-box / single
OBB + smart cylinder + redundant-box filter + collision material detection),
adapted to the Sollumz object model that is exported as an EMBEDDED bound in
the YDR (no .ybn sidecar):

    <drawable>                     sollumz_drawable (empty or armature)
      <prop>.col                   sollumz_bound_composite   (empty)
        Bound GeometryBVH          sollumz_bound_geometrybvh (empty, flags)
          COL_01                   sollumz_bound_poly_box / poly_cylinder
          ...

Export math this relies on (Sollumz 2.8.x, verified by reading ybnexport_io):
- The bound hierarchy hangs under the drawable with identity local transforms;
  each poly-box / poly-cylinder child carries its placement in matrix_basis.
  Sollumz computes primitive transforms as
  composite_transform^-1 @ parent_inverse @ obj.matrix_world, which collapses
  to the child's drawable-local placement for this layout.
- A BOUND_POLY_BOX exports the 4 alternating corners of the child's LOCAL
  bound_box under that transform, so a unit cube (verts +-0.5) whose transform
  scale is the FULL box size becomes a box of exactly those extents.
- A BOUND_POLY_CYLINDER exports (center, axis) from the object transform but
  radius/height from the MESH's own unscaled local bound_box (x range / 2 and
  z range). The cylinder mesh is therefore built at real size along local Z
  and the object carries loc + rotation only (scale 1).
- Each poly shape mesh must have exactly ONE collision material (Sollumz
  MaterialType.COLLISION); zero or 2+ makes Sollumz drop the whole BVH.
- Collision layers are flags on the BVH empty: composite_flags1 = map_* and
  composite_flags2 = every include bit this add-on can write (F1=0x3E,
  F2=0xFFFFFEFF) so the prop collides with world / peds / vehicles.
- The archetype's physics_dictionary must equal the drawable name so the
  embedded bound is used by the game.

Config (`collision` key in _build.json / --config; `true` means defaults):

    "collision": {
      "mode": "auto",           // auto | part | kmeans | single
      "max_boxes": 6,           // kmeans clusters (kmeans / auto fallback)
      "obb": true,               // PCA OBB per part (AABB if not >10% tighter)
      "smart_cylinder": true,   // pole-like square-footprint parts become cylinders
      "filter_redundant": true, // drop boxes fully contained in a larger box
      "filter_eps": 0.07,       // containment tolerance (m)
      "material": null,         // override: collision material name or index (null = auto / DEFAULT)
      "auto_material": true,    // detect material name from source textures
      "padding": 0.0,           // metres added to every half extent
      "min_half_extent": 0.005, // floor on half extents (no degenerate boxes)
      "weld": 0.0001,           // weld tolerance before loose-part split
      "angle_deg": 40,          // kmeans normal-region-growing angle
      "prefix": "COL_",         // object name prefix for primitives
      "flags": "world",         // world | default | none
      "use_obb": true           // legacy alias of "obb"
    }
"""
import bpy
import numpy as np
from mathutils import Matrix, Vector

import collision_math as cm

_DEFAULTS = {
    "mode": "auto",
    "max_boxes": 6,
    "obb": True,
    "smart_cylinder": True,
    "filter_redundant": True,
    "filter_eps": 0.07,
    "material": None,
    "auto_material": True,
    "padding": 0.0,
    "min_half_extent": 0.005,
    "weld": 0.0001,
    "angle_deg": 40.0,
    "prefix": "COL_",
    "flags": "world",
}

# AutoCol's material keyword map (texture/material name -> Sollumz collision mat)
MATERIAL_KEYWORD_MAP = {
    "concrete": "CONCRETE",
    "pavement": "CONCRETE_PAVEMENT",
    "tarmac": "TARMAC",
    "asphalt": "TARMAC",
    "rock": "ROCK",
    "stone": "STONE",
    "brick": "BRICK",
    "sand": "SAND_LOOSE",
    "grass": "GRASS",
    "wood": "WOOD_SOLID_MEDIUM",
    "plank": "WOOD_SOLID_MEDIUM",
    "timber": "WOOD_SOLID_MEDIUM",
    "metal": "METAL_SOLID_MEDIUM",
    "steel": "METAL_SOLID_MEDIUM",
    "iron": "METAL_SOLID_MEDIUM",
    "glass": "GLASS_SHOOT_THROUGH",
    "plastic": "PLASTIC",
    "dirt": "SOIL",
    "soil": "SOIL",
    "mud": "MUD_HARD",
    "gravel": "GRAVEL_SMALL",
    "water": "WATER",
    "blood": "BLOOD",
    "oil": "OIL",
    "petrol": "PETROL",
    "carpet": "CARPET_SOLID",
    "cloth": "CLOTH",
    "leather": "LEATHER",
    "paper": "PAPER",
    "cardboard": "CARDBOARD_BOX",
    "plaster": "PLASTER_SOLID",
    "ceramic": "CERAMIC",
    "tile": "ROOF_TILE",
    "felt": "ROOF_FELT",
    "rubber": "RUBBER",
    "bark": "TREE_BARK",
    "leave": "LEAVES",
    "bush": "BUSHES",
    "twig": "TWIGS",
    "hay": "HAY",
    "snow": "SNOW_LOOSE",
    "ice": "ICE",
}

FLAGS1_WORLD = ("map_animal", "map_cover", "map_dynamic", "map_vehicle", "map_weapon")
FLAGS2_WORLD = (
    "unknown", "map_weapon", "map_dynamic", "map_animal", "map_cover", "map_vehicle",
    "vehicle_not_bvh", "vehicle_bvh", "ped", "ragdoll", "animal", "animal_ragdoll",
    "object", "object_env_cloth", "plant", "projectile", "explosion", "pickup",
    "foliage", "forklift_forks", "test_weapon", "test_camera", "test_ai",
    "test_script", "test_vehicle_wheel", "glass", "map_river", "smoke", "unsmashed",
    "map_stairs", "map_deep_surface",
)
FLAGS1_DEFAULT = FLAGS1_WORLD
FLAGS2_DEFAULT = (
    "vehicle_not_bvh", "vehicle_bvh", "ped", "ragdoll", "animal", "animal_ragdoll",
    "object", "plant", "projectile", "explosion", "forklift_forks", "test_weapon",
    "test_camera", "test_ai", "test_script", "test_vehicle_wheel", "glass",
)


def normalize_config(raw, static=False):
    """Merge a truthy `collision` config (True / dict) onto defaults."""
    cfg = dict(_DEFAULTS)
    if isinstance(raw, dict):
        aliases = {"use_obb": "obb", "auto_collision_material": "auto_material",
                   "eps": "filter_eps", "naming_prefix": "prefix"}
        for k, v in raw.items():
            cfg[aliases.get(k, k)] = v
    cfg["mode"] = str(cfg["mode"]).lower()
    if cfg["mode"] == "kmeans":
        cfg["mode"] = "kmeans"
    if cfg["mode"] not in ("auto", "part", "kmeans", "single"):
        raise RuntimeError("collision.mode must be auto|part|kmeans|single, got %r" % (cfg["mode"],))
    for k in ("obb", "smart_cylinder", "filter_redundant", "auto_material"):
        cfg[k] = bool(cfg[k])
    cfg["max_boxes"] = max(1, int(cfg["max_boxes"]))
    cfg["filter_eps"] = float(cfg["filter_eps"])
    cfg["padding"] = float(cfg["padding"])
    cfg["min_half_extent"] = float(cfg["min_half_extent"])
    cfg["weld"] = float(cfg["weld"])
    cfg["angle_deg"] = float(cfg["angle_deg"])
    cfg["static"] = bool(static)
    return cfg


def _mesh_world_data(obj):
    """World-space verts (Nx3) + triangulated faces (Mx3) for a mesh object."""
    me = obj.data
    me.calc_loop_triangles()
    mw = obj.matrix_world
    verts = np.array([list(mw @ v.co) for v in me.vertices], dtype=np.float64)
    tris = np.array([list(lt.vertices) for lt in me.loop_triangles], dtype=np.int64)
    if len(tris) == 0 and len(me.polygons) > 0:
        tris = np.array([list(p.vertices) for p in me.polygons], dtype=np.int64)
    return verts, tris


def _material_names(obj):
    """Names AutoCol would inspect: material names + image texture names."""
    names = []
    for slot in obj.material_slots:
        mat = slot.material
        if mat is None:
            continue
        names.append(mat.name.lower())
        if mat.use_nodes and mat.node_tree:
            for node in mat.node_tree.nodes:
                if node.type == "TEX_IMAGE" and node.image:
                    names.append(node.image.name.lower())
    return names


def detect_material_name(obj, override=None, auto=True):
    """Resolve the Sollumz collision material name for an object."""
    if override:
        return str(override)
    if not auto:
        return "DEFAULT"
    for name in _material_names(obj):
        for keyword, col_name in MATERIAL_KEYWORD_MAP.items():
            if keyword in name:
                return col_name
    return "DEFAULT"


# ------------------------------------------------------------ box fitting ---

def _boxes_from_mesh(verts, tris, cfg):
    """Fit collision boxes for one mesh (world space). Returns a list of dicts:
    {center, half (ndarray), R (3x3, columns=local axes), kind: 'box'|'cyl'}."""
    mode = cfg["mode"]
    out = []
    if mode == "single":
        u, tt = cm.weld(verts, tris)
        if len(tt):
            out.append(cm.obb(u, tt, use_obb=cfg["obb"]))
        return out

    u, tt = cm.weld(verts, tris)
    if len(tt) == 0:
        return out

    # split into loose parts on the welded mesh
    parts = cm.loose_parts(len(u), tt)
    # drop degenerate (zero-area) and sub-triangle-area noise
    areas_all, centroids_all, _ = cm.tri_data(u, tt)
    min_area = max(1e-8, 0.002 * float(areas_all.max()))
    keep = []
    for p in parts:
        if float(areas_all[p].sum()) < min_area:
            continue
        keep.append(p)
    if not keep:
        keep = parts

    if mode == "auto":
        # default: a part-based pass when the mesh has few large islands,
        # otherwise k-means on the whole mesh (AutoCol's "AutoCol picks a good
        # mode" spirit: boxes that match distinct rigid chunks beat clusters).
        big = [p for p in keep if len(p) >= 8]
        mode = "part" if len(big) <= max(2, cfg["max_boxes"]) else "kmeans"

    if mode == "kmeans":
        out.extend(cm.fit_multi(u, tt, K=cfg["max_boxes"], use_obb=cfg["obb"],
                                angle_deg=cfg["angle_deg"]))
    else:  # part (or auto chosen part)
        for p in keep:
            out.append(cm.obb(u, tt[p], use_obb=cfg["obb"]))
    return out


def _filter_redundant(boxes, eps=0.07):
    """Drop boxes fully contained in a larger box (AutoCol's "Avoid
    Unnecessary Box", corner-in-outer check in the outer box's local frame)."""
    if len(boxes) < 2:
        return boxes
    mults = [(mx, my, mz) for mx in (-1, 1) for my in (-1, 1) for mz in (-1, 1)]
    def vol(b):
        return float(np.prod(b[1])) * 8.0
    order = sorted(range(len(boxes)), key=lambda i: -vol(boxes[i]))
    drop = set()
    for oi in range(len(order)):
        io = order[oi]
        if io in drop:
            continue
        co, ho, Ro = boxes[io]
        for ii in range(oi + 1, len(order)):
            ji = order[ii]
            if ji in drop:
                continue
            ci, hi, Ri = boxes[ji]
            corners = np.array([Ri @ np.array([mx * hi[0], my * hi[1], mz * hi[2]]) + ci
                                for mx, my, mz in mults])
            local = (corners - co) @ Ro
            if np.all(np.abs(local) <= ho + eps):
                # only drop when it is genuinely smaller (not a duplicate pair)
                if vol(boxes[ji]) < vol(boxes[io]) * 0.98:
                    drop.add(ji)
    return [b for k, b in enumerate(boxes) if k not in drop]


# ------------------------------------------------------ sollumz bound build ---

def _collision_material(name, index=None):
    """Get/create a Sollumz collision material by name or index."""
    from bl_ext.user_default.sollumz.ybn.collision_materials import (
        collisionmats, create_collision_material_from_index,
    )
    idx = None
    if index is not None:
        idx = int(index)
    else:
        want = str(name).upper()
        for i, m in enumerate(collisionmats):
            if m.name == want or m.ui_name.upper() == want:
                idx = i
                break
    if idx is None:
        raise RuntimeError("unknown collision material %r" % (name,))
    mat = bpy.data.materials.get(collisionmats[idx].name)
    if mat is None or getattr(mat, "sollum_type", None) != "sollumz_material_collision":
        mat = create_collision_material_from_index(idx)
    return mat
def _unit_cube_mesh(name):
    me = bpy.data.meshes.new(name)
    c = 0.5
    verts = [(-c, -c, -c), (c, -c, -c), (c, c, -c), (-c, c, -c),
             (-c, -c, c), (c, -c, c), (c, c, c), (-c, c, c)]
    faces = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me.from_pydata(verts, [], faces)
    me.update()
    return me


def _unit_cylinder_mesh(name, radius, length):
    """Cylinder along local Z, real size (no object scale)."""
    import bmesh
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=True, segments=24,
                          radius1=radius, radius2=radius, depth=length)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return me


# ------------------------------------------------------------ bound objects ---

def _mesh_in_drawable_space(mesh_obj, drawable_inv):
    """Vertices of mesh_obj expressed in drawable-local space + tris."""
    me = mesh_obj.data
    me.calc_loop_triangles()
    W = drawable_inv @ mesh_obj.matrix_world
    verts = np.array([list(W @ v.co) for v in me.vertices], dtype=np.float64)
    tris = np.array([list(lt.vertices) for lt in me.loop_triangles], dtype=np.int64)
    if len(tris) == 0 and len(me.polygons) > 0:
        tris = np.array([list(p.vertices) for p in me.polygons], dtype=np.int64)
    return verts, tris


def _create_poly_box(name, center, half, R, mat):
    """Create a BOUND_POLY_BOX object: unit cube mesh scaled by the full
    extents in R's local frame (M = T @ R @ S). matrix_basis only -- the
    parent chain (composite, BVH) stays at identity."""
    me = _unit_cube_mesh(name)
    me.materials.append(mat)
    box = bpy.data.objects.new(name, me)
    box.sollum_type = "sollumz_bound_poly_box"
    box.hide_render = True
    half = np.maximum(np.asarray(half, dtype=float), 1e-4)
    M = Matrix.Identity(4)
    for i in range(3):
        for j in range(3):
            M[i][j] = float(R[i][j]) * float(2.0 * half[j])
        M[i][3] = float(center[i])
    box.matrix_basis = M
    return box
def _create_poly_cylinder(name, center, axis_index, radius, length, mat, R=None):
    """BOUND_POLY_CYLINDER: real-size cylinder mesh along local Z; the object
    gets rotation R @ (local Z -> box local axis_index) and translation only.
    Sollumz reads radius/height from the unscaled mesh local bound box."""
    me = _unit_cylinder_mesh(name, radius, length)
    me.materials.append(mat)
    cyl = bpy.data.objects.new(name, me)
    cyl.sollum_type = "sollumz_bound_poly_cylinder"
    cyl.hide_render = True
    Rm = Matrix.Identity(3) if R is None else Matrix([[float(R[i][j]) for j in range(3)] for i in range(3)])
    axis_index = int(axis_index)
    if axis_index == 0:
        rot = Rm @ Matrix.Rotation(1.57079632679, 3, "Y")
    elif axis_index == 1:
        rot = Rm @ Matrix.Rotation(1.57079632679, 3, "X")
    else:
        rot = Rm
    M = Matrix.Identity(4)
    for i in range(3):
        for j in range(3):
            M[i][j] = float(rot[i][j])
        M[i][3] = float(center[i])
    cyl.matrix_basis = M
    return cyl


# ------------------------------------------------------ bound tree helpers ---

def bound_types():
    from bl_ext.user_default.sollumz.sollumz_properties import SollumType
    return (
        SollumType.BOUND_COMPOSITE, SollumType.BOUND_GEOMETRYBVH,
        SollumType.BOUND_POLY_BOX, SollumType.BOUND_POLY_CYLINDER,
        SollumType.BOUND_POLY_TRIANGLE, SollumType.BOUND_POLY_SPHERE,
        SollumType.BOUND_POLY_CAPSULE, SollumType.BOUND_BOX,
        SollumType.BOUND_SPHERE, SollumType.BOUND_CAPSULE,
        SollumType.BOUND_CYLINDER, SollumType.BOUND_DISC,
        SollumType.BOUND_PLANE, SollumType.BOUND_GEOMETRY,
    )


def _iter_descendants(obj):
    for child in obj.children:
        yield child
        yield from _iter_descendants(child)


def remove_existing_bounds(drawable=None):
    """Delete bound objects belonging to `drawable` (or the whole scene when
    `drawable` is None). Idempotent rerun helper."""
    types = bound_types()
    if drawable is not None:
        roots = [o for o in _iter_descendants(drawable)
                 if getattr(o, "sollum_type", None) == bound_types()[0]]
        doomed = []
        for r in roots:
            doomed.append(r)
            doomed.extend(o for o in _iter_descendants(r)
                          if getattr(o, "sollum_type", None) in types)
        seen = set()
        doomed = [o for o in doomed if not (o.name in seen or seen.add(o.name))]
    else:
        doomed = [o for o in list(bpy.data.objects) if getattr(o, "sollum_type", None) in types]
    for o in doomed:
        try:
            bpy.data.objects.remove(o, do_unlink=True)
        except Exception:
            pass
    return len(doomed)


def _set_bvh_flags(bvh, mode):
    mode = str(mode or "world").lower()
    if mode == "none":
        f1, f2 = (), ()
    elif mode == "default":
        f1, f2 = FLAGS1_DEFAULT, FLAGS2_DEFAULT
    else:
        f1, f2 = FLAGS1_WORLD, FLAGS2_WORLD
    for name in f1:
        setattr(bvh.composite_flags1, name, True)
    for name in f2:
        setattr(bvh.composite_flags2, name, True)
    return len(f1), len(f2)


def _resolve_mat_index(cfg):
    raw = cfg.get("material")
    if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.strip().isdigit()):
        return int(raw)
    return None


def _boxes_for_drawable(drawable, meshes, cfg):
    """Fit boxes (drawable-local space) for every mesh in `meshes`."""
    drawable_inv = drawable.matrix_world.inverted()
    boxes = []
    for mesh in meshes:
        verts, tris = _mesh_in_drawable_space(mesh, drawable_inv)
        if len(tris) == 0 or len(verts) == 0:
            continue
        mat_name = detect_material_name(mesh, cfg.get("material"), cfg["auto_material"])
        for (c, h, R) in _boxes_from_mesh(verts, tris, cfg):
            boxes.append({
                "center": np.asarray(c, dtype=float),
                "half": np.asarray(h, dtype=float),
                "R": np.asarray(R, dtype=float),
                "material": mat_name,
            })
    return boxes


def _filter_boxes(boxes, eps):
    """Redundant filter keeping the original dicts (identity match)."""
    keep = _filter_redundant([(b["center"], b["half"], b["R"]) for b in boxes], eps)
    kept = []
    used = set()
    for kb in keep:
        for i, b in enumerate(boxes):
            if i in used:
                continue
            if kb[0] is b["center"] and kb[1] is b["half"] and kb[2] is b["R"]:
                used.add(i)
                kept.append(b)
                break
    return kept


def build_collision(drawable, meshes, raw_cfg, static=False, log=print):
    """Generate an AutoCol-style embedded collision bound and parent it under
    `drawable`. Returns a dict {composite, bvh, primitives, boxes, cfg}."""
    import time
    cfg = normalize_config(raw_cfg, static=static)
    t0 = time.time()

    removed = remove_existing_bounds(drawable)
    if removed:
        log("    collision: removed %d old bound object(s)" % removed)

    boxes = _boxes_for_drawable(drawable, meshes, cfg)
    if not boxes:
        raise RuntimeError("collision: no geometry to fit collision boxes from")
    n_loose = len(boxes)
    log("    collision: fitted %d box(es) from %d mesh(es) [mode=%s]"
        % (n_loose, len(meshes), cfg["mode"]))

    mat_index_override = _resolve_mat_index(cfg)
    for b in boxes:
        half = np.maximum(np.asarray(b["half"], dtype=float), cfg["min_half_extent"])
        if cfg["padding"]:
            half = half + cfg["padding"]
        b["half"] = half
        b["kind"] = "box"
        b["axis_index"] = None
        b["radius"] = None
        b["length"] = None
        if cfg["smart_cylinder"]:
            heur = cm.smart_cylinder(b["center"], half, b["R"])
            if heur is not None:
                axis_index, radius, length = heur
                b["kind"] = "cylinder"
                b["axis_index"] = int(axis_index)
                b["radius"] = float(radius)
                b["length"] = float(length)

    if cfg["filter_redundant"] and len(boxes) > 1:
        boxes = _filter_boxes(boxes, cfg["filter_eps"])
        log("    collision: redundant filter kept %d of %d box(es)" % (len(boxes), n_loose))

    from bl_ext.user_default.sollumz.sollumz_properties import SollumType
    col = bpy.context.scene.collection
    composite = bpy.data.objects.new("%s.col" % drawable.name, None)
    composite.sollum_type = SollumType.BOUND_COMPOSITE
    composite.hide_render = True
    col.objects.link(composite)
    composite.parent = drawable
    composite.matrix_parent_inverse = Matrix.Identity(4)
    composite.location = (0.0, 0.0, 0.0)

    bvh = bpy.data.objects.new("Bound GeometryBVH", None)
    bvh.sollum_type = SollumType.BOUND_GEOMETRYBVH
    bvh.hide_render = True
    col.objects.link(bvh)
    bvh.parent = composite
    bvh.matrix_parent_inverse = Matrix.Identity(4)
    bvh.location = (0.0, 0.0, 0.0)
    f1n, f2n = _set_bvh_flags(bvh, cfg.get("flags", "world"))

    prefix = str(cfg.get("prefix") or "COL_")
    made = []
    for i, b in enumerate(boxes):
        try:
            mat = _collision_material(b["material"], mat_index_override)
        except Exception as exc:
            log("    collision: material %r failed (%s), falling back to DEFAULT"
                % (b["material"], exc))
            mat = _collision_material("DEFAULT", None)
        if b["kind"] == "cylinder":
            obj = _create_poly_cylinder("%s%02d" % (prefix, i + 1), b["center"],
                                        b["axis_index"], b["radius"], b["length"], mat,
                                        R=b["R"])
        else:
            obj = _create_poly_box("%s%02d" % (prefix, i + 1), b["center"],
                                   b["half"], b["R"], mat)
        col.objects.link(obj)
        obj.parent = bvh
        obj.matrix_parent_inverse = Matrix.Identity(4)
        made.append(obj)

    n_box = sum(1 for b in boxes if b["kind"] == "box")
    n_cyl = len(boxes) - n_box
    log("    collision: %d primitives (%d box, %d cylinder) | layers F1=%d bits F2=%d bits | %.2fs"
        % (len(made), n_box, n_cyl, f1n, f2n, time.time() - t0))

    return {
        "composite": composite, "bvh": bvh, "primitives": made, "boxes": boxes,
        "cfg": cfg, "counts": {"boxes": n_box, "cylinders": n_cyl},
    }
