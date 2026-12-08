"""What differs between the Blender releases citybuild renders with (4.5 LTS and 5.0).

Blender 5.0 names Nishita's sky (a single-scattering model) 'SINGLE_SCATTERING', beside a new
'MULTIPLE_SCATTERING' model, and the sky's dust_density became aerosol_density. With the renders' settings,
5.0's single-scattering sky matches 4.5's Nishita within a few levels of 255. The multiple-scattering model turns
the sky and the ground's fill light blue, and it loses the warm band of haze at the horizon. Old socket names such
as 'Fac' (now 'Factor') still find their sockets. 5.0's compositor is a node group (scene.compositing_node_group)
without the Composite, MixRGB and Math nodes; no render here uses the compositor.
"""

SKY_TYPES = ('NISHITA', 'SINGLE_SCATTERING')              # Nishita's sky, up to 4.5 and from 5.0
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
