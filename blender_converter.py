# filename: blender_converter.py
#
# --- Enhanced Converter with COMPLETE Frontend Manual Color/Texture Support ---
# This script prioritizes manual frontend changes for ALL surfaces and assets
# Falls back to MTL/texture downloads only when no manual changes are specified
#
# Usage:
# blender --background --python blender_converter.py -- <input.json> <output_glb>

import bpy
import bmesh
import json
import os
import sys
import math
import glob
import uuid
import datetime
import re
from mathutils import Vector

# --- FIX: Add script directory to Python path to find wall_builder.py ---
try:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if script_dir not in sys.path:
        sys.path.append(script_dir)
except NameError:
    script_dir = os.getcwd()
    if script_dir not in sys.path:
        sys.path.append(script_dir)

# This import will now work correctly if wall_builder.py is in the same directory
import wall_builder

########################################
# Logging utilities (prints + in-memory)
########################################
LOG_LINES = []
def log(s=""):
    txt = str(s)
    print(txt)
    LOG_LINES.append(txt)

def write_log_file(output_glb_path):
    try:
        folder = os.path.dirname(os.path.abspath(output_glb_path))
        ts = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
        lf = os.path.join(folder, f"glb_export_report_{ts}_{str(uuid.uuid4())[:8]}.log")
        with open(lf, "w", encoding="utf-8") as f:
            f.write("\n".join(LOG_LINES))
        log(f"Saved export report to: {lf}")
    except Exception as e:
        log(f"❌ Could not write export log file: {e}")

########################################
# Enhanced Color Conversion Functions
########################################
def parse_rgb_color(color_str):
    """Parse RGB/RGBA color strings like 'rgb(175, 46, 46)' or 'rgba(0,255,0, 1)'"""
    if not isinstance(color_str, str):
        return None
    
    color_str = color_str.strip().lower()
    
    # Handle RGB format: rgb(175, 46, 46)
    if color_str.startswith('rgb('):
        try:
            numbers = color_str[4:-1].split(',')
            if len(numbers) >= 3:
                r = int(numbers[0].strip()) / 255.0
                g = int(numbers[1].strip()) / 255.0
                b = int(numbers[2].strip()) / 255.0
                return (r, g, b, 1.0)
        except Exception:
            return None
    
    # Handle RGBA format: rgba(0,255,0, 1)
    elif color_str.startswith('rgba('):
        try:
            numbers = color_str[5:-1].split(',')
            if len(numbers) >= 4:
                r = int(numbers[0].strip()) / 255.0
                g = int(numbers[1].strip()) / 255.0
                b = int(numbers[2].strip()) / 255.0
                a = float(numbers[3].strip())
                return (r, g, b, a)
        except Exception:
            return None
    
    return None

def hex_to_rgb(hex_color):
    """Converts a hex color string like #RRGGBB to a tuple of (r, g, b) floats."""
    if not isinstance(hex_color, str):
        return (0.8, 0.8, 0.8)
    
    # First try RGB/RGBA parsing
    rgb_result = parse_rgb_color(hex_color)
    if rgb_result:
        return rgb_result[:3]  # Return only RGB components
    
    # Then try HEX parsing
    hex_color = hex_color.lstrip('#')
    if len(hex_color) == 3:  # Short hex #RGB
        hex_color = ''.join([c*2 for c in hex_color])
    elif len(hex_color) != 6:
        return (0.8, 0.8, 0.8) # Default grey
    
    try:
        r = int(hex_color[0:2], 16) / 255.0
        g = int(hex_color[2:4], 16) / 255.0
        b = int(hex_color[4:6], 16) / 255.0
        return (r, g, b)
    except ValueError:
        return (0.8, 0.8, 0.8)

def parse_color_value(color_value):
    """Parse any color format and return (r, g, b, a)"""
    if not color_value:
        return (0.8, 0.8, 0.8, 1.0)
    
    # Try RGB/RGBA first
    rgb_result = parse_rgb_color(color_value)
    if rgb_result:
        return rgb_result
    
    # Try HEX
    if isinstance(color_value, str) and color_value.startswith('#'):
        rgb = hex_to_rgb(color_value)
        return (rgb[0], rgb[1], rgb[2], 1.0)
    
    # Default
    return (0.8, 0.8, 0.8, 1.0)

########################################
# Texture path resolution
########################################
def resolve_texture_path(candidate_path, search_dirs):
    """Try to resolve candidate_path to an existing file in search_dirs with flexible matching."""
    if not candidate_path:
        return None
    # FIX: Handle single-character paths that are remnants of bad JSON parsing
    if len(str(candidate_path)) <= 2:
        return None
    if os.path.isabs(candidate_path) and os.path.exists(candidate_path):
        return os.path.abspath(candidate_path)
    if os.path.exists(candidate_path):
        return os.path.abspath(candidate_path)
    basename = os.path.basename(candidate_path)
    name_no_ext, ext = os.path.splitext(basename)
    for d in search_dirs:
        try:
            cand = os.path.join(d, basename)
            if os.path.exists(cand):
                return os.path.abspath(cand)
        except Exception:
            pass
    for d in search_dirs:
        try:
            for f in os.listdir(d):
                if name_no_ext.lower() in f.lower():
                    candidate = os.path.join(d, f)
                    if os.path.isfile(candidate):
                        return os.path.abspath(candidate)
        except Exception:
            pass
    patterns = [f"**/{name_no_ext}.*", f"**/*{name_no_ext}*.*"]
    for d in search_dirs:
        try:
            for p in patterns:
                for match in glob.glob(os.path.join(d, p), recursive=True):
                    if os.path.isfile(match):
                        return os.path.abspath(match)
        except Exception:
            pass
    try:
        return os.path.abspath(candidate_path)
    except Exception:
        return candidate_path

def ensure_image_for_export(image_path):
    """Load or reuse bpy.data.images for image_path and set deterministic name/filepath."""
    if not image_path:
        return None
    try:
        image_path = os.path.abspath(image_path)
        for img in bpy.data.images:
            try:
                fp = getattr(img, "filepath", "")
                if fp:
                    try:
                        if os.path.abspath(bpy.path.abspath(fp)) == image_path:
                            img.name = os.path.basename(image_path)
                            img["z_realty_source_path"] = image_path
                            try: img.reload()
                            except Exception: pass
                            return img
                    except Exception:
                        pass
            except Exception:
                continue
        try:
            img = bpy.data.images.load(image_path, check_existing=False)
        except Exception:
            try:
                img = bpy.data.images.load(image_path, check_existing=True)
            except Exception as e:
                log(f"  ❌ ensure_image_for_export: failed to load {image_path}: {e}")
                return None
        if img:
            img.name = os.path.basename(image_path)
            img.filepath = image_path
            img["z_realty_source_path"] = image_path
            try: img.reload()
            except Exception: pass
            return img
    except Exception as e:
        log(f"  ❌ ensure_image_for_export error: {e}")
        return None

def report_material_textures(mat):
    textures = []
    if not mat or not mat.use_nodes:
        return textures
    for node in mat.node_tree.nodes:
        if node.type == 'TEX_IMAGE':
            img = getattr(node, "image", None)
            if img:
                src = img.get("z_realty_source_path") or getattr(img, "filepath", getattr(img, "name", None))
                textures.append(src)
    return textures

########################################
# COMPLETE Manual Color/Texture Detection and Application
########################################

def has_manual_changes(material_data):
    """
    Check if material has manual changes from frontend.
    Returns True if manual color or texture is specified.
    """
    if not material_data:
        return False
    
    # Check for manual color (ANY color format)
    if material_data.get('color'):
        color_val = material_data['color']
        if isinstance(color_val, str) and len(color_val.strip()) > 0:
            return True
    
    # Check for manual texture
    if material_data.get('map'):
        map_val = material_data['map']
        if isinstance(map_val, str) and len(map_val.strip()) > 2:
            return True
    
    # Check for any texture maps
    texture_map_keys = ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'bumpMap', 'specularMap', 'envMap']
    for key in texture_map_keys:
        if material_data.get(key):
            val = material_data[key]
            if isinstance(val, str) and len(val.strip()) > 2:
                return True
    
    # Check for other manual properties
    manual_props = ['roughness', 'metalness', 'opacity', 'transparent']
    for prop in manual_props:
        if prop in material_data:
            return True
    
    return False

