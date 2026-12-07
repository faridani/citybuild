"""Build procedural palms (Canary Island date palm, Mexican fan palm) and export them as FBX static meshes.

  blender --background --factory-startup --python build_palms.py -- [--only NAME,NAME] [--no-export]

Outputs (<workspace>/palms):
  SM_PalmCanary_A/B/C.fbx, SM_PalmFan_A/B.fbx     static meshes, metres, Z up
  blend/<name>.blend                              source scene with preview materials
  _work/<name>.json                               measured stats used by the manifest
Run palm_textures.py first (the Canary trunk relief is sampled from its height field).
"""
import json
import math
import pathlib
import sys
import time

import bpy
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import palm_lib as pl            # noqa: E402
import palm_textures as ptx      # noqa: E402
from palm_lib import GOLDEN, MAT_DRY, MAT_FROND, MAT_TRUNK, MeshBuilder, Trunk, sstep, table  # noqa: E402

OUT = pl.OUT
WORK = pl.WORK
BLEND = OUT / 'blend'

# ----------------------------------------------------------------------------
# the five individuals
#   target_height  overall height in metres; apex_z (height of the bud) is only a first
#                  guess and is re-fitted in build_one() so the finished tree hits the target
#   radius         trunk radius at mid height; base_flare widens it at the ground
#   lean / bow     horizontal offset of the trunk top / mid-height sweep, metres
# ----------------------------------------------------------------------------
PHI_FULL = [(0.0, 88), (0.06, 80), (0.18, 60), (0.42, 36), (0.72, 9), (1.0, -24)]
PHI_TRIM = [(0.0, 88), (0.06, 80), (0.20, 60), (0.46, 38), (0.76, 14), (1.0, -10)]

PALMS = {
    # short, stout, very full crown; old fronds left hanging
    'SM_PalmCanary_A': dict(
        species='canary', seed=1101, target_height=9.0, apex_z=5.15, radius=0.43, base_flare=0.30,
        lean=0.16, bow=0.05, lean_azimuth=0.6, pineapple_h=1.25, pineapple_bulge=0.27, n_stubs=250,
        crown_att_h=0.90, n_fronds=112, frond_len=4.45, phi_table=PHI_FULL, n_leaf_side=88,
        leaflet_len=0.52, n_dry=7, n_fruit=4, n_spears=2, theta0=0.3, min_tip_z=2.0),
    # the classic park specimen
    'SM_PalmCanary_B': dict(
        species='canary', seed=2207, target_height=12.0, apex_z=7.95, radius=0.38, base_flare=0.28,
        lean=0.30, bow=0.10, lean_azimuth=2.4, pineapple_h=1.40, pineapple_bulge=0.26, n_stubs=250,
        crown_att_h=0.85, n_fronds=104, frond_len=4.85, phi_table=PHI_FULL, n_leaf_side=92,
        leaflet_len=0.55, n_dry=4, n_fruit=6, n_spears=2, theta0=1.9, min_tip_z=2.6),
    # tall old tree, slimmer trunk with a visible sweep, tidier crown
    'SM_PalmCanary_C': dict(
        species='canary', seed=3319, target_height=15.0, apex_z=10.85, radius=0.345, base_flare=0.34,
        lean=0.62, bow=0.22, lean_azimuth=4.4, pineapple_h=1.55, pineapple_bulge=0.24, n_stubs=260,
        crown_att_h=0.80, n_fronds=90, frond_len=5.05, phi_table=PHI_TRIM, n_leaf_side=94,
        leaflet_len=0.56, n_dry=2, n_fruit=3, n_spears=2, theta0=4.1),
    'SM_PalmFan_A': dict(
        species='fan', seed=4421, target_height=16.0, apex_z=14.3, radius=0.185, base_flare=0.80,
        lean=0.55, bow=0.30, lean_azimuth=1.2, n_live=40, n_skirt=44, skirt_len=2.2, petiole=1.05,
        blade_R=0.78, n_seg=48, theta0=0.8, n_boots=110, boots_len=1.5),
    'SM_PalmFan_B': dict(
        species='fan', seed=5533, target_height=21.0, apex_z=19.25, radius=0.215, base_flare=0.75,
        lean=0.95, bow=0.45, lean_azimuth=3.6, n_live=46, n_skirt=62, skirt_len=3.1, petiole=1.10,
        blade_R=0.82, n_seg=48, theta0=2.6, n_boots=150, boots_len=2.2),
}


