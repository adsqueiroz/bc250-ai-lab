#!/usr/bin/env python3
"""
Dimensioned orthographic drawing sheet of the BC-250 LLM Tower concept (PNG + SVG).

  uv run --with trimesh --with manifold3d --with numpy --with scipy --with matplotlib python cad/drawings.py

Reads the same parametric model as bc250_tower.py (imports it) and projects every part
flat-shaded onto three views (board frame): TOP (look -Z, fins side), FRONT (look -X, intake end),
SIDE (look +Y, from the bottom edge). Output: ../images/drawing-sheet.{png,svg}
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import PolyCollection

import bc250_tower as T

IMG = Path(__file__).resolve().parent.parent / "images"

import json
g, _dims, _ = T.build()
dims = json.loads((Path(__file__).resolve().parent / 'out' / 'model.json').read_text())
COLORS = {k: np.array(m.baseColorFactor[:3]) / 255 for k, (_, m) in g.items()}
SKIP = {"case_divider", "tim_ptm7950", "tim_gddr6_pads"}
for k in COLORS:  # dark parts are invisible on the dark sheet: lighten fans / connectors
    if k.endswith("_frame"):
        COLORS[k] = np.array([0.55, 0.60, 0.67])
    elif k.endswith("_rotor"):
        COLORS[k] = np.array([0.40, 0.44, 0.50])
    elif k in ("board_conn8", "board_gddr6"):
        COLORS[k] = np.array([0.35, 0.37, 0.42])


def project(ax, axes, depth_axis, depth_sign, title, xlabel, ylabel, flip_x=False):
    polys, cols, depths = [], [], []
    for name, (mesh, _) in g.items():
        if name in SKIP:
            continue
        tri = mesh.vertices[mesh.faces]
        p2 = tri[:, :, axes]
        if flip_x:
            p2 = p2 * np.array([-1, 1])
        d = (tri[:, :, depth_axis].mean(axis=1)) * depth_sign
        n = mesh.face_normals[:, depth_axis] * depth_sign
        shade = 0.55 + 0.45 * np.clip(np.abs(n), 0, 1)
        base = COLORS[name]
        alpha = 0.10 if name == "case_shell" else 1.0
        for k in range(len(p2)):
            polys.append(p2[k]); depths.append(d[k])
            cols.append((*(base * shade[k]).clip(0, 1), alpha))
    order = np.argsort(depths)
    pc = PolyCollection([polys[i] for i in order], facecolors=[cols[i] for i in order], edgecolors="none")
    ax.add_collection(pc)
    ax.autoscale(); ax.set_aspect("equal")
    ax.set_title(title, fontsize=11, loc="left", color="#e6edf3")
    ax.set_xlabel(xlabel, color="#9fb0c3"); ax.set_ylabel(ylabel, color="#9fb0c3")
    ax.tick_params(colors="#6b7a8c", labelsize=7)
    ax.grid(True, color="#223040", lw=0.4)
    ax.set_facecolor("#0f141b")


def dim(ax, a, b, off, text, vertical=False):
    (x0, y0), (x1, y1) = a, b
    kw = dict(color="#fbbf24", lw=0.9)
    if vertical:
        x = x0 + off
        ax.annotate("", (x, y0), (x, y1), arrowprops=dict(arrowstyle="<->", **kw))
        ax.plot([x0, x], [y0, y0], ls=":", **kw); ax.plot([x1, x], [y1, y1], ls=":", **kw)
        ax.text(x + 4, (y0 + y1) / 2, text, color="#fbbf24", fontsize=8, va="center", rotation=90)
    else:
        y = y0 + off
        ax.annotate("", (x0, y), (x1, y), arrowprops=dict(arrowstyle="<->", **kw))
        ax.plot([x0, x0], [y0, y], ls=":", **kw); ax.plot([x1, x1], [y1, y], ls=":", **kw)
        ax.text((x0 + x1) / 2, y + 4, text, color="#fbbf24", fontsize=8, ha="center")


def main():
    plt.rcParams["font.family"] = "DejaVu Sans"
    fig = plt.figure(figsize=(18, 11), facecolor="#0b1016")
    gs = fig.add_gridspec(2, 3, width_ratios=[2.6, 1.0, 0.01], height_ratios=[1, 1], wspace=0.15, hspace=0.25)
    ax_top = fig.add_subplot(gs[0, 0]); ax_front = fig.add_subplot(gs[0, 1]); ax_side = fig.add_subplot(gs[1, 0])
    ax_txt = fig.add_subplot(gs[1, 1]); ax_txt.axis("off")

    # TOP: looking at the fin side (from +Z): X horizontal, Y vertical (connector edge -Y drawn up)
    project(ax_top, [0, 1], 2, +1, "TOP VIEW — fin side (board frame, connector edge up)", "X: blade length (mm)  front →",
            "Y: width (mm)")
    ax_top.invert_yaxis()
    dim(ax_top, (T.HS["x0"], T.HS["y1"]), (T.HS["x1"], T.HS["y1"]), 22, f"fin stack {T.HS['x1']-T.HS['x0']:.0f}")
    dim(ax_top, (T.PCB["x0"], T.PCB["y1"]), (T.PCB["x1"], T.PCB["y1"]), 45, f"PCB {T.PCB['x1']-T.PCB['x0']:.0f}")
    c = g["case_shell"][0].bounds
    dim(ax_top, (c[0][0], c[1][1]), (c[1][0], c[1][1]), 20, f"case {c[1][0]-c[0][0]:.0f}")
    dim(ax_top, (c[1][0], c[0][1]), (c[1][0], c[1][1]), 18, f"case {c[1][1]-c[0][1]:.0f}", vertical=True)

    # FRONT: looking from the intake end (-X direction): Y horizontal, Z vertical
    project(ax_front, [1, 2], 0, +1, "FRONT VIEW — intake end", "Y: width (mm)", "Z: thickness (mm)")
    dim(ax_front, (T.HS["y0"], T.HS["top"]), (T.HS["y1"], T.HS["top"]), 75, "fin face 119")
    dim(ax_front, (c[0][1], c[1][2]), (c[1][1], c[1][2]), 12, f"{c[1][1]-c[0][1]:.0f}")
    dim(ax_front, (c[1][1], c[0][2]), (c[1][1], c[1][2]), 14, f"case {c[1][2]-c[0][2]:.0f}", vertical=True)

    # SIDE: from the bottom edge (+Y), X horizontal, Z vertical
    project(ax_side, [0, 2], 1, +1, "SIDE VIEW — from the bottom edge (Z+ = fins / exhaust side)", "X: blade length (mm)  front →",
            "Z: thickness (mm)")
    dim(ax_side, (T.HS["x0"], T.HS["top"]), (T.HS["x1"], T.HS["top"]), 48, "fin tunnel → hood (Z-flow)")
    dim(ax_side, (T.HS["x1"], T.PCB["t"]), (T.HS["x1"], T.HS["top"]), 8, "26", vertical=True)

    txt = [
        ("BC-250 LLM Tower — concept sheet", 13, "#e6edf3"),
        ("", 6, "#e6edf3"),
        (f"Case envelope: {dims['case_mm'][0]:.0f} × {dims['case_mm'][1]:.0f} × {dims['case_mm'][2]:.0f} mm  (~{dims['case_litres']} L)", 9, "#c9d4e0"),
        (f"Fin stack: {dims['fin_length_mm']:.0f} × {dims['fin_face_mm'][0]:.0f} × {dims['fin_face_mm'][1]:.0f} mm, ~{dims['fin_count']} fins (approx.)", 9, "#c9d4e0"),
        (f"Sealed (roofed) fin length: {dims['roofed_fin_length_mm']:.0f} mm; exhaust window over fins: {dims['exhaust_window_over_fins_mm']:.0f} mm", 9, "#c9d4e0"),
        (f"Intake duct {dims['intake_duct_bbox_mm']} mm · {dims['intake_duct_volume_cm3']} cm³", 9, "#c9d4e0"),
        (f"Roof sleeve {dims['fin_roof_sleeve_bbox_mm']} mm · {dims['fin_roof_sleeve_volume_cm3']} cm³", 9, "#c9d4e0"),
        (f"Exhaust hood {dims['exhaust_hood_bbox_mm']} mm · {dims['exhaust_hood_volume_cm3']} cm³", 9, "#c9d4e0"),
        ("", 6, "#e6edf3"),
        ("Airflow", 10, "#e6edf3"),
        ("1  Front 120 mm push → transition → sealed fin tunnel", 9, "#38bdf8"),
        ("    → rear hood → 120 mm pull fan out the fin-side panel", 9, "#f43f5e"),
        ("2  Side 120×15 slim fan → backplate heatsink (GDDR6)", 9, "#34d399"),
        ("3  FlexATX PSU in its own compartment (top vent → rear)", 9, "#a78bfa"),
        ("", 6, "#e6edf3"),
        ("Board geometry: onemorecap BC-250 mockup (CC BY-NC-SA 4.0),", 8, "#8b98a8"),
        ("approximate — measure your board before printing.", 8, "#fbbf24"),
        ("Tower orientation: board vertical, connector edge UP.", 8, "#8b98a8"),
    ]
    y = 0.98
    for t, s, col in txt:
        ax_txt.text(0.0, y, t, fontsize=s, color=col, transform=ax_txt.transAxes, va="top")
        y -= 0.055 if s > 6 else 0.025
    fig.savefig(IMG / "drawing-sheet.png", dpi=130, facecolor=fig.get_facecolor(), bbox_inches="tight")
    fig.savefig(IMG / "drawing-sheet.svg", facecolor=fig.get_facecolor(), bbox_inches="tight")
    print("wrote", IMG / "drawing-sheet.png")


if __name__ == "__main__":
    main()
