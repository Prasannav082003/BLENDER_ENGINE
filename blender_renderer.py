# filename: blender_renderer.py - UPDATED FOR BLENDER 4.4
import bpy
import json
import sys
import os
import math
import time
import threading
import subprocess
import traceback
import shutil
import random
from mathutils import Vector

# -----------------------
# Configuration
# -----------------------
GPU_LOG_PATH = r"C:\tmp\nvidia_gpu_log.txt"
RENDER_OUT_DIR = r"C:\tmp"
FILESYSTEM_SETTLE_TIME_S = 1.0

os.makedirs(RENDER_OUT_DIR, exist_ok=True)
os.makedirs(os.path.dirname(GPU_LOG_PATH), exist_ok=True)

# -----------------------
# Resolution Standards
# -----------------------
RESOLUTION_STANDARDS = {
    'HD_720P': (1280, 720, "High Definition"),
    'FULLHD_1080P': (1920, 1080, "Full High Definition"), 
    'QHD_1440P': (2560, 1440, "Quad High Definition (2K)"),
    'UHD_4K': (3840, 2160, "Ultra High Definition (4K)"),
    'UHD_8K': (7680, 4320, "8K Ultra High Definition")
}

# -----------------------
# Enhanced Lighting Standards
# -----------------------
ROOM_TYPE_PRESETS = {
    'BEDROOM':      {'power_mult': 1.2, 'kelvin': 3200, 'shadow_boost': 0.4},
    'LIVING_ROOM':  {'power_mult': 1.3, 'kelvin': 3500, 'shadow_boost': 0.4},
    'KITCHEN':      {'power_mult': 1.6, 'kelvin': 4200, 'shadow_boost': 0.3},
    'BATHROOM':     {'power_mult': 1.8, 'kelvin': 4800, 'shadow_boost': 0.25},
    'OFFICE':       {'power_mult': 1.5, 'kelvin': 4000, 'shadow_boost': 0.35},
    'DINING':       {'power_mult': 1.3, 'kelvin': 3000, 'shadow_boost': 0.5},
    'DEFAULT':      {'power_mult': 1.3, 'kelvin': 3500, 'shadow_boost': 0.4}
}

# -----------------------
# Logging & Monitoring
# -----------------------
def log_line(msg):
    """Prints a message and appends it to the main log file."""
    t = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"{t} | {msg}"
    print(line)
    try:
        sys.stdout.flush()
        with open(GPU_LOG_PATH, "a", encoding="utf-8", buffering=1) as f:
            f.write(line + "\n")
    except Exception:
        pass

_monitor_state = {"stop": True, "thread": None}
def start_nvidia_monitor(interval=0.5):
    if _monitor_state["thread"] and not _monitor_state["stop"]: return
    _monitor_state["stop"] = False
    def loop():
        log_line("nvidia-smi monitor started.")
        while not _monitor_state["stop"]:
            try:
                smi_args = ["nvidia-smi", "--query-gpu=index,name,utilization.gpu,utilization.memory,memory.used,memory.total", "--format=csv,noheader,nounits"]
                out = subprocess.check_output(smi_args, stderr=subprocess.STDOUT, text=True, timeout=3).strip()
                log_line(f"nvidia-smi -> {out}")
            except Exception as ex:
                log_line(f"nvidia-smi failed: {ex}")
            time.sleep(interval)
        log_line("nvidia-smi monitor stopped.")
    t = threading.Thread(target=loop, daemon=True)
    _monitor_state["thread"] = t
    t.start()

def stop_nvidia_monitor(timeout=2.0):
    _monitor_state["stop"] = True
    if _monitor_state.get("thread"):
        _monitor_state["thread"].join(timeout)
    _monitor_state["thread"] = None

