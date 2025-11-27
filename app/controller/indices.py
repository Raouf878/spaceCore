# app/controller/indices.py
import numpy as np
from dataclasses import dataclass
from typing import Optional
import io
from PIL import Image
import matplotlib.pyplot as plt
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend

@dataclass
class IndexResult:
    mean: float
    min: float
    max: float
    std: float
    p25: Optional[float] = None
    p50: Optional[float] = None
    p75: Optional[float] = None
    heatmap: Optional[bytes] = None

# ============================================
# VEGETATION INDEX CALCULATIONS
# ============================================

def calculate_ndvi(nir: np.ndarray, red: np.ndarray) -> np.ndarray:
    """Normalized Difference Vegetation Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        ndvi = (nir - red) / (nir + red)
        ndvi = np.nan_to_num(ndvi, nan=0, posinf=0, neginf=0)
    return np.clip(ndvi, -1, 1)

def calculate_evi(nir: np.ndarray, red: np.ndarray, blue: np.ndarray) -> np.ndarray:
    """Enhanced Vegetation Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        evi = 2.5 * (nir - red) / (nir + 6*red - 7.5*blue + 1)
        evi = np.nan_to_num(evi, nan=0, posinf=0, neginf=0)
    return np.clip(evi, -3, 3)

def calculate_savi(nir: np.ndarray, red: np.ndarray, L: float = 0.5) -> np.ndarray:
    """Soil Adjusted Vegetation Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        savi = ((nir - red) / (nir + red + L)) * (1 + L)
        savi = np.nan_to_num(savi, nan=0, posinf=0, neginf=0)
    return np.clip(savi, -1, 1)

def calculate_msavi(nir: np.ndarray, red: np.ndarray) -> np.ndarray:
    """Modified Soil Adjusted Vegetation Index (MSAVI2)"""
    with np.errstate(divide='ignore', invalid='ignore'):
        msavi = (2 * nir + 1 - np.sqrt((2 * nir + 1)**2 - 8 * (nir - red))) / 2
        msavi = np.nan_to_num(msavi, nan=0, posinf=0, neginf=0)
    return np.clip(msavi, -1, 1)

def calculate_gndvi(nir: np.ndarray, green: np.ndarray) -> np.ndarray:
    """Green Normalized Difference Vegetation Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        gndvi = (nir - green) / (nir + green)
        gndvi = np.nan_to_num(gndvi, nan=0, posinf=0, neginf=0)
    return np.clip(gndvi, -1, 1)

def calculate_ndre(nir: np.ndarray, rededge: np.ndarray) -> np.ndarray:
    """Normalized Difference Red Edge Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        ndre = (nir - rededge) / (nir + rededge)
        ndre = np.nan_to_num(ndre, nan=0, posinf=0, neginf=0)
    return np.clip(ndre, -1, 1)

def calculate_ndwi(nir: np.ndarray, swir: np.ndarray) -> np.ndarray:
    """Normalized Difference Water Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        ndwi = (nir - swir) / (nir + swir)
        ndwi = np.nan_to_num(ndwi, nan=0, posinf=0, neginf=0)
    return np.clip(ndwi, -1, 1)

def calculate_cig(nir: np.ndarray, green: np.ndarray) -> np.ndarray:
    """Chlorophyll Index - Green"""
    with np.errstate(divide='ignore', invalid='ignore'):
        cig = (nir / green) - 1
        cig = np.nan_to_num(cig, nan=0, posinf=0, neginf=0)
    return np.clip(cig, 0, None)

def calculate_cire(nir: np.ndarray, rededge: np.ndarray) -> np.ndarray:
    """Chlorophyll Index - Red Edge"""
    with np.errstate(divide='ignore', invalid='ignore'):
        cire = (nir / rededge) - 1
        cire = np.nan_to_num(cire, nan=0, posinf=0, neginf=0)
    return np.clip(cire, 0, None)

