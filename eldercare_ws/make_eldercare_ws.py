#!/usr/bin/env python3
"""Creates ~/eldercare_ws with the eldercare_robot_description package.
Needs: python3-numpy. Dimensions in mm here; meshes and URDF in metres."""
import math
import sys
from pathlib import Path
import numpy as np

PKG = "eldercare_robot_description"
WS = Path(sys.argv[1] if len(sys.argv) > 1 else "~/eldercare_ws").expanduser()
ROOT = WS / "src" / PKG
for d in ("urdf", "meshes", "launch", "rviz"):
    (ROOT / d).mkdir(parents=True, exist_ok=True)

# ------------------------------------------------------------ mesh helpers
def gridtri(P, keep=None):
    a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
    q = np.stack([np.stack([a, b, c], 2), np.stack([a, c, d], 2)], 2)
    if keep is not None:
        q = q[keep(a, c)]
    return q.reshape(-1, 3, 3)

def fix(t):
    """Drop empty triangles and make the normals point outwards."""
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    t = t[np.linalg.norm(n, axis=1) > 1e-9]
    vol = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum()
    return t[:, ::-1] if vol < 0 else t

def save(name, *tris):
    t = np.concatenate([fix(x) for x in tris]) / 1000.0
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-15)
    rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, t
    with open(ROOT / "meshes" / name, "wb") as f:
        f.write(b"eldercare robot, metres".ljust(80, b" "))
        f.write(np.uint32(len(t)).tobytes())
        f.write(rec.tobytes())

def lathe(profile, seg=96):
    p, a = np.array(profile, float), np.linspace(0, 2 * np.pi, seg + 1)
    return gridtri(np.stack([np.outer(p[:, 0], np.cos(a)), np.outer(p[:, 0], np.sin(a)),
                             np.repeat(p[:, 1:2], seg + 1, 1)], 2))

def rod(r, z0, z1, f0, f1):
    """Solid round bar along Z with rounded ends."""
    a = np.linspace(0, np.pi / 2, 13)
    p = [(0, z0)] + [(r - f0 + f0 * math.sin(t), z0 + f0 - f0 * math.cos(t)) for t in a]
    p += [(r - f1 + f1 * math.cos(t), z1 - f1 + f1 * math.sin(t)) for t in a] + [(0, z1)]
    return lathe(p)

def tube(ro, ri, z0, z1):
    return lathe([(ri, z0), (ro, z0), (ro, z1), (ri, z1), (ri, z0)])

def torus(R, r, z=0):
    return lathe([(R + r * math.cos(t), z + r * math.sin(t))
                  for t in np.linspace(0, 2 * np.pi, 25)])

def sphere(r):
    return lathe([(r * math.cos(t), r * math.sin(t))
                  for t in np.linspace(-np.pi / 2, np.pi / 2, 49)])

def box(sx, sy, sz, x=0, y=0, z=0):
    s = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]], float) * [sx / 2, sy / 2]
    lo = np.column_stack([s, np.full(5, -sz / 2)])
    hi = np.column_stack([s, np.full(5, sz / 2)])
    return prism(lo, hi) + [x, y, z]

def prism(lo, hi):
    """Solid between two matching closed, convex outlines."""
    fan = lambda p: np.array([[p[:-1].mean(0), p[i], p[i + 1]] for i in range(len(p) - 1)])
    return np.concatenate([fan(hi), fan(lo)[:, ::-1], gridtri(np.stack([lo, hi]))])

def rrect_x(w, h, r, x0, x1, y=0, z=0):
    """Rounded rectangle in the YZ plane, extruded along X."""
    p = []
    for cy, cz, a0 in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for t in np.radians(np.linspace(a0, a0 + 90, 13)):
            p.append((y + cy * (w / 2 - r) + r * math.cos(t),
                      z + cz * (h / 2 - r) + r * math.sin(t)))
    p.append(p[0])
    p = np.array(p)
    return prism(np.column_stack([np.full(len(p), x0), p]),
                 np.column_stack([np.full(len(p), x1), p]))