def create_material_from_manual_changes(name, manual_data, search_dirs=None):
    """
    Create material exclusively from manual frontend changes.
    Prioritizes this over any MTL/texture downloads.
    Supports ALL color formats and PBR maps.
    """
    if search_dirs is None: 
        search_dirs = [os.getcwd()]
    
    log(f"  🎨 Creating material from MANUAL frontend changes: '{name}'")
    
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links

    # Clear default nodes
    for node in list(nodes):
        nodes.remove(node)

    # Create basic nodes
    output_node = nodes.new(type='ShaderNodeOutputMaterial')
    output_node.location = (600, 0)
    bsdf = nodes.new(type='ShaderNodeBsdfPrincipled')
    bsdf.location = (0, 0)
    links.new(bsdf.outputs['BSDF'], output_node.inputs['Surface'])

    # --- Common Texture Coordinate Setup ---
    tex_coord = nodes.new(type='ShaderNodeTexCoord')
    tex_coord.location = (-1000, 0)
    mapping = nodes.new(type='ShaderNodeMapping')
    mapping.location = (-800, 0)
    links.new(tex_coord.outputs['UV'], mapping.inputs['Vector'])

    # Apply global scale
    texture_scale_u = manual_data.get('mapScaleU', manual_data.get('texture_scale_x', 1.0))
    texture_scale_v = manual_data.get('mapScaleV', manual_data.get('texture_scale_y', 1.0))
    mapping.inputs['Scale'].default_value = (texture_scale_u, texture_scale_v, 1.0)
    log(f"    ✅ Applied scale: U={texture_scale_u}, V={texture_scale_v}")

    # --- Helper to load and link a map ---
    def apply_map(map_keys, target_socket_name, is_non_color=False, y_pos=0, is_specular=False):
        # Find the first key that exists in manual_data
        path = None
        for k in map_keys:
            if manual_data.get(k):
                path = manual_data[k]
                break
        
        if path:
            # Handle empty or invalid paths
            if not path or (isinstance(path, str) and len(path.strip()) <= 2):
                return False
                
            resolved_path = resolve_texture_path(path, search_dirs)
            if resolved_path and os.path.exists(resolved_path):
                tex_node = nodes.new(type='ShaderNodeTexImage')
                tex_node.location = (-500, y_pos)
                image = ensure_image_for_export(resolved_path)
                if image:
                    tex_node.image = image
                    if is_non_color and not is_specular:
                        image.colorspace_settings.name = 'Non-Color'
                    
                    links.new(mapping.outputs['Vector'], tex_node.inputs['Vector'])
                    
                    # Special handling for Normal Map
                    if target_socket_name == 'Normal':
                        normal_map_node = nodes.new(type='ShaderNodeNormalMap')
                        normal_map_node.location = (-250, y_pos)
                        links.new(tex_node.outputs['Color'], normal_map_node.inputs['Color'])
                        links.new(normal_map_node.outputs['Normal'], bsdf.inputs['Normal'])
                    else:
                        # Connect to appropriate socket
                        if target_socket_name in bsdf.inputs:
                            links.new(tex_node.outputs['Color'], bsdf.inputs[target_socket_name])
                        elif target_socket_name == 'Specular':
                            # Handle specular separately if needed
                            pass
                        
                    log(f"    ✅ Applied map for {target_socket_name}: {os.path.basename(resolved_path)}")
                return True
        return False

    # Track which sockets are already connected
    connected_sockets = set()

    # 1. Base Color / Map (Priority: Map > Color)
    color_val = manual_data.get('color', '')
    
    # Check if we have a texture map for base color
    has_color_map = apply_map(['map', 'baseMap', 'albedoMap', 'diffuse'], 'Base Color', 
                             is_non_color=False, y_pos=300)
    
    if has_color_map:
        connected_sockets.add('Base Color')
    elif color_val and isinstance(color_val, str) and len(color_val.strip()) > 0:
        # Parse color (handles RGB, RGBA, HEX)
        rgba_color = parse_color_value(color_val)
        bsdf.inputs['Base Color'].default_value = rgba_color
        log(f"    ✅ Applied manual color: {color_val} -> {rgba_color}")
        connected_sockets.add('Base Color')

    # 2. Roughness Map
    has_rough_map = apply_map(['roughnessMap', 'roughMap'], 'Roughness', 
                             is_non_color=True, y_pos=0)
    if has_rough_map:
        connected_sockets.add('Roughness')
    elif 'roughness' in manual_data:
        bsdf.inputs['Roughness'].default_value = float(manual_data['roughness'])
        connected_sockets.add('Roughness')

    # 3. Metallic Map
    has_metal_map = apply_map(['metalnessMap', 'metallicMap', 'metalMap'], 'Metallic', 
                             is_non_color=True, y_pos=-300)
    if has_metal_map:
        connected_sockets.add('Metallic')
    elif 'metalness' in manual_data:
        bsdf.inputs['Metallic'].default_value = float(manual_data['metalness'])
        connected_sockets.add('Metallic')

    # 4. Normal / Bump Map
    has_normal_map = apply_map(['bumpMap', 'normalMap', 'normal'], 'Normal', 
                              is_non_color=True, y_pos=-600)
    if has_normal_map:
        connected_sockets.add('Normal')

    # 5. Specular Map (if provided)
    apply_map(['specularMap', 'specular'], 'Specular', is_non_color=True, y_pos=-900, is_specular=True)

    # 6. Environment Map (if provided)
    apply_map(['envMap'], 'Emission', is_non_color=False, y_pos=-1200)

    # 7. Transparency
    opacity = manual_data.get('opacity', 1.0)
    transparent = manual_data.get('transparent', False)
    
    if float(opacity) < 1.0 or transparent:
        bsdf.inputs['Alpha'].default_value = float(opacity)
        mat.blend_method = 'BLEND'
        log(f"    ✅ Applied transparency: opacity={opacity}, transparent={transparent}")

    # If no base color was set, use default
    if 'Base Color' not in connected_sockets:
        bsdf.inputs['Base Color'].default_value = (0.8, 0.8, 0.8, 1.0)

    return mat

########################################
# Enhanced Material Builder with Manual Change Priority for ALL cases
########################################
TEXTURE_MAP_KEYWORDS = {
    'normal': 'Normal', 'normalmap': 'Normal', 'nrm': 'Normal', 'normaldx': 'Normal', 'normalgl': 'Normal', 'nx': 'Normal',
    'metallicroughness': 'PackedPBR', 'metalrough': 'PackedPBR', 'orm': 'PackedPBR',
    'basecolor': 'Base Color', 'color': 'Base Color', 'albedo': 'Base Color', 'diffuse': 'Base Color', 'diff': 'Base Color', 'kd': 'Base Color',
    'roughness': 'Roughness', 'rough': 'Roughness', 'rgh': 'Roughness',
    'metallic': 'Metallic', 'metalness': 'Metallic', 'metal': 'Metallic', 'pm': 'Metallic',
    'displacement': 'Displacement', 'disp': 'Displacement', 'height': 'Displacement', 'displacemnet': 'Displacement',
    'ao': 'Ambient Occlusion', 'occlusion': 'Ambient Occlusion', 'ambientocclusion': 'Ambient Occlusion',
    'specular': 'Specular', 'spec': 'Specular',
    'emissive': 'Emission', 'emission': 'Emission', 'ke': 'Emission',
    'alpha': 'Alpha', 'opacity': 'Alpha',
}

