"""What differs between the Blender releases citybuild renders with (4.5 LTS and 5.0).

Blender 5.0 renamed the physically based sky: 'NISHITA' became 'MULTIPLE_SCATTERING', beside a new
'SINGLE_SCATTERING', and the sky's dust_density became aerosol_density. Old socket names such as 'Fac' (now
'Factor') still find their sockets. 5.0's compositor is a node group (scene.compositing_node_group) without the
Composite, MixRGB and Math nodes; no render here uses the compositor.
"""

SKY_TYPES = ('NISHITA', 'MULTIPLE_SCATTERING')            # the physically based sky, up to 4.5 and from 5.0
ALIASES = {'dust_density': ('dust_density', 'aerosol_density')}


def physical_sky(node, **props):
    """Make a ShaderNodeTexSky this Blender's physically based sky and set the properties given, each under the name
    this Blender uses (dust_density is aerosol_density from 5.0). A property this Blender lacks is left out. Returns
    the sky type used, or None when this Blender has neither (the node keeps its own)."""
    items = [i.identifier for i in node.bl_rna.properties['sky_type'].enum_items]
    kind = next((k for k in SKY_TYPES if k in items), None)
    if kind:
        node.sky_type = kind
    for key, value in props.items():
        name = next((n for n in ALIASES.get(key, (key,)) if hasattr(node, n)), None)
        if name:
            setattr(node, name, value)
    return kind
