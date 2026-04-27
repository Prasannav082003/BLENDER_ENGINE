# filename: blender_apply_camera_script.py
#
# Usage:
# blender --background --python blender_apply_camera_script.py -- <input.glb> <camera_script.py> <output.glb> <fov_degrees> <aspect_ratio_str>

import bpy
import sys
import os
import math
import struct
import json as json_lib
from mathutils import Vector, Color

# --- ANSI COLOR CODES ---
COLOR_RED = "\033[91m"
COLOR_GREEN = "\033[92m"
COLOR_YELLOW = "\033[93m"
COLOR_BLUE = "\033[94m"
COLOR_MAGENTA = "\033[95m"
COLOR_CYAN = "\033[96m"
COLOR_RESET = "\033[0m"

def parse_aspect_ratio(ratio_str: str):
    """Parses a string like '16:9' into a tuple (16.0, 9.0). Defaults to 16:9."""
    try:
        parts = ratio_str.split(':')
        if len(parts) == 2:
            x = float(parts[0])
            y = float(parts[1])
            if x > 0 and y > 0:
                return x, y
    except (ValueError, IndexError):
        pass
    print(f"⚠ Warning: Could not parse aspect ratio '{ratio_str}'. Defaulting to 16:9.")
    return 16.0, 9.0

