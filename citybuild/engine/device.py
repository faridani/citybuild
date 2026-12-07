"""Cycles device and thread selection for every citybuild Blender script (runs inside Blender's Python).

The citybuild CLI passes its options through the environment:
  CITYBUILD_DEVICE    auto | CPU | OPTIX | CUDA | HIP | METAL | ONEAPI   (auto: the first GPU backend that has a device)
  CITYBUILD_THREADS   CPU render threads for this Blender process; 0 or unset = all cores
"""
import os

GPU_ORDER = ['OPTIX', 'CUDA', 'METAL', 'HIP', 'ONEAPI']


def configure(scene):
    """Set the scene to render with Cycles on the requested device; returns the backend used ('CPU' or a GPU type)."""
    import bpy
    want = (os.environ.get('CITYBUILD_DEVICE') or 'auto').upper()
    threads = int(os.environ.get('CITYBUILD_THREADS') or 0)
    scene.render.engine = 'CYCLES'
    if threads > 0:
        scene.render.threads_mode = 'FIXED'
        scene.render.threads = threads
    else:
        scene.render.threads_mode = 'AUTO'
    if want == 'CPU':
        scene.cycles.device = 'CPU'
        return 'CPU'
    prefs = bpy.context.preferences.addons['cycles'].preferences
    for kind in (GPU_ORDER if want == 'AUTO' else [want]):
        try:
            prefs.compute_device_type = kind
        except (TypeError, ValueError):
            continue
        prefs.get_devices()
        found = [d for d in prefs.devices if d.type == kind]
        if found:
            for d in prefs.devices:
                d.use = d.type == kind
            scene.cycles.device = 'GPU'
            return kind
    scene.cycles.device = 'CPU'
    return 'CPU'
