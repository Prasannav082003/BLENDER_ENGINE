# wall_builder.py
#
# This module contains the complete, advanced logic for generating architectural geometry.
#
# VERSION 4: Fixed visibility handling - only creates walls and holes where visible=true

import bpy
import bmesh
import math
from mathutils import Vector

# --- GEOMETRY HELPER FUNCTIONS ---

def get_corner_extension(v_curr, v_prev, v_next, thickness):
    """Calculates the extension length needed for a mitered corner joint."""
    try:
        v1 = Vector((v_prev['x'] - v_curr['x'], v_prev['y'] - v_curr['y']))
        v2 = Vector((v_next['x'] - v_curr['x'], v_next['y'] - v_curr['y']))

        if v1.length == 0 or v2.length == 0:
            return 0.0

        v1.normalize()
        v2.normalize()

        dot = max(-1.0, min(1.0, v1.dot(v2)))
        angle = math.acos(dot)

        if abs(angle - math.pi / 2) < 0.001:
            return thickness / 2.0 + (thickness * 0.0001)

        corner_angle = angle / 2.0
        if math.tan(corner_angle) < 0.0001:
            return thickness / 2.0

        extension = (thickness / 2.0) / math.tan(corner_angle)
        min_extension = thickness / 10.0
        final_extension = max(min_extension, abs(extension))
        return final_extension + (thickness * 0.0001)
    except Exception:
        return 0.0

def is_point_in_polygon(point, polygon_verts):
    """Determines if a point is inside a polygon using the ray-casting algorithm."""
    x, y = point.x, point.y
    inside = False
    p1 = polygon_verts[-1]
    for i in range(len(polygon_verts)):
        p2 = polygon_verts[i]
        if y > min(p1.y, p2.y):
            if y <= max(p1.y, p2.y):
                if x <= max(p1.x, p2.x):
                    if p1.y != p2.y:
                        xinters = (y - p1.y) * (p2.x - p1.x) / (p2.y - p1.y) + p1.x
                    if p1.x == p2.x or x <= xinters:
                        inside = not inside
        p1 = p2
    return inside

def get_wall_facing_direction(line, vertices_map, areas):
    """Determines if the 'inner' side of a wall is to its geometric left or right."""
    v_ids = line.get('vertices', [])
    if len(v_ids) < 2: return "inner-right"
    vA_data, vB_data = vertices_map.get(v_ids[0]), vertices_map.get(v_ids[1])
    if not vA_data or not vB_data: return "inner-right"

    vA = Vector((vA_data['x'], vA_data['y']))
    vB = Vector((vB_data['x'], vB_data['y']))

    wall_area = next((a for a in areas.values() if v_ids[0] in a.get('vertices', []) and v_ids[1] in a.get('vertices', [])), None)
    if not wall_area: return "inner-right"

    polygon = [Vector((vertices_map[vId]['x'], vertices_map[vId]['y'])) for vId in wall_area['vertices'] if vId in vertices_map]
    if len(polygon) < 3: return "inner-right"

    try:
        wall_dir = (vB - vA).normalized()
    except Exception:
        return "inner-right"

    left_normal = Vector((-wall_dir.y, wall_dir.x))
    sample_point = ((vA + vB) / 2.0) + left_normal * 5.0

    return "inner-left" if is_point_in_polygon(sample_point, polygon) else "inner-right"

# --- CORE WALL AND HOLE CREATION FUNCTIONS ---

def _create_single_wall_obj(v1, v2, height, thickness, mat_inner, mat_outer, wall_facing, ext1, ext2, scale):
    """Creates a single, correctly scaled and oriented wall object before holes are cut."""
    dx, dy = v2['x'] - v1['x'], v2['y'] - v1['y']
    base_length_scaled = math.hypot(dx, dy) * scale
    total_length = base_length_scaled + ext1 + ext2
    angle = math.atan2(dy, dx)

    shift_dist = (ext1 - ext2) / 2.0
    shift_vec = Vector((dx, dy, 0)).normalized() * shift_dist if Vector((dx, dy, 0)).length > 0 else Vector()

    cx = ((v1['x'] + v2['x']) / 2.0) * scale + shift_vec.x
    cy = ((v1['y'] + v2['y']) / 2.0) * scale + shift_vec.y

    bpy.ops.mesh.primitive_cube_add(size=1, location=(cx, cy, height / 2.0), scale=(total_length, thickness, height), rotation=(0, 0, angle))
    wall_obj = bpy.context.active_object
    if mat_inner: wall_obj.data.materials.append(mat_inner)
    if mat_outer: wall_obj.data.materials.append(mat_outer)

    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(wall_obj.data)
    bm.faces.ensure_lookup_table()
    side_faces = sorted([f for f in bm.faces if abs(f.normal.y) > 0.9], key=lambda f: f.normal.y)
    if len(side_faces) >= 2:
        face_plus_y, face_minus_y = side_faces[-1], side_faces[0]
        if wall_facing == "inner-left":
            face_plus_y.material_index, face_minus_y.material_index = 0, 1
        else:
            face_minus_y.material_index, face_plus_y.material_index = 0, 1
    bmesh.update_edit_mesh(wall_obj.data); bm.free()
    bpy.ops.object.mode_set(mode='OBJECT')
    
    Z_FIGHT_OFFSET, Z_AXIS_OFFSET = 0.0008, 0.0008
    local_normal = Vector((0, 1, 0)) if wall_facing == "inner-left" else Vector((0, -1, 0))
    world_normal = wall_obj.rotation_euler.to_matrix() @ local_normal
    wall_obj.location += world_normal * Z_FIGHT_OFFSET
    wall_obj.location.z += Z_AXIS_OFFSET
    
    return wall_obj