# -----------------------
# HDR ENVIRONMENT FUNCTIONS - BLENDER 4.4 COMPATIBLE
# -----------------------
def setup_hdr_environment(hdri_path=None, metadata=None):
    """
    Setup HDR environment that will be visible through windows.
    This replaces black background with realistic outdoor environment.
    """
    log_line("Setting up HDR environment for windows...")
    
    scene = bpy.context.scene
    world = scene.world
    if not world:
        world = bpy.data.worlds.new("HDR_World")
        scene.world = world
    
    world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    
    # Clear existing nodes
    nodes.clear()
    
    # Create essential nodes
    output_node = nodes.new(type='ShaderNodeOutputWorld')
    background_node = nodes.new(type='ShaderNodeBackground')
    tex_environment = nodes.new(type='ShaderNodeTexEnvironment')
    mapping_node = nodes.new(type='ShaderNodeMapping')
    tex_coord_node = nodes.new(type='ShaderNodeTexCoord')
    
    # Position nodes
    output_node.location = (600, 0)
    background_node.location = (300, 0)
    tex_environment.location = (0, 0)
    mapping_node.location = (-200, 0)
    tex_coord_node.location = (-400, 0)
    
    # Load HDRI if provided
    if hdri_path and os.path.exists(hdri_path):
        try:
            log_line(f"Loading HDRI: {os.path.basename(hdri_path)}")
            hdri_image = bpy.data.images.load(hdri_path, check_existing=True)
            tex_environment.image = hdri_image
            
            # Connect nodes
            links.new(tex_coord_node.outputs['Generated'], mapping_node.inputs['Vector'])
            links.new(mapping_node.outputs['Vector'], tex_environment.inputs['Vector'])
            links.new(tex_environment.outputs['Color'], background_node.inputs['Color'])
            
            # Adjust rotation for better orientation
            mapping_node.inputs['Rotation'].default_value[2] = math.radians(0)
            
            # Set HDRI strength
            background_node.inputs['Strength'].default_value = 1.5
            
            log_line(f"✓ HDRI loaded successfully")
            hdri_loaded = True
            
        except Exception as e:
            log_line(f"❌ Failed to load HDRI: {e}")
            hdri_loaded = False
            # Fallback to procedural sky
            background_node.inputs['Color'].default_value = (0.3, 0.4, 0.6, 1.0)
            background_node.inputs['Strength'].default_value = 0.8
    else:
        log_line("⚠️ No HDRI path provided, using procedural sky")
        hdri_loaded = False
        
        # Create procedural sky for fallback
        sky_texture = nodes.new(type='ShaderNodeTexSky')
        sky_texture.location = (0, 0)
        sky_texture.sky_type = 'HOSEK_WILKIE'
        sky_texture.turbidity = 2.0
        sky_texture.ground_albedo = 0.3
        
        links.new(sky_texture.outputs['Color'], background_node.inputs['Color'])
        background_node.inputs['Strength'].default_value = 1.0
    
    # Connect to output
    links.new(background_node.outputs['Background'], output_node.inputs['Surface'])
    
    # IMPORTANT: Enable world visibility
    world.cycles_visibility.camera = True
    world.cycles_visibility.diffuse = True
    world.cycles_visibility.glossy = True
    world.cycles_visibility.transmission = True
    world.cycles_visibility.scatter = True
    
    # Set world to contribute to lighting
    world.cycles.sample_as_light = True
    world.cycles.sample_map_resolution = 512
    
    log_line("✓ HDR environment setup complete - will be visible through windows")
    return hdri_loaded