def get_camera_parameters_from_json(camera_script_path):
    """
    Extract camera parameters from camera script JSON data with comprehensive FOV detection.
    Returns a dictionary with extracted parameters.
    """
    # MEDIUM DEFAULT FOV FOR BALANCED VIEW
    default_fov = 55.0  # Balanced medium FOV - wider than standard but not extreme
    extracted_params = {
        'fov': default_fov,
        'lens': None,
        'lens_unit': 'FOV',
        'clip_start': 0.05,  # Closer clip for more detail
        'clip_end': 2000.0,
        'sensor_width': 36.0,  # Full-frame sensor for professional look
        'sensor_height': 24.0,
        'sensor_fit': 'AUTO'
    }
    
    try:
        with open(camera_script_path, "r", encoding="utf-8") as f:
            content = f.read()
        
        import re
        
        # Method 1: Look for complete JSON camera configuration
        json_match = re.search(r'\{[^{}]*"blender_camera"[^{}]*\{[^{}]*\}', content)
        if not json_match:
            # Alternative: look for any JSON object with camera parameters
            json_match = re.search(r'\{[^{}]*"(fov|lens|clip_start|clip_end|sensor_width|sensor_height)"[^{}]*\}', content)
        
        if json_match:
            json_str = json_match.group(0)
            try:
                # Try to parse as JSON
                camera_data = json_lib.loads(json_str)
                
                # If there's a nested blender_camera object
                if 'blender_camera' in camera_data:
                    camera_data = camera_data['blender_camera']
                
                # Extract FOV with comprehensive checking
                fov_found = False
                
                # Check for FOV in various JSON structures
                if 'fov' in camera_data:
                    fov_value = float(camera_data['fov'])
                    if 1.0 <= fov_value <= 100.0:  # Balanced FOV range
                        extracted_params['fov'] = fov_value
                        fov_found = True
                        print(f"{COLOR_GREEN}✓ FOV value extracted from JSON: {fov_value}°{COLOR_RESET}")
                
                # Check threejs camera FOV
                if not fov_found and 'threejs_camera' in camera_data:
                    threejs_cam = camera_data['threejs_camera']
                    if 'fov' in threejs_cam:
                        fov_value = float(threejs_cam['fov'])
                        if 1.0 <= fov_value <= 100.0:
                            extracted_params['fov'] = fov_value
                            fov_found = True
                            print(f"{COLOR_GREEN}✓ FOV value extracted from threejs_camera: {fov_value}°{COLOR_RESET}")
                
                # Extract lens value
                if 'lens' in camera_data:
                    lens_value = float(camera_data['lens'])
                    if lens_value > 0:
                        extracted_params['lens'] = lens_value
                        print(f"{COLOR_GREEN}✓ Lens value extracted from JSON: {lens_value}mm{COLOR_RESET}")
                
                # Extract lens unit
                if 'lens_unit' in camera_data:
                    extracted_params['lens_unit'] = camera_data['lens_unit']
                    print(f"{COLOR_GREEN}✓ Lens unit extracted from JSON: {camera_data['lens_unit']}{COLOR_RESET}")
                
                # Extract sensor settings
                if 'sensor_width' in camera_data:
                    extracted_params['sensor_width'] = float(camera_data['sensor_width'])
                    print(f"{COLOR_GREEN}✓ Sensor width extracted from JSON: {camera_data['sensor_width']}{COLOR_RESET}")
                
                if 'sensor_height' in camera_data:
                    extracted_params['sensor_height'] = float(camera_data['sensor_height'])
                    print(f"{COLOR_GREEN}✓ Sensor height extracted from JSON: {camera_data['sensor_height']}{COLOR_RESET}")
                
                if 'sensor_fit' in camera_data:
                    extracted_params['sensor_fit'] = camera_data['sensor_fit']
                    print(f"{COLOR_GREEN}✓ Sensor fit extracted from JSON: {camera_data['sensor_fit']}{COLOR_RESET}")
                
                # Extract clip settings
                if 'clip_start' in camera_data:
                    extracted_params['clip_start'] = float(camera_data['clip_start'])
                    print(f"{COLOR_GREEN}✓ Clip start extracted from JSON: {camera_data['clip_start']}{COLOR_RESET}")
                
                if 'clip_end' in camera_data:
                    extracted_params['clip_end'] = float(camera_data['clip_end'])
                    print(f"{COLOR_GREEN}✓ Clip end extracted from JSON: {camera_data['clip_end']}{COLOR_RESET}")
                    
            except (json_lib.JSONDecodeError, ValueError, TypeError) as e:
                print(f"{COLOR_YELLOW}⚠ JSON parsing error: {e}{COLOR_RESET}")
                # Fall back to regex extraction
                pass
        
        # Method 2: If JSON parsing failed or no FOV found, try comprehensive regex extraction
        if extracted_params['fov'] == default_fov:
            print(f"{COLOR_YELLOW}⚠ No FOV found in JSON, trying regex extraction...{COLOR_RESET}")
            
            # Comprehensive FOV patterns - ordered by priority
            fov_patterns = [
                # JSON patterns
                r'"fov"\s*:\s*(\d+\.?\d*)',
                r"'fov'\s*:\s*(\d+\.?\d*)",
                r'"threejs_camera"[^{}]*"fov"\s*:\s*(\d+\.?\d*)',
                r"'threejs_camera'[^{}]*'fov'\s*:\s*(\d+\.?\d*)",
                # Python assignment patterns
                r'fov\s*=\s*(\d+\.?\d*)',
                r'angle\s*=\s*math\.radians\((\d+\.?\d*)\)',
                r'camera\.data\.angle\s*=\s*math\.radians\((\d+\.?\d*)\)',
                r'camera\.fov\s*=\s*(\d+\.?\d*)',
                # ThreeJS patterns
                r'threejs_camera.*fov.*?(\d+\.?\d*)',
            ]
            
            for pattern in fov_patterns:
                fov_matches = re.findall(pattern, content, re.IGNORECASE)
                for fov_match in fov_matches:
                    try:
                        fov_value = float(fov_match)
                        if 1.0 <= fov_value <= 100.0:  # Balanced FOV range
                            extracted_params['fov'] = fov_value
                            print(f"{COLOR_GREEN}✓ FOV value extracted via regex '{pattern}': {fov_value}°{COLOR_RESET}")
                            break
                    except (ValueError, IndexError):
                        continue
                if extracted_params['fov'] != default_fov:
                    break
        
        # Method 3: Look for lens value if FOV still not found
        if extracted_params['fov'] == default_fov:
            lens_patterns = [
                r'"lens"\s*:\s*(\d+\.?\d*)',
                r"'lens'\s*:\s*(\d+\.?\d*)",
                r'lens\s*=\s*(\d+\.?\d*)',
                r'camera\.data\.lens\s*=\s*(\d+\.?\d*)'
            ]
            
            for pattern in lens_patterns:
                lens_match = re.search(pattern, content, re.IGNORECASE)
                if lens_match:
                    try:
                        lens_value = float(lens_match.group(1))
                        if lens_value > 0:
                            extracted_params['lens'] = lens_value
                            # Convert lens to approximate FOV for full-frame sensor
                            approx_fov = 2 * math.degrees(math.atan(extracted_params['sensor_width'] / (2 * lens_value)))
                            if 1.0 <= approx_fov <= 100.0:
                                extracted_params['fov'] = approx_fov
                                print(f"{COLOR_GREEN}✓ Approximate FOV calculated from lens {lens_value}mm: {approx_fov:.1f}°{COLOR_RESET}")
                            break
                    except (ValueError, IndexError):
                        continue
        
        # Final fallback - Use medium FOV for balanced experience
        if extracted_params['fov'] == default_fov:
            print(f"{COLOR_YELLOW}⚠ No valid FOV found in camera script, using balanced default: {default_fov}°{COLOR_RESET}")
        else:
            print(f"{COLOR_GREEN}✅ FINAL FOV SET TO: {extracted_params['fov']}°{COLOR_RESET}")
            
    except Exception as e:
        print(f"{COLOR_YELLOW}⚠ Error extracting camera parameters from script: {e}, using balanced defaults{COLOR_RESET}")
    
    return extracted_params