def create_material_from_paths(name, mat_info, is_wall_or_floor=False, search_dirs=None, manual_data=None):
    """
    Enhanced material creation that prioritizes manual frontend changes.
    Falls back to MTL/texture downloads only when no manual changes exist.
    """
    # PRIORITY 1: Check for manual changes from frontend
    if manual_data and has_manual_changes(manual_data):
        return create_material_from_manual_changes(name, manual_data, search_dirs)
    
    # PRIORITY 2: Fall back to original MTL/texture download logic
    if search_dirs is None: search_dirs = [os.getcwd()]
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links

    for n in list(nodes): nodes.remove(n)
    output_node = nodes.new(type='ShaderNodeOutputMaterial'); output_node.location = (400, 0)
    bsdf = nodes.new(type='ShaderNodeBsdfPrincipled'); bsdf.location = (0, 0)
    links.new(bsdf.outputs['BSDF'], output_node.inputs['Surface'])

    maps, props, fallback_textures, fallback_color = {}, {}, [], None
    texture_scale_u = 1.0
    texture_scale_v = 1.0
    
    if not mat_info: log(f"  - create_material_from_paths: no mat_info for material '{name}'")
    elif isinstance(mat_info, dict):
        maps = mat_info.get('maps', {})
        props = mat_info.get('props', {})
        fallback_textures = mat_info.get('textures', []) or mat_info.get('textures_list', []) or []
        fallback_color = mat_info.get('fallback_color')
        
        # Extract texture scaling parameters
        texture_scale_u = mat_info.get('mapScaleU', mat_info.get('texture_scale_x', 1.0))
        texture_scale_v = mat_info.get('mapScaleV', mat_info.get('texture_scale_y', 1.0))
        
        if 'mapScale' in mat_info:
            scale_data = mat_info.get('mapScale', {})
            if isinstance(scale_data, dict):
                texture_scale_u = scale_data.get('U', texture_scale_u)
                texture_scale_v = scale_data.get('V', texture_scale_v)
    else:
        if isinstance(mat_info, str):
            if mat_info.strip().startswith('['):
                try:
                    parsed_list = json.loads(mat_info.replace("'", '"'))
                    fallback_textures = [p for p in parsed_list if isinstance(p, str)]
                except json.JSONDecodeError:
                    log(f"  ❌ Could not parse stringified list for material '{name}': {mat_info}")
                    fallback_textures = [mat_info]
            else:
                fallback_textures = [mat_info]
        elif isinstance(mat_info, list): fallback_textures = mat_info

    mapping_node, tex_coord_node = None, None
    if is_wall_or_floor or maps or fallback_textures:
        tex_coord_node = nodes.new(type='ShaderNodeTexCoord'); tex_coord_node.location = (-1000, 200)
        mapping_node = nodes.new(type='ShaderNodeMapping'); mapping_node.location = (-800, 200)
        try:
            if is_wall_or_floor:
                mapping_node.inputs['Rotation'].default_value[2] = math.radians(90)
                mapping_node.inputs['Scale'].default_value = (4.0 * texture_scale_u, 4.0 * texture_scale_v, 4.0)
            else:
                mapping_node.inputs['Scale'].default_value = (texture_scale_u, texture_scale_v, 1.0)
            links.new(tex_coord_node.outputs['UV'], mapping_node.inputs['Vector'])
        except: pass

    used_images = []

    def create_tex_node(image_path, map_settings=None, node_y=0):
        resolved = resolve_texture_path(image_path, search_dirs)
        if not resolved or not os.path.exists(resolved):
            log(f"  ❌ Texture file missing for mat '{name}': candidate='{image_path}' resolved='{resolved}'")
            return None, None
        image = ensure_image_for_export(resolved)
        if not image: return None, None
        tex_node = nodes.new(type='ShaderNodeTexImage'); tex_node.image = image
        tex_node.location = (-400, node_y)
        used_images.append(resolved)

        if map_settings and ('scale' in map_settings or 'offset' in map_settings):
            local_mapping = nodes.new(type='ShaderNodeMapping'); local_mapping.location = (-650, node_y)
            if tex_coord_node: links.new(tex_coord_node.outputs['UV'], local_mapping.inputs['Vector'])
            if 'scale' in map_settings and map_settings['scale']: local_mapping.inputs['Scale'].default_value = (map_settings['scale'][0], map_settings['scale'][1], 1.0)
            if 'offset' in map_settings and map_settings['offset']: local_mapping.inputs['Location'].default_value = (map_settings['offset'][0], map_settings['offset'][1], 0.0)
            links.new(local_mapping.outputs['Vector'], tex_node.inputs['Vector'])
        elif mapping_node: links.new(mapping_node.outputs['Vector'], tex_node.inputs['Vector'])
        return tex_node, image

    texture_paths_to_process = []
    processed_paths = set()
    if maps:
        for channel, entries in maps.items():
            for entry in entries:
                path = entry.get('path')
                if path and path not in processed_paths:
                    texture_paths_to_process.append(path); processed_paths.add(path)

    if isinstance(fallback_textures, str):
        try:
            parsed_list = json.loads(fallback_textures.replace("'", '"'))
            if isinstance(parsed_list, list):
                fallback_textures = parsed_list
            else:
                fallback_textures = []
        except (json.JSONDecodeError, TypeError):
            log(f"  ❌ Could not parse texture list for '{name}', treating as empty.")
            fallback_textures = []

    for path in fallback_textures:
        if path and path not in processed_paths:
            texture_paths_to_process.append(path); processed_paths.add(path)

    node_y = 300

    if is_wall_or_floor and texture_paths_to_process:
        base_color_path = None
        color_keywords = ['basecolor', 'color', 'diffuse', 'albedo']

        for path in texture_paths_to_process:
            fname_lower = os.path.basename(str(path)).lower()
            if any(k in fname_lower for k in color_keywords):
                base_color_path = path
                break

        if base_color_path:
            log(f"  - Prioritizing '{os.path.basename(base_color_path)}' as Base Color for wall/floor material '{name}'.")
            tex_node, image = create_tex_node(base_color_path, None, node_y)
            if tex_node:
                if 'Base Color' in bsdf.inputs and not bsdf.inputs['Base Color'].is_linked:
                    links.new(tex_node.outputs['Color'], bsdf.inputs['Base Color'])
                node_y -= 260

            texture_paths_to_process = [p for p in texture_paths_to_process if p != base_color_path]
        else:
            log(f"  - No specific base color texture found for wall/floor '{name}', using default assignment order.")

    for path in texture_paths_to_process:
        fname_lower = os.path.basename(str(path)).lower().replace('_', '')
        chosen_map = None
        for keyword, socket in TEXTURE_MAP_KEYWORDS.items():
            if keyword in fname_lower:
                chosen_map = socket; break
        if not chosen_map: chosen_map = 'Base Color'

        tex_node, image = create_tex_node(path, None, node_y); node_y -= 260
        if not tex_node: continue

        if chosen_map == 'Normal':
            image.colorspace_settings.name = 'Non-Color'
            norm_map_node = nodes.new(type='ShaderNodeNormalMap'); norm_map_node.location = (-200, tex_node.location.y)
            links.new(tex_node.outputs['Color'], norm_map_node.inputs['Color'])
            if not bsdf.inputs['Normal'].is_linked:
                links.new(norm_map_node.outputs['Normal'], bsdf.inputs['Normal'])
        elif chosen_map == 'PackedPBR':
            image.colorspace_settings.name = 'Non-Color'
            sep_node = nodes.new(type='ShaderNodeSeparateColor'); sep_node.location = (-200, tex_node.location.y)
            links.new(tex_node.outputs['Color'], sep_node.inputs['Color'])
            if 'Metallic' in bsdf.inputs and not bsdf.inputs['Metallic'].is_linked: links.new(sep_node.outputs['Red'], bsdf.inputs['Metallic'])
            if 'Roughness' in bsdf.inputs and not bsdf.inputs['Roughness'].is_linked: links.new(sep_node.outputs['Green'], bsdf.inputs['Roughness'])
            log(f"    - Interpreted '{os.path.basename(path)}' as Packed PBR (R->Metallic, G->Roughness)")
        elif chosen_map == 'Displacement':
            image.colorspace_settings.name = 'Non-Color'
            disp_node = nodes.new(type='ShaderNodeDisplacement'); disp_node.location = (150, tex_node.location.y)
            links.new(tex_node.outputs['Color'], disp_node.inputs['Height'])
            links.new(disp_node.outputs['Displacement'], output_node.inputs['Displacement'])
            mat.cycles.displacement_method = 'DISPLACEMENT'
        elif chosen_map == 'Alpha':
            image.colorspace_settings.name = 'Non-Color'
            if not bsdf.inputs['Alpha'].is_linked: links.new(tex_node.outputs['Color'], bsdf.inputs['Alpha'])
            mat.blend_method = 'BLEND'
        else:
            target_socket = chosen_map
            if target_socket not in bsdf.inputs: target_socket = 'Base Color'
            if target_socket != 'Base Color': image.colorspace_settings.name = 'Non-Color'
            if not bsdf.inputs[target_socket].is_linked:
                links.new(tex_node.outputs['Color'], bsdf.inputs[target_socket])

    if fallback_color and not bsdf.inputs['Base Color'].is_linked:
        rgba_color = parse_color_value(fallback_color)
        bsdf.inputs['Base Color'].default_value = rgba_color
        log(f"    - Applied fallback color {fallback_color} -> {rgba_color} to material '{name}'")

    if 'Kd' in props and not bsdf.inputs['Base Color'].is_linked:
        r,g,b = props.get('Kd', (0.8,0.8,0.8)); a = props.get('d', 1.0)
        if max(r,g,b) > 1.5: r,g,b = r/255.0, g/255.0, b/255.0
        bsdf.inputs['Base Color'].default_value = (r, g, b, a)
    if not bsdf.inputs['Roughness'].is_linked:
        if 'roughness' in props: bsdf.inputs['Roughness'].default_value = float(props['roughness'])
        elif 'Ns' in props: bsdf.inputs['Roughness'].default_value = 1.0 - min(1.0, float(props['Ns']) / 1000.0)
    if 'metallic' in props and not bsdf.inputs['Metallic'].is_linked: bsdf.inputs['Metallic'].default_value = float(props['metallic'])
    if not bsdf.inputs['Alpha'].is_linked:
        alpha_val = None
        if 'd' in props: alpha_val = float(props['d'])
        elif 'Tr' in props: alpha_val = 1.0 - float(props['Tr'])
        if alpha_val is not None:
            bsdf.inputs['Alpha'].default_value = alpha_val
            if alpha_val < 0.999: mat.blend_method = 'BLEND'

    mat["z_realty_used_textures"] = json.dumps(list(set(used_images)))
    log(f"  ✅ Material created: '{name}' | images: {len(used_images)} | scale: U={texture_scale_u}, V={texture_scale_v}")
    for p in used_images: log(f"     - {p}")
    return mat