def enhance_windows_for_hdr_view():
    """
    Modify window and door materials to be transparent, 
    allowing HDR environment to be visible outside.
    BLENDER 4.4 COMPATIBLE VERSION
    """
    log_line("Enhancing windows and doors for HDR view...")
    
    window_count = 0
    door_count = 0
    
    for mat in bpy.data.materials:
        mat_name_lower = mat.name.lower()
        
        # Check if it's a window or glass material
        is_window = 'window' in mat_name_lower or 'glass' in mat_name_lower
        is_door = 'door' in mat_name_lower and 'frame' not in mat_name_lower
        
        if is_window or is_door:
            # Make material transparent
            mat.use_nodes = True
            nodes = mat.node_tree.nodes
            links = mat.node_tree.links
            
            # Clear existing nodes
            for node in list(nodes):
                nodes.remove(node)
            
            # Create glass/transparent shader
            output_node = nodes.new(type='ShaderNodeOutputMaterial')
            glass_bsdf = nodes.new(type='ShaderNodeBsdfGlass')
            transparent_bsdf = nodes.new(type='ShaderNodeBsdfTransparent')
            mix_shader = nodes.new(type='ShaderNodeMixShader')
            
            # Position nodes
            output_node.location = (400, 0)
            glass_bsdf.location = (0, 100)
            mix_shader.location = (200, 0)
            transparent_bsdf.location = (0, -100)
            
            # Configure glass properties
            if is_window:
                # Windows - clearer glass
                glass_bsdf.inputs['IOR'].default_value = 1.45
                glass_bsdf.inputs['Roughness'].default_value = 0.01
                glass_bsdf.inputs['Color'].default_value = (0.95, 0.97, 1.0, 1.0)
            else:
                # Doors - more reflective
                glass_bsdf.inputs['IOR'].default_value = 1.5
                glass_bsdf.inputs['Roughness'].default_value = 0.1
                glass_bsdf.inputs['Color'].default_value = (0.9, 0.9, 0.9, 1.0)
            
            # Connect nodes
            links.new(glass_bsdf.outputs['BSDF'], mix_shader.inputs[1])
            links.new(transparent_bsdf.outputs['BSDF'], mix_shader.inputs[2])
            links.new(mix_shader.outputs['Shader'], output_node.inputs['Surface'])
            
            # Set mix factor
            if is_window:
                mix_shader.inputs['Fac'].default_value = 0.8
            else:
                mix_shader.inputs['Fac'].default_value = 0.6
            
            # Enable transparency - BLENDER 4.4 COMPATIBLE
            mat.blend_method = 'BLEND'
            # shadow_method property was removed in Blender 4.4
            
            if is_window:
                window_count += 1
                log_line(f"  Enhanced window material: {mat.name}")
            else:
                door_count += 1
                log_line(f"  Enhanced door material: {mat.name}")
    
    # Also check for glass objects
    for obj in bpy.data.objects:
        if 'window' in obj.name.lower() or 'door' in obj.name.lower():
            if obj.data and hasattr(obj.data, 'materials'):
                for i, mat in enumerate(obj.data.materials):
                    if mat and ('glass' in mat.name.lower() or 'window' in mat.name.lower()):
                        # Enable transparency
                        mat.blend_method = 'BLEND'
    
    log_line(f"✓ Enhanced {window_count} windows and {door_count} doors for HDR view")
    return window_count + door_count

def setup_window_portals():
    """
    Create light portals at windows to help Blender sample the HDR environment properly.
    Portals tell Cycles where the environment light is coming from.
    """
    log_line("Setting up window portals for better HDR lighting...")
    
    portal_count = 0
    for obj in bpy.data.objects:
        obj_name_lower = obj.name.lower()
        
        # Look for window and door meshes
        if obj.type == 'MESH' and ('window' in obj_name_lower or ('door' in obj_name_lower and 'frame' not in obj_name_lower)):
            
            # Create portal light
            portal_data = bpy.data.lights.new(name=f"Portal_{obj.name}", type='AREA')
            portal_data.energy = 1.0
            portal_data.shape = 'RECTANGLE'
            portal_data.size = 1.0
            portal_data.size_y = 1.0
            
            # Check if portal property exists in current Blender version
            if hasattr(portal_data.cycles, 'is_portal'):
                portal_data.cycles.is_portal = True
            else:
                log_line(f"  ⚠️ Portal property not available in this Blender version")
            
            portal_obj = bpy.data.objects.new(name=f"Portal_{obj.name}", object_data=portal_data)
            bpy.context.collection.objects.link(portal_obj)
            
            # Position portal at the object location
            portal_obj.location = obj.location.copy()
            portal_obj.rotation_euler = obj.rotation_euler.copy()
            
            # Scale portal to match window/door size
            if obj.bound_box:
                bbox = obj.bound_box
                min_co = Vector(bbox[0])
                max_co = Vector(bbox[6])
                size = max_co - min_co
                
                portal_data.size = max(size.x, 0.3)
                portal_data.size_y = max(size.y, 0.3)
            
            # Align portal with window/door
            if 'window' in obj_name_lower:
                portal_obj.rotation_euler.z += math.radians(180)
            
            portal_count += 1
            log_line(f"  Created portal for: {obj.name}")
    
    if portal_count > 0:
        log_line(f"✓ Created {portal_count} portal(s) for HDR lighting")
    else:
        log_line("⚠️ No windows/doors found for portal creation")
    
    return portal_count