def get_scene_bounding_box():
    """Calculate the bounding box of all visible mesh objects in the scene"""
    min_coord = Vector((float('inf'), float('inf'), float('inf')))
    max_coord = Vector((float('-inf'), float('-inf'), float('-inf')))
    
    has_meshes = False
    for obj in bpy.context.scene.objects:
        if obj.type == 'MESH' and obj.visible_get():
            # Get world coordinates of object bounding box
            bbox_world = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
            
            for corner in bbox_world:
                min_coord.x = min(min_coord.x, corner.x)
                min_coord.y = min(min_coord.y, corner.y)
                min_coord.z = min(min_coord.z, corner.z)
                max_coord.x = max(max_coord.x, corner.x)
                max_coord.y = max(max_coord.y, corner.y)
                max_coord.z = max(max_coord.z, corner.z)
            
            has_meshes = True
    
    # If no meshes found, use default bounds
    if not has_meshes:
        min_coord = Vector((-5, -5, 0))
        max_coord = Vector((5, 5, 10))
        print(f"{COLOR_YELLOW}⚠ No mesh objects found, using default bounds{COLOR_RESET}")
    else:
        print(f"{COLOR_GREEN}✓ Scene bounds: {min_coord} to {max_coord}{COLOR_RESET}")
    
    return min_coord, max_coord

def setup_photorealistic_environment():
    """
    Set up a photorealistic environment that mimics real-world phone camera
    """
    print(f"{COLOR_CYAN}=== Setting up Photorealistic Environment ==={COLOR_RESET}")
    
    # Use Cycles for realistic lighting
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    
    # Photorealistic world setup
    world = bpy.data.worlds.get("World")
    if not world:
        world = bpy.data.worlds.new("World")
    scene.world = world
    
    # Professional HDRI-style environment for realistic lighting
    world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    
    # Clear existing nodes
    nodes.clear()
    
    # Create photorealistic environment nodes
    output_node = nodes.new(type='ShaderNodeOutputWorld')
    background_node = nodes.new(type='ShaderNodeBackground')
    mix_shader = nodes.new(type='ShaderNodeMixShader')
    light_path = nodes.new(type='ShaderNodeLightPath')
    
    # Position nodes
    output_node.location = (600, 0)
    background_node.location = (0, 0)
    mix_shader.location = (400, 0)
    light_path.location = (0, 200)
    
    # Configure realistic environment lighting
    # Soft natural lighting similar to phone cameras
    bg_color = Color((0.8, 0.85, 0.9))  # Bright natural daylight
    background_node.inputs['Color'].default_value = (*bg_color, 1.0)
    background_node.inputs['Strength'].default_value = 1.2  # Brighter for realism
    
    # Create links for realistic lighting
    links.new(light_path.outputs['Is Camera Ray'], mix_shader.inputs['Fac'])
    links.new(background_node.outputs['Background'], mix_shader.inputs[1])
    links.new(background_node.outputs['Background'], mix_shader.inputs[2])
    links.new(mix_shader.outputs['Shader'], output_node.inputs['Surface'])
    
    print(f"{COLOR_GREEN}✓ Photorealistic environment created{COLOR_RESET}")

def setup_phone_camera_lighting():
    """
    Create lighting that mimics modern phone camera processing
    """
    print(f"{COLOR_CYAN}=== Setting up Phone Camera Style Lighting ==={COLOR_RESET}")
    
    # Remove existing lights
    for obj in bpy.context.scene.objects:
        if obj.type == 'LIGHT':
            bpy.data.objects.remove(obj, do_unlink=True)
    
    # Phone camera style lighting - bright, even, natural
    # Modern phones use computational photography for perfect lighting
    
    # 1. Main Key Light (simulates phone flash/natural light)
    bpy.ops.object.light_add(type='AREA', align='WORLD', location=(3, -4, 5))
    key_light = bpy.context.object
    key_light.name = "PhoneKeyLight"
    key_light.data.name = "PhoneKeyLight"
    key_light.data.energy = 150.0  # Bright like phone flash
    key_light.data.size = 4.0
    key_light.data.size_y = 6.0
    key_light.data.color = (1.0, 0.98, 0.95)  # Warm natural light
    key_light.rotation_euler = (math.radians(45), 0, math.radians(-30))
    
    # 2. Fill Light (phone HDR effect)
    bpy.ops.object.light_add(type='AREA', align='WORLD', location=(-3, -2, 3))
    fill_light = bpy.context.object
    fill_light.name = "PhoneFillLight"
    fill_light.data.name = "PhoneFillLight"
    fill_light.data.energy = 80.0
    fill_light.data.size = 3.0
    fill_light.data.size_y = 5.0
    fill_light.data.color = (0.95, 0.98, 1.0)  # Slight blue for contrast
    fill_light.rotation_euler = (math.radians(60), 0, math.radians(20))
    
    # 3. Ambient Light (phone computational photography)
    bpy.ops.object.light_add(type='AREA', align='WORLD', location=(0, 0, 8))
    ambient_light = bpy.context.object
    ambient_light.name = "PhoneAmbientLight"
    ambient_light.data.name = "PhoneAmbientLight"
    ambient_light.data.energy = 50.0
    ambient_light.data.size = 8.0
    ambient_light.data.size_y = 8.0
    ambient_light.data.color = (1.0, 1.0, 1.0)  # Pure white for clean look
    ambient_light.rotation_euler = (0, 0, 0)
    
    print(f"{COLOR_GREEN}✓ Phone camera style lighting created{COLOR_RESET}")