def build_architecture(lines, vertices, holes, areas, materials_map, scale):
    """Main entry point to build all walls and cut all holes."""
    print("--- Building Architecture with Advanced Geometry ---")
    
    # Filter out invisible vertices, lines, and holes - FIXED VISIBILITY CHECK
    vertices_map = {v_id: v_data for v_id, v_data in vertices.items() if v_data.get('visible', True)}
    lines_map = {line_id: line for line_id, line in lines.items() if line.get('visible', True)}
    holes_map = {hole_id: hole for hole_id, hole in holes.items() if hole.get('visible', True)}
    
    print(f"  Visible vertices: {len(vertices_map)}/{len(vertices)}")
    print(f"  Visible lines: {len(lines_map)}/{len(lines)}")
    print(f"  Visible holes: {len(holes_map)}/{len(holes)}")
    
    # Build vertex connectivity only for visible vertices and lines
    vertex_connectivity = {v_id: [] for v_id in vertices_map}
    
    for line_id, line in lines_map.items():
        v1_id, v2_id = line.get('vertices', [None, None])
        if v1_id in vertices_map and v2_id in vertices_map:
            vertex_connectivity[v1_id].append(line_id)
            vertex_connectivity[v2_id].append(line_id)
        else:
            print(f"  ⚠ WARNING: Skipping line '{line_id}' because it references a missing or invisible vertex ID.")

    # 1. Create all physical wall objects first (only visible ones)
    wall_objects = {}
    invisible_wall_count = 0
    
    for line_id, line in lines_map.items():
        try:
            # FIXED: Properly check visibility - only create walls where visible is True
            if not line.get('visible', True):
                invisible_wall_count += 1
                print(f"  ↧ Skipping invisible wall: {line_id}")
                continue
                
            v1_id, v2_id = line.get('vertices', [None, None])
            if v1_id not in vertices_map or v2_id not in vertices_map:
                print(f"  ⚠ Skipping line '{line_id}' - vertices not visible")
                continue
            v1, v2 = vertices_map[v1_id], vertices_map[v2_id]

            v1_adj_lines = [l for l in vertex_connectivity.get(v1_id, []) if l != line_id]
            prev_vertex = vertices_map.get(next((vid for vid in lines_map[v1_adj_lines[0]]['vertices'] if vid != v1_id), None)) if v1_adj_lines else None
            
            v2_adj_lines = [l for l in vertex_connectivity.get(v2_id, []) if l != line_id]
            next_vertex = vertices_map.get(next((vid for vid in lines_map[v2_adj_lines[0]]['vertices'] if vid != v2_id), None)) if v2_adj_lines else None

            height = line['properties']['height']['length'] * scale
            thickness = line['properties']['thickness']['length'] * scale
            ext1 = get_corner_extension(v1, prev_vertex, v2, thickness) if prev_vertex else 0
            ext2 = get_corner_extension(v2, v1, next_vertex, thickness) if next_vertex else 0
            
            mat_inner = materials_map.get(f"mat_{line_id}_inner")
            mat_outer = materials_map.get(f"mat_{line_id}_outer")
            wall_facing = get_wall_facing_direction(line, vertices_map, areas)

            wall_obj = _create_single_wall_obj(v1, v2, height, thickness, mat_inner, mat_outer, wall_facing, ext1, ext2, scale)
            wall_obj.name = f"Wall_{line_id}"
            wall_objects[line_id] = wall_obj
            print(f"  ✓ Created visible wall: {line_id}")
        except Exception as e:
            print(f"  ⚠ Error creating wall mesh for '{line_id}': {e}")
    
    print(f"  ↧ Skipped {invisible_wall_count} invisible walls")
            
    # 2. After all walls exist, cut only visible holes
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    scene = bpy.context.scene
    
    invisible_hole_count = 0
    
    for hole_id, hole in holes_map.items():
        try:
            # FIXED: Properly check hole visibility - only cut holes where visible is True
            if not hole.get('visible', True):
                invisible_hole_count += 1
                print(f"  ↧ Skipping invisible hole: {hole_id}")
                continue
                
            line_id = hole.get('line')
            if line_id not in wall_objects:
                print(f"  ⚠ Skipping hole '{hole_id}' - parent wall '{line_id}' not found or not visible")
                continue
            
            primary_wall = wall_objects[line_id]
            line = lines_map[line_id]
            props = hole.get('properties', {})
            v1, v2 = vertices_map[line['vertices'][0]], vertices_map[line['vertices'][1]]
            
            width = props.get('width', {}).get('length', 0) * scale
            height = props.get('height', {}).get('length', 0) * scale
            altitude = props.get('altitude', {}).get('length', 0) * scale
            offset = hole.get('offset', 0.5)

            if width <= 0 or height <= 0:
                print(f"  ⚠ Skipping hole '{hole_id}' due to zero width or height.")
                continue

            line_vec = Vector((v2['x'] - v1['x'], v2['y'] - v1['y']))
            mid_point_2d = Vector((v1['x'], v1['y'])) + (line_vec * offset)
            wall_angle = math.atan2(line_vec.y, line_vec.x)
            hole_center_3d = Vector((mid_point_2d.x * scale, mid_point_2d.y * scale, altitude + height / 2))
            
            walls_to_cut = {primary_wall}
            wall_facing = get_wall_facing_direction(line, vertices_map, areas)
            local_normal = Vector((0, 1, 0)) if wall_facing == "inner-left" else Vector((0, -1, 0))
            world_normal = primary_wall.matrix_world.to_3x3() @ local_normal.normalized()
            
            for direction in [world_normal, -world_normal]:
                hit, loc, _, _, hit_obj, _ = scene.ray_cast(depsgraph, hole_center_3d, direction, distance=5.0)
                if hit and hit_obj and hit_obj.name.startswith("Wall_"):
                    walls_to_cut.add(hit_obj)

            # Create cutter object
            bpy.ops.mesh.primitive_cube_add(size=1.0)
            cutter_obj = bpy.context.active_object
            cutter_obj.name = f"Cutter_{hole_id}"

            cutter_obj.location = hole_center_3d
            cutter_obj.scale = (width, 5.0, height) # Make it very thick to ensure it cuts
            cutter_obj.rotation_euler = (0, 0, wall_angle)

            for wall in walls_to_cut:
                bool_mod = wall.modifiers.new(name=f"Bool_{hole_id}", type='BOOLEAN')
                bool_mod.operation = 'DIFFERENCE'
                bool_mod.object = cutter_obj
                bpy.context.view_layer.objects.active = wall
                bpy.ops.object.modifier_apply(modifier=bool_mod.name)
            
            # Clean up cutter object
            cutter_mesh = cutter_obj.data
            bpy.data.objects.remove(cutter_obj, do_unlink=True)
            bpy.data.meshes.remove(cutter_mesh)
            
            print(f"  ✓ Cut visible hole: {hole_id}")

        except Exception as e:
            print(f"  ⚠ Error cutting hole '{hole_id}': {e}")
    
    print(f"  ↧ Skipped {invisible_hole_count} invisible holes")
            
    print(f"--- Finished building {len(wall_objects)} visible walls and cutting {len(holes_map)} visible holes. ---")
    return wall_objects