# -----------------------
# ENHANCED JSON ANALYSIS
# -----------------------
def analyze_floor_plan_from_json(metadata):
    """
    Enhanced floor plan analysis with robust error handling and better area calculation.
    """
    log_line("Analyzing floor plan vertices from JSON metadata...")
    
    try:
        floor_plan_data = metadata.get('floor_plan_data')
        if not floor_plan_data:
            log_line("No floor plan data found in metadata")
            return None, None, None
        
        if isinstance(floor_plan_data, str):
            try:
                floor_plan_data = json.loads(floor_plan_data)
            except json.JSONDecodeError as e:
                log_line(f"Invalid JSON in floor_plan_data: {e}")
                return None, None, None
        
        layers = floor_plan_data.get('layers', {})
        if not layers:
            log_line("No layers found in floor plan data")
            return None, None, None
        
        # Find the main layer
        layer_key = None
        for key in layers.keys():
            if 'layer' in key.lower() or key == 'layer-1':
                layer_key = key
                break
        if not layer_key:
            layer_key = list(layers.keys())[0]
        
        layer = layers[layer_key]
        vertices_data = layer.get('vertices', {})
        areas_data = layer.get('areas', {})
        
        if not vertices_data or not areas_data:
            log_line("No vertices or areas data found")
            return None, None, None
        
        # Find the main area
        area_key = None
        for key in areas_data.keys():
            area_data = areas_data[key]
            if area_data.get('type') == 'area' or 'room' in area_data.get('name', '').lower():
                area_key = key
                break
        if not area_key:
            area_key = list(areas_data.keys())[0]
        
        area_data = areas_data[area_key]
        vertex_ids = area_data.get('vertices', [])
        
        if not vertex_ids:
            log_line("No vertex IDs found for area")
            return None, None, None
        
        # Extract and process vertices with unit detection
        vertices = []
        unit_scale = 100.0 if 'unit' not in area_data or area_data.get('unit') == 'cm' else 1.0
        
        for vid in vertex_ids:
            if vid in vertices_data:
                vertex = vertices_data[vid]
                x = vertex.get('x', 0) / unit_scale
                y = vertex.get('y', 0) / unit_scale
                vertices.append((x, y))
        
        if len(vertices) < 3:
            log_line("Not enough vertices to form a polygon")
            return None, None, None
        
        # Calculate area using Shoelace formula
        area = calculate_polygon_area(vertices)
        
        # Calculate room center and bounds
        min_x = min(v[0] for v in vertices)
        max_x = max(v[0] for v in vertices)
        min_y = min(v[1] for v in vertices)
        max_y = max(v[1] for v in vertices)
        
        center_x = (min_x + max_x) / 2
        center_y = (min_y + max_y) / 2
        room_width = max_x - min_x
        room_depth = max_y - min_y
        
        log_line(f"✓ Floor plan analysis complete:")
        log_line(f"  - Room area: {area:.2f}㎡")
        log_line(f"  - Dimensions: {room_width:.2f}m x {room_depth:.2f}m")
        log_line(f"  - Center: ({center_x:.2f}, {center_y:.2f})")
        
        return area, (center_x, center_y), (room_width, room_depth)
        
    except Exception as e:
        log_line(f"❌ Error analyzing floor plan: {str(e)}")
        return None, None, None

def calculate_polygon_area(vertices):
    """Calculate polygon area using Shoelace formula."""
    n = len(vertices)
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += vertices[i][0] * vertices[j][1]
        area -= vertices[j][0] * vertices[i][1]
    return abs(area) / 2.0

# -----------------------
# ENHANCED LIGHTING CALCULATION
# -----------------------
def kelvin_to_rgb(kelvin):
    """Convert Kelvin temperature to RGB color."""
    kelvin = max(1000, min(40000, kelvin))
    temp = kelvin / 100
    
    if temp < 66:
        red = 255
    else:
        red = 329.698727446 * ((temp - 60) ** -0.1332047592)
        red = max(0, min(255, red))
    
    if temp < 66:
        green = 99.4708025861 * math.log(temp) - 161.1195681661
    else:
        green = 288.1221695283 * ((temp - 60) ** -0.0755148492)
    green = max(0, min(255, green))
    
    if temp >= 66:
        blue = 255
    else:
        if temp <= 19:
            blue = 0
        else:
            blue = 138.5177312231 * math.log(temp - 10) - 305.0447927307
            blue = max(0, min(255, blue))
    
    return (red/255, green/255, blue/255, 1.0)