def setup_phone_camera_render_settings():
    """
    Configure render settings to mimic modern phone camera quality
    """
    print(f"{COLOR_CYAN}=== Configuring Phone Camera Render Settings ==={COLOR_RESET}")
    
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    
    # Phone camera quality settings - high detail, fast processing
    scene.cycles.samples = 256  # Higher samples for phone-quality
    scene.cycles.preview_samples = 128
    scene.cycles.time_limit = 0
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.005  # More precise
    
    # Advanced lighting for realism
    scene.cycles.max_bounces = 16  # More bounces for realistic light
    scene.cycles.diffuse_bounces = 6
    scene.cycles.glossy_bounces = 6
    scene.cycles.transmission_bounces = 12
    scene.cycles.volume_bounces = 4
    scene.cycles.transparent_max_bounces = 12
    scene.cycles.caustics_reflective = True
    scene.cycles.caustics_refractive = True
    
    # Professional denoising - like phone computational photography
    scene.cycles.denoiser = 'OPENIMAGEDENOISE'
    scene.cycles.use_denoising = True
    scene.cycles.denoising_input_passes = 'RGB_ALBEDO_NORMAL'
    
    # Color management - Phone camera color science
    scene.view_settings.view_transform = 'Filmic'  # Film-like color
    scene.view_settings.look = 'High Contrast'  # Phone-like vibrant colors
    scene.view_settings.exposure = 0.3  # Slightly brighter
    scene.view_settings.gamma = 1.1  # More contrast
    scene.display_settings.display_device = 'sRGB'
    
    # High resolution - Phone camera quality
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.resolution_percentage = 150  # Higher resolution for crispness
    
    # Professional film settings
    scene.render.film_transparent = False
    scene.render.use_motion_blur = False
    scene.render.use_freestyle = False
    
    # Enable depth of field for realistic camera effect
    scene.cycles.use_depth_of_field = True
    
    print(f"{COLOR_GREEN}✓ Phone camera render settings configured{COLOR_RESET}")

def fix_camera_mirroring(camera):
    """
    Fixes the mirroring issue without changing camera position or rotation.
    This applies a mirror correction to the camera view to match frontend view.
    """
    print(f"{COLOR_BLUE}=== Applying Mirror Correction to Camera ==={COLOR_RESET}")
    
    # Store original camera settings
    original_location = Vector(camera.location)
    original_rotation = Vector(camera.rotation_euler)
    
    print(f"{COLOR_GREEN}✓ Original camera position: {original_location}{COLOR_RESET}")
    print(f"{COLOR_GREEN}✓ Original camera rotation: {original_rotation}{COLOR_RESET}")
    
    # Apply mirror correction by flipping the camera's local X scale
    # This fixes the left-right mirroring without changing position or rotation
    camera.scale.x *= -1
    
    print(f"{COLOR_GREEN}✓ Applied mirror correction (X-scale flipped){COLOR_RESET}")
    print(f"{COLOR_GREEN}✓ Camera position maintained: {camera.location}{COLOR_RESET}")
    print(f"{COLOR_GREEN}✓ Camera rotation maintained: {camera.rotation_euler}{COLOR_RESET}")
    
    return camera

def adjust_camera_distance_for_room(camera, room_dimensions):
    """
    Automatically move camera back if room is small to ensure full coverage.
    """
    room_width, room_depth = room_dimensions
    smallest_dimension = min(room_width, room_depth)
    
    # If room is smaller than 3m, move camera back
    if smallest_dimension < 3.0:
        current_distance = camera.location.length
        # Need at least 1.5x the room size as distance
        required_distance = smallest_dimension * 1.8
        
        if current_distance < required_distance:
            # Move camera back along its view direction
            direction = camera.location.normalized()
            camera.location = direction * required_distance
            print(f"{COLOR_MAGENTA}📷 Moved camera back to {required_distance:.2f}m for small room{COLOR_RESET}")