# --- ADDITIONAL UTILITY FUNCTIONS ---

def calculate_wall_dimensions(line, vertices_map, scale):
    """Calculate the length and orientation of a wall."""
    v1_id, v2_id = line.get('vertices', [None, None])
    if v1_id not in vertices_map or v2_id not in vertices_map:
        return 0.0, 0.0
    
    v1, v2 = vertices_map[v1_id], vertices_map[v2_id]
    dx = v2['x'] - v1['x']
    dy = v2['y'] - v1['y']
    
    length = math.hypot(dx, dy) * scale
    angle = math.atan2(dy, dx)
    
    return length, angle

def get_wall_center_point(line, vertices_map, scale):
    """Get the center point of a wall in 3D space."""
    v1_id, v2_id = line.get('vertices', [None, None])
    if v1_id not in vertices_map or v2_id not in vertices_map:
        return Vector((0, 0, 0))
    
    v1, v2 = vertices_map[v1_id], vertices_map[v2_id]
    height = line['properties']['height']['length'] * scale
    
    center_x = (v1['x'] + v2['x']) / 2.0 * scale
    center_y = (v1['y'] + v2['y']) / 2.0 * scale
    center_z = height / 2.0
    
    return Vector((center_x, center_y, center_z))

def validate_wall_data(line, vertices_map):
    """Validate that a wall has all required data."""
    if not line:
        return False, "Line data is None"
    
    v_ids = line.get('vertices', [])
    if len(v_ids) < 2:
        return False, "Insufficient vertices"
    
    if v_ids[0] not in vertices_map or v_ids[1] not in vertices_map:
        return False, "Vertex IDs not found in vertices map"
    
    props = line.get('properties', {})
    if 'height' not in props or 'thickness' not in props:
        return False, "Missing height or thickness properties"
    
    return True, "Valid"

