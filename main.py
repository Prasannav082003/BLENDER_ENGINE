# filename: main.py
from fastapi import FastAPI, HTTPException, BackgroundTasks, Query, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel
from typing import Optional, List, Set, Dict, Any
import os
import json
import uuid
import subprocess
import requests
import tempfile
from urllib.parse import urlparse
from datetime import datetime
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import shlex
import logging
from logging.handlers import RotatingFileHandler

# --- APP INITIALIZATION ---
app = FastAPI(title="Z_Realty 4K Render Backend")

# --- CONFIGURATION ---
BLENDER_EXECUTABLE_PATH = r"C:/Program Files/Blender Foundation/Blender 4.4/blender.exe"
CONVERTER_SCRIPT_PATH = "blender_converter.py"
APPLY_CAMERA_SCRIPT_PATH = "blender_apply_camera_script.py"
RENDERER_SCRIPT_PATH = "blender_renderer.py"

ASSET_DOWNLOAD_DIR = "asset_downloads"
GLB_OUTPUT_DIR = "output_glb"
RENDER_OUTPUT_DIR = "output_renders"
RUNTIME_DIR = os.path.join(tempfile.gettempdir(), "zrealty_backend_runtime")
RENDER_LOGS_DIR = "render_logs"

# --- CREATE DIRECTORIES ---
os.makedirs(ASSET_DOWNLOAD_DIR, exist_ok=True)
os.makedirs(GLB_OUTPUT_DIR, exist_ok=True)
os.makedirs(RENDER_OUTPUT_DIR, exist_ok=True)
os.makedirs(RUNTIME_DIR, exist_ok=True)
os.makedirs(RENDER_LOGS_DIR, exist_ok=True)  # Create logs directory

# --- API & TOKENS ---
SAS_TOKEN = os.getenv("AZURE_SAS_TOKEN", "sv=2024-11-04&ss=bfqt&srt=sco&sp=rwdlacupiytfx&se=2026-11-18T20:34:53Z&st=2025-09-12T12:19:53Z&spr=https,http&sig=KNQs7rhe81AeQfnd%2BS4QMPWWo55VbNICTufFVYe5KhA%3D")
UPLOAD_API_URL = os.getenv("UPLOAD_API_URL", "http://216.48.182.24:4050/api/v1/Project/UploadProjectGallery")

# --- CONSOLE COLORS ---
COLOR_RED = "\033[91m"
COLOR_GREEN = "\033[92m"
COLOR_YELLOW = "\033[93m"
COLOR_BLUE = "\033[94m"
COLOR_RESET = "\033[0m"

# --- CORS MIDDLEWARE ---
origins = [
    "http://localhost:3000",
    "http://localhost:3001",
    "http://localhost:3002",
    "http://127.0.0.1:8005",
    "http://127.0.0.1:8006",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- LOGGING SETUP ---
def setup_render_logger(job_id: str) -> logging.Logger:
    """Creates a dedicated logger for each render job."""
    logger = logging.getLogger(f"render_{job_id}")
    logger.setLevel(logging.DEBUG)
    
    # Remove existing handlers to avoid duplication
    logger.handlers.clear()
    
    # Create log file with job ID
    log_file = os.path.join(RENDER_LOGS_DIR, f"{job_id}.log")
    
    # File handler for detailed logs
    file_handler = RotatingFileHandler(
        log_file, 
        maxBytes=10*1024*1024,  # 10 MB
        backupCount=5,
        encoding='utf-8'
    )
    file_handler.setLevel(logging.DEBUG)
    
    # Formatter for file logs
    file_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_formatter)
    
    logger.addHandler(file_handler)
    
    return logger

