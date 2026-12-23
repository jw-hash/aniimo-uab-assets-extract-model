"""Aniimo character materials and deformable shell fur for Blender 4.5.

Pass the unmodified RGBA texture exports (including Unity's packed normal).
All controls and shaders live inside the blend; no Python callbacks at playback.
"""

import bpy


_DEPTH = 'aniimo_shell_depth'
_GROUP = 'Aniimo • Shell Fur'
_WHITE = (1., 1., 1., 1.)


class _Graph:
    """Connect named sockets or literal inputs without relying on active nodes."""

    def __init__(self, tree):
        self.tree = tree

    def put(self, node, key, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, node.inputs[key])
        else:
            node.inputs[key].default_value = value

    def node(self, kind, x, y, label='', args=(), **settings):
        n = self.tree.nodes.new(kind)
        n.location = (x, y)
        n.label = label
        for key, value in settings.items():
            setattr(n, key, value)
        for key, value in (args.items() if isinstance(args, dict) else enumerate(args)):
            self.put(n, key, value)
        return n

    def math(self, op, x, y, a, b, label='', clamp=False):
        return self.node('ShaderNodeMath', x, y, label, (a, b),
                         operation=op, use_clamp=clamp).outputs[0]

    def vec(self, op, x, y, a, b=None, label=''):
        args = {0: a}
        if b is not None:
            args['Scale' if op == 'SCALE' else 1] = b
        return self.node('ShaderNodeVectorMath', x, y, label, args, operation=op).outputs[0]

    def split(self, x, y, v, label=''):
        return self.node('ShaderNodeSeparateXYZ', x, y, label, (v,)).outputs

    def mix(self, x, y, fac, a, b, label, mode='MIX'):
        return self.node('ShaderNodeMixRGB', x, y, label, (fac, a, b),
                         blend_type=mode).outputs[0]


def _groom_frame(g, uv, normal):
    """Construct handed UV axes on *posed* triangles, then average at vertices.

    Tangents stored as static custom attributes would not follow the armature.
    det = du1*dv2 - du2*dv1.  Only the sign is needed after normalization.
    """
    idx = g.node('GeometryNodeInputIndex', -3100, 70).outputs[0]
    pos = g.node('GeometryNodeInputPosition', -3100, -120).outputs[0]
    edge, delta = [], []
    for offset, y in ((1, 440), (-1, -80)):
        corner = g.node('GeometryNodeOffsetCornerInFace', -2900, y,
                        args=(idx, offset)).outputs[0]
        for j, src in enumerate((pos, uv)):
            row = y - 245 * j
            other = g.node('GeometryNodeFieldAtIndex', -2690, row, args={'Index': corner,
                           'Value': src}, data_type='FLOAT_VECTOR', domain='CORNER').outputs[0]
            d = g.vec('SUBTRACT', -2480, row, other, src)
            if j:
                delta.append(g.split(-2270, row, d))
            else:
                edge.append(d)
    a = g.vec('SCALE', -2060, 440, edge[0], delta[1]['Y'])
    b = g.vec('SCALE', -2060, 210, edge[1], delta[0]['Y'])
    t = g.vec('SUBTRACT', -1850, 440, a, b, 'T × determinant')
    a = g.math('MULTIPLY', -2060, -40, delta[0]['X'], delta[1]['Y'])
    b = g.math('MULTIPLY', -2060, -280, delta[1]['X'], delta[0]['Y'])
    det = g.math('SUBTRACT', -1850, -40, a, b)
    sign = g.math('SIGN', -1640, -40, det, 0., 'Mirrored UVs')
    tangent = g.vec('NORMALIZE', -1640, 440, t)
    bitangent = g.vec('CROSS_PRODUCT', -1420, 200, normal, tangent, 'Bitangent')
    tangent = g.vec('SCALE', -1420, 440, tangent, sign, 'Tangent')
    return [g.node('GeometryNodeFieldOnDomain', -1200, y, args=(v,), domain='CORNER',
                   data_type='FLOAT_VECTOR').outputs[0]
            for y, v in ((440, tangent), (200, bitangent))]