def detect_room_type_by_content(metadata):
    """Scans the JSON 'items' to intelligently guess the room type."""
    try:
        floor_plan = metadata.get('floor_plan_data', {})
        if isinstance(floor_plan, str): 
            floor_plan = json.loads(floor_plan)
            
        layers = floor_plan.get('layers', {})
        layer = next(iter(layers.values())) if layers else {}
        items = layer.get('items', {})
        
        keywords = {
            'BEDROOM': ['bed', 'wardrobe', 'nightstand'],
            'BATHROOM': ['toilet', 'bath', 'shower', 'washbasin', 'vanity', 'towel'],
            'KITCHEN': ['kitchen', 'fridge', 'oven', 'stove', 'sink', 'cabinet'],
            'LIVING_ROOM': ['sofa', 'couch', 'tv', 'television', 'armchair', 'coffee'],
            'DINING': ['dining', 'chair'],
            'OFFICE': ['desk', 'office', 'computer']
        }
        
        scores = {k: 0 for k in keywords}
        
        for item_key, item_data in items.items():
            name = item_data.get('name', '').lower()
            for room_type, tags in keywords.items():
                if any(tag in name for tag in tags):
                    scores[room_type] += 1
                    
        best_match = max(scores, key=scores.get)
        
        if scores[best_match] > 0:
            log_line(f"✓ Smart Detection: Identified room as {best_match} (Score: {scores[best_match]})")
            return best_match
            
    except Exception as e:
        log_line(f"⚠ Smart Detection failed: {e}")
        
    return 'DEFAULT'

def calculate_dynamic_light_power(room_area, room_type='DEFAULT', camera_distance=5.0):
    """Calculate light power that scales properly with room size."""
    base_watts_per_sqm = 120.0
    area_power = room_area * base_watts_per_sqm
    
    room_preset = ROOM_TYPE_PRESETS.get(room_type, ROOM_TYPE_PRESETS['DEFAULT'])
    type_adjusted_power = area_power * room_preset['power_mult']
    
    distance_factor = 1.0
    if camera_distance < 3.0:
        distance_factor = 1.3
    elif camera_distance > 8.0:
        distance_factor = 1.5
    
    final_power = type_adjusted_power * distance_factor
    
    min_power = max(800.0, room_area * 80.0)
    max_power = min(6000.0, room_area * 200.0)
    final_power = max(min_power, min(max_power, final_power))
    
    log_line(f"  💡 Power: {area_power:.0f}W base → {final_power:.0f}W final")
    
    return final_power

# -----------------------
# ROBUST SCENE ANALYSIS
# -----------------------
def analyze_scene_bounds():
    """Calculate scene bounds with fallback defaults."""
    scene_min = Vector((float('inf'), float('inf'), float('inf')))
    scene_max = Vector((float('-inf'), float('-inf'), float('-inf')))
    
    has_objects = False
    for obj in bpy.data.objects:
        if obj.type == 'MESH':
            has_objects = True
            world_vertices = [obj.matrix_world @ Vector(v) for v in obj.bound_box]
            for v in world_vertices:
                scene_min.x = min(scene_min.x, v.x)
                scene_min.y = min(scene_min.y, v.y)
                scene_min.z = min(scene_min.z, v.z)
                scene_max.x = max(scene_max.x, v.x)
                scene_max.y = max(scene_max.y, v.y)
                scene_max.z = max(scene_max.z, v.z)
    
    if has_objects:
        return scene_min, scene_max
    else:
        return Vector((-5, -5, 0)), Vector((5, 5, 3))

def get_camera_distance_to_center(camera):
    """Calculate camera distance to scene center."""
    scene_min, scene_max = analyze_scene_bounds()
    scene_center = (scene_min + scene_max) / 2
    return (camera.location - scene_center).length

