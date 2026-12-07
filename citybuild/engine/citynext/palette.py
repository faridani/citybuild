"""Write <workspace>/city/palette.json: every generator material's linear base colour and roughness (renderers and the
Blender-side library read it). Generation rewrites it too; the kit stage writes it first so Blender steps can run early."""
from common import *
from a2_architecture import register_palette
from mesh import PALETTE

if __name__ == '__main__':
    register_palette()
    write_json(NEXT / 'palette.json', {'schema': 'citybuild-city-palette/2', 'materials': {k: {'base_color_linear': c, 'roughness': r} for k, (c, r) in PALETTE.items()}}, True)
    print('PALETTE', len(PALETTE), flush=True)