def cleanup_wall_objects():
    """Remove all wall objects from the scene (for cleanup)."""
    wall_objects = [obj for obj in bpy.data.objects if obj.name.startswith("Wall_")]
    for wall_obj in wall_objects:
        bpy.data.objects.remove(wall_obj, do_unlink=True)
    
    cutter_objects = [obj for obj in bpy.data.objects if obj.name.startswith("Cutter_")]
    for cutter_obj in cutter_objects:
        bpy.data.objects.remove(cutter_obj, do_unlink=True)
    
    print(f"Cleaned up {len(wall_objects)} wall objects and {len(cutter_objects)} cutter objects")

def get_wall_statistics(wall_objects):
    """Get statistics about the created walls."""
    total_walls = len(wall_objects)
    total_vertices = 0
    total_faces = 0
    
    for wall_obj in wall_objects.values():
        if wall_obj.type == 'MESH':
            mesh = wall_obj.data
            total_vertices += len(mesh.vertices)
            total_faces += len(mesh.polygons)
    
    return {
        'total_walls': total_walls,
        'total_vertices': total_vertices,
        'total_faces': total_faces,
        'average_vertices_per_wall': total_vertices / max(1, total_walls),
        'average_faces_per_wall': total_faces / max(1, total_walls)
    }

# --- EXPORT FUNCTIONS ---

def export_walls_to_gltf(wall_objects, filepath):
    """Export wall objects to GLTF format."""
    if not wall_objects:
        print("No wall objects to export")
        return False
    
    try:
        # Select all wall objects
        bpy.ops.object.select_all(action='DESELECT')
        for wall_obj in wall_objects.values():
            wall_obj.select_set(True)
        
        # Set the first wall as active
        first_wall = list(wall_objects.values())[0]
        bpy.context.view_layer.objects.active = first_wall
        
        # Export selected objects
        bpy.ops.export_scene.gltf(
            filepath=filepath,
            use_selection=True,
            export_format='GLB'
        )
        
        print(f"Exported {len(wall_objects)} walls to {filepath}")
        return True
        
    except Exception as e:
        print(f"Error exporting walls: {e}")
        return False

# --- DEBUG FUNCTIONS ---

def print_wall_debug_info(wall_objects):
    """Print debug information about wall objects."""
    print("=== WALL DEBUG INFO ===")
    for wall_id, wall_obj in wall_objects.items():
        print(f"Wall {wall_id}:")
        print(f"  Name: {wall_obj.name}")
        print(f"  Location: {wall_obj.location}")
        print(f"  Rotation: {wall_obj.rotation_euler}")
        print(f"  Scale: {wall_obj.scale}")
        print(f"  Materials: {len(wall_obj.data.materials)}")
        
        if wall_obj.type == 'MESH':
            mesh = wall_obj.data
            print(f"  Vertices: {len(mesh.vertices)}")
            print(f"  Faces: {len(mesh.polygons)}")
            print(f"  UV Layers: {len(mesh.uv_layers)}")
        
        print("  ---")

def visualize_wall_normals(wall_objects):
    """Create visualization objects for wall normals (for debugging)."""
    for wall_id, wall_obj in wall_objects.items():
        # Create a small sphere at the wall center
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.1, location=wall_obj.location)
        normal_obj = bpy.context.active_object
        normal_obj.name = f"Normal_{wall_id}"
        
        # Color based on facing direction
        material = bpy.data.materials.new(name=f"NormalMaterial_{wall_id}")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        
        bsdf = nodes.new(type='ShaderNodeBsdfPrincipled')
        output = nodes.new(type='ShaderNodeOutputMaterial')
        material.node_tree.links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
        
        # Set color based on some property (e.g., material index)
        if wall_obj.data.materials:
            bsdf.inputs['Base Color'].default_value = (1.0, 0.0, 0.0, 1.0)  # Red for inner
        else:
            bsdf.inputs['Base Color'].default_value = (0.0, 0.0, 1.0, 1.0)  # Blue for outer
        
        normal_obj.data.materials.append(material)

# --- MAIN EXECUTION GUARD ---
if __name__ == "__main__":
    print("wall_builder.py loaded as main script")
    print("This module is designed to be imported, not run directly.")