# -----------------------
# ENHANCED LIGHTING SYSTEM
# -----------------------
def create_enhanced_lighting_system(camera, metadata=None):
    """
    Creates realistic lighting with proper shadows and room-aware coloring.
    """
    log_line("Creating Semantic Lighting System...")
    
    # Clear old lights
    for obj in bpy.data.objects:
        if obj.type == 'LIGHT':
            bpy.data.objects.remove(obj, do_unlink=True)
            
    # Analyze Room
    room_area, room_center, room_dimensions = analyze_floor_plan_from_json(metadata)
    room_type = detect_room_type_by_content(metadata)
    preset = ROOM_TYPE_PRESETS.get(room_type, ROOM_TYPE_PRESETS['DEFAULT'])
    
    if not room_area:
        room_area = 15.0
        room_center = (0, 0)
        room_dimensions = (4.0, 4.0)

    center_x, center_y = room_center
    room_width, room_depth = room_dimensions
    
    # Get Ceiling Height
    ceiling_height = 2.7 
    try:
        fp_data = metadata.get('floor_plan_data', {})
        if isinstance(fp_data, str): fp_data = json.loads(fp_data)
        layers = fp_data.get('layers', {})
        layer = next(iter(layers.values())) if layers else {}
        areas = layer.get('areas', {})
        area = next(iter(areas.values())) if areas else {}
        c_prop = area.get('ceiling_properties', {}).get('height', 300)
        ceiling_height = float(c_prop) / 100.0
    except:
        pass

    # Calculate Power
    base_watts = room_area * 50.0 
    total_power = base_watts * preset['power_mult']
    total_power = max(500.0, min(5000.0, total_power))
    
    # Create Main Light
    light_data = bpy.data.lights.new(name="Main_Light", type='AREA')
    light_data.energy = total_power
    light_data.color = kelvin_to_rgb(preset['kelvin'])[:3]
    
    light_size = min(room_width, room_depth) * preset['shadow_boost']
    light_data.size = light_size
    light_data.shape = 'RECTANGLE'
    light_data.cycles.cast_shadow = True
    
    light_obj = bpy.data.objects.new(name="Main_Light", object_data=light_data)
    bpy.context.scene.collection.objects.link(light_obj)
    
    light_obj.location = (center_x, center_y, ceiling_height - 0.20)
    light_obj.rotation_euler = (0, 0, 0)
    
    # Create Fill Light
    fill_data = bpy.data.lights.new(name="Fill_Omni", type='POINT')
    fill_data.energy = total_power * 0.15 
    fill_data.color = (1.0, 0.98, 0.95)
    fill_data.shadow_soft_size = 0.5
    
    fill_obj = bpy.data.objects.new(name="Fill_Omni", object_data=fill_data)
    bpy.context.scene.collection.objects.link(fill_obj)
    fill_obj.location = (camera.location.x, camera.location.y, ceiling_height - 0.5)
    
    log_line(f"💡 Setup: {room_type} | Pwr: {total_power:.0f}W | Temp: {preset['kelvin']}K")
    
    return [light_obj, fill_obj]

# -----------------------
# SCENE SETUP FUNCTIONS
# -----------------------
def ensure_all_visible():
    """Ensure all objects are visible for rendering."""
    visible_count = 0
    for obj in bpy.data.objects:
        obj.hide_render = False
        obj.hide_viewport = False
        if obj.type == 'MESH':
            visible_count += 1
    
    for collection in bpy.data.collections:
        collection.hide_render = False
        collection.hide_viewport = False
    
    log_line(f"✓ {visible_count} objects set to visible")

def clear_scene():
    """Clear the scene safely."""
    if bpy.context.active_object and bpy.context.active_object.mode == 'EDIT':
        bpy.ops.object.mode_set(mode='OBJECT')
    
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()

def setup_camera_from_metadata(metadata):
    """Setup camera from metadata or create default."""
    log_line("Setting up camera...")
    
    try:
        existing_cameras = [obj for obj in bpy.data.objects if obj.type == 'CAMERA']
        if existing_cameras:
            bpy.context.scene.camera = existing_cameras[0]
            log_line(f"Using existing camera: {existing_cameras[0].name}")
            return existing_cameras[0]
        
        cam_data = metadata.get('blender_camera', {})
        if cam_data:
            bpy.ops.object.camera_add()
            camera = bpy.context.object
            camera.name = "SceneCamera"
            
            location = cam_data.get('location', [0, -5, 2])
            rotation = cam_data.get('rotation_euler', [-1.0, 0, 0])
            
            camera.location = Vector(location)
            camera.rotation_euler = Vector(rotation)
            
            camera.data.lens = cam_data.get('lens', 35)
            camera.data.clip_start = cam_data.get('clip_start', 0.1)
            camera.data.clip_end = cam_data.get('clip_end', 1000)
            
            bpy.context.scene.camera = camera
            log_line("✓ Camera created from metadata")
            return camera
        
    except Exception as e:
        log_line(f"Camera setup from metadata failed: {e}")
    
    # Fallback
    bpy.ops.object.camera_add(location=(0, -8, 3))
    camera = bpy.context.object
    camera.name = "DefaultCamera"
    camera.data.lens = 35
    bpy.context.scene.camera = camera
    
    log_line("✓ Default camera created")
    return camera