########################################
# COMPLETE Wall Material Creation with Manual Change Support
########################################

def create_wall_material_with_manual_support(line_id, line_data, search_dirs):
    """
    Create wall materials with priority for manual frontend changes.
    Now properly handles asset_urls inner/outer colors.
    """
    materials = {}
    
    # Get asset URLs data
    asset_urls = line_data.get('asset_urls', {})
    inner_asset_urls = asset_urls.get('inner', {})
    outer_asset_urls = asset_urls.get('outer', {})
    
    # Extract colors from asset_urls (these are MANUAL colors from frontend)
    inner_fallback_color = inner_asset_urls.get('fallback_color')
    outer_fallback_color = outer_asset_urls.get('fallback_color')
    
    # Extract scaling parameters
    inner_scale_u = inner_asset_urls.get('mapScaleU', inner_asset_urls.get('texture_scale_x', 1.0))
    inner_scale_v = inner_asset_urls.get('mapScaleV', inner_asset_urls.get('texture_scale_y', 1.0))
    outer_scale_u = outer_asset_urls.get('mapScaleU', outer_asset_urls.get('texture_scale_x', 1.0))
    outer_scale_v = outer_asset_urls.get('mapScaleV', outer_asset_urls.get('texture_scale_y', 1.0))
    
    # Prepare manual data for inner wall
    inner_manual_data = {}
    if inner_fallback_color and len(str(inner_fallback_color).strip()) > 0:
        inner_manual_data = {
            'color': inner_fallback_color,
            'roughness': 0.6,
            'mapScaleU': inner_scale_u,
            'mapScaleV': inner_scale_v
        }
    
    # Prepare manual data for outer wall
    outer_manual_data = {}
    if outer_fallback_color and len(str(outer_fallback_color).strip()) > 0:
        outer_manual_data = {
            'color': outer_fallback_color,
            'roughness': 0.6,
            'mapScaleU': outer_scale_u,
            'mapScaleV': outer_scale_v
        }
    
    # Check if there are any textures in asset_urls
    inner_textures = inner_asset_urls.get('textures', [])
    if isinstance(inner_textures, str):
        try:
            inner_textures = json.loads(inner_textures.replace("'", '"'))
        except:
            inner_textures = [inner_textures] if inner_textures and len(inner_textures) > 2 else []
    
    outer_textures = outer_asset_urls.get('textures', [])
    if isinstance(outer_textures, str):
        try:
            outer_textures = json.loads(outer_textures.replace("'", '"'))
        except:
            outer_textures = [outer_textures] if outer_textures and len(outer_textures) > 2 else []
    
    # If textures exist, use them instead of colors
    if inner_textures and len(inner_textures) > 0:
        inner_mat_info = {
            'textures': inner_textures,
            'mapScaleU': inner_scale_u,
            'mapScaleV': inner_scale_v
        }
        log(f"  ✨ Found texture for inner wall in line '{line_id}'. Using texture.")
    else:
        inner_mat_info = inner_manual_data
    
    if outer_textures and len(outer_textures) > 0:
        outer_mat_info = {
            'textures': outer_textures,
            'mapScaleU': outer_scale_u,
            'mapScaleV': outer_scale_v
        }
        log(f"  ✨ Found texture for outer wall in line '{line_id}'. Using texture.")
    else:
        outer_mat_info = outer_manual_data
    
    # Create materials with manual change priority
    mat_inner = create_material_from_paths(
        f"mat_{line_id}_inner", 
        inner_mat_info, 
        is_wall_or_floor=True, 
        search_dirs=search_dirs,
        manual_data=inner_manual_data if inner_manual_data else None
    )
    
    mat_outer = create_material_from_paths(
        f"mat_{line_id}_outer", 
        outer_mat_info, 
        is_wall_or_floor=True, 
        search_dirs=search_dirs,
        manual_data=outer_manual_data if outer_manual_data else None
    )
    
    if mat_inner: 
        materials[f"mat_{line_id}_inner"] = mat_inner
        if inner_manual_data:
            log(f"  🎨 Applied MANUAL inner wall material for line '{line_id}': {inner_fallback_color}")
        elif inner_textures:
            log(f"  🎨 Applied TEXTURE inner wall material for line '{line_id}'")
        else:
            log(f"  📥 Used DOWNLOADED inner wall material for line '{line_id}'")
    
    if mat_outer: 
        materials[f"mat_{line_id}_outer"] = mat_outer
        if outer_manual_data:
            log(f"  🎨 Applied MANUAL outer wall material for line '{line_id}': {outer_fallback_color}")
        elif outer_textures:
            log(f"  🎨 Applied TEXTURE outer wall material for line '{line_id}'")
        else:
            log(f"  📥 Used DOWNLOADED outer wall material for line '{line_id}'")
    
    return materials

########################################
# COMPLETE Floor/Ceiling Material Creation with Manual Change Support
########################################

def create_floor_ceiling_material_with_manual_support(area_id, area_data, surface_type, search_dirs):
    """
    Create floor or ceiling materials with priority for manual frontend changes.
    """
    # 1. Get Data Sources
    surface_properties = area_data.get(f'{surface_type}_properties', {})
    area_props = area_data.get('properties', {})
    
    # Copy props to prepare material info
    surface_mat_info = surface_properties.copy()
    
    # 2. Extract scaling parameters
    scale_u = surface_properties.get('mapScaleU', surface_properties.get('texture_scale_x', 1.0))
    scale_v = surface_properties.get('mapScaleV', surface_properties.get('texture_scale_y', 1.0))
    
    surface_mat_info['mapScaleU'] = float(scale_u)
    surface_mat_info['mapScaleV'] = float(scale_v)
    
    # 3. Check for Textures (Highest Priority)
    textures_data = surface_properties.get('textures')
    has_texture = False
    texture_list = []
    
    if textures_data:
        if isinstance(textures_data, str):
            # Try to parse JSON array
            if textures_data.strip().startswith('['):
                try:
                    parsed = json.loads(textures_data.replace("'", '"'))
                    if isinstance(parsed, list):
                        texture_list = [t for t in parsed if isinstance(t, str) and len(t.strip()) > 2]
                except:
                    # If parsing fails, check if it's a single URL
                    if len(textures_data.strip()) > 5 and ('http' in textures_data or '/' in textures_data):
                        texture_list = [textures_data]
            elif len(textures_data.strip()) > 5 and ('http' in textures_data or '/' in textures_data):
                texture_list = [textures_data]
        elif isinstance(textures_data, list):
            texture_list = [t for t in textures_data if isinstance(t, str) and len(t.strip()) > 2]
    
    has_texture = len(texture_list) > 0
    
    # 4. Check for Fallback Color (Priority 2)
    fallback_color = surface_properties.get('fallback_color')
    
    # 5. Check for Pattern/AI Color (Priority 3)
    pattern_color = area_props.get('patternColor')
    
    # 6. Prepare Manual Data based on priority
    manual_data = None
    
    if has_texture:
        log(f"  ✨ Found {len(texture_list)} texture(s) for {surface_type} in area '{area_id}'. [Priority 1: Texture]")
        log(f"     Scale X(U): {scale_u}, Y(V): {scale_v}")
        
        # Use textures in material info
        surface_mat_info['textures'] = texture_list
        surface_mat_info['props'] = {'roughness': surface_properties.get('roughness', 0.6)}
        
    elif fallback_color and len(str(fallback_color).strip()) > 0:
        manual_data = {
            'color': fallback_color,
            'roughness': surface_properties.get('roughness', 0.6),
            'mapScaleU': scale_u,
            'mapScaleV': scale_v
        }
        log(f"  🎨 Using specific fallback color for {surface_type}: {fallback_color} [Priority 2]")
        
    elif pattern_color and len(str(pattern_color).strip()) > 0:
        manual_data = {
            'color': pattern_color,
            'roughness': surface_properties.get('roughness', 0.6),
            'mapScaleU': scale_u,
            'mapScaleV': scale_v
        }
        log(f"  🎨 Using AI/Pattern color for {surface_type}: {pattern_color} [Priority 3]")
        
    else:
        # Default White (Priority 4)
        manual_data = {
            'color': '#ffffff',
            'roughness': 0.8,
            'mapScaleU': scale_u,
            'mapScaleV': scale_v
        }
        log(f"  ⚪ No color found. Using Default White for {surface_type} [Priority 4]")
    
    # 7. Create the Material
    mat = create_material_from_paths(
        f"mat_{area_id}_{surface_type}", 
        surface_mat_info, 
        is_wall_or_floor=True, 
        search_dirs=search_dirs,
        manual_data=manual_data
    )
    
    return mat