def _geometry():
    existing = bpy.data.node_groups.get(_GROUP)
    if existing and existing.get('aniimo_shell_version') == 1:
        return existing
    tree = bpy.data.node_groups.new(_GROUP, 'GeometryNodeTree')
    tree.is_modifier = True
    tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')

    def control(name, kind, default=None, lo=None, hi=None, help_text=''):
        s = tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocket' + kind)
        if default is not None:
            s.default_value = default
        if lo is not None:
            s.min_value, s.max_value = lo, hi
        if hasattr(s, 'force_non_field'):
            s.force_non_field = True
        s.description = help_text

    control('Geometry', 'Geometry')
    control('Viewport Layers', 'Int', 10, 1, 48)
    control('Render Layers', 'Int', 18, 1, 64)
    control('Length', 'Float', .08, 0., 2., 'Maximum local length in metres, multiplied by flow alpha')
    control('Comb', 'Float', .75, 0., 1., 'Blend between surface normal and painted direction')
    control('Gravity', 'Float', 0., -1., 1., 'Quadratic bend toward local -Z')
    control('Flow Map', 'Image', help_text='RGB: tangent-space direction, A: strand length')
    control('Flow UV', 'String', 'UVMap')
    control('Painted Groom', 'Bool', True)
    g = _Graph(tree)
    inputs = g.node('NodeGroupInput', -3360, 710).outputs
    uv = g.node('GeometryNodeInputNamedAttribute', -3100, 640, 'Flow UV',
                (inputs['Flow UV'],), data_type='FLOAT_VECTOR').outputs[0]
    n = g.node('GeometryNodeInputNormal', -1670, 660).outputs[0]
    t, b = _groom_frame(g, uv, n)
    flow = g.node('GeometryNodeImageTexture', -1640, -460, 'Groom • direction + length',
                  (inputs['Flow Map'], uv)).outputs
    v = g.vec('SUBTRACT', -1420, -470, flow['Color'], (.5, .5, .5))
    rgb = g.split(-1200, -470, g.vec('SCALE', -1420, -710, v, 2.))
    tx = g.vec('SCALE', -980, 440, t, rgb['X'])
    by = g.vec('SCALE', -980, 200, b, rgb['Y'])
    xy = g.vec('ADD', -760, 440, tx, by)
    nz = g.vec('SCALE', -760, 200, n, g.math('MAXIMUM', -980, -40, rgb['Z'], .08))
    groom = g.vec('ADD', -540, 440, xy, nz, 'Posed groom')
    ctrl = g.node('NodeGroupInput', -940, -380).outputs
    comb = g.node('GeometryNodeSwitch', -510, -60, 'Normal fallback',
                  (ctrl['Painted Groom'], 0., ctrl['Comb']), input_type='FLOAT').outputs[0]
    direction = g.vec('SUBTRACT', -320, 440, groom, n)
    direction = g.vec('SCALE', -120, 440, direction, comb)
    direction = g.vec('NORMALIZE', 290, 440, g.vec('ADD', 80, 440, direction, n))
    weight = g.node('GeometryNodeSwitch', -510, -330, 'Length mask',
                    (ctrl['Painted Groom'], .18, flow['Alpha']), input_type='FLOAT').outputs[0]
    length = g.math('MULTIPLY', -300, -330, weight, ctrl['Length'])
    # Sample the expensive groom only once on the source mesh, not per layer.
    cap = g.node('GeometryNodeCaptureAttribute', 540, 550, 'Bind groom before instancing', domain='POINT')
    cap.capture_items.new('VECTOR', 'Axis')
    cap.capture_items.new('FLOAT', 'Length')
    g.put(cap, 'Geometry', ctrl['Geometry'])
    g.put(cap, 'Axis', direction)
    g.put(cap, 'Length', length)

    view = g.node('GeometryNodeIsViewport', -190, 1080).outputs[0]
    settings = g.node('NodeGroupInput', -190, 940).outputs
    count = g.node('GeometryNodeSwitch', 20, 1080, 'Layer budget',
                   (view, settings['Render Layers'], settings['Viewport Layers']), input_type='INT').outputs[0]
    line = g.node('GeometryNodeMeshLine', 240, 1410, 'Coincident origins',
                  {'Count': count, 'Offset': (0., 0., 0.)}).outputs[0]
    idx = g.node('GeometryNodeInputIndex', 30, 690).outputs[0]
    depth = g.math('DIVIDE', 460, 920, g.math('ADD', 240, 810, idx, 1.), count, 'Root → tip')
    layers = g.node('GeometryNodeStoreNamedAttribute', 690, 1350, 'Shader depth',
                    {'Geometry': line, 'Name': _DEPTH, 'Value': depth},
                    data_type='FLOAT', domain='POINT').outputs[0]
    inst = g.node('GeometryNodeInstanceOnPoints', 930, 1350, 'Intact UV shells',
                  {'Points': layers, 'Instance': cap.outputs['Geometry']}).outputs[0]
    real = g.node('GeometryNodeRealizeInstances', 1150, 1350, args=(inst,)).outputs[0]
    h = g.node('GeometryNodeInputNamedAttribute', 860, 360, 'Fraction', (_DEPTH,),
               data_type='FLOAT').outputs[0]
    distance = g.math('MULTIPLY', 1110, 560, h, cap.outputs['Length'])
    sag = g.math('MULTIPLY', 1110, 300, h, settings['Gravity'])
    bend = g.vec('SCALE', 1330, 300, (0., 0., -1.), sag)
    axis = g.vec('ADD', 1540, 590, cap.outputs['Axis'], bend)
    offset = g.vec('SCALE', 1750, 590, axis, distance, 'Grow & bend')
    shells = g.node('GeometryNodeSetPosition', 1980, 1350, 'Shells',
                    {'Geometry': real, 'Offset': offset}).outputs[0]
    join = g.node('GeometryNodeJoinGeometry', 2200, 1350, 'Keep opaque skin', (shells,))
    g.put(join, 'Geometry', settings['Geometry'])
    g.node('NodeGroupOutput', 2420, 1350, args=(join.outputs[0],))
    tree['aniimo_shell_version'] = 1
    return tree