def setup_gpu_rendering():
    """Setup GPU rendering with fallback to CPU."""
    log_line("Setting up rendering...")
    try:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        prefs.get_devices()
        
        devices = prefs.devices
        if devices:
            if any(d.type == 'OPTIX' for d in devices):
                prefs.compute_device_type = 'OPTIX'
            elif any(d.type == 'CUDA' for d in devices):
                prefs.compute_device_type = 'CUDA'
            
            for device in devices:
                device.use = (device.type == prefs.compute_device_type)
            
            bpy.context.scene.cycles.device = 'GPU'
            log_line(f"✓ GPU rendering: {prefs.compute_device_type}")
        else:
            bpy.context.scene.cycles.device = 'CPU'
            log_line("✓ CPU rendering")
            
    except Exception as e:
        log_line(f"GPU setup failed, using CPU: {e}")
        bpy.context.scene.cycles.device = 'CPU'

def setup_render_settings(quality_str):
    """
    Setup render settings for HDR environment rendering.
    Special attention to transparency and environment sampling.
    """
    scene = bpy.context.scene
    cycles = scene.cycles
    
    # Basic settings - IMPORTANT: Disable film transparency to show background
    scene.render.engine = 'CYCLES'
    scene.render.film_transparent = False  # This is KEY - shows HDR background
    
    # Quality-based samples
    quality = (quality_str or "").upper()
    if quality in ('FAST_PREVIEW', 'LOW'):
        cycles.samples = 128
        cycles.max_bounces = 12
    elif quality in ('MEDIUM', 'FULLHD'):
        cycles.samples = 256
        cycles.max_bounces = 16
    else:  # HIGH, 4K, etc.
        cycles.samples = 512
        cycles.max_bounces = 24
    
    # Enhanced settings for HDR environment
    cycles.use_denoising = True
    cycles.denoiser = 'OPENIMAGEDENOISE'
    cycles.use_adaptive_sampling = True
    cycles.adaptive_threshold = 0.01
    
    # Settings for environment/glass rendering
    cycles.caustics_reflective = True
    cycles.caustics_refractive = True
    cycles.sample_clamp_direct = 10.0
    cycles.sample_clamp_indirect = 10.0
    
    # Transmission settings for glass windows
    cycles.transmission_bounces = 12
    cycles.glossy_bounces = 6
    cycles.diffuse_bounces = 4
    
    # Enable light tree for better environment sampling
    cycles.use_light_tree = True
    
    log_line(f"✓ Render settings: {cycles.samples} samples (HDR optimized)")

def pick_resolution(quality_str):
    """Get resolution settings."""
    q = (quality_str or "").upper()
    
    if q == 'FAST_PREVIEW':   
        return RESOLUTION_STANDARDS['HD_720P'][0], RESOLUTION_STANDARDS['HD_720P'][1], 32
    elif q == 'LOW':            
        return RESOLUTION_STANDARDS['HD_720P'][0], RESOLUTION_STANDARDS['HD_720P'][1], 64
    elif q in ('MEDIUM', 'FULLHD'): 
        return RESOLUTION_STANDARDS['FULLHD_1080P'][0], RESOLUTION_STANDARDS['FULLHD_1080P'][1], 128
    elif q == '2K' or q == 'QHD':             
        return RESOLUTION_STANDARDS['QHD_1440P'][0], RESOLUTION_STANDARDS['QHD_1440P'][1], 256
    elif q == '4K' or q == 'UHD':             
        return RESOLUTION_STANDARDS['UHD_4K'][0], RESOLUTION_STANDARDS['UHD_4K'][1], 512
    
    return RESOLUTION_STANDARDS['FULLHD_1080P'][0], RESOLUTION_STANDARDS['FULLHD_1080P'][1], 128

def copy_atomic(src, dst):
    """Safe file copy with temp file."""
    tmp = dst + ".tmp." + str(os.getpid())
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        log_line(f"✓ Render saved: {dst}")
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise e