########################################
# COMPLETE Asset Material Application with Manual Change Support
########################################

def apply_materials_to_obj_with_manual_support(obj_dict, mtl_data, item_data, search_dirs, context_name=""):
    """
    Apply materials to objects with priority for manual frontend changes.
    Falls back to MTL data when no manual changes exist.
    """
    if search_dirs is None: 
        search_dirs = [os.path.join(os.getcwd(), "asset_downloads"), os.getcwd()]
    
    log(f"  Applying materials for asset context: '{context_name}'")
    
    # Get manual material data from item_data
    manual_materials_data = item_data.get('materials', {}) if item_data else {}
    
    for mat_name, obj in obj_dict.items():
        # 1. Try Exact Match
        manual_mat_data = manual_materials_data.get(mat_name)
        
        # 2. Try Prefix Match (Fix for 'wire_028149177.001' vs 'wire_028149177')
        if not manual_mat_data:
            # Check if the Blender material name starts with any key in the JSON
            # e.g., "wire_028149177.001" starts with "wire_028149177"
            for key, data in manual_materials_data.items():
                if mat_name.startswith(key) and len(key) > 0:
                    manual_mat_data = data
                    log(f"    🔄 Matched '{mat_name}' to JSON key '{key}'")
                    break
        
        # 3. Try removing suffixes like .001, .002 etc.
        if not manual_mat_data:
            base_name = re.sub(r'\.\d+$', '', mat_name)
            if base_name != mat_name:
                manual_mat_data = manual_materials_data.get(base_name)
                if manual_mat_data:
                    log(f"    🔄 Matched '{mat_name}' to JSON key '{base_name}' (removed suffix)")
        
        if manual_mat_data and has_manual_changes(manual_mat_data):
            # Apply manual material changes (HIGHEST PRIORITY)
            blender_mat = create_material_from_manual_changes(
                f"mat_{context_name}_{mat_name}_manual", 
                manual_mat_data, 
                search_dirs
            )
            obj.data.materials.append(blender_mat)
            
            # Log what was applied
            color_info = ""
            if manual_mat_data.get('color'):
                color_info = f"color: {manual_mat_data['color']}"
            elif manual_mat_data.get('map'):
                color_info = f"texture: {os.path.basename(manual_mat_data['map'])}"
            
            log(f"    🎨 Applied MANUAL material '{blender_mat.name}' to '{obj.name}' ({color_info})")
            
        else:
            # Fall back to MTL data
            mat_info = mtl_data.get(mat_name)
            if mat_info:
                blender_mat = create_material_from_paths(
                    f"mat_{context_name}_{mat_name}", 
                    mat_info, 
                    is_wall_or_floor=False, 
                    search_dirs=search_dirs
                )
                obj.data.materials.append(blender_mat)
                log(f"    📥 Applied DOWNLOADED material '{blender_mat.name}' to object '{obj.name}' from MTL data.")
            else:
                # Create a default material
                blender_mat = bpy.data.materials.new(name=f"mat_{context_name}_{mat_name}_default")
                blender_mat.use_nodes = True
                nodes = blender_mat.node_tree.nodes
                links = blender_mat.node_tree.links
                for node in list(nodes): nodes.remove(node)
                output = nodes.new('ShaderNodeOutputMaterial')
                bsdf = nodes.new('ShaderNodeBsdfPrincipled')
                links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
                bsdf.inputs['Base Color'].default_value = (0.8, 0.8, 0.8, 1.0)
                obj.data.materials.append(blender_mat)
                log(f"    ⚪ Created DEFAULT material '{blender_mat.name}' for '{obj.name}' (no data found)")