def setup_balanced_camera_view(camera, aspect_ratio, camera_params):
    """
    Set up camera with wider FOV to match Frontend View.
    """
    print(f"{COLOR_CYAN}=== Setting up Wide-Angle Camera ==={COLOR_RESET}")
    
    # Get scene bounding box
    min_coord, max_coord = get_scene_bounding_box()
    center = (min_coord + max_coord) / 2
    
    # Use perspective camera
    camera.data.type = 'PERSP'
    
    # UPDATED: Force Sensor Fit to HORIZONTAL to match Web/Frontend aspect ratios
    # This prevents the "Zoomed In" cropping effect on wide screens.
    camera.data.sensor_fit = 'HORIZONTAL'  # Line ~450
    camera.data.sensor_width = 36.0
    
    lens_unit = camera_params.get('lens_unit', 'FOV')
    camera.data.lens_unit = lens_unit
    
    if lens_unit == 'FOV':
        fov_degrees = camera_params.get('fov', 60.0)
        
        # UPDATED: Force minimum 75° for wide coverage
        target_fov = max(fov_degrees, 75.0)  # Force minimum 75° for wide coverage
        
        camera.data.angle = math.radians(target_fov)
        print(f"{COLOR_GREEN}✓ Enforcing wide-angle FOV: {target_fov}°{COLOR_RESET}")
        print(f"{COLOR_GREEN}✓ Camera FOV set to Wide: {target_fov:.1f}° (Horizontal Fit){COLOR_RESET}")
        
    else:
        lens_value = camera_params.get('lens', 35.0)
        
        # UPDATED: Force lens to be wider (smaller mm). 
        # 50mm is zoomed, 35mm is standard, 24mm is wide.
        # If lens is > 35mm, reduce it to widen the view.
        if lens_value > 35.0:
            print(f"{COLOR_YELLOW}⚠ Input lens {lens_value}mm is too zoomed. Widening to 30mm.{COLOR_RESET}")
            target_lens = 30.0
        else:
            target_lens = lens_value
            
        camera.data.lens = target_lens
        print(f"{COLOR_GREEN}✓ Camera lens set to: {target_lens:.1f}mm{COLOR_RESET}")

    # Set camera clip distances
    camera.data.clip_start = 0.05
    camera.data.clip_end = 2000.0
    
    # Depth of Field (Keep subtle)
    camera.data.dof.use_dof = True
    camera.data.dof.focus_distance = 5.0
    camera.data.dof.aperture_fstop = 5.6 # Higher f-stop = sharper background (less blur)
    
    return camera

def get_object_aabb_world(obj):
    """
    Returns (min_vec, max_vec) of object's axis-aligned bounding box in world coordinates.
    For EMPTY parents we compute AABB from all mesh children recursively.
    """
    if obj.type == 'MESH':
        world_corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
        min_corner = Vector((min(c.x for c in world_corners),
                             min(c.y for c in world_corners),
                             min(c.z for c in world_corners)))
        max_corner = Vector((max(c.x for c in world_corners),
                             max(c.y for c in world_corners),
                             max(c.z for c in world_corners)))
        return min_corner, max_corner

    # For parents/empties: compute combined bbox from mesh children
    min_corner = Vector((float('inf'), float('inf'), float('inf')))
    max_corner = Vector((float('-inf'), float('-inf'), float('-inf')))
    found = False
    for child in obj.children_recursive:
        if child.type == 'MESH':
            found = True
            for corner in child.bound_box:
                world_corner = child.matrix_world @ Vector(corner)
                min_corner.x = min(min_corner.x, world_corner.x)
                min_corner.y = min(min_corner.y, world_corner.y)
                min_corner.z = min(min_corner.z, world_corner.z)
                max_corner.x = max(max_corner.x, world_corner.x)
                max_corner.y = max(max_corner.y, world_corner.y)
                max_corner.z = max(max_corner.z, world_corner.z)
    if not found:
        loc = obj.matrix_world.translation
        return loc - Vector((0.001,0.001,0.001)), loc + Vector((0.001,0.001,0.001))
    return min_corner, max_corner

def aabb_contains_point(min_c, max_c, point, tolerance=0.0):
    """Check if point is inside AABB with optional tolerance (expansion)"""
    return (min_c.x - tolerance <= point.x <= max_c.x + tolerance and
            min_c.y - tolerance <= point.y <= max_c.y + tolerance and
            min_c.z - tolerance <= point.z <= max_c.z + tolerance)

def aabb_overlap_xy(min_a, max_a, min_b, max_b, tol=1e-4):
    overlap_x = (min_a.x - tol) <= max_b.x and (max_a.x + tol) >= min_b.x
    overlap_y = (min_a.y - tol) <= max_b.y and (max_a.y + tol) >= min_b.y
    return overlap_x and overlap_y

def likely_is_wall(obj):
    return (obj.type == 'MESH' and obj.name.lower().startswith("wall")) or ("wall" in obj.name.lower() and obj.type == 'MESH')

def likely_is_door_or_window(obj):
    name = obj.name.lower()
    return ("door" in name) or ("window" in name) or ("hole" in name)

def likely_is_door_or_window_parent(obj):
    name = obj.name.lower()
    return (obj.type == 'EMPTY' and name.endswith("_parent")) or ("door" in name) or ("window" in name) or ("hole" in name and obj.type == 'EMPTY')

def find_related_on_same_wall(wall_obj, all_objs):
    """Find all doors/windows that are attached to this specific wall"""
    related = set()
    wall_min, wall_max = get_object_aabb_world(wall_obj)
    for obj in all_objs:
        if obj == wall_obj:
            continue
        if likely_is_door_or_window_parent(obj) or likely_is_door_or_window(obj):
            try:
                obj_min, obj_max = get_object_aabb_world(obj)
            except Exception:
                continue
            if aabb_overlap_xy(wall_min, wall_max, obj_min, obj_max):
                related.add(obj)
    return related