def log_render_start(logger: logging.Logger, job_id: str, project_id: int, gallery_id: int, payload: Dict[str, Any]):
    """Logs render job start details."""
    logger.info("=" * 80)
    logger.info("RENDER JOB STARTED")
    logger.info("=" * 80)
    logger.info(f"Job ID: {job_id}")
    logger.info(f"Project ID: {project_id}")
    logger.info(f"Gallery ID: {gallery_id}")
    logger.info(f"Start Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"Render Quality: {payload.get('render_quality', 'Unknown')}")
    logger.info(f"FOV: {payload.get('fov', 60.0)}")
    logger.info(f"Aspect Ratio: {payload.get('aspect_ratio', 'Unknown')}")
    logger.info(f"HDRI: {payload.get('hdri_filename', 'Not specified')}")
    logger.info("-" * 80)

def log_render_step(logger: logging.Logger, step_num: int, total_steps: int, step_name: str, details: str = ""):
    """Logs a render step with timing information."""
    logger.info(f"STEP {step_num}/{total_steps}: {step_name}")
    logger.info(f"Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    if details:
        logger.info(f"Details: {details}")
    logger.info("-" * 40)

def log_asset_download(logger: logging.Logger, url: str, local_path: str, duration: float, status: str):
    """Logs asset download details."""
    logger.info(f"Asset Download: {os.path.basename(url)}")
    logger.info(f"  Status: {status}")
    logger.info(f"  Local Path: {local_path}")
    logger.info(f"  Duration: {duration:.2f}s")

def log_texture_info(logger: logging.Logger, element_type: str, element_id: str, texture_data: Dict[str, Any]):
    """Logs texture application details."""
    logger.info(f"Texture Application - {element_type}: {element_id}")
    logger.info(f"  Scale X: {texture_data.get('scale_x', 1.0)}")
    logger.info(f"  Scale Y: {texture_data.get('scale_y', 1.0)}")
    logger.info(f"  Offset X: {texture_data.get('offset_x', 0.0)}")
    logger.info(f"  Offset Y: {texture_data.get('offset_y', 0.0)}")
    logger.info(f"  Rotation: {texture_data.get('rotation', 0.0)}")
    if texture_data.get('texture_path'):
        logger.info(f"  Texture File: {os.path.basename(texture_data['texture_path'])}")

def log_blender_command(logger: logging.Logger, command: List[str], output_path: str = ""):
    """Logs Blender command execution."""
    logger.info(f"Blender Command: {' '.join(command)}")
    if output_path:
        logger.info(f"Output Path: {output_path}")

def log_blender_output(logger: logging.Logger, stdout: str, stderr: str = ""):
    """Logs Blender output."""
    if stdout:
        logger.debug(f"Blender STDOUT:\n{stdout}")
    if stderr:
        logger.warning(f"Blender STDERR:\n{stderr}")

def log_upload_attempt(logger: logging.Logger, image_path: str, blob_url: str, status_code: int, response_text: str = ""):
    """Logs upload attempt details."""
    logger.info(f"Upload Attempt: {os.path.basename(image_path)}")
    logger.info(f"  Blob URL: {blob_url}")
    logger.info(f"  Status Code: {status_code}")
    if response_text:
        logger.info(f"  Response: {response_text}")

def log_render_summary(logger: logging.Logger, job_id: str, start_time: float, end_time: float, 
                      success: bool, status: str, details: Dict[str, Any]):
    """Logs final render summary."""
    total_time = end_time - start_time
    logger.info("=" * 80)
    logger.info("RENDER JOB SUMMARY")
    logger.info("=" * 80)
    logger.info(f"Job ID: {job_id}")
    logger.info(f"Status: {'SUCCESS' if success else 'FAILED'}")
    logger.info(f"Overall Status: {status}")
    logger.info(f"Start Time: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(start_time))}")
    logger.info(f"End Time: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(end_time))}")
    logger.info(f"Total Duration: {total_time:.2f} seconds")
    logger.info(f"Render Quality: {details.get('render_quality', 'Unknown')}")
    logger.info(f"Final Image Path: {details.get('image_path', 'N/A')}")
    logger.info(f"Uploaded URL: {details.get('uploaded_url', 'N/A')}")
    logger.info(f"Project ID: {details.get('project_id', 'N/A')}")
    logger.info(f"Gallery ID: {details.get('gallery_id', 'N/A')}")
    
    # Log error details if any
    if not success and details.get('error'):
        logger.error(f"Error Type: {details.get('error_type', 'Unknown')}")
        logger.error(f"Error Message: {details.get('error', 'No error details')}")
        if details.get('blender_stdout'):
            logger.error(f"Blender STDOUT: {details.get('blender_stdout')}")
        if details.get('blender_stderr'):
            logger.error(f"Blender STDERR: {details.get('blender_stderr')}")
    
    logger.info("=" * 80)

# --- DATA MODELS (SCHEMA) ---
class Vector3(BaseModel):
    x: float
    y: float
    z: float

class ColorRGB(BaseModel):
    r: float
    g: float
    b: float

class DirectionalLight(BaseModel):
    intensity: float
    position: Vector3
    color: ColorRGB
    target: Optional[Vector3] = None
    cast_shadow: Optional[bool] = True

class AmbientLight(BaseModel):
    intensity: float

class GenerationPayload(BaseModel):
    floor_plan_data: str
    blender_script: str
    fov: float = 60.0
    directional_light: DirectionalLight
    ambient_light: Optional[AmbientLight] = None
    aspect_ratio: str
    render_quality: str
    timestamp: int
    hdri_filename: Optional[str] = "kloppenheim_06_puresky_4k.exr"

# --- ASSET HANDLING & URL LOCALIZATION ---

def _convert_to_high_poly_url(url: str) -> str:
    """
    Converts Low Poly (LP) URLs to High Poly (HP) URLs.
    
    Examples:
    - LowPoly_Obj_ToiletW_LP.obj -> HighPoly_Obj_ToiletW_HP.obj
    - Fridge_LP.obj -> Fridge_HP.obj
    - LowPoly_Mtl_Kitchensink_LP.mtl -> HighPoly_Mtl_Kitchensink_HP.mtl
    """
    if not url or not isinstance(url, str):
        return url
    
    # Replace LowPoly with HighPoly
    url = url.replace("LowPoly_Obj_", "HighPoly_Obj_")
    url = url.replace("LowPoly_Mtl_", "HighPoly_Mtl_")
    
    # Replace _LP with _HP (for filenames like Fridge_LP.obj)
    url = url.replace("_LP.", "_HP.")
    
    return url

def _timed_download_worker(url: str, context: str = "", logger: logging.Logger = None):
    """Worker function to download a single file, time it, and provide context with retries."""
    start_time = time.monotonic()
    
    base_url_prefix = "https://zrealtystoragedev.blob.core.windows.net/"
    cleaned_url = url.strip().strip('"')
    if not cleaned_url or not isinstance(cleaned_url, str) or not cleaned_url.startswith(base_url_prefix):
        return url, "", 0.0, None

    last_error = None
    for attempt in range(3):
        try:
            download_url = f"{cleaned_url}?{SAS_TOKEN}" if '?' not in cleaned_url else f"{cleaned_url}&{SAS_TOKEN.lstrip('?')}"
            response = requests.get(download_url, timeout=360)
            response.raise_for_status()
            
            filename = os.path.basename(urlparse(cleaned_url).path)
            local_path = os.path.abspath(os.path.join(ASSET_DOWNLOAD_DIR, filename))
            
            with open(local_path, "wb") as f:
                f.write(response.content)
            
            duration = time.monotonic() - start_time
            if logger:
                log_asset_download(logger, cleaned_url, local_path, duration, f"SUCCESS (Attempt {attempt + 1}/3)")
            return url, local_path, duration, None

        except requests.RequestException as e:
            last_error = e
            if logger:
                logger.warning(f"Download attempt {attempt + 1} failed for {os.path.basename(cleaned_url)}: {str(e)}")
            if attempt < 2:
                time.sleep(2)
    
    duration = time.monotonic() - start_time
    if logger:
        log_asset_download(logger, cleaned_url, "", duration, f"FAILED after 3 attempts")
        logger.error(f"Download failed: {str(last_error)}")
    return url, "", duration, last_error

def _download_asset_with_fallback(original_url: str, use_high_poly: bool = True, logger: logging.Logger = None):
    """
    Downloads assets with fallback chain.
    If use_high_poly is True, attempts HP first, then falls back to LP.
    """
    # Skip SVG and thumbnail files - we don't need these for rendering
    if any(skip in original_url.lower() for skip in ['.svg', 'thumbnail', 'svg_']):
        if logger:
            logger.info(f"Skipping SVG/Thumbnail: {os.path.basename(original_url)}")
        return original_url, ""
    
    # Handle texture URLs differently (no HP conversion for textures)
    if "/textures/" in original_url.lower():
        if "/LowResolution/" not in original_url:
            url, local_path, duration, error = _timed_download_worker(original_url, "Texture", logger)
            if error and logger:
                logger.error(f"Texture download failed: {os.path.basename(url)} - {str(error)}")
            return original_url, local_path
        
        # Handle LowRes to HighRes texture conversion
        high_res_base = original_url.replace("/LowResolution/", "/HighResolution/")
        if "_LR_" in high_res_base:
            high_res_base = high_res_base.replace("_LR_", "_HR_")
        elif "-LR_" in high_res_base:
            high_res_base = high_res_base.replace("-LR_", "-HR_")

        stem, _ = os.path.splitext(high_res_base)
        high_res_jpg_url = stem + ".jpg"
        high_res_png_url = stem + ".png"

        if logger:
            logger.info(f"Processing texture: {os.path.basename(original_url)}")

        # Attempt High-Res JPG
        _, local_path_jpg, _, error_jpg = _timed_download_worker(high_res_jpg_url, "High-Res JPG", logger)
        if not error_jpg:
            return original_url, local_path_jpg

        # Attempt High-Res PNG
        _, local_path_png, _, error_png = _timed_download_worker(high_res_png_url, "High-Res PNG", logger)
        if not error_png:
            return original_url, local_path_png
        
        # Fallback to Low-Res
        _, local_path_low, _, error_low = _timed_download_worker(original_url, "Low-Res", logger)
        if not error_low:
            return original_url, local_path_low

        if logger:
            logger.error(f"All download attempts failed for {os.path.basename(original_url)}")
        return original_url, ""
    
    # Handle OBJ/MTL files (3D models) - these need HP conversion
    if use_high_poly and (original_url.lower().endswith('.obj') or original_url.lower().endswith('.mtl')):
        # Check if it's a Low Poly file that should be converted
        if "_LP." in original_url or "LowPoly" in original_url:
            hp_url = _convert_to_high_poly_url(original_url)
            if logger:
                logger.info(f"Attempting High-Poly: {os.path.basename(hp_url)}")
            
            _, local_path_hp, _, error_hp = _timed_download_worker(hp_url, "High-Poly", logger)
            if not error_hp:
                return original_url, local_path_hp
            
            if logger:
                logger.warning(f"High-Poly not found, falling back to Low-Poly: {os.path.basename(original_url)}")
    
    # Fallback to original URL (for textures, LP models, or any other assets)
    url, local_path, duration, error = _timed_download_worker(original_url, "Asset", logger)
    if error and logger:
        logger.error(f"Download failed: {os.path.basename(url)} - {str(error)}")
    return original_url, local_path

def _parse_texture_urls_from_mtl(mtl_filepath: str) -> Set[str]:
    """Scans a local MTL file and extracts all external texture URLs."""
    urls = set()
    texture_keys = ('map_Kd', 'map_Ks', 'map_Ka', 'map_Bump', 'bump', 'map_d', 'map_Pr', 'map_Pm', 'map_Ke', 'map_bump', 'map_disp', 'map_Disp')
    try:
        with open(mtl_filepath, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                line = line.strip()
                parts = line.split()
                if not parts or parts[0] not in texture_keys:
                    continue
                
                for part in parts[1:]:
                    cleaned_part = part.strip('\"\'')
                    if cleaned_part.startswith(('http://', 'https://')):
                        urls.add(cleaned_part)
                        break
    except Exception as e:
        print(f"{COLOR_RED}ERROR parsing MTL for texture URLs {os.path.basename(mtl_filepath)}: {e}{COLOR_RESET}")
    return urls

def _update_mtl_texture_paths(mtl_filepath: str, download_map: dict):
    """Updates texture URLs inside a local MTL file to local basenames."""
    print(f"{COLOR_YELLOW}  -> Finalizing texture paths in: {os.path.basename(mtl_filepath)}{COLOR_RESET}")
    try:
        with open(mtl_filepath, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        
        new_lines, was_updated = [], False
        for line in lines:
            for original_url, local_path in list(download_map.items()):
                if local_path and original_url in line:
                    basename = os.path.basename(local_path)
                    line = line.replace(original_url, basename)
                    was_updated = True
                    break
            new_lines.append(line)
        
        if was_updated:
            with open(mtl_filepath, 'w', encoding='utf-8') as f:
                f.writelines(new_lines)
    except Exception as e:
        print(f"{COLOR_RED}ERROR updating MTL file {mtl_filepath}: {e}{COLOR_RESET}")

def _extract_texture_urls_from_structure(data_obj: dict, texture_urls: set):
    """
    Recursively extracts texture URLs from the floor plan structure,
    including nested inner/outer texture configurations with texture scaling.
    """
    if isinstance(data_obj, dict):
        # Check for direct texture URLs
        for key, value in data_obj.items():
            if isinstance(value, str) and value.startswith("https://"):
                texture_urls.add(value)
            elif key == "textures" and isinstance(value, str):
                # Handle JSON-encoded texture arrays
                if value.strip().startswith('[') and value.strip().endswith(']'):
                    try:
                        texture_list = json.loads(value)
                        for texture_url in texture_list:
                            if isinstance(texture_url, str) and texture_url.startswith("https://"):
                                texture_urls.add(texture_url)
                    except json.JSONDecodeError:
                        pass
            elif isinstance(value, (dict, list)):
                _extract_texture_urls_from_structure(value, texture_urls)
    
    elif isinstance(data_obj, list):
        for item in data_obj:
            _extract_texture_urls_from_structure(item, texture_urls)

def _extract_all_texture_urls_comprehensive(plan: dict) -> Set[str]:
    """
    COMPREHENSIVE texture extraction that finds ALL texture URLs in the entire JSON structure.
    Handles Native Lists and Stringified JSON Lists robustly.
    """
    texture_urls = set()
    
    def deep_extract(data_obj, path=""):
        # 1. Handle String 
        if isinstance(data_obj, str):
            clean_str = data_obj.strip()
            
            # Case A: It's a Direct URL
            if clean_str.startswith("https://") and any(ext in clean_str.lower() for ext in ['.jpg', '.jpeg', '.png', '.tga', '.bmp', '.exr', '.hdr']):
                texture_urls.add(clean_str)
            
            # Case B: It's a Stringified JSON Array (e.g. "['https://...']")
            elif clean_str.startswith('[') and clean_str.endswith(']'):
                try:
                    parsed_list = json.loads(clean_str)
                    # Recursively check the parsed content
                    deep_extract(parsed_list, path)
                except (json.JSONDecodeError, TypeError):
                    pass

        # 2. Handle Dictionary
        elif isinstance(data_obj, dict):
            for key, value in data_obj.items():
                deep_extract(value, f"{path}.{key}" if path else key)
        
        # 3. Handle List
        elif isinstance(data_obj, list):
            for i, item in enumerate(data_obj):
                deep_extract(item, f"{path}[{i}]")
    
    # Extract from the entire structure
    deep_extract(plan)
    return texture_urls

def _enhanced_extract_texture_urls_and_scaling(plan: dict) -> Set[str]:
    """
    Enhanced texture extraction targeting specific keys (walls, floors, etc).
    Handles both List and Stringified List formats.
    """
    texture_urls = set()
    
    def extract_from_structure(data_obj, path=""):
        if isinstance(data_obj, dict):
            for key, value in data_obj.items():
                # Identify keys that might hold textures
                is_texture_key = key in ["textures", "floor_texture", "ceiling_texture", "wall_texture", "inner_texture", "outer_texture"] or \
                                 any(x in key for x in ["texture", "diffuse", "specular", "normal"])

                if is_texture_key:
                    # Handle Stringified List (The "Manual" Case)
                    if isinstance(value, str) and value.strip().startswith('['):
                        try:
                            parsed = json.loads(value)
                            if isinstance(parsed, list):
                                for item in parsed:
                                    if isinstance(item, str) and item.startswith("https://"):
                                        texture_urls.add(item)
                        except:
                            pass
                    
                    # Handle Native List (The AI JSON Case)
                    elif isinstance(value, list):
                        for item in value:
                            if isinstance(item, str) and item.startswith("https://"):
                                texture_urls.add(item)
                    
                    # Handle Direct String
                    elif isinstance(value, str) and value.startswith("https://"):
                        texture_urls.add(value)

                # Recursion
                if isinstance(value, (dict, list)):
                    extract_from_structure(value, f"{path}.{key}" if path else key)
        
        elif isinstance(data_obj, list):
            for i, item in enumerate(data_obj):
                extract_from_structure(item, f"{path}[{i}]")
    
    extract_from_structure(plan)
    return texture_urls

def _enhanced_replace_urls_with_scaling(data_obj, download_map):
    """
    Replaces URLs with local paths.
    CRITICAL: Converts 'Stringified JSON Arrays' into 'Native Python Lists' 
    so Blender can iterate over them easily.
    """
    
    # --- 1. Handle Stringified JSON Arrays (The Manual JSON Fix) ---
    if isinstance(data_obj, str):
        clean_str = data_obj.strip()
        # Check if it looks like a JSON array
        if clean_str.startswith('[') and clean_str.endswith(']'):
            try:
                parsed_list = json.loads(clean_str)
                if isinstance(parsed_list, list):
                    # RECURSION: Process the parsed list as a native list
                    # This converts "[\"url\"]" -> [local_path] (Native List)
                    return _enhanced_replace_urls_with_scaling(parsed_list, download_map)
            except (json.JSONDecodeError, TypeError):
                # If parsing fails, treat it as a normal string
                pass

    # --- 2. Handle Direct String URL ---
    if isinstance(data_obj, str):
        # Return local path if exists, otherwise return original string
        return download_map.get(data_obj, data_obj)
    
    # --- 3. Handle Native Lists (The AI JSON Case) ---
    if isinstance(data_obj, list):
        return [_enhanced_replace_urls_with_scaling(item, download_map) for item in data_obj]
    
    # --- 4. Handle Dictionaries (Recursive) ---
    if isinstance(data_obj, dict):
        new_dict = {}
        for key, value in data_obj.items():
            # Special handling for inner/outer to ensure structural integrity
            if key in ["inner", "outer"] and isinstance(value, dict):
                enhanced_value = {}
                for sub_key, sub_value in value.items():
                    # Process the value (this handles the 'textures' key automatically via recursion)
                    enhanced_value[sub_key] = _enhanced_replace_urls_with_scaling(sub_value, download_map)
                new_dict[key] = enhanced_value
            else:
                new_dict[key] = _enhanced_replace_urls_with_scaling(value, download_map)
        return new_dict
    
    return data_obj

def _extract_texture_mapping_data(plan: dict) -> dict:
    """
    Extracts comprehensive texture mapping data including scaling, rotation, and offset
    for ALL structural elements (walls, floors, ceilings, assets).
    Returns a dictionary with complete texture mapping information.
    """
    texture_mapping_data = {
        "walls": {},
        "floors": {},
        "ceilings": {},
        "assets": {},
        "global_textures": {}
    }
    
    def extract_mapping_recursive(data_obj, current_path=""):
        if isinstance(data_obj, dict):
            # Extract wall texture mapping
            if "type" in data_obj and data_obj.get("type") == "wall" and "properties" in data_obj:
                wall_id = data_obj.get("id", "unknown")
                texture_mapping_data["walls"][wall_id] = {
                    "thickness": data_obj.get("properties", {}).get("thickness", {}).get("length", 10),
                    "height": data_obj.get("properties", {}).get("height", {}).get("length", 270),
                    "inner_texture": {},
                    "outer_texture": {}
                }
                
                # Extract inner/outer texture scaling
                if "inner" in data_obj:
                    inner_data = data_obj["inner"]
                    if isinstance(inner_data, dict):
                        texture_mapping_data["walls"][wall_id]["inner_texture"] = {
                            "scale_x": inner_data.get("texture_scale_x", 1.0),
                            "scale_y": inner_data.get("texture_scale_y", 1.0),
                            "offset_x": inner_data.get("texture_offset_x", 0.0),
                            "offset_y": inner_data.get("texture_offset_y", 0.0),
                            "rotation": inner_data.get("texture_rotation", 0.0)
                        }
                
                if "outer" in data_obj:
                    outer_data = data_obj["outer"]
                    if isinstance(outer_data, dict):
                        texture_mapping_data["walls"][wall_id]["outer_texture"] = {
                            "scale_x": outer_data.get("texture_scale_x", 1.0),
                            "scale_y": outer_data.get("texture_scale_y", 1.0),
                            "offset_x": outer_data.get("texture_offset_x", 0.0),
                            "offset_y": outer_data.get("texture_offset_y", 0.0),
                            "rotation": outer_data.get("texture_rotation", 0.0)
                        }
            
            # Extract floor texture mapping
            elif "type" in data_obj and data_obj.get("type") == "floor" and "properties" in data_obj:
                floor_id = data_obj.get("id", "unknown")
                texture_mapping_data["floors"][floor_id] = {
                    "thickness": data_obj.get("properties", {}).get("thickness", {}).get("length", 10),
                    "texture_scale_x": data_obj.get("texture_scale_x", 1.0),
                    "texture_scale_y": data_obj.get("texture_scale_y", 1.0),
                    "texture_offset_x": data_obj.get("texture_offset_x", 0.0),
                    "texture_offset_y": data_obj.get("texture_offset_y", 0.0),
                    "texture_rotation": data_obj.get("texture_rotation", 0.0)
                }
            
            # Extract ceiling texture mapping
            elif "type" in data_obj and data_obj.get("type") == "ceiling" and "properties" in data_obj:
                ceiling_id = data_obj.get("id", "unknown")
                texture_mapping_data["ceilings"][ceiling_id] = {
                    "thickness": data_obj.get("properties", {}).get("thickness", {}).get("length", 10),
                    "texture_scale_x": data_obj.get("texture_scale_x", 1.0),
                    "texture_scale_y": data_obj.get("texture_scale_y", 1.0),
                    "texture_offset_x": data_obj.get("texture_offset_x", 0.0),
                    "texture_offset_y": data_obj.get("texture_offset_y", 0.0),
                    "texture_rotation": data_obj.get("texture_rotation", 0.0)
                }
            
            # Extract asset texture mapping
            elif "asset_urls" in data_obj and isinstance(data_obj["asset_urls"], dict):
                asset_id = data_obj.get("id", "unknown")
                texture_mapping_data["assets"][asset_id] = {
                    "inner_texture": {},
                    "outer_texture": {}
                }
                
                asset_urls = data_obj["asset_urls"]
                for side in ["inner", "outer"]:
                    if side in asset_urls and isinstance(asset_urls[side], dict):
                        side_data = asset_urls[side]
                        texture_mapping_data["assets"][asset_id][f"{side}_texture"] = {
                            "scale_x": side_data.get("texture_scale_x", 1.0),
                            "scale_y": side_data.get("texture_scale_y", 1.0),
                            "offset_x": side_data.get("texture_offset_x", 0.0),
                            "offset_y": side_data.get("texture_offset_y", 0.0),
                            "rotation": side_data.get("texture_rotation", 0.0)
                        }
            
            # Extract global texture settings
            elif "texture_scale_x" in data_obj or "texture_scale_y" in data_obj:
                element_id = data_obj.get("id", f"global_{len(texture_mapping_data['global_textures'])}")
                texture_mapping_data["global_textures"][element_id] = {
                    "scale_x": data_obj.get("texture_scale_x", 1.0),
                    "scale_y": data_obj.get("texture_scale_y", 1.0),
                    "offset_x": data_obj.get("texture_offset_x", 0.0),
                    "offset_y": data_obj.get("texture_offset_y", 0.0),
                    "rotation": data_obj.get("texture_rotation", 0.0)
                }
            
            # Recursively process all nested structures
            for key, value in data_obj.items():
                extract_mapping_recursive(value, f"{current_path}.{key}" if current_path else key)
        
        elif isinstance(data_obj, list):
            for i, item in enumerate(data_obj):
                extract_mapping_recursive(item, f"{current_path}[{i}]")
    
    extract_mapping_recursive(plan)
    return texture_mapping_data

def _download_and_localize_assets(plan: dict, use_high_res: bool = True, logger: logging.Logger = None):
    """
    COMPREHENSIVE workflow that handles ALL textures including default and manual textures:
    1. Download primary OBJ/MTL for items/holes (converting to HP if available)
    2. Extract and download ALL texture URLs from the entire JSON structure
    3. Parse downloaded MTLs to find and download secondary texture assets for items/holes
    4. Update MTLs to use local texture paths
    5. Update the main floorplan dict to use local paths while preserving texture mapping and scaling
    """
    primary_obj_mtl_urls = set()
    all_texture_urls = set()
    layer = plan.get('layers', {}).get('layer-1', {})

    # Collect OBJ/MTL from items and holes
    items_and_holes = list(layer.get('items', {}).values()) + list(layer.get('holes', {}).values())
    for asset in items_and_holes:
        if isinstance(asset, dict):
            urls = asset.get('asset_urls', {})
            if isinstance(urls, dict):
                if urls.get('OBJ_File_URL'):
                    primary_obj_mtl_urls.add(urls['OBJ_File_URL'])
                if urls.get('MTL_File_URL'):
                    primary_obj_mtl_urls.add(urls['MTL_File_URL'])

    # Extract ALL texture URLs from the ENTIRE structure using comprehensive extraction
    all_texture_urls = _extract_all_texture_urls_comprehensive(plan)
    
    if logger:
        logger.info(f"Found {len(all_texture_urls)} texture URLs in floor plan structure (comprehensive extraction)")
    
    # Also add textures from enhanced extraction for compatibility
    enhanced_texture_urls = _enhanced_extract_texture_urls_and_scaling(plan)
    all_texture_urls.update(enhanced_texture_urls)
    
    if logger:
        logger.info(f"Total unique texture URLs after enhanced extraction: {len(all_texture_urls)}")

    # Extract comprehensive texture mapping data
    texture_mapping_data = _extract_texture_mapping_data(plan)
    if logger:
        logger.info(f"Extracted texture mapping data:")
        logger.info(f"  - Walls: {len(texture_mapping_data['walls'])}")
        logger.info(f"  - Floors: {len(texture_mapping_data['floors'])}")
        logger.info(f"  - Ceilings: {len(texture_mapping_data['ceilings'])}")
        logger.info(f"  - Assets: {len(texture_mapping_data['assets'])}")
        logger.info(f"  - Global textures: {len(texture_mapping_data['global_textures'])}")

    # Phase 1: Download OBJ/MTL (with HP conversion) and ALL textures
    urls_to_download_phase1 = primary_obj_mtl_urls.union(all_texture_urls)
    if logger:
        logger.info(f"Asset Download Step 1: Downloading {len(urls_to_download_phase1)} primary assets")

    download_map = {}
    with ThreadPoolExecutor(max_workers=16) as executor:
        futures = {executor.submit(_download_asset_with_fallback, url, use_high_res, logger): url for url in urls_to_download_phase1}
        for future in as_completed(futures):
            try:
                original_url, final_path = future.result()
                download_map[original_url] = final_path
            except Exception as e:
                if logger:
                    logger.error(f"Error in initial download worker: {str(e)}")

    # Phase 2: Parse MTLs and download secondary item/hole textures
    item_textures_to_download = set()
    mtl_files_to_update = []
    for url in primary_obj_mtl_urls:
        local_path = download_map.get(url)
        if local_path and local_path.lower().endswith('.mtl'):
            mtl_files_to_update.append(local_path)
            if logger:
                logger.info(f"Parsing MTL for associated textures: {os.path.basename(local_path)}")
            texture_urls_in_mtl = _parse_texture_urls_from_mtl(local_path)
            if texture_urls_in_mtl:
                if logger:
                    logger.info(f"Found {len(texture_urls_in_mtl)} texture(s) to download from MTL")
                item_textures_to_download.update(texture_urls_in_mtl)
    
    if item_textures_to_download:
        if logger:
            logger.info(f"Asset Download Step 2: Downloading {len(item_textures_to_download)} item/hole textures discovered in MTLs")
        with ThreadPoolExecutor(max_workers=16) as executor:
            futures = {executor.submit(_download_asset_with_fallback, url, use_high_res, logger): url for url in item_textures_to_download}
            for future in as_completed(futures):
                try:
                    original_url, final_path = future.result()
                    download_map[original_url] = final_path
                except Exception as e:
                    if logger:
                        logger.error(f"Error in texture download worker: {str(e)}")

    # Step 3: Update downloaded MTL files with local texture paths
    if mtl_files_to_update:
        if logger:
            logger.info(f"Asset Processing: Updating MTL files with local texture paths")
        for mtl_path in mtl_files_to_update:
            _update_mtl_texture_paths(mtl_path, download_map)

    # Step 4: Replace ALL URLs in the main floorplan dict with their local paths while preserving structure
    if logger:
        logger.info(f"Finalizing floor plan data with ALL local asset paths and texture scaling")
    localized_plan = _enhanced_replace_urls_with_scaling(plan, download_map)
    
    # Add texture mapping data to the localized plan for use in Blender
    localized_plan["_texture_mapping_data"] = texture_mapping_data

    # Log ALL texture mapping and scaling information for debugging
    def log_all_texture_info(data_obj, path=""):
        if isinstance(data_obj, dict):
            # Log texture scaling for any element
            if "texture_scale_x" in data_obj or "texture_scale_y" in data_obj:
                scale_x = data_obj.get("texture_scale_x", 1.0)
                scale_y = data_obj.get("texture_scale_y", 1.0)
                offset_x = data_obj.get("texture_offset_x", 0.0)
                offset_y = data_obj.get("texture_offset_y", 0.0)
                rotation = data_obj.get("texture_rotation", 0.0)
                log_texture_info(logger, path, "", {
                    "scale_x": scale_x,
                    "scale_y": scale_y,
                    "offset_x": offset_x,
                    "offset_y": offset_y,
                    "rotation": rotation
                })
            
            # Log ALL texture fields
            for key, value in data_obj.items():
                if any(texture_key in key.lower() for texture_key in ['texture', 'diffuse', 'specular', 'normal', 'bump']):
                    if isinstance(value, str) and os.path.exists(value):
                        logger.info(f"Applied texture: {path}.{key} -> {os.path.basename(value)}")
                    elif isinstance(value, list) and len(value) > 0:
                         if isinstance(value[0], str) and os.path.exists(value[0]):
                             logger.info(f"Applied texture array (List): {path}.{key} -> {os.path.basename(value[0])}")
                    elif isinstance(value, str) and "[" in value:
                        try:
                            texture_list = json.loads(value)
                            if isinstance(texture_list, list) and len(texture_list) > 0:
                                first_texture = texture_list[0]
                                if isinstance(first_texture, str) and os.path.exists(first_texture):
                                    logger.info(f"Applied texture array (String): {path}.{key} -> {os.path.basename(first_texture)}")
                        except:
                            pass
            
            # Log specific structural elements with inner/outer textures
            for element_type in ["inner", "outer"]:
                if element_type in data_obj:
                    element_data = data_obj[element_type]
                    if isinstance(element_data, dict) and "textures" in element_data:
                        textures = element_data["textures"]
                        scale_x = element_data.get("texture_scale_x", 1.0)
                        scale_y = element_data.get("texture_scale_y", 1.0)
                        
                        # Handle Actual List
                        if isinstance(textures, list) and len(textures) > 0:
                            texture_path = textures[0] if isinstance(textures[0], str) else ""
                            if texture_path and os.path.exists(texture_path):
                                logger.info(f"{element_type.capitalize()} texture (List): {os.path.basename(texture_path)} with scale ({scale_x}, {scale_y})")

                        # Handle Stringified List
                        elif isinstance(textures, str) and "[" in textures:
                            try:
                                texture_list = json.loads(textures)
                                if texture_list and len(texture_list) > 0:
                                    texture_path = texture_list[0] if isinstance(texture_list[0], str) else ""
                                    if texture_path and os.path.exists(texture_path):
                                        logger.info(f"{element_type.capitalize()} texture (String): {os.path.basename(texture_path)} with scale ({scale_x}, {scale_y})")
                            except:
                                pass
            
            for key, value in data_obj.items():
                log_all_texture_info(value, f"{path}.{key}" if path else key)
        
        elif isinstance(data_obj, list):
            for i, item in enumerate(data_obj):
                log_all_texture_info(item, f"{path}[{i}]")
    
    if logger:
        logger.info("COMPREHENSIVE TEXTURE APPLICATION REPORT")
        log_all_texture_info(localized_plan)
        logger.info("END TEXTURE REPORT")
    
    return localized_plan

# --- BLENDER PROCESS HELPERS ---

def _run_blender(args_list: List[str], logger: logging.Logger = None):
    """
    Executes a Blender command-line process safely, handling paths with spaces.
    """
    command_str_for_logging = shlex.join(args_list)
    if logger:
        log_blender_command(logger, args_list)
    
    result = subprocess.run(
        args_list, 
        capture_output=True, 
        text=True, 
        check=True, 
        encoding='utf-8', 
        shell=False
    )
    
    if logger:
        log_blender_output(logger, result.stdout, result.stderr)
    
    return result

def _build_base_glb(job_id: str, floor_plan_json: str, use_high_res: bool, logger: logging.Logger):
    """Creates a base GLB file from localized floor plan data."""
    log_render_step(logger, 1, 4, "Building base 3D model", f"Using High-Poly assets: {use_high_res}")
    
    scene_data = json.loads(floor_plan_json)
    localized_scene_data = _download_and_localize_assets(scene_data, use_high_res=use_high_res, logger=logger)
    
    input_json_path = os.path.abspath(os.path.join(RUNTIME_DIR, f"{job_id}_input.json"))
    with open(input_json_path, "w", encoding="utf-8") as f:
        json.dump(localized_scene_data, f, indent=2)
    
    logger.info(f"Input JSON saved to: {input_json_path}")
    
    base_glb_path = os.path.abspath(os.path.join(GLB_OUTPUT_DIR, f"{job_id}_model_base.glb"))
    cmd = [BLENDER_EXECUTABLE_PATH, "--background", "--python", os.path.abspath(CONVERTER_SCRIPT_PATH), "--", input_json_path, base_glb_path]
    
    try:
        res = _run_blender(cmd, logger)
        logger.info(f"Base GLB generation completed: {base_glb_path}")
    except subprocess.CalledProcessError as e:
        logger.error(f"Base GLB generation failed with exit code {e.returncode}")
        raise
    
    if not os.path.exists(base_glb_path):
        logger.error(f"Base GLB file not found at expected path: {base_glb_path}")
        raise HTTPException(status_code=500, detail="Base GLB generation failed.")
    
    logger.info(f"Base GLB file size: {os.path.getsize(base_glb_path)} bytes")
    return base_glb_path

def _apply_camera(job_id: str, base_glb_path: str, camera_script_text: str, fov: float, aspect_ratio: str, logger: logging.Logger):
    """Applies camera settings to a GLB file."""
    log_render_step(logger, 2, 4, "Applying camera to model", f"FOV: {fov}, Aspect Ratio: {aspect_ratio}")
    
    cam_script_path = os.path.abspath(os.path.join(RUNTIME_DIR, f"{job_id}_camera.py"))
    with open(cam_script_path, "w", encoding="utf-8") as f:
        f.write(camera_script_text)
    
    logger.info(f"Camera script saved to: {cam_script_path}")
    
    out_glb_path = os.path.abspath(os.path.join(GLB_OUTPUT_DIR, f"{job_id}_with_camera.glb"))
    
    # Force minimum FOV for small rooms
    final_fov = max(float(fov), 75.0)
    logger.info(f"Final FOV (after minimum enforcement): {final_fov}")
    
    cmd = [
        BLENDER_EXECUTABLE_PATH, 
        "--background", 
        "--python", 
        os.path.abspath(APPLY_CAMERA_SCRIPT_PATH), 
        "--", 
        base_glb_path, 
        cam_script_path, 
        out_glb_path, 
        str(final_fov), 
        aspect_ratio
    ]
    
    try:
        res = _run_blender(cmd, logger)
        logger.info(f"Camera application completed: {out_glb_path}")
    except subprocess.CalledProcessError as e:
        logger.error(f"Camera application failed with exit code {e.returncode}")
        raise
    
    if not os.path.exists(out_glb_path):
        logger.error(f"Camera GLB file not found at expected path: {out_glb_path}")
        raise HTTPException(status_code=500, detail="Failed to apply camera to GLB.")
    
    logger.info(f"Camera GLB file size: {os.path.getsize(out_glb_path)} bytes")
    return out_glb_path

def _upload_image_to_blob_storage(image_path: str, sas_token: str, logger: logging.Logger) -> str:
    """
    Uploads the image to Azure Blob Storage under 'render-images' container.
    Returns the public URL to the uploaded image.
    """
    logger.info(f"Uploading image to Azure Blob Storage: {os.path.basename(image_path)}")
    
    container_name = "render-images"
    blob_name = os.path.basename(image_path)
    blob_url = f"https://zrealtystoragedev.blob.core.windows.net/{container_name}/{blob_name}?{sas_token}"
    
    logger.info(f"Target blob URL: {blob_url}")
    
    headers = {"x-ms-blob-type": "BlockBlob"}
    try:
        with open(image_path, "rb") as img_file:
            response = requests.put(blob_url, data=img_file, headers=headers, timeout=360)
        
        log_upload_attempt(logger, image_path, blob_url, response.status_code, response.text[:500])
        
        if response.status_code in [201, 202]:
            public_url = f"https://zrealtystoragedev.blob.core.windows.net/{container_name}/{blob_name}"
            logger.info(f"Upload successful. Public URL: {public_url}")
            return public_url
        else:
            logger.error(f"Blob upload failed with status {response.status_code}")
            return ""
            
    except Exception as e:
        logger.error(f"Exception during blob upload: {str(e)}")
        return ""

def _upload_render_to_api(project_id: int, gallery_id: int, image_path: str, logger: logging.Logger):
    """Uploads the final rendered image to Azure Blob Storage and sends the link to the API."""
    try:
        logger.info("Starting upload process to Azure Blob Storage and API")
        
        # Upload to Blob Storage
        image_url = _upload_image_to_blob_storage(image_path, SAS_TOKEN, logger)
        if not image_url:
            logger.error("Failed to upload image to blob storage")
            return False

        # Send to API
        logger.info(f"Sending image link to API: {UPLOAD_API_URL}")
        
        data = {
            'UserId': '0',
            'ProjectId': str(project_id),
            'Id': str(gallery_id),
            'ImageUrl': image_url
        }
        
        logger.info(f"API payload: {data}")
        
        response = requests.post(UPLOAD_API_URL, data=data, verify=False, timeout=360)
        
        log_upload_attempt(logger, image_path, UPLOAD_API_URL, response.status_code, response.text[:500])
        
        if response.status_code in [200, 201]:
            logger.info("API upload successful")
            return True
        else:
            logger.error(f"API upload failed with status {response.status_code}")
            return False
            
    except Exception as e:
        logger.error(f"Exception during API upload: {str(e)}")
        return False

# --- BACKGROUND RENDER TASK ---

def _background_render_task(project_id: int, gallery_id: int, payload: GenerationPayload, job_id: str):
    """The main function that runs in the background to perform the full render and upload pipeline."""
    # Setup logger for this render job
    logger = setup_render_logger(job_id)
    
    start_time = time.monotonic()
    details = {
        'project_id': project_id,
        'gallery_id': gallery_id,
        'render_quality': payload.render_quality,
        'image_path': '',
        'uploaded_url': '',
        'error': '',
        'error_type': '',
        'blender_stdout': '',
        'blender_stderr': ''
    }
    
    try:
        # Log render start
        log_render_start(logger, job_id, project_id, gallery_id, payload.dict())
        
        print(f"\n{'='*80}\n🚀 BACKGROUND RENDER TASK STARTED\n{'='*80}\nJob ID: {job_id}\nProject ID: {project_id}\nGallery ID: {gallery_id}\nTimestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n{'='*80}\n")
        
        # Step 1: Build base GLB
        print(f"📦 STEP 1/4: Building base 3D model (using High-Poly assets with fallback)...\n{'─'*60}")
        base_glb = _build_base_glb(job_id, payload.floor_plan_data, use_high_res=True, logger=logger)
        print(f"✅ Base GLB created: {base_glb}\n")
        
        # Step 2: Apply camera
        print(f"📷 STEP 2/4: Applying camera to model...\n{'─'*60}")
        glb_with_camera = _apply_camera(job_id, base_glb, payload.blender_script, payload.fov, payload.aspect_ratio, logger)
        print(f"✅ Camera applied: {glb_with_camera}\n")
        
        # Step 3: Render image
        print(f"🎨 STEP 3/4: Rendering image with Cycles...\n{'─'*60}")
        meta_path = os.path.abspath(os.path.join(RUNTIME_DIR, f"{job_id}_render_meta.json"))
        
        # Parse floor_plan_data as dict before passing
        floor_plan_dict = json.loads(payload.floor_plan_data) if isinstance(payload.floor_plan_data, str) else payload.floor_plan_data
        meta_obj = {
            "directional_light": payload.directional_light.dict(),
            "ambient_light": (payload.ambient_light.dict() if payload.ambient_light else {"intensity": 1.0}),
            "aspect_ratio": payload.aspect_ratio,
            "render_quality": payload.render_quality,
            "floor_plan_data": floor_plan_dict
        }

        # Check for and add the HDRI path
        if payload.hdri_filename:
            hdri_path = os.path.abspath(os.path.join(ASSET_DOWNLOAD_DIR, payload.hdri_filename))
            if os.path.exists(hdri_path):
                meta_obj["hdri_path"] = hdri_path
                logger.info(f"Found HDRI file for render: {payload.hdri_filename}")
                print(f"{COLOR_GREEN}✓ Found HDRI file for render: {payload.hdri_filename}{COLOR_RESET}")
            else:
                logger.warning(f"HDRI '{payload.hdri_filename}' not found, attempting direct download")
                print(f"{COLOR_YELLOW}HDRI '{payload.hdri_filename}' not found, attempting direct download...{COLOR_RESET}")
                hdri_url = f"https://zrealtystoragedev.blob.core.windows.net/z-realty-storage/HDRI/{payload.hdri_filename}"
                _, hdri_local_path, _, error = _timed_download_worker(hdri_url, "HDRI", logger)
                if not error:
                    meta_obj["hdri_path"] = hdri_local_path
                else:
                    logger.warning(f"HDRI download failed. Renderer will use fallback lighting")
                    print(f"{COLOR_RED}✗ HDRI download failed. Renderer will use fallback lighting.{COLOR_RESET}")

        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta_obj, f, indent=2)
        
        logger.info(f"Render metadata saved to: {meta_path}")
        
        output_image_path = os.path.abspath(os.path.join(RENDER_OUTPUT_DIR, f"{job_id}_render.png"))
        details['image_path'] = output_image_path
        
        cmd = [BLENDER_EXECUTABLE_PATH, "--background", "--python", os.path.abspath(RENDERER_SCRIPT_PATH), "--", glb_with_camera, meta_path, output_image_path]
        
        logger.info(f"Starting render with quality: {payload.render_quality}")
        render_start = time.monotonic()
        
        res = _run_blender(cmd, logger)
        render_duration = time.monotonic() - render_start
        
        logger.info(f"Render completed in {render_duration:.2f} seconds")
        print("Blender renderer output:")
        print(res.stdout)
        if res.stderr:
            print("Warnings/Errors:", res.stderr)
        
        if not os.path.exists(output_image_path):
            logger.error("Render failed - output image not found")
            raise Exception("Render failed - output image not found")
        
        logger.info(f"Render saved to: {output_image_path}, Size: {os.path.getsize(output_image_path)} bytes")
        print(f"✅ Render completed: {output_image_path}\n")
        
        # Step 4: Upload
        print(f"📤 STEP 4/4: Uploading to external API...\n{'─'*60}")
        upload_success = _upload_render_to_api(project_id, gallery_id, output_image_path, logger)
        
        end_time = time.monotonic()
        total_time = end_time - start_time
        
        if upload_success:
            logger.info(f"Upload successful")
            print(f"\n{'='*80}\n🎉 ALL STEPS COMPLETED SUCCESSFULLY! (Total Time: {total_time:.2f}s)\n{'='*80}")
            
            # Log success summary
            details['uploaded_url'] = f"https://zrealtystoragedev.blob.core.windows.net/render-images/{os.path.basename(output_image_path)}"
            log_render_summary(logger, job_id, start_time, end_time, True, "COMPLETED_SUCCESSFULLY", details)
        else:
            logger.warning("Render completed but upload failed")
            print(f"\n{'='*80}\n⚠️ RENDER COMPLETED BUT UPLOAD FAILED (Total Time: {total_time:.2f}s)\n{'='*80}")
            
            # Log partial success summary
            details['uploaded_url'] = "UPLOAD_FAILED"
            log_render_summary(logger, job_id, start_time, end_time, False, "RENDER_SUCCESS_UPLOAD_FAILED", details)
            
    except subprocess.CalledProcessError as e:
        end_time = time.monotonic()
        logger.error(f"Blender process error: {str(e)}")
        
        details['error'] = str(e)
        details['error_type'] = "BlenderProcessError"
        details['blender_stdout'] = e.stdout[:1000] if e.stdout else ""
        details['blender_stderr'] = e.stderr[:1000] if e.stderr else ""
        
        log_render_summary(logger, job_id, start_time, end_time, False, "BLENDER_PROCESS_ERROR", details)
        
        print(f"\n{'='*80}\n{COLOR_RED}❌ BLENDER ERROR{COLOR_RESET}\n{'='*80}\nJob ID: {job_id}\nError: {str(e)}\n\nStdout:\n{e.stdout}\n\nStderr:\n{e.stderr}\n{'='*80}\n")
        
    except Exception as e:
        end_time = time.monotonic()
        logger.error(f"Unexpected error: {str(e)}")
        
        details['error'] = str(e)
        details['error_type'] = type(e).__name__
        
        log_render_summary(logger, job_id, start_time, end_time, False, "UNEXPECTED_ERROR", details)
        
        print(f"\n{'='*80}\n{COLOR_RED}❌ UNEXPECTED ERROR IN BACKGROUND TASK{COLOR_RESET}\n{'='*80}\nJob ID: {job_id}\nError: {str(e)}\nError Type: {type(e).__name__}\n{'='*80}\n")
    
    finally:
        # Close all handlers to release file locks
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)

@app.get("/")
async def root():
    """Root endpoint to confirm the service is running."""
    return {"message": "✅ Z_Realty 4K Rendering Engine with High-Poly Support is running successfully!"}

@app.get("/render-logs/{job_id}")
async def get_render_logs(job_id: str):
    """Endpoint to retrieve render logs for a specific job."""
    log_file = os.path.join(RENDER_LOGS_DIR, f"{job_id}.log")
    if os.path.exists(log_file):
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                logs = f.read()
            return {"job_id": job_id, "logs": logs}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error reading log file: {str(e)}")
    else:
        raise HTTPException(status_code=404, detail=f"No logs found for job ID: {job_id}")

@app.get("/render-logs/")
async def list_render_logs():
    """Endpoint to list all available render logs."""
    try:
        log_files = []
        for file in os.listdir(RENDER_LOGS_DIR):
            if file.endswith('.log'):
                file_path = os.path.join(RENDER_LOGS_DIR, file)
                file_size = os.path.getsize(file_path)
                modified_time = datetime.fromtimestamp(os.path.getmtime(file_path)).strftime('%Y-%m-%d %H:%M:%S')
                log_files.append({
                    'job_id': file.replace('.log', ''),
                    'size_bytes': file_size,
                    'modified': modified_time
                })
        
        # Sort by modified time (newest first)
        log_files.sort(key=lambda x: x['modified'], reverse=True)
        return {"total_logs": len(log_files), "logs": log_files}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error listing log files: {str(e)}")

@app.post("/generate-glb-with-camera/")
async def generate_glb_with_camera(payload: GenerationPayload):
    """Generates a fast, low-resolution GLB with a camera for preview purposes."""
    job_id = str(uuid.uuid4())
    logger = setup_render_logger(job_id)
    
    try:
        logger.info(f"Starting low-res GLB generation for preview (Job ID: {job_id})")
        print(f"Generating low-res GLB for preview (Job ID: {job_id})")
        
        base_glb = _build_base_glb(job_id, payload.floor_plan_data, use_high_res=False, logger=logger)
        glb_with_cam = _apply_camera(job_id, base_glb, payload.blender_script, payload.fov, payload.aspect_ratio, logger)
        
        logger.info(f"Preview GLB generation completed successfully: {glb_with_cam}")
        
        return FileResponse(path=glb_with_cam, media_type='model/gltf-binary', filename=f"model_with_camera_{job_id}.glb")
    except subprocess.CalledProcessError as e:
        logger.error(f"Blender error in preview generation: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Blender error:\n{e.stdout}\n{e.stderr}")
    except Exception as e:
        logger.error(f"Unexpected error in preview generation: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        # Clean up logger handlers
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)

@app.post("/generate-4k-render/")
async def generate_4k_render_async(
    background_tasks: BackgroundTasks,
    project_id: int = Query(..., alias="ProjectId", description="The master Project ID for the render."),
    id: int = Query(..., alias="Id", description="The specific gallery item ID for this render."),
    payload: GenerationPayload = Body(...)
):
    """
    Accepts a render job, starts it in the background, and immediately returns a confirmation.
    """
    job_id = str(uuid.uuid4())
    print(f"\n{'='*80}\n🎬 NEW RENDER REQUEST RECEIVED (NON-BLOCKING)\n{'='*80}")
    print(f"Job ID: {job_id}\nProject ID: {project_id}\nGallery ID: {id}\nTimestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\nQuality: {payload.render_quality}\n{'='*80}")
    
    # Create initial log entry
    initial_logger = setup_render_logger(job_id)
    initial_logger.info("Render job accepted and queued for background processing")
    initial_logger.info(f"Project ID: {project_id}, Gallery ID: {id}")
    initial_logger.info(f"Render quality: {payload.render_quality}")
    
    # Close initial logger
    for handler in initial_logger.handlers[:]:
        handler.close()
        initial_logger.removeHandler(handler)
    
    background_tasks.add_task(_background_render_task, project_id, id, payload, job_id)
    
    print(f"\n{COLOR_GREEN}✅ Request accepted. Task is now running in the background.{COLOR_RESET}")
    print("📊 Progress updates will be shown in this terminal.")
    print(f"📝 Detailed logs available at: {os.path.join(RENDER_LOGS_DIR, f'{job_id}.log')}")
    
    return JSONResponse(
        status_code=202,
        content={
            "status": "processing",
            "message": "Render job accepted and is now processing in the background.",
            "job_id": job_id,
            "project_id": project_id,
            "gallery_id": id,
            "log_url": f"/render-logs/{job_id}"
        }
    )

# You can run this once to create the container if it doesn't exist
import requests

def create_blob_container(container_name: str, sas_token: str):
    url = f"https://zrealtystoragedev.blob.core.windows.net/{container_name}?restype=container&{sas_token}"
    response = requests.put(url)
    if response.status_code in [201, 202]:
        print("Container created successfully.")
    elif response.status_code == 409:
        print("Container already exists.")
    else:
        print(f"Failed to create container: {response.status_code} {response.text}")

# Uncomment and run once to create the container
# create_blob_container("render-images", SAS_TOKEN)