########################################
# OBJ loader & Advanced MTL parsing
########################################
def load_obj_manual(obj_path, name_prefix="ImportedObj"):
    if not os.path.exists(obj_path):
        log(f"  ❌ OBJ file not found: {obj_path}"); return {}
    verts, uvs, normals, faces_by_material = [], [], [], {'default': []}
    current_material = 'default'
    try:
        with open(obj_path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                parts = line.strip().split()
                if not parts: continue
                if parts[0] == 'v': verts.append(tuple(map(float, parts[1:4])))
                elif parts[0] == 'vt': uvs.append(tuple(map(float, parts[1:3])))
                elif parts[0] == 'vn': normals.append(tuple(map(float, parts[1:4])))
                elif parts[0] == 'usemtl':
                    current_material = parts[1]
                    if current_material not in faces_by_material: faces_by_material[current_material] = []
                elif parts[0] == 'f':
                    face = []
                    for p in parts[1:]:
                        indices = p.split('/'); indices.extend(['0'] * (3 - len(indices)))
                        try: face.append(tuple(int(i) if i else 0 for i in indices))
                        except: face.append((0,0,0))
                    faces_by_material.setdefault(current_material, []).append(face)
    except Exception as e:
        log(f"  ❌ Error reading OBJ {obj_path}: {e}"); return {}

    created_objects = {}
    for mat_name, faces in faces_by_material.items():
        if not faces: continue
        mesh_verts, mesh_faces, vert_map, mesh_uvs = [], [], {}, []
        for face in faces:
            for i in range(1, len(face) - 1):
                tri = (face[0], face[i], face[i+1])
                tri_indices = []
                for v_idx, vt_idx, vn_idx in tri:
                    key = (v_idx, vt_idx, vn_idx)
                    if key not in vert_map:
                        if v_idx <= 0 or v_idx > len(verts): continue
                        vert_map[key] = len(mesh_verts)
                        v = verts[v_idx - 1]
                        mesh_verts.append((v[0], -v[2], v[1]))
                        mesh_uvs.append(uvs[vt_idx - 1] if vt_idx and 1 <= vt_idx <= len(uvs) else None)
                    tri_indices.append(vert_map[key])
                if len(tri_indices) == 3: mesh_faces.append(tri_indices)

        if not mesh_verts: continue
        mesh = bpy.data.meshes.new(name=f"{name_prefix}_{mat_name}")
        mesh.from_pydata(mesh_verts, [], mesh_faces)
        mesh.update()
        if any(u is not None for u in mesh_uvs):
            try:
                uv_layer = mesh.uv_layers.new(name='UVMap')
                for i, loop in enumerate(mesh.loops):
                    uv = mesh_uvs[loop.vertex_index] if loop.vertex_index < len(mesh_uvs) else None
                    if uv: uv_layer.data[i].uv = (uv[0], uv[1])
            except Exception as e:
                log(f"  ❌ Could not create UV layer for '{mesh.name}': {e}")
        obj = bpy.data.objects.new(name=mesh.name, object_data=mesh)
        bpy.context.collection.objects.link(obj)
        created_objects[mat_name] = obj
    log(f"  ✅ Imported '{obj_path}' | created {len(created_objects)} mesh object(s)")
    return created_objects


def parse_mtl(mtl_path, search_dirs=None):
    materials = {}
    current_mat_name = None
    if search_dirs is None:
        search_dirs = [os.path.dirname(mtl_path) if mtl_path else os.getcwd(), os.path.join(os.getcwd(), "asset_downloads"), os.getcwd()]
    if not os.path.exists(mtl_path):
        log(f"  ❌ MTL file not found: {mtl_path}"); return {}

    texture_map_keys = ['map_Kd', 'map_Ks', 'map_Ka', 'map_Bump', 'bump', 'map_d', 'map_Pr', 'map_Pm', 'map_Ke', 'map_bump', 'map_disp', 'map_Disp']

    try:
        with open(mtl_path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'): continue
                parts = line.split()
                key = parts[0]
                if key == 'newmtl':
                    current_mat_name = parts[1]
                    materials[current_mat_name] = {'maps': {}, 'props': {}, 'textures': []}
                    continue
                if not current_mat_name: continue
                mat_entry = materials[current_mat_name]

                if key in ('Kd', 'Ks', 'Ka', 'Ke'):
                    try: mat_entry['props'][key] = tuple(float(x) for x in parts[1:4])
                    except: pass
                elif key in ('Ns', 'd', 'Tr', 'Ni', 'metallic', 'roughness', 'specular'):
                    try: mat_entry['props'][key.lower()] = float(parts[1])
                    except: pass
                elif key in texture_map_keys or key.startswith('map_') or key in ('bump', 'disp'):
                    tokens = parts[1:]; flags = {}; filename = None
                    i = 0
                    while i < len(tokens):
                        t = tokens[i]
                        if t == '-s' and i+2 < len(tokens):
                            try: flags['scale'] = (float(tokens[i+1]), float(tokens[i+2])); i += 3; continue
                            except: pass
                        elif t == '-o' and i+2 < len(tokens):
                            try: flags['offset'] = (float(tokens[i+1]), float(tokens[i+2])); i += 3; continue
                            except: pass
                        elif not t.startswith('-'): filename = t
                        i += 1

                    if filename:
                        filename = filename.strip('\"\'')
                        resolved = resolve_texture_path(filename, search_dirs)
                        channel_name = key.replace('map_', '').replace('Map_', '').strip()
                        map_data = {'path': filename, 'resolved': resolved, **flags}
                        mat_entry['maps'].setdefault(channel_name, []).append(map_data)
                        if resolved: mat_entry['textures'].append(resolved)
    except Exception as e:
        log(f"  ❌ Error parsing MTL {mtl_path}: {e}")
    return materials

########################################
# Ceiling creation with Manual Change Support
########################################

def create_central_light_for_area(area_id, area, vertices, ceiling_height=2.7):
    """
    Creates a central ceiling light for an area with 10cm gap from ceiling.
    """
    try:
        log(f"  Creating central light for area: {area_id}")
        
        scaled_area_verts = [{'x': vertices[vid]['x'] * 0.01, 'y': vertices[vid]['y'] * 0.01} for vid in area['vertices']]
        
        xs = [v['x'] for v in scaled_area_verts]
        ys = [v['y'] for v in scaled_area_verts]
        
        center_x = sum(xs) / len(xs)
        center_y = sum(ys) / len(ys)
        
        width = max(xs) - min(xs)
        depth = max(ys) - min(ys)
        
        light_height = ceiling_height - 0.10
        
        light_data = bpy.data.lights.new(name=f"CentralLight_{area_id}", type='AREA')
        light_data.energy = 160
        light_data.color = (1.0, 1.0, 1.0)
        light_data.size = max(width, depth) * 0.7
        
        light_obj = bpy.data.objects.new(name=f"CentralLight_{area_id}", object_data=light_data)
        bpy.context.collection.objects.link(light_obj)
        
        light_obj.location = (center_x, center_y, light_height)
        light_obj.rotation_euler = (0, 0, 0)
        
        log(f"  ✅ Created central light for area '{area_id}'")
        
        return light_obj
        
    except Exception as e:
        log(f"  ❌ Error creating central light for area '{area_id}': {e}")
        return None

def create_ceiling_for_area(area_id, area, vertices, search_dirs, ceiling_height=2.7):
    """
    Creates a ceiling for an area with manual change support.
    """
    try:
        log(f"  Creating ceiling for area: {area_id}")
        
        scaled_area_verts = [{'x': vertices[vid]['x'] * 0.01, 'y': vertices[vid]['y'] * 0.01} for vid in area['vertices']]
        
        # Create ceiling material with manual change support
        ceiling_mat = create_floor_ceiling_material_with_manual_support(
            area_id, area, 'ceiling', search_dirs
        )
        
        if not ceiling_mat:
            # Fallback to white material
            ceiling_mat = bpy.data.materials.new(name=f"mat_{area_id}_ceiling_fallback")
            ceiling_mat.use_nodes = True
            nodes = ceiling_mat.node_tree.nodes
            links = ceiling_mat.node_tree.links
            for node in list(nodes): nodes.remove(node)
            output = nodes.new('ShaderNodeOutputMaterial')
            bsdf = nodes.new('ShaderNodeBsdfPrincipled')
            links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
            bsdf.inputs['Base Color'].default_value = (1.0, 1.0, 1.0, 1.0)
        
        mesh = bpy.data.meshes.new(f"Ceiling_{area_id}")
        obj = bpy.data.objects.new(f"Ceiling_{area_id}", mesh)
        bpy.context.collection.objects.link(obj)
        
        verts = [(v['x'], v['y'], ceiling_height) for v in scaled_area_verts]
        # Ensure winding is correct for normals pointing down
        mesh.from_pydata(verts, [], [list(range(len(verts)))])
        mesh.update()
        
        # Check normal direction and flip if necessary
        if mesh.polygons[0].normal.z > 0: # If pointing up
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.flip_normals()
            bpy.ops.object.mode_set(mode='OBJECT')

        # IMPROVED UV MAPPING: Use Metric World Scale
        bm = bmesh.new()
        bm.from_mesh(mesh)
        try: 
            uv_layer = bm.loops.layers.uv.new("UVMap")
        except: 
            uv_layer = bm.loops.layers.uv.active
        
        # Get texture scaling from properties
        surf_props = area.get('ceiling_properties', {})
        tex_scale_u = surf_props.get('mapScaleU', surf_props.get('texture_scale_x', 1.0))
        tex_scale_v = surf_props.get('mapScaleV', surf_props.get('texture_scale_y', 1.0))
        
        # Apply metric mapping (1 unit = 1 meter)
        for face in bm.faces:
            for loop in face.loops:
                # Use actual world coordinates for UVs
                u = loop.vert.co.x * tex_scale_u
                v = loop.vert.co.y * tex_scale_v
                loop[uv_layer].uv = (u, v)
        
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
        
        if ceiling_mat:
            obj.data.materials.append(ceiling_mat)
        
        light_obj = create_central_light_for_area(area_id, area, vertices, ceiling_height)
        
        log(f"  ✅ Created ceiling for area '{area_id}' at height {ceiling_height}")
        return obj, light_obj
        
    except Exception as e:
        log(f"  ❌ Error creating ceiling for area '{area_id}': {e}")
        return None, None

def create_all_ceilings(areas, vertices, search_dirs):
    """
    Creates ceilings for all areas in the floor plan with central lights.
    """
    log("Creating ceilings for all areas...")
    ceiling_objects = []
    light_objects = []
    
    for area_id, area in areas.items():
        ceiling_obj, light_obj = create_ceiling_for_area(area_id, area, vertices, search_dirs)
        if ceiling_obj:
            ceiling_objects.append(ceiling_obj)
        if light_obj:
            light_objects.append(light_obj)
    
    log(f"✅ Created {len(ceiling_objects)} ceiling(s) with {len(light_objects)} central light(s)")
    return ceiling_objects, light_objects

########################################
# Lighting functions
########################################

def create_sunlight():
    """
    Creates a sunlight source for realistic outdoor illumination.
    """
    try:
        log("Creating sunlight source...")
        
        light_data = bpy.data.lights.new(name="Sunlight", type='SUN')
        light_data.energy = 5.0
        light_data.color = (1.0, 0.95, 0.9)
        
        light_obj = bpy.data.objects.new(name="Sunlight", object_data=light_data)
        bpy.context.collection.objects.link(light_obj)
        
        light_obj.location = (10.0, 10.0, 15.0)
        light_obj.rotation_euler = (math.radians(45), 0, math.radians(45))
        
        log("  ✅ Created sunlight source")
        return light_obj
        
    except Exception as e:
        log(f"  ❌ Error creating sunlight: {e}")
        return None

def create_180w_central_light():
    """
    Creates a powerful 180W central light for overall scene illumination.
    """
    try:
        log("Creating 180W central light...")
        
        scene_center = Vector((0, 0, 0))
        scene_size = 10.0
        
        try:
            min_coord = Vector((float('inf'), float('inf'), float('inf')))
            max_coord = Vector((float('-inf'), float('-inf'), float('-inf')))
            
            for obj in bpy.context.scene.objects:
                if obj.type == 'MESH':
                    world_vertices = [obj.matrix_world @ Vector(v) for v in obj.bound_box]
                    for v in world_vertices:
                        min_coord.x = min(min_coord.x, v.x)
                        min_coord.y = min(min_coord.y, v.y)
                        min_coord.z = min(min_coord.z, v.z)
                        max_coord.x = max(max_coord.x, v.x)
                        max_coord.y = max(max_coord.y, v.y)
                        max_coord.z = max(max_coord.z, v.z)
            
            if min_coord.x != float('inf'):
                scene_center = (min_coord + max_coord) / 2
                scene_size = max((max_coord - min_coord).length(), 10.0)
        except:
            pass
        
        light_height = scene_center.z + scene_size * 0.8
        
        light_data = bpy.data.lights.new(name="CentralLight_180W", type='POINT')
        light_data.energy = 180
        light_data.color = (1.0, 1.0, 1.0)
        light_data.shadow_soft_size = 2.0
        
        light_obj = bpy.data.objects.new(name="CentralLight_180W", object_data=light_data)
        bpy.context.collection.objects.link(light_obj)
        
        light_obj.location = (scene_center.x, scene_center.y, light_height)
        
        log("  ✅ Created 180W central light")
        return light_obj
        
    except Exception as e:
        log(f"  ❌ Error creating 180W central light: {e}")
        return None

########################################
# Global texture inference for untextured materials
########################################
ROLE_PATTERNS = {
    "basecolor": ["_diff", "_color", "_basecolor", "basecolor", "_albedo", "albedo", "diff"],
    "normal": ["_normalgl", "_normaldx", "_normal", "_nrm"],
    "roughness": ["_roughness", "_rough"],
    "metallic": ["_metallic", "_metal"],
    "ao": ["_ao", "ambientocclusion", "_ao_"],
    "displacement": ["_disp", "_displacement", "_height"]
}

def build_asset_index(root):
    index = {}
    if not os.path.isdir(root):
        return index
    for dirpath, dirs, files in os.walk(root):
        for f in files:
            name_noext = os.path.splitext(f.lower())[0]
            index.setdefault(name_noext, []).append(os.path.join(dirpath, f))
    return index

def find_texture_by_role(index, mat_name, role):
    mat_key = re.sub(r'[^a-z0-9]', '_', mat_name.lower())
    patterns = ROLE_PATTERNS.get(role, [])
    for p in patterns:
        candidate_key = mat_key + p
        if candidate_key in index: return index[candidate_key][0]
    for key, paths in index.items():
        if mat_key in key:
            for p in patterns:
                if p in key: return paths[0]
    return None

def assign_missing_textures_global(search_dirs):
    assets_dir = os.path.join(os.getcwd(), "asset_downloads")
    if assets_dir not in search_dirs: search_dirs.append(assets_dir)
    index = build_asset_index(assets_dir)
    log(f"Built global asset index with {len(index)} keys from: {assets_dir}")

    for mat in list(bpy.data.materials):
        if report_material_textures(mat): continue

        log(f"Attempting global texture inference for material '{mat.name}'")
        candidates = {
            "basecolor": find_texture_by_role(index, mat.name, "basecolor"),
            "normal": find_texture_by_role(index, mat.name, "normal"),
            "roughness": find_texture_by_role(index, mat.name, "roughness"),
            "metallic": find_texture_by_role(index, mat.name, "metallic"),
            "ao": find_texture_by_role(index, mat.name, "ao"),
            "displacement": find_texture_by_role(index, mat.name, "displacement"),
        }
        texture_paths = [p for p in candidates.values() if p]

        if not texture_paths:
            log(f"  ↧ No candidate textures found for '{mat.name}' in global index.")
            continue

        new_mat = create_material_from_paths(f"{mat.name}_inferred", texture_paths, is_wall_or_floor=False, search_dirs=search_dirs)

        for obj in bpy.context.scene.objects:
            if obj.type == 'MESH':
                for i, m in enumerate(obj.data.materials):
                    if m == mat:
                        obj.data.materials[i] = new_mat

        try: bpy.data.materials.remove(mat)
        except: pass
        log(f"  ✅ Replaced '{mat.name}' with inferred material '{new_mat.name}' using {len(texture_paths)} textures.")

########################################
# Main conversion flow with COMPLETE Manual Change Priority
########################################
def main():
    try:
        args = sys.argv[sys.argv.index("--") + 1:]
        input_json_path, output_glb_path = args[0], args[1]
    except (ValueError, IndexError):
        print("Usage: blender --background --python blender_converter.py -- <input.json> <output.glb>")
        sys.exit(1)

    log(f"Blender converter started. Input JSON: {input_json_path} -> Output GLB: {output_glb_path}")

    with open(input_json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    clear_scene()
    SCALE = 0.01
    asset_download_dir = os.path.join(os.getcwd(), "asset_downloads")
    search_dirs = [asset_download_dir, os.getcwd()]

    # --- ROBUST DATA ACCESS LOGIC ---
    floor_plan_data = None
    if 'floor_plan_data' in data:
        log("Found 'floor_plan_data' key. Parsing its content.")
        floor_plan_data_str = data.get('floor_plan_data')
        try:
            floor_plan_data = json.loads(floor_plan_data_str)
        except (json.JSONDecodeError, TypeError):
            log(f"Error: Could not parse the string content of 'floor_plan_data'. Value was: {floor_plan_data_str}")
            sys.exit(1)
    elif 'layers' in data and 'unit' in data:
        log("Found 'layers' key at the root. Assuming this is the floor plan data.")
        floor_plan_data = data
    else:
        log("Error: Could not find 'floor_plan_data' or a valid 'layers' structure in the input JSON.")
        sys.exit(1)

    layer = floor_plan_data.get('layers', {}).get('layer-1', {})
    vertices, lines, areas, items, holes = (layer.get(k, {}) for k in ['vertices', 'lines', 'areas', 'items', 'holes'])
    log(f"Parsed input: vertices={len(vertices)} lines={len(lines)} areas={len(areas)} items={len(items)} holes={len(holes)}")

    # --- STEP 1: Pre-create all wall materials with COMPLETE MANUAL CHANGE SUPPORT ---
    log("Pre-creating wall materials with COMPLETE MANUAL CHANGE SUPPORT...")
    materials_map = {}
    for line_id, line in lines.items():
        try:
            line_materials = create_wall_material_with_manual_support(line_id, line, search_dirs)
            materials_map.update(line_materials)
        except Exception as e:
            log(f"  ❌ Could not create material for wall '{line_id}': {e}")

    # --- STEP 2: Build all walls and cut all holes using the advanced builder ---
    wall_objects = wall_builder.build_architecture(
        lines, vertices, holes, areas, materials_map, SCALE
    )

    # --- STEP 3: Create Floors with COMPLETE MANUAL CHANGE SUPPORT ---
    log("Creating floors with COMPLETE MANUAL CHANGE SUPPORT...")
    for area_id, area in areas.items():
        try:
            scaled_area_verts = [{'x': vertices[vid]['x'] * SCALE, 'y': vertices[vid]['y'] * SCALE} for vid in area['vertices']]
            
            # Create floor material with manual change support
            floor_mat = create_floor_ceiling_material_with_manual_support(
                area_id, area, 'floor', search_dirs
            )
            
            if not floor_mat:
                # Fallback material
                floor_mat = bpy.data.materials.new(name=f"mat_{area_id}_floor_fallback")
                floor_mat.use_nodes = True
                nodes = floor_mat.node_tree.nodes
                links = floor_mat.node_tree.links
                for node in list(nodes): nodes.remove(node)
                output = nodes.new('ShaderNodeOutputMaterial')
                bsdf = nodes.new('ShaderNodeBsdfPrincipled')
                links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
                bsdf.inputs['Base Color'].default_value = (0.8, 0.8, 0.8, 1.0)
            
            # Create mesh manually with proper UVs
            create_polygon_mesh(f"Floor_{area_id}", scaled_area_verts, floor_mat, 0, area.get('floor_properties', {}))
        except Exception as e: 
            log(f"  ❌ Error creating floor '{area_id}': {e}")

    # --- STEP 4: Create Ceilings with COMPLETE MANUAL CHANGE SUPPORT AND CENTRAL LIGHTS ---
    log("Creating ceilings for all areas with COMPLETE MANUAL CHANGE SUPPORT and central lights...")
    ceiling_objects, light_objects = create_all_ceilings(areas, vertices, search_dirs)

    # --- STEP 5: Create Sunlight for realistic outdoor illumination ---
    log("Creating sunlight source...")
    sunlight_obj = create_sunlight()

    # --- STEP 6: Create 180W Central Light for overall scene illumination ---
    log("Creating 180W central light...")
    central_light_180w_obj = create_180w_central_light()

    # --- STEP 7: Place Hole Assets (Doors/Windows) with COMPLETE MANUAL CHANGE SUPPORT ---
    for hole_id, hole in holes.items():
        try:
            line_id = hole.get('line')
            if line_id not in wall_objects: continue

            asset_urls = hole.get('asset_urls', {});
            obj_path = asset_urls.get('OBJ_File_URL');
            mtl_path = asset_urls.get('MTL_File_URL')

            if obj_path and os.path.exists(obj_path):
                line_data = lines[line_id]
                v1, v2 = vertices[line_data['vertices'][0]], vertices[line_data['vertices'][1]]
                line_vec = Vector((v2['x'] - v1['x'], v2['y'] - v1['y'], 0))
                mid_point = Vector((v1['x'], v1['y'], 0)) + (line_vec * hole.get('offset', 0.5))
                wall_angle = math.atan2(line_vec.y, line_vec.x)

                imported_objs = load_obj_manual(obj_path, name_prefix=hole_id)
                mtl_data = parse_mtl(mtl_path, search_dirs) if mtl_path and os.path.exists(mtl_path) else {}
                
                # Apply materials with COMPLETE MANUAL CHANGE SUPPORT
                apply_materials_to_obj_with_manual_support(
                    imported_objs, mtl_data, hole, search_dirs, context_name=hole_id
                )

                parent = bpy.data.objects.new(f"{hole_id}_parent", None); bpy.context.collection.objects.link(parent)
                for obj in imported_objs.values(): obj.parent = parent

                props = hole.get('properties', {})
                target_w = props.get('width', {}).get('length', 100) * SCALE
                target_h = props.get('height', {}).get('length', 100) * SCALE
                target_d = line_data['properties']['thickness']['length'] * SCALE

                min_c, max_c = get_hierarchy_bbox(parent); dims = max_c - min_c
                scale = Vector((target_w / dims.x if dims.x else 1, target_d / dims.y if dims.y else 1, target_h / dims.z if dims.z else 1))
                z_offset = min_c.z * scale.z

                parent.location = (mid_point.x * SCALE, mid_point.y * SCALE, props.get('altitude', {}).get('length', 0) * SCALE - z_offset)
                parent.rotation_euler = (0, 0, wall_angle + (math.pi if not asset_is_excluded_from_flip(hole_id, obj_path) else 0))
                parent.scale = scale
                log(f"  ✅ Placed hole asset '{hole_id}'")
        except Exception as e:
            log(f"  ❌ Error placing asset for hole '{hole_id}': {e}")

    # --- STEP 8: Place Item Assets with COMPLETE MANUAL CHANGE SUPPORT ---
    for item_id, item in items.items():
        try:
            if not isinstance(item, dict):
                log(f"  ❌ Item '{item_id}' has invalid data format. Skipping.")
                continue

            obj_path = item.get('asset_urls', {}).get('OBJ_File_URL'); mtl_path = item.get('asset_urls', {}).get('MTL_File_URL')
            if obj_path and os.path.exists(obj_path):
                imported_objs = load_obj_manual(obj_path, name_prefix=item_id)
                mtl_data = parse_mtl(mtl_path, search_dirs) if mtl_path and os.path.exists(mtl_path) else {}
                
                # Apply materials with COMPLETE MANUAL CHANGE SUPPORT
                apply_materials_to_obj_with_manual_support(
                    imported_objs, mtl_data, item, search_dirs, context_name=item_id
                )

                parent = bpy.data.objects.new(f"{item_id}_parent", None); bpy.context.collection.objects.link(parent)
                for obj in imported_objs.values(): obj.parent = parent

                props = item.get('properties', {})
                if not isinstance(props, dict):
                     log(f"  ❌ Item '{item_id}' has invalid properties format. Using default dimensions.")
                     props = {}

                target_w = props.get('width', {}).get('length', 100) * SCALE
                target_d = props.get('depth', {}).get('length', 100) * SCALE
                target_h = props.get('height', {}).get('length', 100) * SCALE
                min_c, max_c = get_hierarchy_bbox(parent); dims = max_c - min_c
                scale = Vector((target_w / dims.x if dims.x else 1, target_d / dims.y if dims.y else 1, target_h / dims.z if dims.z else 1))
                z_offset = min_c.z * scale.z
                parent.location = (item.get('x', 0) * SCALE, item.get('y', 0) * SCALE, (props.get('altitude', {}).get('length', 0) * SCALE) - z_offset)
                parent.rotation_euler.z = math.radians(item.get('rotation', 0)) + (math.pi if not asset_is_excluded_from_flip(item_id, obj_path) else 0)
                parent.scale = scale
                log(f"  ✅ Placed item asset '{item_id}'")
        except Exception as e: 
            log(f"  ❌ Error processing item '{item_id}': {e}")

    # --- Final Scene Adjustments and Export ---
    log("Applying global Y-axis mirror to correct coordinate system.")
    scene_root = bpy.data.objects.new("SceneRoot", None); bpy.context.collection.objects.link(scene_root)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in bpy.context.scene.objects:
        if obj.parent is None and obj != scene_root: obj.select_set(True)
    if bpy.context.selected_objects:
        bpy.context.view_layer.objects.active = scene_root
        bpy.ops.object.parent_set(type='OBJECT', keep_transform=True)
    scene_root.scale.y = -1.0

    log("\n=== FINAL ASSET / MESH REPORT ===")
    mesh_count = sum(1 for obj in bpy.context.scene.objects if obj.type == 'MESH')
    light_count = sum(1 for obj in bpy.context.scene.objects if obj.type == 'LIGHT')
    log(f"Total meshes in scene: {mesh_count}")
    log(f"Total lights in scene: {light_count}")
    for m in bpy.data.materials:
        texs = report_material_textures(m)
        log(f"Material: '{m.name}' | Textures used: {len(texs)}")
        for t in texs: log(f"  - {t}")

    log("\nEnsuring all images are properly linked for export...")
    for img in list(bpy.data.images):
        src = img.get("z_realty_source_path")
        if src and os.path.exists(src):
            img.filepath = src; img.name = os.path.basename(src)
            try: img.reload()
            except: pass
        log(f"  Image: '{img.name}' -> '{getattr(img, 'filepath', 'Packed')}'")

    log("\nAttempting to assign textures for materials with no image maps...")
    try:
        assign_missing_textures_global(search_dirs)
    except Exception as e:
        log(f"  ❌ Global texture assignment step failed: {e}")

    log(f"\nExporting scene to GLB: {output_glb_path}")
    try:
        bpy.ops.export_scene.gltf(filepath=output_glb_path, export_format='GLB', export_apply=True, export_image_format='AUTO')
        log("Export complete.")
    except Exception as e:
        log(f"  ❌ Export failed: {e}"); write_log_file(output_glb_path); raise

    write_log_file(output_glb_path)
    log("Blender converter finished successfully.")

########################################
# Helper functions
########################################
def clear_scene():
    if bpy.context.active_object and bpy.context.active_object.mode == 'EDIT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    for block in list(bpy.data.meshes):
        try: bpy.data.meshes.remove(block)
        except Exception: pass
    for block in list(bpy.data.materials):
        try: bpy.data.materials.remove(block)
        except Exception: pass
    for block in list(bpy.data.lights):
        try: bpy.data.lights.remove(block)
        except Exception: pass
    # keep images, we will manage them

def create_polygon_mesh(name, vertices, material, z_offset=0.0, props=None):
    mesh = bpy.data.meshes.new(name); obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    verts = [(v['x'], v['y'], z_offset) for v in vertices]
    
    mesh.from_pydata(verts, [], [list(range(len(verts)))])
    mesh.update()
    
    # Ensure normals point up
    if mesh.polygons[0].normal.z < 0:
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.flip_normals()
        bpy.ops.object.mode_set(mode='OBJECT')

    bm = bmesh.new(); bm.from_mesh(mesh)
    try: uv_layer = bm.loops.layers.uv.new("UVMap")
    except: uv_layer = bm.loops.layers.uv.active
    
    # IMPROVED UV MAPPING: Metric Scale
    tex_scale_u = 1.0
    tex_scale_v = 1.0
    if props:
        tex_scale_u = props.get('mapScaleU', props.get('texture_scale_x', 1.0))
        tex_scale_v = props.get('mapScaleV', props.get('texture_scale_y', 1.0))

    for face in bm.faces:
        for loop in face.loops:
            u = loop.vert.co.x * tex_scale_u
            v = loop.vert.co.y * tex_scale_v
            loop[uv_layer].uv = (u, v)
            
    bm.to_mesh(mesh); bm.free(); mesh.update()
    if material: obj.data.materials.append(material)
    log(f"  ✅ Created polygon mesh '{name}'")
    return obj

def asset_is_excluded_from_flip(identifier=None, file_path=None):
    s = ((identifier or "") + (os.path.basename(file_path or ""))).lower()
    return any(kw in s for kw in ("door", "wall", "floor"))

def get_hierarchy_bbox(parent_obj):
    min_c, max_c = Vector((float('inf'),)*3), Vector((float('-inf'),)*3)
    objects = [o for o in parent_obj.children_recursive if o.type == 'MESH']
    if parent_obj.type == 'MESH': objects.append(parent_obj)
    if not objects: return Vector((0,)*3), Vector((0,)*3)
    for obj in objects:
        matrix = obj.matrix_world
        for corner_local in obj.bound_box:
            cw = matrix @ Vector(corner_local)
            min_c.x, min_c.y, min_c.z = min(min_c.x, cw.x), min(min_c.y, cw.y), min(min_c.z, cw.z)
            max_c.x, max_c.y, max_c.z = max(max_c.x, cw.x), max(max_c.y, cw.y), max(max_c.z, cw.z)
    return (Vector((0,)*3), Vector((0,)*3)) if float('inf') in min_c else (min_c, max_c)

########################################
# Entry point
########################################
if __name__ == "__main__":
    main()