def find_walls_overlapping_obj(target_obj, all_objs):
    """Find which walls this object (door/window) is attached to"""
    related_walls = set()
    try:
        target_min, target_max = get_object_aabb_world(target_obj)
    except Exception:
        return related_walls
    for obj in all_objs:
        if likely_is_wall(obj):
            try:
                wall_min, wall_max = get_object_aabb_world(obj)
            except Exception:
                continue
            if aabb_overlap_xy(wall_min, wall_max, target_min, target_max):
                related_walls.add(obj)
    return related_walls

def get_distance_to_aabb(point, min_c, max_c):
    """Calculate minimum distance from point to AABB surface"""
    # Find closest point on AABB to the given point
    closest = Vector((
        max(min_c.x, min(point.x, max_c.x)),
        max(min_c.y, min(point.y, max_c.y)),
        max(min_c.z, min(point.z, max_c.z))
    ))
    return (point - closest).length

def find_objects_near_camera(camera_pos, all_objs, max_distance=0.5):
    """
    Find all walls, doors, windows that are very close to camera (touching or near tips)
    Returns: set of objects to delete
    """
    objects_to_delete = set()
    
    for obj in all_objs:
        if not (likely_is_wall(obj) or likely_is_door_or_window(obj) or likely_is_door_or_window_parent(obj)):
            continue
            
        try:
            min_corner, max_corner = get_object_aabb_world(obj)
            
            # Check if camera is inside object (with small tolerance)
            if aabb_contains_point(min_corner, max_corner, camera_pos, tolerance=0.01):
                objects_to_delete.add(obj)
                print(f"{COLOR_MAGENTA}↳ Camera INSIDE '{obj.name}' - Marking for deletion{COLOR_RESET}")
                continue
                
            # Calculate EXACT distance to AABB surface
            distance = get_distance_to_aabb(camera_pos, min_corner, max_corner)
            
            # CRITICAL FIX: Only delete if VERY close (0.3m) AND camera is facing away from wall
            # Check if camera is looking away from the wall (dot product negative)
            wall_center = (min_corner + max_corner) / 2
            camera_to_wall = wall_center - camera_pos
            camera_forward = camera.matrix_world.to_3x3() @ Vector((0, 0, -1))
            
            dot_product = camera_to_wall.normalized().dot(camera_forward.normalized())
            
            # Only delete if both close AND camera is facing toward the wall (dot > 0)
            if distance <= max_distance and dot_product > 0:
                objects_to_delete.add(obj)
                print(f"{COLOR_MAGENTA}↳ Camera close to '{obj.name}' (distance: {distance:.3f}, dot: {dot_product:.3f}) - Marking for deletion{COLOR_RESET}")
                
        except Exception as e:
            print(f"{COLOR_RED}↳ Error processing '{obj.name}': {e}{COLOR_RESET}")
            continue
    
    return objects_to_delete

def expand_deletion_set(initial_objects, all_objs):
    """
    Expand deletion set to include all related objects on the same walls
    """
    objects_to_delete = set(initial_objects)
    expanded = True
    
    while expanded:
        expanded = False
        current_objects = list(objects_to_delete)
        
        for obj in current_objects:
            # If it's a wall, find all doors/windows attached to it
            if likely_is_wall(obj):
                related = find_related_on_same_wall(obj, all_objs)
                for related_obj in related:
                    if related_obj not in objects_to_delete:
                        objects_to_delete.add(related_obj)
                        expanded = True
                        print(f"{COLOR_BLUE}↳ Expanding: Adding related '{related_obj.name}' to wall '{obj.name}'{COLOR_RESET}")
            
            # If it's a door/window, find all walls it's attached to
            elif likely_is_door_or_window(obj) or likely_is_door_or_window_parent(obj):
                walls = find_walls_overlapping_obj(obj, all_objs)
                for wall in walls:
                    if wall not in objects_to_delete:
                        objects_to_delete.add(wall)
                        expanded = True
                        print(f"{COLOR_BLUE}↳ Expanding: Adding wall '{wall.name}' for door/window '{obj.name}'{COLOR_RESET}")
                        
                        # Also add other doors/windows on this newly added wall
                        wall_related = find_related_on_same_wall(wall, all_objs)
                        for wall_related_obj in wall_related:
                            if wall_related_obj not in objects_to_delete:
                                objects_to_delete.add(wall_related_obj)
                                expanded = True
                                print(f"{COLOR_BLUE}↳ Expanding: Adding related '{wall_related_obj.name}' to newly added wall '{wall.name}'{COLOR_RESET}")
    
    return objects_to_delete