# ----------------------------------------------------------------------------
# preview materials (importers build their own; only the slot names matter)
# ----------------------------------------------------------------------------
def _nodes(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    return m, nt


def _image(path, non_color=False):
    img = bpy.data.images.load(str(path), check_existing=True)
    if non_color:
        img.colorspace_settings.name = 'Non-Color'
    return img


def make_trunk_material(tex_name):
    m, nt = _nodes('Palm_Trunk')
    N, L = nt.nodes, nt.links
    out = N.new('ShaderNodeOutputMaterial')
    bsdf = N.new('ShaderNodeBsdfPrincipled')
    L.new(bsdf.outputs[0], out.inputs[0])
    base = N.new('ShaderNodeTexImage')
    base.image = _image(OUT / f'{tex_name}_BaseColor.png')
    rough = N.new('ShaderNodeTexImage')
    rough.image = _image(OUT / f'{tex_name}_Roughness.png', True)
    nrm = N.new('ShaderNodeTexImage')
    nrm.image = _image(OUT / f'{tex_name}_Normal.png', True)
    nm = N.new('ShaderNodeNormalMap')
    L.new(nrm.outputs['Color'], nm.inputs['Color'])
    L.new(nm.outputs['Normal'], bsdf.inputs['Normal'])
    L.new(base.outputs['Color'], bsdf.inputs['Base Color'])
    L.new(rough.outputs['Color'], bsdf.inputs['Roughness'])
    m.diffuse_color = (0.20, 0.15, 0.10, 1)
    return m


def make_leaf_material(name, ramp, translucency, trans_tint, rough, vary):
    """Colour gradient along UV.v, per-frond variation from Col.G, thin-leaf translucency."""
    m, nt = _nodes(name)
    N, L = nt.nodes, nt.links
    out = N.new('ShaderNodeOutputMaterial')
    uv = N.new('ShaderNodeUVMap')
    sep = N.new('ShaderNodeSeparateXYZ')
    L.new(uv.outputs['UV'], sep.inputs[0])
    cr = N.new('ShaderNodeValToRGB')
    cr.color_ramp.elements[0].position = ramp[0][0]
    cr.color_ramp.elements[0].color = (*ramp[0][1], 1)
    cr.color_ramp.elements[1].position = ramp[-1][0]
    cr.color_ramp.elements[1].color = (*ramp[-1][1], 1)
    for pos, col in ramp[1:-1]:
        e = cr.color_ramp.elements.new(pos)
        e.color = (*col, 1)
    L.new(sep.outputs['Y'], cr.inputs['Fac'])
    vc = N.new('ShaderNodeVertexColor')
    vc.layer_name = 'Col'
    sc = N.new('ShaderNodeSeparateColor')
    L.new(vc.outputs['Color'], sc.inputs[0])
    mix = N.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    mix.blend_type = 'MIX'
    mix.inputs['B'].default_value = (*vary, 1)
    mm = N.new('ShaderNodeMath')
    mm.operation = 'MULTIPLY'
    mm.inputs[1].default_value = 0.55
    L.new(sc.outputs['Green'], mm.inputs[0])
    L.new(mm.outputs[0], mix.inputs['Factor'])
    L.new(cr.outputs['Color'], mix.inputs['A'])
    bsdf = N.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Roughness'].default_value = rough
    L.new(mix.outputs['Result'], bsdf.inputs['Base Color'])
    tr = N.new('ShaderNodeBsdfTranslucent')
    tint = N.new('ShaderNodeMix')
    tint.data_type = 'RGBA'
    tint.blend_type = 'MULTIPLY'
    tint.inputs['Factor'].default_value = 1.0
    tint.inputs['B'].default_value = (*trans_tint, 1)
    L.new(mix.outputs['Result'], tint.inputs['A'])
    L.new(tint.outputs['Result'], tr.inputs['Color'])
    ms = N.new('ShaderNodeMixShader')
    ms.inputs[0].default_value = translucency
    L.new(bsdf.outputs[0], ms.inputs[1])
    L.new(tr.outputs[0], ms.inputs[2])
    L.new(ms.outputs[0], out.inputs[0])
    m.diffuse_color = (*ramp[-1][1], 1)
    return m


def make_materials(species):
    tex = ptx.CANARY if species == 'canary' else ptx.FAN
    mats = {'Palm_Trunk': make_trunk_material(tex['name'])}
    if species == 'canary':
        ramp = [(0.0, (0.260, 0.270, 0.055)), (0.10, (0.038, 0.095, 0.020)), (0.60, (0.046, 0.115, 0.023)),
                (1.0, (0.095, 0.170, 0.036))]
        vary = (0.085, 0.120, 0.024)
    else:
        ramp = [(0.0, (0.200, 0.240, 0.055)), (0.12, (0.058, 0.140, 0.028)), (0.65, (0.066, 0.158, 0.030)),
                (1.0, (0.150, 0.210, 0.055))]
        vary = (0.105, 0.150, 0.032)
    mats['Palm_Frond'] = make_leaf_material('Palm_Frond', ramp, 0.30, (1.8, 2.3, 0.7), 0.50, vary)
    dry = [(0.0, (0.200, 0.120, 0.055)), (0.15, (0.330, 0.220, 0.105)), (0.7, (0.420, 0.300, 0.150)),
           (1.0, (0.480, 0.370, 0.200))]
    mats['Palm_FrondDry'] = make_leaf_material('Palm_FrondDry', dry, 0.22, (1.5, 1.2, 0.7), 0.7,
                                               (0.300, 0.200, 0.100))
    fruit = [(0.0, (0.620, 0.330, 0.035)), (0.5, (0.700, 0.300, 0.030)), (1.0, (0.800, 0.270, 0.020))]
    mats['Palm_Fruit'] = make_leaf_material('Palm_Fruit', fruit, 0.10, (1.3, 0.9, 0.5), 0.45,
                                            (0.850, 0.420, 0.040))
    return mats


# ----------------------------------------------------------------------------
# Canary Island date palm
# ----------------------------------------------------------------------------
def build_canary(P, mb):
    rng = np.random.default_rng(P['seed'])
    H, r0 = P['apex_z'], P['radius']
    P['crown_base_z'] = H - 0.06 - P['crown_att_h'] - 0.04
    trunk = Trunk(P, rng)
    z_p1 = H - 0.62
    z_p0 = z_p1 - P['pineapple_h']
    dome_h = 0.85
    ph = trunk.ph

    def radius_fn(z):
        z = np.asarray(z, np.float64)
        flare = 1 + P['base_flare'] * np.exp(-np.clip(z, 0, None) / 0.38)
        wob = 1 + 0.040 * np.sin(z * 1.15 + ph[0]) + 0.024 * np.sin(z * 2.9 + ph[1])
        swell = 1 + 0.14 * sstep(z_p0 - 0.5, z_p0 + P['pineapple_h'] * 0.6, z)
        td = np.clip((z - (H - dome_h)) / dome_h, 0, 1)
        dome = np.sqrt(np.clip(1 - td ** 2.4, 0.0009, 1))
        return r0 * flare * wob * swell * dome

    def lump_fn(th, z):
        root = np.exp(-np.clip(z, 0, None) / 0.26)
        knobs = 0.6 * np.sin(9 * th + 1.4 * np.sin(4 * th + ph[2]) + z * 3.0) + 0.4 * np.sin(15 * th + ph[3] - z * 5.0)
        slow = np.sin(2 * th + z * 0.9 + ph[4]) * np.sin(z * 0.7 + ph[5])
        return r0 * (0.075 * root * knobs + 0.022 * slow)

    hmap = np.load(WORK / 'T_PalmTrunk_height.npy').astype(np.float64)
    hmap = pl.blur_wrap(hmap, 7.0, 5.0)
    relief = ptx.CANARY['relief_m'] * (r0 / ptx.CANARY['ref_radius']) * 1.15

    def relief_mask(z):                              # old bases near the ground are worn flatter
        return (0.62 + 0.38 * sstep(0.3, 3.0, z)) * (1 - 0.75 * sstep(z_p0 + 0.15, z_p0 + 0.7, z))

    pl.build_trunk(mb, trunk, radius_fn, 72, 0.026, ptx.CANARY, hmap, relief, relief_mask, lump_fn)
    pl.build_stubs(mb, trunk, radius_fn, z_p0, z_p1 + 0.12, P['pineapple_bulge'], P['n_stubs'], rng, ptx.CANARY,
                   style='canary')

    # ---- crown (local frame at the bud, then tilted with the trunk top) ------
    crown = MeshBuilder()
    n = P['n_fronds']
    att_h = P['crown_att_h']
    for i in range(n):
        f = i / (n - 1)
        theta = i * GOLDEN + P['theta0'] + rng.normal(0, 0.11)
        dry = i >= n - P['n_dry']
        phi0 = table(f, P['phi_table']) + rng.normal(0, 5.5)
        droop = table(f, [(0, 18), (0.18, 46), (0.42, 68), (0.72, 72), (1.0, 60)]) + rng.normal(0, 8)
        if dry:
            phi0 -= rng.uniform(22, 42)
            droop = rng.uniform(25, 50)
        z_att = -0.06 - att_h * f ** 0.9
        r_att = 0.60 * float(radius_fn(H + z_att))
        base = np.array([math.cos(theta) * r_att, math.sin(theta) * r_att, z_att])
        L = P['frond_len'] * table(f, [(0, 0.50), (0.07, 0.68), (0.18, 0.92), (0.32, 1.0), (1, 0.96)])
        L *= rng.uniform(0.92, 1.06)
        pw = table(f, [(0, 1.9), (0.5, 1.55), (1, 1.3)])
        yaw = rng.normal(0, 0.16)
        roll = rng.normal(0, 0.50) * (0.35 + 0.65 * f)
        if P.get('min_tip_z') is not None:           # keep hanging fronds clear of people walking under the tree
            for _ in range(10):
                tip = pl.stem_frames(base, theta, math.radians(phi0), L, math.radians(max(droop, 4)), pw, yaw,
                                     roll, 30)[1][:, 2].min()
                if H + tip - 0.45 >= P['min_tip_z']:
                    break
                L *= 0.93
        n_side = int(round(P['n_leaf_side'] * L / P['frond_len']))
        pl.pinnate_frond(crown, rng, base, theta, math.radians(phi0), L, math.radians(max(droop, 4)), pw,
                         yaw, roll, f, 1.0, rng.random(), MAT_DRY if dry else MAT_FROND, n_side,
                         P['leaflet_len'] * (L / P['frond_len']) ** 0.5, dry=dry,
                         tag='dryfrond' if dry else 'frond')
    for k in range(P['n_spears']):
        theta = rng.uniform(0, math.tau)
        base = np.array([math.cos(theta) * 0.04, math.sin(theta) * 0.04, -0.05])
        L = P['frond_len'] * rng.uniform(0.50, 0.66)
        pl.pinnate_frond(crown, rng, base, theta, math.radians(rng.uniform(84, 89)), L, math.radians(5), 2.0,
                         0.0, 0.0, 0.0, 1.0, rng.random(), MAT_FROND, int(P['n_leaf_side'] * 0.6),
                         P['leaflet_len'] * 0.8, spear=True, tag='spear')
    for k in range(P['n_fruit']):
        theta = rng.uniform(0, math.tau)
        z_att = -att_h * rng.uniform(0.62, 0.95)
        r_att = 0.75 * float(radius_fn(H + z_att))
        base = np.array([math.cos(theta) * r_att, math.sin(theta) * r_att, z_att])
        pl.fruit_stalk(crown, rng, base, theta, math.radians(rng.uniform(15, 40)), rng.uniform(1.25, 1.7), 1.0,
                       rng.random())
    rot, org = trunk.top_matrix()
    crown.transform(rot, org)
    mb.extend(crown)
    return trunk


# ----------------------------------------------------------------------------
# Mexican fan palm
# ----------------------------------------------------------------------------
def build_fan(P, mb):
    rng = np.random.default_rng(P['seed'])
    H, r0 = P['apex_z'], P['radius']
    live_h = 0.85
    P['crown_base_z'] = H - 0.08 - live_h - 0.05
    trunk = Trunk(P, rng)
    ph = trunk.ph

    def radius_fn(z):
        z = np.asarray(z, np.float64)
        flare = 1 + P['base_flare'] * np.exp(-np.clip(z, 0, None) / 0.60)
        taper = 1 - 0.12 * np.clip(z / H, 0, 1)
        wob = 1 + 0.030 * np.sin(z * 0.8 + ph[0]) + 0.020 * np.sin(z * 2.1 + ph[1])
        head = 1 + 0.45 * sstep(H - 1.5, H - 0.6, z)
        td = np.clip((z - (H - 0.40)) / 0.40, 0, 1)
        dome = np.sqrt(np.clip(1 - td ** 2.2, 0.0016, 1))
        return r0 * flare * taper * wob * head * dome

    def lump_fn(th, z):
        root = np.exp(-np.clip(z, 0, None) / 0.50)
        knobs = 0.6 * np.sin(7 * th + 1.2 * np.sin(3 * th + ph[2])) + 0.4 * np.sin(12 * th + ph[3] - z * 4.0)
        slow = np.sin(2 * th + z * 0.6 + ph[4]) * np.sin(z * 0.45 + ph[5])
        return r0 * (0.17 * root * knobs + 0.035 * slow)

    pl.build_trunk(mb, trunk, radius_fn, 36, 0.06, ptx.FAN, None, 0.0, None, lump_fn)
    # criss-crossing old leaf bases around the head, under the crown and skirt
    pl.build_stubs(mb, trunk, radius_fn, H - 0.55 - P['boots_len'], H - 0.50, 0.0, P['n_boots'], rng, ptx.FAN,
                   style='boots')

    crown = MeshBuilder()
    n = P['n_live']
    for i in range(n):
        f = i / (n - 1)
        theta = i * GOLDEN + P['theta0'] + rng.normal(0, 0.12)
        phi0 = table(f, [(0, 86), (0.22, 66), (0.50, 38), (0.80, 6), (1.0, -28)]) + rng.normal(0, 6)
        z_att = -0.08 - live_h * f ** 0.85
        r_att = 0.80 * float(radius_fn(H + z_att))
        base = np.array([math.cos(theta) * r_att, math.sin(theta) * r_att, z_att])
        pet = P['petiole'] * (0.66 + 0.34 * float(sstep(0.0, 0.35, f))) * rng.uniform(0.90, 1.12)
        R = P['blade_R'] * (0.76 + 0.24 * float(sstep(0.0, 0.25, f))) * rng.uniform(0.93, 1.07)
        pl.fan_leaf(crown, rng, base, theta, math.radians(phi0), pet, math.radians(8 + 34 * f + rng.normal(0, 5)),
                    R, P['n_seg'], math.radians(rng.uniform(238, 282)),
                    math.radians(24 + 44 * f + rng.normal(0, 9)), math.radians(rng.uniform(-28, 18)),
                    math.radians(4 + 36 * f + rng.normal(0, 8)), 0.30 + 0.75 * f, 1.0, rng.random(),
                    MAT_FROND, yaw=rng.normal(0, 0.12), roll=rng.normal(0, 0.25), tag='fan')
    m = P['n_skirt']
    for i in range(m):
        f = i / (m - 1)
        theta = i * GOLDEN + P['theta0'] + 1.0 + rng.normal(0, 0.15)
        z_att = -0.55 - (P['skirt_len'] - 1.2) * f ** 1.2 - rng.uniform(0, 0.15)
        r_att = 0.85 * float(radius_fn(H + z_att))
        base = np.array([math.cos(theta) * r_att, math.sin(theta) * r_att, z_att])
        phi0 = -(table(f, [(0, 40), (0.2, 64), (0.5, 77), (1.0, 84)]) + rng.normal(0, 4))
        pet = P['petiole'] * rng.uniform(0.78, 1.05)
        R = P['blade_R'] * rng.uniform(0.74, 0.92)
        z_world = H + z_att
        pl.fan_leaf(crown, rng, base, theta, math.radians(phi0), pet, math.radians(rng.uniform(4, 16)), R, 24,
                    math.radians(rng.uniform(95, 165)), math.radians(rng.uniform(10, 55)),
                    math.radians(rng.uniform(15, 70)), math.radians(rng.uniform(-6, 14)),
                    rng.uniform(0.2, 0.6), float(trunk.sway(z_world)), rng.random(), MAT_DRY, pleat=52.0,
                    split=0.50, pet_w=0.021, yaw=rng.normal(0, 0.2), roll=rng.normal(0, 0.3), tag='skirt')
    rot, org = trunk.top_matrix()
    crown.transform(rot, org)
    mb.extend(crown)
    return trunk


# ----------------------------------------------------------------------------
def build_one(name, export=True):
    P = dict(PALMS[name])
    t0 = time.time()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1.0
    mats = make_materials(P['species'])
    builder = build_canary if P['species'] == 'canary' else build_fan
    # Measure the overall height, then move the bud so the tree hits its target (two rounds:
    # the crown tilts with the trunk top, so the first correction is not exact).
    for _ in range(2):
        probe = MeshBuilder()
        builder(dict(P), probe)
        P['apex_z'] = round(P['apex_z'] + P['target_height'] - float(probe.arrays()[0][:, 2].max()), 4)
    mb = MeshBuilder()
    trunk = builder(P, mb)
    ob = mb.to_object(name, mats)
    me = ob.data
    co = np.zeros(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    v_all, _, _, c_all, t_all, m_all = mb.arrays()
    leafy = np.unique(t_all[m_all != MAT_TRUNK])
    stats = dict(
        name=name, species=P['species'], triangles=len(me.polygons), vertices=len(me.vertices),
        crown_min_z_m=round(float(v_all[leafy, 2].min()), 3),
        crown_radius_m=round(float(np.linalg.norm(v_all[leafy, :2] - v_all[leafy, :2].mean(0), axis=1).max()), 3),
        custom_normal_error_deg=dict(zip(('mean', 'p99.9', 'max'), [round(x, 3) for x in mb.normal_error_deg])),
        bounds_min=[round(float(x), 3) for x in co.min(0)], bounds_max=[round(float(x), 3) for x in co.max(0)],
        height_m=round(float(co[:, 2].max()), 3), trunk_radius_m=P['radius'],
        trunk_radius_at_ground_m=round(P['radius'] * (1 + P['base_flare']), 3), bud_height_m=P['apex_z'],
        sway_ramp_z_m=[2.0, round(P['crown_base_z'], 3)],
        material_slots=[m.name for m in me.materials], breakdown=mb.stats,
        trunk_texture=(ptx.CANARY if P['species'] == 'canary' else ptx.FAN)['name'],
        trunk_uv_v_per_metre=round(1.0 / (math.tau * P['radius'] *
                                          (ptx.CANARY if P['species'] == 'canary' else ptx.FAN)['aspect']), 5),
        color_attribute=dict(name='Col', domain='CORNER', type='FLOAT_COLOR'),
        fbx_export_settings=pl.EXPORT_SETTINGS)
    BLEND.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0          # no .blend1 backups next to the sources
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND / f'{name}.blend'), compress=True)
    bpy.ops.file.make_paths_relative()               # textures referenced as //../T_Palm*.png
    bpy.ops.wm.save_mainfile(compress=True)
    if export:
        pl.fbx_export(ob, OUT / f'{name}.fbx')
        stats['fbx'] = f'{name}.fbx'
        stats['fbx_bytes'] = (OUT / f'{name}.fbx').stat().st_size
    (WORK / f'{name}.json').write_text(json.dumps(stats, indent=2))
    print('BUILT', name, 'tris', stats['triangles'], 'height', stats['height_m'], 'target', P['target_height'],
          'crown_min_z', stats['crown_min_z_m'], 'crown_r', stats['crown_radius_m'],
          'normal_err', stats['custom_normal_error_deg'],
          'bounds', stats['bounds_min'], stats['bounds_max'], 'parts', mb.stats,
          'sec', round(time.time() - t0, 1), flush=True)
    return stats


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    only = argv[argv.index('--only') + 1].split(',') if '--only' in argv else list(PALMS)
    for nm in only:
        build_one(nm, export='--no-export' not in argv)
    print('PALM_BUILD_COMPLETE', flush=True)