def _coat(obj, g, tex, uv, floats, colors, base, rgb):
    uv_layers = obj.data.uv_layers
    uv_name = uv_layers.active.name if uv_layers.active else 'UVMap'
    if len(uv_layers) > 1 and floats.get('_FlowDirectionUV2', 0):
        uv_name = uv_layers[1].name
    flow = tex('_FlowDirectionMap', -1840, -1300, True,
               g.node('ShaderNodeUVMap', -2060, -1300, 'Groom UV', uv_map=uv_name).outputs[0])
    mod = obj.modifiers.new('Shell Fur • Aniimo', 'NODES')
    mod.node_group = tree = _geometry()
    # In the PC material, spacing is large on maps with low painted alpha.
    # Treat spacing as millimetres, not as a layer count or a per-layer delta.
    values = {'Flow UV': uv_name, 'Painted Groom': bool(flow),
              'Length': max(.001, floats.get('_FurSpacing', 80.) * .001),
              'Comb': max(0., min(1., floats.get('_FlowDirectionIntensity', .75))),
              'Gravity': floats.get('_FurGravityIntensity', 0.)}
    if flow:
        values['Flow Map'] = flow.image
    for s in tree.interface.items_tree:
        if s.in_out == 'INPUT' and s.name in values:
            mod[s.identifier] = values[s.name]

    depth = g.node('ShaderNodeAttribute', -1390, -1740, 'Shell • 0 = skin',
                   attribute_name=_DEPTH).outputs['Fac']
    skin = g.math('LESS_THAN', -1170, -1950, depth, .001, 'Opaque foundation')
    mask = g.math('MULTIPLY', -1540, -1320, flow.outputs['Alpha'], 95., 'Growth mask', True) if flow else 1.
    if base:
        mask = g.math('MULTIPLY', -1310, -1320, mask, base.outputs['Alpha'], 'Painted coverage')
    if len(uv_layers) > 1 and floats.get('_FlowTexUV2', 0):
        uv = g.node('ShaderNodeUVMap', -2060, -960, 'Fibre UV', uv_map=uv_layers[1].name).outputs[0]
    tiling = max(.2, floats.get('_FlowTilling', 7.))
    coord = g.vec('SCALE', -1840, -970, uv, tiling, 'Flow tiling')
    grain = tex('_FlowTex', -1580, -800, True, coord)
    # A small procedural component keeps strand heights distinct when the
    # fine Unity texture collapses to a single mip level at viewing distance.
    detail = g.node('ShaderNodeTexNoise', -1290, -780, 'Fibre breakup',
                    {'Vector': coord, 'Scale': 92., 'Detail': 1.}, noise_dimensions='2D').outputs['Fac']
    height = g.math('MULTIPLY', -1050, -800, detail, 1.65, 'Tuft contrast')
    height = g.math('SUBTRACT', -830, -800, height, .325)
    if grain:
        height = g.mix(-610, -790, .42, grain.outputs['Color'], height, 'Strand heights')
    curve = max(.35, floats.get('_FurTicknessCurve', 1.))
    taper = g.math('POWER', -1050, -1550, depth, .6 + .4 * curve, 'Taper curve')
    taper = g.math('MULTIPLY', -830, -1550, taper, .83)
    edge = g.math('SUBTRACT', -360, -940, height, taper, 'Strands above layer')
    edge = g.math('MULTIPLY', -140, -940, edge, 5., 'Tip softness', True)
    cover = g.math('MULTIPLY', 70, -940, edge, mask)
    thickness = max(.1, floats.get('_FurTickness', .8))
    cover = g.math('MULTIPLY', 280, -940, cover, .32 + .40 * thickness, 'Density', True)
    alpha = g.math('MAXIMUM', 490, -940, skin, cover, 'Skin + fibres')

    # Attenuation at roots only, so bare areas retain their original colour.
    root = g.math('SUBTRACT', -830, -1250, 1., depth)
    root = g.math('MULTIPLY', -610, -1250, mask, root)
    attenuation = max(.0, min(.7, floats.get('_FurAttenuation', .3)))
    tint = tuple(v * (1. - attenuation) for v in colors('_DarkColor')[:3]) + (1.,)
    rgb = g.mix(210, 510, root, rgb, tint, 'Root shadow', 'MULTIPLY')
    return rgb, alpha