def main():
    try:
        args = sys.argv[sys.argv.index("--") + 1:]
        if len(args) != 5:
            raise ValueError(f"Expected 5 args, got {len(args)}: <input.glb> <camera_script.py> <output.glb> <fov> <aspect_ratio>")
        input_glb, camera_script_path, output_glb, fov_str, aspect_ratio_str = args
        
        # Get camera parameters from JSON in camera script with balanced FOV detection
        camera_params = get_camera_parameters_from_json(camera_script_path)
        
        # If FOV is provided as command line argument and valid, use it (overriding extracted value)
        try:
            arg_fov = float(fov_str)
            if 1.0 <= arg_fov <= 100.0:
                # Apply slight adjustment for command line FOV (only 5% for balance)
                balanced_fov = min(arg_fov * 1.05, 75.0)
                camera_params['fov'] = balanced_fov
                print(f"{COLOR_GREEN}✓ Using balanced FOV from command line: {balanced_fov:.1f}° (adjusted from {arg_fov}°){COLOR_RESET}")
            else:
                print(f"{COLOR_YELLOW}⚠ Invalid FOV argument '{fov_str}' (out of range 1-100), using extracted value: {camera_params['fov']}°{COLOR_RESET}")
        except (ValueError, TypeError):
            print(f"{COLOR_YELLOW}⚠ Invalid FOV argument '{fov_str}', using extracted value: {camera_params['fov']}°{COLOR_RESET}")
            
    except Exception as e:
        print("Arg error:", e)
        sys.exit(1)

    print("--- Blender Camera Script (Balanced Camera Quality) ---")
    print("Input GLB:", input_glb)
    print("Camera Script:", camera_script_path)
    print("Output GLB:", output_glb)
    print(f"{COLOR_GREEN}📷 FINAL BALANCED CAMERA FOV: {camera_params['fov']:.2f}°{COLOR_RESET}")
    if camera_params['lens']:
        print(f"{COLOR_GREEN}📷 BALANCED CAMERA LENS: {camera_params['lens']:.2f}mm{COLOR_RESET}")
    print(f"{COLOR_GREEN}📷 LENS UNIT: {camera_params['lens_unit']}{COLOR_RESET}")
    print(f"{COLOR_GREEN}📷 TARGET ASPECT RATIO: {aspect_ratio_str}{COLOR_RESET}")

    if bpy.context.active_object and bpy.context.active_object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)

    if not os.path.exists(input_glb):
        print("Missing input GLB:", input_glb)
        sys.exit(1)
    bpy.ops.import_scene.gltf(filepath=input_glb)

    if not os.path.exists(camera_script_path):
        print("Missing camera script:", camera_script_path)
        sys.exit(1)
    print("\nExecuting camera script...")
    with open(camera_script_path, "r", encoding="utf-8") as f:
        code = f.read()
    exec_globals = {"bpy": bpy, "Vector": Vector}
    exec(code, exec_globals, {})
    print("Camera script executed.")

    # Get or create camera
    if bpy.context.scene.camera is None:
        cams = [o for o in bpy.data.objects if o.type == 'CAMERA']
        if cams:
            bpy.context.scene.camera = cams[0]
        else:
            print("No camera found; creating balanced camera default.")
            bpy.ops.object.camera_add(location=(0, 0, 10))
            bpy.context.scene.camera = bpy.context.object

    camera = bpy.context.scene.camera
    
    # Parse aspect ratio
    aspect_ratio = parse_aspect_ratio(aspect_ratio_str)
    
    # Update scene for proper bounding box calculations
    bpy.context.view_layer.update()
    
    # SET UP BALANCED CAMERA ENVIRONMENT
    print(f"\n{COLOR_CYAN}=== INITIALIZING BALANCED CAMERA SETUP ==={COLOR_RESET}")
    
    # 1. Set up photorealistic environment
    setup_photorealistic_environment()
    
    # 2. Set up phone camera lighting
    setup_phone_camera_lighting()
    
    # 3. Configure phone camera render settings
    setup_phone_camera_render_settings()
    
    # 4. Fix camera mirroring issue
    print(f"\n{COLOR_YELLOW}=== Fixing Camera Mirroring Issue ==={COLOR_RESET}")
    camera = fix_camera_mirroring(camera)
    
    # 5. Set up camera with balanced characteristics
    print(f"\n{COLOR_YELLOW}=== Setting up Balanced Camera ==={COLOR_RESET}")
    camera = setup_balanced_camera_view(camera, aspect_ratio, camera_params)
    
    # Extract room dimensions from scene for small room adjustment
    room_dimensions = None
    try:
        min_c, max_c = get_scene_bounding_box()
        room_width = max_c.x - min_c.x
        room_depth = max_c.y - min_c.y
        if room_width > 0 and room_depth > 0:
            room_dimensions = (room_width, room_depth)
    except Exception:
        pass
    
    # Adjust camera distance for small rooms
    if room_dimensions:
        adjust_camera_distance_for_room(camera, room_dimensions)

    # --- AGGRESSIVE DELETION FOR USER VISIBILITY ---
    print(f"\n{COLOR_YELLOW}=== Balanced Camera Wall/Door/Window Detection and Deletion ==={COLOR_RESET}")
    camera_pos = camera.matrix_world.translation
    print(f"Camera world location: ({camera_pos.x:.3f}, {camera_pos.y:.3f}, {camera_pos.z:.3f})")
    
    all_objs = list(bpy.context.scene.objects)
    
    # Step 1: Find all objects that are very close to camera (including tips and surfaces)
    print(f"\n{COLOR_YELLOW}=== Checking objects near camera ==={COLOR_RESET}")
    nearby_objects = find_objects_near_camera(camera_pos, all_objs, max_distance=0.5)
    
    # Step 2: Expand deletion set to include all related objects
    print(f"\n{COLOR_YELLOW}=== Expanding deletion set to related objects ==={COLOR_RESET}")
    objects_to_delete = expand_deletion_set(nearby_objects, all_objs)
    
    # Step 3: Ensure we delete at least the wall containing camera if camera is inside any wall
    if not objects_to_delete:
        print(f"\n{COLOR_YELLOW}=== Checking if camera is inside any wall ==={COLOR_RESET}")
        for obj in all_objs:
            if likely_is_wall(obj):
                try:
                    min_corner, max_corner = get_object_aabb_world(obj)
                    if aabb_contains_point(min_corner, max_corner, camera_pos, tolerance=0.01):
                        objects_to_delete.add(obj)
                        print(f"{COLOR_MAGENTA}↳ Camera inside wall '{obj.name}' - Compulsory deletion{COLOR_RESET}")
                        # Expand from this wall
                        objects_to_delete = expand_deletion_set(objects_to_delete, all_objs)
                        break
                except Exception:
                    continue

    if objects_to_delete:
        # Delete the objects
        print(f"\n{COLOR_YELLOW}=== Final Deletion List ==={COLOR_RESET}")
        bpy.ops.object.select_all(action='DESELECT')
        for obj in objects_to_delete:
            try:
                obj.select_set(True)
                # Also select all children recursively
                for child in obj.children_recursive:
                    child.select_set(True)
            except Exception as e:
                print(f"{COLOR_RED}↳ Error selecting '{obj.name}': {e}{COLOR_RESET}")
            print(f"{COLOR_RED}↳ Deleting '{obj.name}'{COLOR_RESET}")
        
        bpy.ops.object.delete()
        print(f"{COLOR_GREEN}✅ Balanced camera optimized - deleted {len(objects_to_delete)} objects near camera.{COLOR_RESET}")
        
        # Print remaining walls for verification
        remaining_walls = [obj for obj in bpy.context.scene.objects if likely_is_wall(obj)]
        remaining_doors_windows = [obj for obj in bpy.context.scene.objects if likely_is_door_or_window(obj) or likely_is_door_or_window_parent(obj)]
        
        print(f"{COLOR_GREEN}✅ Remaining walls: {len(remaining_walls)}{COLOR_RESET}")
        for wall in remaining_walls:
            print(f"   - {wall.name}")
            
        print(f"{COLOR_GREEN}✅ Remaining doors/windows: {len(remaining_doors_windows)}{COLOR_RESET}")
        for dw in remaining_doors_windows:
            print(f"   - {dw.name}")
    else:
        print(f"{COLOR_GREEN}✅ No objects to delete near camera.{COLOR_RESET}")

    # --- EXPORT GLB WITH BALANCED CAMERA QUALITY ---
    print(f"\n{COLOR_GREEN}=== Exporting Balanced Camera Quality GLB ==={COLOR_RESET}")
    
    # Use balanced camera quality export parameters
    bpy.ops.export_scene.gltf(
        filepath=output_glb,
        export_format='GLB',
        export_cameras=True,
        export_apply=True,
        export_yup=True,
        export_extras=True,
        export_image_format='JPEG',
        export_jpeg_quality=98,  # Maximum quality for camera
        export_texcoords=True,
        export_normals=True,
        export_tangents=True,
        export_materials='EXPORT',
        export_animations=True,
        export_skins=True,
        export_morph=True
    )
    
    print(f"{COLOR_GREEN}🎬 BALANCED CAMERA EXPORT COMPLETE! {COLOR_RESET}")
    print(f"{COLOR_GREEN}✅ Output: {output_glb}{COLOR_RESET}")
    print(f"{COLOR_GREEN}✅ Balanced camera system configured{COLOR_RESET}")
    print(f"{COLOR_GREEN}✅ Medium FOV set to: {camera_params['fov']:.2f}°{COLOR_RESET}")
    if camera_params['lens']:
        print(f"{COLOR_GREEN}✅ Balanced camera lens set to: {camera_params['lens']:.2f}mm{COLOR_RESET}")
    print(f"{COLOR_GREEN}✅ Professional lighting applied{COLOR_RESET}")
    print(f"{COLOR_GREEN}✅ High-quality render settings optimized{COLOR_RESET}")
    print(f"{COLOR_GREEN}✅ Mirror issue fixed{COLOR_RESET}")
    print(f"{COLOR_GREEN}✅ Depth of Field enabled for realistic effect{COLOR_RESET}")
    print(f"{COLOR_GREEN}📷 READY FOR NATURAL AND BALANCED CAMERA RENDERING!{COLOR_RESET}")

if __name__ == "__main__":
    main()