def sweep(path, r, normal):
    """Round bar with domed ends along a curve that lies in one plane."""
    path, normal = np.array(path, float), np.array(normal, float)
    t = np.gradient(path, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    C, S, K = [], [], []
    dome = np.linspace(0, np.pi / 2, 8)
    for a in dome:
        C.append(path[0] - t[0] * r * math.cos(a)); S.append(r * math.sin(a)); K.append(t[0])
    for c, k in zip(path[1:-1], t[1:-1]):
        C.append(c); S.append(r); K.append(k)
    for a in dome[::-1]:
        C.append(path[-1] + t[-1] * r * math.cos(a)); S.append(r * math.sin(a)); K.append(t[-1])
    ang, rows = np.linspace(0, 2 * np.pi, 33), []
    for c, s, k in zip(C, S, K):
        b = np.cross(k, normal)
        rows.append(c + s * (np.outer(np.cos(ang), normal) + np.outer(np.sin(ang), b)))
    return gridtri(np.array(rows))

def z_to_y(t):
    return np.stack([t[..., 0], t[..., 2], -t[..., 1]], -1)

def mirror_y(t):
    return t * [1, -1, 1]

# ------------------------------------------------------------ body surface
ZS = [35, 80, 150, 290, 430, 540, 600]
WIDTH = [300, 350, 360, 318, 275, 238, 220]
DEPTH = [260, 310, 320, 285, 248, 215, 200]
RADIUS = [110, 130, 140, 125, 110, 98, 90]

def exponent(d, w, r):
    a, b, k = d / 2, w / 2, r * (1 - math.sqrt(0.5))
    lo, hi = 2.0, 6.0
    for _ in range(50):
        n = (lo + hi) / 2
        if (1 - k / a) ** n + (1 - k / b) ** n > 1: lo = n
        else: hi = n
    return lo

def spline(X, Y):
    n = len(X)
    A, rhs = np.eye(n), np.zeros(n)
    h = np.diff(X).astype(float)
    for i in range(1, n - 1):
        A[i, i - 1:i + 2] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        rhs[i] = 6 * ((Y[i + 1] - Y[i]) / h[i] - (Y[i] - Y[i - 1]) / h[i - 1])
    m = np.linalg.solve(A, rhs)
    def f(x):
        i = min(max(int(np.searchsorted(X, x)) - 1, 0), n - 2)
        a, b = (X[i + 1] - x) / h[i], (x - X[i]) / h[i]
        return a * Y[i] + b * Y[i + 1] + ((a**3 - a) * m[i] + (b**3 - b) * m[i + 1]) * h[i]**2 / 6
    return f

fW, fD = spline(ZS, WIDTH), spline(ZS, DEPTH)
fN = spline(ZS, [exponent(*v) for v in zip(DEPTH, WIDTH, RADIUS)])
spow = lambda c, e: np.sign(c) * np.abs(c) ** e

def front_x(y, z):
    a, b, n = fD(z) / 2, fW(z) / 2, fN(z)
    return a * (1 - (abs(y) / b) ** n) ** (1 / n)

ang = np.linspace(0, 2 * np.pi, 289)
rows, phi0 = [], math.atan(0.14)
z_top = 580 + 20 * math.sin(phi0)
levels = [(35, 35, None)] + [(z, z, 0.0) for z in np.linspace(35, z_top, 190)]
levels += [(z_top, 580 + 20 * math.sin(p), 20 * (math.cos(phi0) - math.cos(p)))
           for p in np.linspace(phi0, np.pi / 2, 12)[1:]] + [(z_top, 600, None)]
for zs, z, inset in levels:
    a, b, n = fD(zs) / 2, fW(zs) / 2, fN(zs)
    a, b = (0, 0) if inset is None else (a - inset, b - inset)
    rows.append(np.column_stack([a * spow(np.cos(ang), 2 / n), b * spow(np.sin(ang), 2 / n),
                                 np.full(len(ang), z)]))
def not_door(a, c):
    m = (a + c) / 2
    return ~((m[..., 0] > 0) & (abs(m[..., 1]) < 114) & (m[..., 2] > 131) & (m[..., 2] < 284))
save("body_shell.stl", gridtri(np.array(rows), not_door))

# Medicine door: curved slab that follows the body; frame on its hinge corner
ys, zs = np.linspace(-120, 120, 81), np.linspace(125, 290, 41)
P = np.array([[(front_x(y, z), y, z) for y in ys] for z in zs])
dxdz, dxdy = np.gradient(P[..., 0], zs, ys)
N = np.stack([np.ones_like(dxdy), -dxdy, -dxdz], 2)
N /= np.linalg.norm(N, axis=2, keepdims=True)
H0 = np.array([front_x(120, 125), 120, 125])
H1 = np.array([front_x(120, 290), 120, 290])
HAX = (H1 - H0) / np.linalg.norm(H1 - H0)
out, inn = P + N * 2.5 - H0, P + N * 0.3 - H0
loop = lambda G: np.concatenate([G[0], G[1:, -1], G[-1, -2::-1], G[-2::-1, 0]])
save("door.stl", np.concatenate([gridtri(out), gridtri(inn)[:, ::-1],
                                 gridtri(np.stack([loop(inn), loop(out)]))]))

save("neck.stl", rod(85, 600, 620, 2, 8), tube(45, 41, 618, 692))
save("chest_light.stl", rrect_x(74, 9, 4.4, front_x(0, 528.5) - 4, front_x(0, 528.5) + 1.2, 0, 528.5))
frame = [box(140, 150, 70, -10, 0, 81), box(180, 206, 3, 0, 0, 276), box(160, 120, 3, 0, 0, 592)]
frame += [box(20, 20, 305, x, y, 430) for x in (-70, 70) for y in (-45, 45)]
for s in (1, -1):
    frame += [box(200, 3, 230, 0, s * 106, 160),
              z_to_y(rod(22.5, -60, 60, 1, 1)) + [s * 85, s * 44, 182.7]]
save("internal_frame.stl", *frame)
save("foot.stl", box(20, 158, 10, 0, 0, 43), rod(4, 47, 123, .5, .5) + [0, 55, 0],
     rod(4, 47, 123, .5, .5) + [0, -55, 0])

# ------------------------------------------------------------ head
rows = []
for f in np.linspace(-np.pi / 2, np.pi / 2, 151):
    c, s = (118 if f > 0 else 100), abs(math.cos(f)) ** (2 / 3)
    x = min(97.0, c * math.copysign(abs(math.sin(f)) ** 0.5, f))
    rows.append(np.column_stack([np.full(len(ang), x), 190 * s * spow(np.cos(ang), 2 / 3),
                                 105 * s * spow(np.sin(ang), 2 / 3)]))
save("head_shell.stl", gridtri(np.array(rows)))
save("face_glass.stl", rrect_x(300, 165, 58, 92, 98.5))
smile = [(99, 17 * math.cos(t), -20 + 17 * math.sin(t)) for t in np.linspace(np.pi * 1.2, np.pi * 1.8, 25)]
save("face_features.stl", rrect_x(29, 52, 14.4, 98, 99.5, 47, 8), rrect_x(29, 52, 14.4, 98, 99.5, -47, 8),
     sweep(smile, 1.8, (1, 0, 0)))
pod, ring = z_to_y(rod(60, 170, 225, 3, 14)), z_to_y(torus(47, 2.6, 224.2))
save("ear_pods.stl", pod, mirror_y(pod))
save("ear_rings.stl", ring, mirror_y(ring))

# ------------------------------------------------------------ arms and hands
save("shoulder_shaft.stl", z_to_y(rod(6, -45, 45, 1, 1)))
save("shoulder_ball.stl", sphere(48))
relief = math.tan(math.radians(25))          # clearance cut for the 130 degree elbow
t = rod(29, -137, -46, 9, 3); t[..., 0] = np.minimum(t[..., 0], (t[..., 2] + 165) * relief - .75)
save("upper_arm.stl", t)
t = rod(27, -141, -28, 9, 3); t[..., 0] = np.minimum(t[..., 0], -t[..., 2] * relief - .75)
save("forearm.stl", t)
save("elbow_ball.stl", sphere(28.8))
save("palm.stl", rod(25.5, -48, 8, 12, 8))
kz = [0, -10, -22, -35, -45]                 # finger bends outwards along +X
fz = np.linspace(0, -45, 41)
fxs = np.interp(-fz, [-k for k in kz], [0, 7, 9, 5, -.5])
fxs = np.convolve(np.pad(fxs, 3, mode="edge"), np.ones(7) / 7, "valid")
save("finger.stl", sweep([(x, 0, z) for x, z in zip(fxs, fz)], 7, (0, 1, 0)))

# ------------------------------------------------------------ wheels, carousel
a = np.linspace(0, np.pi / 2, 13)
tyre = [(100, -26)] + [(114 + 16 * math.sin(k), -14 - 16 * math.cos(k)) for k in a]
tyre += [(114 + 16 * math.cos(k), 14 + 16 * math.sin(k)) for k in a] + [(100, 26), (100, -26)]
save("tyre.stl", z_to_y(lathe(tyre)))
hub = [(0, -20), (100, -20), (100, 22)] + [(98 * k, 28.5 - 3.5 * k**3) for k in np.linspace(1, 0, 25)]
save("wheel_hub.stl", z_to_y(lathe(hub)))
save("wheel_ring.stl", z_to_y(torus(101, 3.4, 23.5)))
car = [tube(100, 97.5, -14, 14), tube(69, 67, -14, 14), tube(98, 10, -14, -12)]
for i in range(28):
    k = (i + .5) * 2 * math.pi / 28
    R = np.array([[math.cos(k), -math.sin(k), 0], [math.sin(k), math.cos(k), 0], [0, 0, 1]])
    car.append(box(29, 1.6, 27, 83) @ R.T)
save("carousel.stl", *car)

# ------------------------------------------------------------ URDF
X = []
v3 = lambda v: " ".join(f"{k:.5g}" for k in v)
rad = math.radians
RX = (math.pi / 2, 0, 0)

def link(name, visuals=(), mass=None, com=(0, 0, 0), size=None, collisions=(), note=""):
    X.append(f"\n  <!-- {note or name} -->\n  <link name=\"{name}\">")
    for v in visuals:
        mesh, mat, xyz, rpy = (list(v) + [(0, 0, 0)] * 2)[:4]
        X.append(f'    <visual>\n      <origin xyz="{v3(xyz)}" rpy="{v3(rpy)}"/>\n'
                 f'      <geometry><mesh filename="package://{PKG}/meshes/{mesh}.stl"/></geometry>\n'
                 f'      <material name="{mat}"/>\n    </visual>')
    for geo, xyz, rpy in collisions:
        X.append(f'    <collision>\n      <origin xyz="{v3(xyz)}" rpy="{v3(rpy)}"/>\n'
                 f'      <geometry>{geo}</geometry>\n    </collision>')
    if mass:
        x, y, z = size
        i = [mass / 12 * k for k in (y*y + z*z, x*x + z*z, x*x + y*y)]
        X.append(f'    <inertial>\n      <origin xyz="{v3(com)}" rpy="0 0 0"/>\n      <mass value="{mass}"/>\n'
                 f'      <inertia ixx="{i[0]:.4g}" ixy="0" ixz="0" iyy="{i[1]:.4g}" iyz="0" izz="{i[2]:.4g}"/>\n'
                 f'    </inertial>')
    X.append("  </link>")

def joint(name, kind, parent, child, xyz, axis=None, lim=None, eff=0, vel=0, rpy=(0, 0, 0), mimic=None, note=""):
    X.append(f'  <!-- {note or name} -->\n  <joint name="{name}" type="{kind}">\n'
             f'    <parent link="{parent}"/>\n    <child link="{child}"/>\n'
             f'    <origin xyz="{v3(xyz)}" rpy="{v3(rpy)}"/>')
    if axis is not None:
        X.append(f'    <axis xyz="{v3(axis)}"/>')
        lo = f'lower="{lim[0]:.5g}" upper="{lim[1]:.5g}" ' if lim else ""
        X.append(f'    <limit {lo}effort="{eff}" velocity="{vel}"/>\n    <dynamics damping="0.05" friction="0.02"/>')
    if mimic:
        X.append(f'    <mimic joint="{mimic}" multiplier="1" offset="0"/>')
    X.append("  </joint>")

cyl = lambda r, l: f'<cylinder radius="{r}" length="{l}"/>'
bx = lambda x, y, z: f'<box size="{x} {y} {z}"/>'
sph = lambda r: f'<sphere radius="{r}"/>'
F = (0, 0, -0.130)                           # floor level seen from base_link

X.append('<?xml version="1.0"?>\n<!-- Self-balancing elder-care robot. X forward, Y left, Z up, metres and radians.\n'
         '     Zero pose: arms straight down. Masses are estimates; confirm on the real robot. -->\n'
         '<robot name="eldercare_robot">')
for n, c in {"white": "0.97 0.97 0.98 1", "graphite": "0.29 0.31 0.34 1", "teal": "0.10 0.76 0.80 1",
             "black_glass": "0.02 0.03 0.04 1", "glow": "0.92 0.97 1 1", "rubber": "0.20 0.22 0.25 1",
             "aluminium": "0.72 0.75 0.78 1"}.items():
    X.append(f'  <material name="{n}"><color rgba="{c}"/></material>')

link("base_footprint", note="Point on the floor midway between the wheels")
link("base_link", [("body_shell", "white", F), ("neck", "graphite", F), ("chest_light", "teal", F),
                   ("internal_frame", "aluminium", F)], 11.2, (-0.004, 0, 0.120), (0.28, 0.30, 0.50),
     [(cyl(0.165, 0.26), (0, 0, 0.040), (0, 0, 0)), (cyl(0.125, 0.30), (0, 0, 0.320), (0, 0, 0))],
     "L0 body, frame, battery and motors; origin at the wheel axle")
joint("base_joint", "fixed", "base_footprint", "base_link", (0, 0, 0.130))

link("head_link", [("head_shell", "white"), ("face_glass", "black_glass"), ("face_features", "glow"),
                   ("ear_pods", "graphite"), ("ear_rings", "teal")], 2.1, (0.010, 0, 0), (0.20, 0.38, 0.21),
     [(bx(0.20, 0.38, 0.21), (0, 0, 0), (0, 0, 0)), (cyl(0.06, 0.45), (0, 0, 0), RX)], "L1 head")
joint("head_yaw_joint", "revolute", "base_link", "head_link", (0, 0, 0.665), (0, 0, 1),
      (rad(-80), rad(80)), 0.98, 4.7, note="J1 head yaw, ST3215")

def arm(side, s, j):
    n, S = lambda k: f"{side}_{k}", side.capitalize()
    link(n("shoulder_pitch_link"), [("shoulder_shaft", "aluminium")], 0.20, (0, 0, 0), (0.06, 0.06, 0.06), (), f"{S} pitch carrier")
    joint(n("shoulder_pitch_joint"), "revolute", "base_link", n("shoulder_pitch_link"), (0, s * 0.150, 0.415),
          (0, -1, 0), (rad(-45), rad(170)), 3.9, 2.6, note=f"J{j} forward positive, STS3250 with 3:1")
    link(n("shoulder_roll_link"), [("shoulder_ball", "graphite")], 0.20, (0, 0, 0), (0.08, 0.08, 0.08),
         [(sph(0.048), (0, 0, 0), (0, 0, 0))], f"{S} shoulder ball")
    joint(n("shoulder_roll_joint"), "revolute", n("shoulder_pitch_link"), n("shoulder_roll_link"), (0, 0, 0),
          (s, 0, 0), (0, rad(100)), 3.9, 2.6, note=f"J{j+1} outward positive, STS3250 with 3:1")
    link(n("upper_arm_link"), [("upper_arm", "white")], 0.50, (0, 0, -0.095), (0.055, 0.055, 0.13),
         [(cyl(0.029, 0.091), (0, 0, -0.0915), (0, 0, 0))], f"{S} upper arm, 165 mm")
    joint(n("upper_arm_turn_joint"), "revolute", n("shoulder_roll_link"), n("upper_arm_link"), (0, 0, 0),
          (0, 0, s), (rad(-90), rad(90)), 3.3, 3.0, note=f"J{j+2} outward positive, STS3250 with 2.56:1")
    link(n("forearm_link"), [("forearm", "white"), ("elbow_ball", "graphite")], 0.26, (0, 0, -0.080),
         (0.05, 0.05, 0.13), [(cyl(0.027, 0.113), (0, 0, -0.0845), (0, 0, 0))], f"{S} forearm, 150 mm")
    joint(n("elbow_joint"), "revolute", n("upper_arm_link"), n("forearm_link"), (0, 0, -0.165),
          (0, -1, 0), (0, rad(130)), 1.45, 7.2, note=f"J{j+3} bends forward, STS3250 direct")
    link(n("hand_link"), [("palm", "graphite")], 0.13, (0, 0, -0.018), (0.05, 0.05, 0.05),
         [(cyl(0.0255, 0.056), (0, 0, -0.020), (0, 0, 0))], f"{S} palm")
    joint(n("wrist_joint"), "revolute", n("forearm_link"), n("hand_link"), (0, 0, -0.150),
          (0, 0, s), (rad(-90), rad(90)), 2.3, 1.8, note=f"J{j+4} wrist, ST3215 with 2.56:1")
    for k, d in (("front", 1), ("rear", -1)):
        link(n(f"finger_{k}_link"), [("finger", "graphite", (0, 0, 0), (0, 0, 0 if d > 0 else math.pi))], 0.02,
             (d * 0.004, 0, -0.022), (0.015, 0.014, 0.05), [(bx(0.014, 0.014, 0.045), (d * 0.004, 0, -0.024), (0, 0, 0))],
             f"{S} {k} finger")
    joint(n("gripper_joint"), "revolute", n("hand_link"), n("finger_front_link"), (0.011, 0, -0.0435),
          (0, -1, 0), (0, 0.7297), 0.42, 3.4, note=f"J{j+5} gripper: 0 closed, 0.73 rad = 60 mm open")
    joint(n("gripper_mimic_joint"), "revolute", n("hand_link"), n("finger_rear_link"), (-0.011, 0, -0.0435),
          (0, 1, 0), (0, 0.7297), 0.42, 3.4, mimic=n("gripper_joint"), note="Meshed second finger")
    link(n("hand_tip"), note=f"{S} fingertip frame, for checking reach")
    joint(n("hand_tip_joint"), "fixed", n("hand_link"), n("hand_tip"), (0, 0, -0.095))

arm("right", -1, 2)
arm("left", 1, 8)

for side, s, j in (("left", 1, 14), ("right", -1, 15)):
    flip = (0, 0, 0 if s > 0 else math.pi)
    link(f"{side}_wheel_link", [("tyre", "rubber"), ("wheel_hub", "white", (0, 0, 0), flip),
                                ("wheel_ring", "teal", (0, 0, 0), flip)], 0.85, (0, 0, 0), (0.225, 0.05, 0.225),
         [(cyl(0.130, 0.060), (0, 0, 0), RX)], f"{side.capitalize()} wheel, 260 x 60 mm")
    joint(f"{side}_wheel_joint", "continuous", "base_link", f"{side}_wheel_link", (0, s * 0.215, 0),
          (0, 1, 0), None, 2.94, 7.96, note=f"J{j} drive wheel, RMCS-1219, 1:1 belt")

link("carousel_link", [("carousel", "white")], 0.45, (0, 0, 0), (0.17, 0.17, 0.03), (), "28-slot medicine carousel")
joint("carousel_joint", "continuous", "base_link", "carousel_link", (0.030, 0, 0.117), (0, 0, 1), None, 0.98, 4.7,
      note="J16 carousel, one slot = 0.2244 rad")
link("medicine_door_link", [("door", "white")], 0.18, (0.018, -0.120, 0.080), (0.02, 0.24, 0.165), (), "Curved medicine door")
joint("medicine_door_joint", "revolute", "base_link", "medicine_door_link", (H0 / 1000 + F), HAX, (0, rad(95)), 0.98, 4.7,
      note="J17 door, hinged on the robot's left edge")
for k, d in (("front", 1), ("rear", -1)):
    link(f"{k}_foot_link", [("foot", "graphite")], 0.15, (0, 0, 0.060), (0.02, 0.158, 0.05),
         [(bx(0.02, 0.158, 0.010), (0, 0, 0.043), (0, 0, 0))], f"{k.capitalize()} parking foot")
joint("parking_stand_joint", "prismatic", "base_link", "front_foot_link", (0.105, 0, -0.130), (0, 0, -1),
      (0, 0.038), 22, 0.3, note="J18 parking stand: 0 stowed, 0.038 m on the floor")
joint("rear_foot_mimic_joint", "prismatic", "base_link", "rear_foot_link", (-0.105, 0, -0.130), (0, 0, -1),
      (0, 0.038), 22, 0.3, mimic="parking_stand_joint")

for n, parent, xyz, rpy in (("camera_link", "head_link", (0.078, -0.135, 0), (0, rad(-15), 0)),
                            ("camera_optical_frame", "camera_link", (0, 0, 0), (-math.pi / 2, 0, -math.pi / 2)),
                            ("lidar_link", "base_link", (0.094, 0, 0.212), (0, 0, 0)),
                            ("imu_link", "base_link", (0, 0.045, -0.005), (0, 0, 0))):
    link(n, note="Sensor frame")
    joint(n + "_joint", "fixed", parent, n, xyz, rpy=rpy)
X.append("</robot>\n")
(ROOT / "urdf" / "eldercare_robot.urdf").write_text("\n".join(X))

# ------------------------------------------------------------ package files
(ROOT / "package.xml").write_text(f"""<?xml version="1.0"?>
<package format="3">
  <name>{PKG}</name>
  <version>0.1.0</version>
  <description>URDF, meshes and launch file for the self-balancing elder-care robot</description>
  <maintainer email="you@example.com">Your Name</maintainer>
  <license>Apache-2.0</license>
  <buildtool_depend>ament_cmake</buildtool_depend>
  <exec_depend>robot_state_publisher</exec_depend>
  <exec_depend>joint_state_publisher</exec_depend>
  <exec_depend>joint_state_publisher_gui</exec_depend>
  <exec_depend>rviz2</exec_depend>
  <exec_depend>launch_ros</exec_depend>
  <export><build_type>ament_cmake</build_type></export>
</package>
""")
(ROOT / "CMakeLists.txt").write_text(f"""cmake_minimum_required(VERSION 3.8)
project({PKG})
find_package(ament_cmake REQUIRED)
install(DIRECTORY urdf meshes launch rviz DESTINATION share/${{PROJECT_NAME}})
ament_package()
""")
(ROOT / "launch" / "display.launch.py").write_text('''from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

START_POSE = {"zeros": {"right_shoulder_roll_joint": 0.4887, "right_elbow_joint": 0.1745,
                        "left_shoulder_roll_joint": 0.4887, "left_elbow_joint": 0.1745}}


def generate_launch_description():
    share = Path(get_package_share_directory("eldercare_robot_description"))
    urdf = (share / "urdf" / "eldercare_robot.urdf").read_text()
    gui = LaunchConfiguration("gui")
    return LaunchDescription([
        DeclareLaunchArgument("gui", default_value="true", description="Show the joint sliders"),
        Node(package="robot_state_publisher", executable="robot_state_publisher",
             parameters=[{"robot_description": urdf}]),
        Node(package="joint_state_publisher_gui", executable="joint_state_publisher_gui",
             parameters=[START_POSE], condition=IfCondition(gui)),
        Node(package="joint_state_publisher", executable="joint_state_publisher",
             parameters=[START_POSE], condition=UnlessCondition(gui)),
        Node(package="rviz2", executable="rviz2",
             arguments=["-d", str(share / "rviz" / "display.rviz")]),
    ])
''')
(ROOT / "rviz" / "display.rviz").write_text("""Panels:
  - Class: rviz_common/Displays
    Name: Displays
Visualization Manager:
  Class: ""
  Displays:
    - Class: rviz_default_plugins/Grid
      Name: Grid
      Enabled: true
      Cell Size: 0.5
      Plane Cell Count: 10
    - Class: rviz_default_plugins/RobotModel
      Name: RobotModel
      Enabled: true
      Description Source: Topic
      Description Topic:
        Value: /robot_description
        Depth: 5
        Durability Policy: Transient Local
        Reliability Policy: Reliable
        History Policy: Keep Last
    - Class: rviz_default_plugins/TF
      Name: TF
      Enabled: false
  Global Options:
    Background Color: 225; 230; 234
    Fixed Frame: base_footprint
    Frame Rate: 30
  Tools:
    - Class: rviz_default_plugins/MoveCamera
  Views:
    Current:
      Class: rviz_default_plugins/Orbit
      Name: Current View
      Distance: 2.2
      Focal Point: {X: 0, Y: 0, Z: 0.45}
      Pitch: 0.2
      Yaw: 5.8
Window Geometry:
  Width: 1280
  Height: 860
""")
print("Created", ROOT)
print("Meshes:", len(list((ROOT / "meshes").glob("*.stl"))))