def calculate_arvi(nir: np.ndarray, red: np.ndarray, blue: np.ndarray) -> np.ndarray:
    """Atmospherically Resistant Vegetation Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        rb = red - (blue - red)
        arvi = (nir - rb) / (nir + rb)
        arvi = np.nan_to_num(arvi, nan=0, posinf=0, neginf=0)
    return np.clip(arvi, -1, 1)

def calculate_ndmi(nir: np.ndarray, swir: np.ndarray) -> np.ndarray:
    """Normalized Difference Moisture Index"""
    with np.errstate(divide='ignore', invalid='ignore'):
        ndmi = (nir - swir) / (nir + swir)
        ndmi = np.nan_to_num(ndmi, nan=0, posinf=0, neginf=0)
    return np.clip(ndmi, -1, 1)

def estimate_lai(ndvi: np.ndarray) -> float:
    """
    Estimate Leaf Area Index from NDVI
    Using empirical relationship: LAI = -ln(1-NDVI) / k
    where k is the extinction coefficient (typically 0.5)
    """
    k = 0.5
    with np.errstate(divide='ignore', invalid='ignore'):
        # Remove invalid/negative NDVI values
        valid_ndvi = ndvi[(ndvi > 0) & (ndvi < 1)]
        if len(valid_ndvi) == 0:
            return 0.0
        lai = -np.log(1 - valid_ndvi) / k
        lai = np.nan_to_num(lai, nan=0, posinf=0, neginf=0)
        return float(np.mean(lai))

# ============================================
# UTILITIES
# ============================================

def generate_heatmap(data: np.ndarray, cmap: str = 'RdYlGn',
                     vmin: float = -1, vmax: float = 1) -> bytes:
    """Generate heatmap PNG using Pillow (no matplotlib issues)"""
    
    # Handle 3D array
    if data.ndim == 3:
        data = data[0]
    
    # Normalize data to 0-255
    normalized = (data - vmin) / (vmax - vmin)
    normalized = np.clip(normalized, 0, 1)
    
    # Apply colormap manually (RdYlGn: Red -> Yellow -> Green)
    # Red (low) -> Yellow (mid) -> Green (high)
    r = np.zeros_like(normalized)
    g = np.zeros_like(normalized)
    b = np.zeros_like(normalized)
    
    # Red to Yellow (0 to 0.5)
    mask = normalized <= 0.5
    r[mask] = 1.0
    g[mask] = normalized[mask] * 2
    b[mask] = 0
    
    # Yellow to Green (0.5 to 1.0)
    mask = normalized > 0.5
    r[mask] = 2 * (1 - normalized[mask])
    g[mask] = 1.0
    b[mask] = 0
    
    # Stack and convert to uint8
    rgb = np.stack([r, g, b], axis=-1)
    rgb = (rgb * 255).astype(np.uint8)
    
    # Create image
    img = Image.fromarray(rgb, mode='RGB')
    
    # Resize to reasonable size if too large
    max_size = 800
    if max(img.size) > max_size:
        ratio = max_size / max(img.size)
        new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
        img = img.resize(new_size, Image.Resampling.LANCZOS)
    
    # Save to bytes
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    
    return buf.getvalue()

def compute_statistics(data: np.ndarray, include_percentiles: bool = False) -> dict:
    """Compute statistics for an index"""
    # Flatten and remove invalid values
    valid = data[np.isfinite(data)]

    if len(valid) == 0:
        stats = {'mean': 0.0, 'min': 0.0, 'max': 0.0, 'std': 0.0}
        if include_percentiles:
            stats.update({'p25': 0.0, 'p50': 0.0, 'p75': 0.0})
        return stats

    stats = {
        'mean': float(np.mean(valid)),
        'min': float(np.min(valid)),
        'max': float(np.max(valid)),
        'std': float(np.std(valid))
    }

    if include_percentiles:
        percentiles = np.percentile(valid, [25, 50, 75])
        stats.update({
            'p25': float(percentiles[0]),
            'p50': float(percentiles[1]),
            'p75': float(percentiles[2])
        })

    return stats

def compute_quality_metrics(data: np.ndarray) -> dict:
    """Compute quality metrics for the data"""
    total_pixels = data.size
    valid_pixels = np.sum(np.isfinite(data))
    valid_percentage = (valid_pixels / total_pixels * 100) if total_pixels > 0 else 0.0

    return {
        'pixel_count': int(total_pixels),
        'valid_pixel_percentage': float(valid_percentage)
    }

# ============================================
# MAIN PROCESSING FUNCTION
# ============================================

async def process_farm_indices(bands: dict, generate_heatmaps: bool = True, bbox: list = None) -> dict:
    """
    Calculate all vegetation indices for a farm

    Args:
        bands: Dictionary with band arrays (blue, green, red, rededge1, nir, swir16)
        generate_heatmaps: Whether to generate heatmap images
        bbox: Bounding box [minx, miny, maxx, maxy]

    Returns:
        Dictionary with all indices and their statistics
    """

    results = {}

    # NDVI - with percentiles
    ndvi = calculate_ndvi(bands['nir'], bands['red'])
    results['ndvi'] = compute_statistics(ndvi, include_percentiles=True)
    if generate_heatmaps:
        results['ndvi']['heatmap'] = generate_heatmap(ndvi, cmap='RdYlGn')

    # EVI
    evi = calculate_evi(bands['nir'], bands['red'], bands['blue'])
    results['evi'] = compute_statistics(evi)
    if generate_heatmaps:
        results['evi']['heatmap'] = generate_heatmap(evi, cmap='RdYlGn', vmin=-3, vmax=3)

    # SAVI
    savi = calculate_savi(bands['nir'], bands['red'])
    results['savi'] = compute_statistics(savi)
    if generate_heatmaps:
        results['savi']['heatmap'] = generate_heatmap(savi, cmap='RdYlGn')

    # MSAVI
    msavi = calculate_msavi(bands['nir'], bands['red'])
    results['msavi'] = compute_statistics(msavi)

    # GNDVI
    gndvi = calculate_gndvi(bands['nir'], bands['green'])
    results['gndvi'] = compute_statistics(gndvi)

    # NDRE
    ndre = calculate_ndre(bands['nir'], bands['rededge1'])
    results['ndre'] = compute_statistics(ndre)
    if generate_heatmaps:
        results['ndre']['heatmap'] = generate_heatmap(ndre, cmap='RdYlGn')

    # NDWI
    ndwi = calculate_ndwi(bands['nir'], bands['swir16'])
    results['ndwi'] = compute_statistics(ndwi)
    if generate_heatmaps:
        results['ndwi']['heatmap'] = generate_heatmap(ndwi, cmap='RdYlBu')

    # CIG
    cig = calculate_cig(bands['nir'], bands['green'])
    results['cig'] = compute_statistics(cig)

    # CIRE
    cire = calculate_cire(bands['nir'], bands['rededge1'])
    results['cire'] = compute_statistics(cire)

    # ARVI
    arvi = calculate_arvi(bands['nir'], bands['red'], bands['blue'])
    results['arvi'] = {'mean': float(np.mean(arvi[np.isfinite(arvi)]))}

    # NDMI
    ndmi = calculate_ndmi(bands['nir'], bands['swir16'])
    results['ndmi'] = compute_statistics(ndmi)

    # LAI Estimate
    results['lai'] = {'estimate': estimate_lai(ndvi)}

    # Quality metrics
    results['quality'] = compute_quality_metrics(bands['nir'])

    # Georeferencing metadata
    if bbox:
        results['georef'] = {
            'bbox': bbox,
            'raster_width': bands['nir'].shape[-1] if bands['nir'].ndim >= 2 else 0,
            'raster_height': bands['nir'].shape[-2] if bands['nir'].ndim >= 2 else 0
        }

    return results