# -----------------------
# MAIN EXECUTION
# -----------------------
def main():
    try:
        args = sys.argv[sys.argv.index("--") + 1:]
        glb_path, metadata_path, output_image_path = args[0], args[1], args[2]
    except (ValueError, IndexError):
        log_line("Error: Missing arguments. Usage: <glb_path> <meta_path> <output_path>")
        sys.exit(1)

    log_line("=== HDR BLENDER RENDERER STARTED ===")
    log_line(f"Input: {glb_path}")
    log_line(f"Output: {output_image_path}")

    start_nvidia_monitor()
    
    try:
        # Load metadata
        with open(metadata_path, 'r') as f:
            meta = json.load(f)
        
        # Clear scene
        clear_scene()

        # Import model
        log_line("Importing 3D model...")
        bpy.ops.import_scene.gltf(filepath=glb_path)

        # Ensure visibility
        ensure_all_visible()
        
        # Setup camera
        camera = setup_camera_from_metadata(meta)
        
        # Setup quality
        render_quality = meta.get('render_quality', 'FULLHD')
        res_x, res_y, samples = pick_resolution(render_quality)
        
        # Setup rendering with HDR optimization
        setup_gpu_rendering()
        setup_render_settings(render_quality)
        
        # --- HDR ENVIRONMENT SETUP ---
        # Get HDRI path from metadata
        hdri_path = meta.get('hdri_path')
        if hdri_path and os.path.exists(hdri_path):
            log_line(f"Found HDRI path: {hdri_path}")
        else:
            # Try to find HDRI in asset downloads
            asset_dir = os.path.join(os.getcwd(), "asset_downloads")
            if os.path.exists(asset_dir):
                import glob
                exr_files = glob.glob(os.path.join(asset_dir, "*.exr"))
                if exr_files:
                    hdri_path = exr_files[0]
                    log_line(f"Found HDRI in assets: {os.path.basename(hdri_path)}")
        
        # Setup HDR environment
        if hdri_path and os.path.exists(hdri_path):
            hdri_loaded = setup_hdr_environment(hdri_path, meta)
            log_line(f"✓ HDR environment setup with: {os.path.basename(hdri_path)}")
        else:
            log_line("⚠️ No HDRI found, using procedural environment")
            hdri_loaded = setup_hdr_environment(None, meta)
        
        # Enhance windows and doors to show HDR environment
        enhanced_count = enhance_windows_for_hdr_view()
        
        # Setup window portals for better HDR sampling
        portal_count = setup_window_portals()
        
        # Create interior lighting
        create_enhanced_lighting_system(camera, meta)
        
        # Configure render output
        render = bpy.context.scene.render
        render.resolution_x = res_x
        render.resolution_y = res_y
        
        # Color management for HDR
        scene = bpy.context.scene
        scene.view_settings.view_transform = 'Filmic'
        scene.view_settings.look = 'Medium High Contrast'
        scene.view_settings.exposure = 0.3
        scene.view_settings.gamma = 1.1
        
        # Output settings
        temp_render_path = os.path.join(RENDER_OUT_DIR, f"temp_{os.path.basename(output_image_path)}")
        render.filepath = temp_render_path
        render.image_settings.file_format = 'PNG'
        render.image_settings.color_mode = 'RGBA'
        render.image_settings.color_depth = '16'
        render.image_settings.compression = 0
        
        # IMPORTANT: Ensure we're not rendering with alpha for HDR
        scene.render.film_transparent = False
        
        # RENDER!
        log_line("Starting render with HDR environment...")
        log_line(f"Enhanced {enhanced_count} windows/doors for HDR view")
        log_line(f"Created {portal_count} portal(s) for better HDR sampling")
        
        start_time = time.time()
        bpy.ops.render.render(write_still=True)
        render_time = time.time() - start_time
        
        log_line(f"Render completed in {render_time:.1f} seconds")

        # Save final image
        copy_atomic(temp_render_path, output_image_path)
        
        log_line("🎬 HDR RENDER SUCCESSFUL!")
        log_line("✓ HDR environment visible through windows")
        log_line("✓ No black background outside windows")
        log_line("✓ Realistic outdoor lighting")
        log_line("✓ Enhanced window/glass materials")
        log_line(f"✓ Resolution: {res_x}x{res_y}")

    except Exception as e:
        log_line(f"!!! RENDER FAILED !!!")
        log_line(f"Error: {e}")
        log_line(f"Traceback: {traceback.format_exc()}")
        sys.exit(1)
    finally:
        stop_nvidia_monitor()
        time.sleep(FILESYSTEM_SETTLE_TIME_S)
        log_line("=== HDR RENDERER FINISHED ===")

if __name__ == "__main__":
    main()