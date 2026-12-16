#!/usr/bin/env python3
"""
BC-250 "LLM Tower" — parametric cooling concept model.

Generates:
  out/bc250_tower.glb        full assembly (board + cooling + PSU + case shell), for the 3D viewer
  out/intake_duct.stl        printable: 120 mm fan -> fin-face transition (front, push)
  out/fin_roof_sleeve.stl    printable: roof + side skirts that turn the open-top fin stack into a sealed tunnel
  out/exhaust_hood.stl       printable: rear hood carrying the 120 mm pull fan above the fin outlet
  out/model.json             key dimensions used (for the docs and viewer)

Run (no install needed, uv fetches deps into its cache):
  uv run --with trimesh --with manifold3d --with numpy --with scipy python cad/bc250_tower.py

Coordinate system (BOARD frame, millimetres):
  X = blade length  (+X = front / intake end, -X = rear / I/O end)
  Y = board width   (-Y = PCIe 8-pin connector edge)
  Z = thickness     (+Z = heatsink fins, -Z = backplate / GDDR6 side)
The viewer rotates the board frame into a vertical tower (connector edge UP).

Board geometry is taken from onemorecap's BC-250 mockup STEP
(github.com/onemorecap/bc-250-sleeve-adapter, CC BY-NC-SA 4.0), measured with build123d:
  PCB 310 x 121 x 1.6 (+ connector tab), fin stack 252 x 119 x 26, backplate 288 x 119 x 4.3.
The mockup is approximate: MEASURE YOUR BOARD (calipers) and edit the constants before printing.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(parents=True, exist_ok=True)

# ----------------------------------------------------------------------------- board
PCB = dict(x0=-155.0, x1=155.0, y0=-49.0, y1=72.0, t=1.6)
TAB = dict(x0=62.0, x1=142.0, y0=-72.0, y1=-49.0)          # connector tab (approx.)
CONN8 = dict(x0=72.0, x1=90.4, y0=-72.0, y1=-59.2, z1=15.9)   # PCIe 8-pin housing
HS = dict(x0=-109.0, x1=143.0, y0=-49.0, y1=70.0, base=4.4, top=27.6)  # fin stack
FIN_PITCH, FIN_T = 2.0, 0.5
BP = dict(x0=-138.0, x1=150.0, y0=-49.0, y1=70.0, t=4.3)    # backplate (z = -4.3..0)
APU = dict(x=20.0, y=10.5)                                  # approx. die centre (under fin stack)

# ----------------------------------------------------------------------------- cooling parts
WALL = 2.0          # printed wall thickness
CLR = 0.6           # clearance to heatsink
FAN = 120.0         # fan frame size
FAN_HOLE = 105.0    # screw spacing
FAN_BORE = 114.0    # duct bore at the fan flange
INTAKE_FAN_T = 25.0  # 25 = Arctic P12 Max; use 38 for a 120x38 high-pressure fan (e.g. S12038-4K)
DUCT_LEN = 34.0     # transition length (rect fin face -> round fan bore)
SLEEVE_OVERLAP = 14.0  # how far the intake sleeve slides over the fin stack
HOOD = dict(x0=-140.0, x1=-20.0, fan_cx=-80.0)  # rear exhaust hood span
EXH_FAN_T = 25.0
BP_HS = dict(size=120.0, h=20.0, cx=20.0, pad=0.5)  # aluminium heatsink glued to backplate
BP_FAN_T = 15.0     # slim fan blowing onto the backplate heatsink
PSU = dict(l=150.0, h=81.5, w=40.5, x0=-95.0, gap=10.0)  # FlexATX (e.g. Metalfish BD550M)

fin_cy = (HS["y0"] + HS["y1"]) / 2          # 10.5
fin_cz = (PCB["t"] + HS["top"]) / 2         # 14.6


# ----------------------------------------------------------------------------- helpers
def mat(rgba, metal=0.0, rough=0.6, blend=False):
    return PBRMaterial(baseColorFactor=rgba, metallicFactor=metal, roughnessFactor=rough,
                       alphaMode="BLEND" if blend else "OPAQUE", doubleSided=blend)


def box(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box(extents=(x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def cyl(r, h, axis="x", center=(0, 0, 0), sections=64):
    m = trimesh.creation.cylinder(radius=r, height=h, sections=sections)
    if axis == "x":
        m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 1, 0)))
    elif axis == "y":
        m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (1, 0, 0)))
    m.apply_translation(center)
    return m


def union(ms):
    return trimesh.boolean.union(ms, engine="manifold")


def diff(a, bs):
    return trimesh.boolean.difference([a] + list(bs), engine="manifold")


def hull(*ms):
    return trimesh.convex.convex_hull(np.vstack([m.vertices for m in ms]))


def slab_rect_x(x, y0, y1, z0, z1, t=0.01):
    return box(x, x + t, y0, y1, z0, z1)


def disc_x(x, r, cy, cz, t=0.01):
    return cyl(r, t, "x", (x + t / 2, cy, cz), sections=72)


def fan(axis, center, size=FAN, thick=25.0, name="fan"):
    """Simple 120 mm fan: frame ring + hub + 7 blades. axis = 'x' or 'z' (airflow axis)."""
    s, r = size / 2, size * 0.475
    frame = diff(box(-thick / 2, thick / 2, -s, s, -s, s), [cyl(r, thick + 2, "x")])
    for sy in (-1, 1):
        for sz in (-1, 1):
            frame = diff(frame, [cyl(2.2, thick + 2, "x", (0, sy * FAN_HOLE / 2, sz * FAN_HOLE / 2), 16)])
    hub = cyl(21, thick * 0.9, "x")
    blades = []
    for i in range(7):
        b = box(-thick * 0.35, thick * 0.35, 18, r - 1.5, -9, 9)
        b.apply_transform(trimesh.transformations.rotation_matrix(math.radians(28), (0, 1, 0)))
        b.apply_transform(trimesh.transformations.rotation_matrix(i * 2 * math.pi / 7, (1, 0, 0)))
        blades.append(b)
    parts = {"frame": frame, "rotor": union([hub] + blades)}
    for k, m in parts.items():
        if axis == "z":
            m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 1, 0)))
        m.apply_translation(center)
    return parts


# ----------------------------------------------------------------------------- board model
def build_board():
    g = {}
    pcb = union([box(PCB["x0"], PCB["x1"], PCB["y0"], PCB["y1"], 0, PCB["t"]),
                 box(TAB["x0"], TAB["x1"], TAB["y0"], TAB["y1"] + 1, 0, PCB["t"])])
    g["board_pcb"] = (pcb, mat([22, 92, 58, 255], 0.0, 0.55))
    g["board_conn8"] = (box(CONN8["x0"], CONN8["x1"], CONN8["y0"], CONN8["y1"], PCB["t"], CONN8["z1"]),
                        mat([25, 25, 28, 255], 0.0, 0.7))
    # fin stack: base + fins running along X (air flows along the blade length)
    parts = [box(HS["x0"], HS["x1"], HS["y0"], HS["y1"], PCB["t"], HS["base"])]
    n = int((HS["y1"] - HS["y0"]) // FIN_PITCH)
    for i in range(n + 1):
        y = HS["y0"] + i * FIN_PITCH
        parts.append(box(HS["x0"], HS["x1"], y, min(y + FIN_T, HS["y1"]), HS["base"], HS["top"]))
    g["board_heatsink"] = (trimesh.util.concatenate(parts), mat([196, 202, 210, 255], 0.85, 0.35))
    # heat pipes (visual hint, 4 pipes across the fins near the base)
    pipes = [cyl(3.0, HS["y1"] - HS["y0"] - 6, "y", (APU["x"] + dx, fin_cy, HS["base"] + 3.2), 24)
             for dx in (-27, -9, 9, 27)]
    g["board_heatpipes"] = (union(pipes), mat([184, 115, 51, 255], 0.9, 0.3))
    g["board_backplate"] = (box(BP["x0"], BP["x1"], BP["y0"], BP["y1"], -BP["t"], 0), mat([48, 52, 58, 255], 0.6, 0.5))
    # GDDR6 (8 packages, approx. layout around the APU on the underside, under the backplate)
    chips = []
    for k, (dx, dy) in enumerate([(-38, -30), (-38, 0), (-38, 30), (38, -30), (38, 0), (38, 30), (0, -42), (0, 42)]):
        chips.append(box(APU["x"] + dx - 7, APU["x"] + dx + 7, APU["y"] + dy - 6, APU["y"] + dy + 6, -1.2, -0.05))
    g["board_gddr6"] = (trimesh.util.concatenate(chips), mat([20, 20, 22, 255], 0.2, 0.5))
    # rear I/O (DP, 2x USB, RJ45 — approximate positions on the -X edge)
    io = [box(-158, -140, fin_cy + o - 7, fin_cy + o + 7, PCB["t"], PCB["t"] + h)
          for o, h in ((-40, 14), (-18, 15), (2, 7), (24, 13))]
    g["board_io"] = (trimesh.util.concatenate(io), mat([150, 155, 160, 255], 0.8, 0.4))
    return g


# ----------------------------------------------------------------------------- cooling parts
def build_intake_duct():
    """Front sleeve (slides over the fin stack end) + rect->round transition + 120 mm flange."""
    y0, y1 = HS["y0"] - CLR, HS["y1"] + CLR
    z0, z1 = PCB["t"], HS["top"] + CLR
    xs = HS["x1"] - SLEEVE_OVERLAP            # sleeve starts over the fins
    xe = PCB["x1"] + 3.0                       # transition starts just past the PCB edge
    xf = xe + DUCT_LEN                         # fan flange
    # straight sleeve (open bottom: the PCB is the floor; a short floor closes the gap past the PCB edge)
    sleeve_o = box(xs, xe, y0 - WALL, y1 + WALL, z0, z1 + WALL)
    sleeve_i = box(xs - 1, xe + 1, y0, y1, z0 - 1, z1)
    sleeve = diff(sleeve_o, [sleeve_i])
    floor = box(PCB["x1"] + 0.5, xe, y0 - WALL, y1 + WALL, z0 - WALL - 0.5, z0)
    # transition: hull(rect) -> hull(round bore)
    outer = hull(slab_rect_x(xe, y0 - WALL, y1 + WALL, z0 - WALL - 0.5, z1 + WALL),
                 slab_rect_x(xf - 0.01, fin_cy - FAN / 2, fin_cy + FAN / 2, fin_cz - FAN / 2, fin_cz + FAN / 2))
    inner = hull(slab_rect_x(xe - 0.02, y0, y1, z0 - 0.5, z1),
                 disc_x(xf + 0.02, FAN_BORE / 2, fin_cy, fin_cz))
    trans = diff(outer, [inner])
    flange = box(xf - 3.0, xf, fin_cy - FAN / 2, fin_cy + FAN / 2, fin_cz - FAN / 2, fin_cz + FAN / 2)
    cut = [cyl(FAN_BORE / 2, 10, "x", (xf - 1.5, fin_cy, fin_cz))]
    for sy in (-1, 1):
        for sz in (-1, 1):
            cut.append(cyl(2.25, 10, "x", (xf - 1.5, fin_cy + sy * FAN_HOLE / 2, fin_cz + sz * FAN_HOLE / 2), 20))
    flange = diff(flange, cut)
    duct = union([sleeve, floor, trans, flange])
    # the transition hull must not intrude into the bore: re-cut
    duct = diff(duct, [inner])
    return duct, xf


def build_roof_sleeve():
    """Roof + side skirts over the open-top fin stack, from the hood to the intake sleeve."""
    y0, y1 = HS["y0"] - CLR, HS["y1"] + CLR
    z0, z1 = PCB["t"], HS["top"] + CLR
    xa, xb = HOOD["x1"] - 6, HS["x1"] - SLEEVE_OVERLAP + 6    # overlaps hood and intake sleeve
    o = box(xa, xb, y0 - WALL, y1 + WALL, z0 + 3, z1 + WALL)
    i = box(xa - 1, xb + 1, y0, y1, z0, z1)
    sleeve = diff(o, [i])
    # cable notch + finger grips are left to the user; add 3 straps that clip under the PCB edge? (no: PCB edge is
    # not free along the length). The roof is held by the intake sleeve and hood overlaps + 2 Kapton tape strips.
    return sleeve


def build_exhaust_hood():
    """Rear hood: closes the fin outlet + I/O-side plenum and carries a 120 mm pull fan facing +Z."""
    y0, y1 = HS["y0"] - CLR, HS["y1"] + CLR
    z0 = PCB["t"]
    zt = HS["top"] + CLR + 6.0          # 6 mm plenum above the fins under the fan
    xa, xb = HOOD["x0"], HOOD["x1"]
    o = box(xa - WALL, xb, y0 - WALL, y1 + WALL, z0 + 3, zt + WALL)
    i = box(xa, xb + 1, y0, y1, z0, zt)
    hood = diff(o, [i])
    # fan plate (120 x 120) centred on fan_cx, overhanging the hood as needed
    cx = HOOD["fan_cx"]
    plate = box(cx - FAN / 2, cx + FAN / 2, fin_cy - FAN / 2, fin_cy + FAN / 2, zt, zt + 3)
    cut = [cyl(FAN_BORE / 2, 20, "z", (cx, fin_cy, zt + 1.5))]
    cut[0] = trimesh.creation.cylinder(radius=FAN_BORE / 2, height=20, sections=72)
    cut[0].apply_translation((cx, fin_cy, zt + 1.5))
    for sx in (-1, 1):
        for sy in (-1, 1):
            h = trimesh.creation.cylinder(radius=2.25, height=20, sections=20)
            h.apply_translation((cx + sx * FAN_HOLE / 2, fin_cy + sy * FAN_HOLE / 2, zt + 1.5))
            cut.append(h)
    plate = diff(plate, cut)
    # plate overhangs beyond the hood walls: close the gap with a skirt down to the hood
    hood = union([hood, plate])
    hood = diff(hood, [box(xa, xb + 1, y0, y1, z0, zt)])
    return hood, zt + 3


def build_backplate_cooler():
    s, h, cx, pad = BP_HS["size"], BP_HS["h"], BP_HS["cx"], BP_HS["pad"]
    z1 = -BP["t"] - pad
    base = box(cx - s / 2, cx + s / 2, fin_cy - s / 2, fin_cy + s / 2, z1 - 4, z1)
    fins = [box(cx - s / 2, cx + s / 2, fin_cy - s / 2 + k * 6, fin_cy - s / 2 + k * 6 + 1.2, z1 - h, z1 - 4)
            for k in range(int(s // 6) + 1) if fin_cy - s / 2 + k * 6 + 1.2 <= fin_cy + s / 2]
    hs = trimesh.util.concatenate([base] + fins)
    padm = box(cx - s / 2, cx + s / 2, fin_cy - s / 2, fin_cy + s / 2, z1, -BP["t"])
    return hs, padm, z1 - h


# ----------------------------------------------------------------------------- assembly
def build():
    g = build_board()
    duct, xf = build_intake_duct()
    roof = build_roof_sleeve()
    hood, hood_top = build_exhaust_hood()
    bphs, bppad, bphs_bottom = build_backplate_cooler()

    PETG_A = mat([242, 140, 40, 255], 0.0, 0.5)      # orange PETG
    PETG_B = mat([28, 160, 170, 255], 0.0, 0.5)      # teal PETG
    g["cool_intake_duct"] = (duct, PETG_A)
    g["cool_roof_sleeve"] = (roof, PETG_B)
    g["cool_exhaust_hood"] = (hood, PETG_A)
    g["cool_bp_heatsink"] = (bphs, mat([200, 205, 212, 255], 0.85, 0.35))
    g["cool_bp_pad"] = (bppad, mat([90, 160, 230, 255], 0.0, 0.8))
    # APU interface (PTM7950) + heatsink-side pads (1.5 mm) + GDDR6 pads (2.0 mm) — exploded-view only items
    g["tim_ptm7950"] = (box(APU["x"] - 20, APU["x"] + 20, APU["y"] - 17, APU["y"] + 17, PCB["t"] + 0.6, PCB["t"] + 0.8),
                        mat([140, 140, 150, 255], 0.3, 0.6))
    g["tim_gddr6_pads"] = (trimesh.util.concatenate(
        [box(APU["x"] + dx - 7, APU["x"] + dx + 7, APU["y"] + dy - 6, APU["y"] + dy + 6, -2.0, -1.2)
         for dx, dy in [(-38, -30), (-38, 0), (-38, 30), (38, -30), (38, 0), (38, 30), (0, -42), (0, 42)]]),
        mat([90, 160, 230, 255], 0.0, 0.8))

    # fans
    f1 = fan("x", (xf + INTAKE_FAN_T / 2 + 0.5, fin_cy, fin_cz), thick=INTAKE_FAN_T)
    f2 = fan("z", (HOOD["fan_cx"], fin_cy, hood_top + EXH_FAN_T / 2 + 0.5), thick=EXH_FAN_T)
    f3 = fan("z", (BP_HS["cx"], fin_cy, bphs_bottom - 5 - BP_FAN_T / 2), thick=BP_FAN_T)
    FRAME, ROTOR = mat([30, 32, 36, 255], 0.0, 0.6), mat([70, 74, 80, 255], 0.0, 0.5)
    for tag, f in (("fan_intake", f1), ("fan_exhaust", f2), ("fan_backplate", f3)):
        g[f"{tag}_frame"] = (f["frame"], FRAME)
        g[f"{tag}_rotor"] = (f["rotor"], ROTOR)

    # PSU above the connector edge (-Y), 8-pin lead kept short
    p0y = TAB["y0"] - PSU["gap"]
    psu = box(PSU["x0"], PSU["x0"] + PSU["l"], p0y - PSU["h"], p0y, fin_cz - PSU["w"] / 2, fin_cz + PSU["w"] / 2)
    g["psu_flexatx"] = (psu, mat([170, 175, 182, 255], 0.8, 0.4))
    # 8-pin cable (simple swept tube)
    cable_pts = np.array([[81, -66, 16], [81, -66, 26], [70, -80, 26], [40, p0y + 2, fin_cz]], float)
    segs = []
    for a, b in zip(cable_pts[:-1], cable_pts[1:]):
        v = b - a
        L = np.linalg.norm(v)
        c = trimesh.creation.cylinder(radius=3.5, height=L, sections=16)
        c.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], v / L))
        c.apply_translation((a + b) / 2)
        segs.append(c)
    g["psu_cable8"] = (trimesh.util.concatenate(segs), mat([200, 200, 40, 255], 0.0, 0.6))

    # case shell (translucent), board frame extents + margins
    zmin = bphs_bottom - 5 - BP_FAN_T - 3
    zmax = hood_top + EXH_FAN_T + 3
    xmin, xmax = PCB["x0"] - 6, xf + INTAKE_FAN_T + 6
    ymin, ymax = p0y - PSU["h"] - 8, PCB["y1"] + 14
    shell_o = box(xmin, xmax, ymin, ymax, zmin, zmax)
    shell_i = box(xmin + 3, xmax - 3, ymin + 3, ymax - 3, zmin + 3, zmax - 3)
    shell = diff(shell_o, [shell_i])
    # openings: front intake, side exhaust (+Z), backplate intake (-Z), rear I/O + PSU, top PSU vent
    openings = [
        cyl(FAN_BORE / 2, 20, "x", (xmax - 1.5, fin_cy, fin_cz)),
        box(xmin - 5, xmin + 5, PCB["y0"] + 4, PCB["y1"] - 4, -2, 22),                      # I/O window
        box(xmin - 5, xmin + 5, p0y - PSU["h"] + 6, p0y - 6, fin_cz - 16, fin_cz + 16),      # PSU rear
        box(PSU["x0"] + 10, PSU["x0"] + PSU["l"] - 10, ymin - 5, ymin + 5, fin_cz - 15, fin_cz + 15),  # PSU top vent
    ]
    c = trimesh.creation.cylinder(radius=FAN_BORE / 2, height=20, sections=72)
    c.apply_translation((HOOD["fan_cx"], fin_cy, zmax - 1.5)); openings.append(c)
    c = trimesh.creation.cylinder(radius=FAN_BORE / 2, height=20, sections=72)
    c.apply_translation((BP_HS["cx"], fin_cy, zmin + 1.5)); openings.append(c)
    # GDDR6-side compartment exhaust slots (rear-bottom of the -Z side)
    for k in range(6):
        openings.append(box(xmin + 20 + k * 14, xmin + 28 + k * 14, PCB["y1"] - 2, ymax + 5, zmin + 6, -8))
    shell = diff(shell, openings)
    g["case_shell"] = (shell, mat([60, 70, 85, 70], 0.1, 0.3, blend=True))
    # internal divider: PSU compartment vs board compartment
    div = box(xmin + 3, xmax - 3, p0y + 3, p0y + 5, zmin + 3, zmax - 3)
    div = diff(div, [box(60, 100, p0y, p0y + 8, 0, 40)])  # cable pass-through
    g["case_divider"] = (div, mat([60, 70, 85, 110], 0.1, 0.3, blend=True))

    dims = dict(case_mm=[round(xmax - xmin, 1), round(ymax - ymin, 1), round(zmax - zmin, 1)],
                case_litres=round((xmax - xmin) * (ymax - ymin) * (zmax - zmin) / 1e6, 1),
                fin_face_mm=[HS["y1"] - HS["y0"], HS["top"] - PCB["t"]],
                fin_length_mm=HS["x1"] - HS["x0"],
                roofed_fin_length_mm=round((HS["x1"] - SLEEVE_OVERLAP + 6) - (HOOD["x1"] - 6), 1),
                exhaust_window_over_fins_mm=round(HOOD["x1"] - HS["x0"], 1),
                fin_count=int((HS["y1"] - HS["y0"]) // FIN_PITCH) + 1,
                intake_fan_thickness_mm=INTAKE_FAN_T, duct_length_mm=DUCT_LEN,
                board_frame_note="X length (+front), Y width (-Y connector edge), Z thickness (+Z fins)")
    return g, dims, dict(intake_duct=duct, fin_roof_sleeve=roof, exhaust_hood=hood)


def main():
    g, dims, printable = build()
    scene = trimesh.Scene()
    for name, (mesh, m) in g.items():
        mesh = mesh.copy()
        mesh.visual = trimesh.visual.TextureVisuals(material=m)
        scene.add_geometry(mesh, node_name=name, geom_name=name)
    scene.export(OUT / "bc250_tower.glb")
    for name, mesh in printable.items():
        m = mesh.copy()
        # print orientation: put the largest flat face down (flange / roof) — rotate to sit on Z=0
        m.apply_translation(-m.bounds[0])
        m.export(OUT / f"{name}.stl")
        dims[f"{name}_bbox_mm"] = [round(v, 1) for v in (mesh.bounds[1] - mesh.bounds[0])]
        dims[f"{name}_watertight"] = bool(mesh.is_watertight)
        dims[f"{name}_volume_cm3"] = round(mesh.volume / 1000, 1)
    (OUT / "model.json").write_text(json.dumps(dims, indent=2))
    print(json.dumps(dims, indent=2))


if __name__ == "__main__":
    main()
