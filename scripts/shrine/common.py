"""Small helpers shared by the shrine scripts (Blender's bpy)."""

import bpy
from mathutils import Matrix


def material(name, base, metal=0.0, rough=0.5, emit=None, emit_strength=0.0, transmission=0.0, ior=1.45, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*base, 1)
    b.inputs['Metallic'].default_value = metal
    b.inputs['Roughness'].default_value = rough
    if emit:
        b.inputs['Emission Color'].default_value = (*emit, 1)
        b.inputs['Emission Strength'].default_value = emit_strength
    if transmission:
        b.inputs['Transmission Weight'].default_value = transmission
        b.inputs['IOR'].default_value = ior
    if alpha < 1:
        b.inputs['Alpha'].default_value = alpha
    return m


def emission(name, color=(1, 1, 1), strength=1.0):
    """A pure emitter (no surface shading) - for the magic light that the browser recolours."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*color, 1)
    em.inputs['Strength'].default_value = strength
    nt.links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def set_smooth(obj):
    for p in obj.data.polygons:
        p.use_smooth = True


def take(obj):
    """Detaches a freshly added primitive from the active collection so it can be placed anywhere."""
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    return obj


def place(col, obj, matrix=None, parent=None, pivot=(0, 0, 0)):
    """Links `obj` into `col`. `matrix` is in the parent's rest space; a parent
    that turns around `pivot` (a hinge) gets the matching parent inverse."""
    col.objects.link(obj)
    if matrix is not None:
        obj.matrix_basis = matrix
    if parent is not None:
        obj.parent = parent
        obj.matrix_parent_inverse = Matrix.Translation(pivot).inverted()
    return obj


def collection(name):
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col