def apply(obj, mat, textures, enable_fur):
    """Assign one character part and return its Blender material."""
    mat = mat or {}
    saved = mat.get('m_SavedProperties', {})
    floats = dict(saved.get('m_Floats', ()))
    palette = dict(saved.get('m_Colors', ()))

    def colors(name, default=_WHITE):
        c = palette.get(name, {})
        return tuple(c.get(k, d) for k, d in zip('rgba', default))

    name = mat.get('m_Name') or obj.name
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.surface_render_method = 'DITHERED'
    tree = material.node_tree
    tree.nodes.clear()
    g = _Graph(tree)
    uv = g.node('ShaderNodeTexCoord', -2110, 650).outputs['UV']

    def tex(key, x, y, data=False, vector=uv):
        path = textures.get(key)
        if not path:
            return None
        try:
            img = bpy.data.images.load(str(path), check_existing=True)
        except RuntimeError as e:
            print(f'{name}: {key} unavailable: {e}')
            return None
        # Do not premultiply the RGB by a packed mask (often zero on skin).
        img.alpha_mode = 'CHANNEL_PACKED'
        space = 'Non-Color' if data else 'sRGB'
        if img.colorspace_settings.name != space:
            img.colorspace_settings.name = space
        return g.node('ShaderNodeTexImage', x, y, key, (vector,), image=img, width=230)

    base_key = next((k for k in ('_BaseMap', '_MainTex', '_MainTexture', '_BaseColorMap')
                     if textures.get(k)), '_BaseMap')
    base = tex(base_key, -1780, 810)
    tint = colors('_BaseColor', colors('_Color'))
    material.diffuse_color = tint
    rgb = base.outputs['Color'] if base else tint
    if base and tint[:3] != _WHITE[:3]:
        rgb = g.mix(-1370, 800, 1., rgb, tint, 'Base tint', 'MULTIPLY')
    eye = '_eye' in name.lower()
    bsdf = g.node('ShaderNodeBsdfPrincipled', 890, 560, 'Velvet coat' if enable_fur else 'Surface')
    g.node('ShaderNodeOutputMaterial', 1210, 560, args=(bsdf.outputs[0],))
    g.put(bsdf, 'Specular IOR Level', floats.get('_Reflectance', .5))
    metallic = floats.get('_Metallic', 0.)
    rough = max(.13 if eye else .16, floats.get('_Roughness', .24 if eye else .73))
    mask = tex('_MaskMap', -1780, 450, True)
    if mask:
        mohr = g.split(-1470, 400, mask.outputs['Color'], 'M • AO • Height')
        metallic = g.math('MULTIPLY', -1180, 330, mohr['X'], metallic, 'Metallic')
        rough = g.math('MULTIPLY', -1180, 90, mask.outputs['Alpha'], rough, 'Roughness')
        rough = g.math('MAXIMUM', -960, 90, rough, .13 if eye else .16)
        rgb = g.mix(-940, 650, .65 * floats.get('_Occlusion', 1.), rgb, mohr['Y'],
                    'Ambient occlusion', 'MULTIPLY')
    g.put(bsdf, 'Metallic', metallic)
    g.put(bsdf, 'Roughness', rough)
    normal = tex('_NormalMap', -1780, 60, True)
    if normal:
        # Unity UnpackNormalmapRGorAG: BC7 stores (1,Y,Y,X), BC5 stores (X,Y,*,1).
        xy = g.split(-1460, -80, normal.outputs['Color'], 'Packed normal')
        x = g.math('MULTIPLY', -1190, -190, xy['X'], normal.outputs['Alpha'], 'R × A')
        packed = g.node('ShaderNodeCombineXYZ', -960, -190, args=(x, xy['Y'], .5)).outputs[0]
        signed = g.vec('SUBTRACT', -750, -190, packed, (.5, .5, .5))
        r2 = g.node('ShaderNodeVectorMath', -530, -190, 'XY²',
                    (signed, signed), operation='DOT_PRODUCT').outputs['Value']
        z = g.math('SUBTRACT', -320, -190, .25, r2, clamp=True)
        z = g.math('SQRT', -110, -190, z, 0., 'Recover +Z')
        decoded = g.vec('ADD', 300, -170, packed,
                        g.node('ShaderNodeCombineXYZ', 100, -190, args={'Z': z}).outputs[0])
        normal_map = g.node('ShaderNodeNormalMap', 510, -170, 'Unity tangent normal',
                            (floats.get('_NormalScale', 1.), decoded))
        g.put(bsdf, 'Normal', normal_map.outputs[0])
    emission = colors('_EmissiveColor', (0., 0., 0., 1.))
    if max(emission[:3]) > 0:
        light = tex('_EmissiveMap', -1770, 1210)
        if light:
            color = g.mix(-1260, 1210, 1., light.outputs['Color'], emission,
                          'Emissive tint', 'MULTIPLY')
            g.put(bsdf, 'Emission Color', color)
            g.put(bsdf, 'Emission Strength', 1.)
    if enable_fur:
        rgb, alpha = _coat(obj, g, tex, uv, floats, colors, base, rgb)
        g.put(bsdf, 'Alpha', alpha)
        g.put(bsdf, 'Sheen Weight', min(.5, .16 + .15 * floats.get('_FurRimIntensity', 1.)))
        g.put(bsdf, 'Sheen Roughness', .58)
    elif base and '_FurSpacing' not in floats:
        if floats.get('_AlphaCutoffEnable', 0.):
            # Alpha 1.0 is a frequent Unity eye threshold; equality must pass.
            threshold = min(.98, floats.get('_AlphaCutoff', .5))
            alpha = g.math('GREATER_THAN', -450, 940, base.outputs['Alpha'], threshold, 'Cutout')
            g.put(bsdf, 'Alpha', alpha)
        elif floats.get('_Surface', 0.):
            g.put(bsdf, 'Alpha', g.math('MULTIPLY', -450, 940, base.outputs['Alpha'], tint[3]))
    g.put(bsdf, 'Base Color', rgb)
    if base:
        tree.nodes.active = base
    obj.data.materials.append(material)
    return material
