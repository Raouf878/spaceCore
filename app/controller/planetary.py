# app/planetary.py
import planetary_computer
import pystac_client
import numpy as np
import rioxarray
from datetime import datetime, timedelta
import asyncio
from concurrent.futures import ThreadPoolExecutor
from rasterio.warp import transform_bounds
from rasterio.enums import Resampling

# Thread pool for blocking IO
executor = ThreadPoolExecutor(max_workers=20)

# Connect to Planetary Computer STAC
catalog = pystac_client.Client.open(
    "https://planetarycomputer.microsoft.com/api/stac/v1",
    modifier=planetary_computer.sign_inplace
)

async def search_sentinel_images(bbox: list, date: str, max_cloud: float = 20):
    """Search for Sentinel-2 images"""
    
    # Search window: 10 days before target date
    target_date = datetime.strptime(date, "%Y-%m-%d")
    start_date = target_date - timedelta(days=10)
    
    def _search():
        search = catalog.search(
            collections=["sentinel-2-l2a"],
            bbox=bbox,
            datetime=f"{start_date.strftime('%Y-%m-%d')}/{date}",
            query={"eo:cloud_cover": {"lt": max_cloud}}
        )
        items = list(search.items())
        # Sort by cloud cover, return best
        if items:
            items.sort(key=lambda x: x.properties.get("eo:cloud_cover", 100))
            return items[0]
        return None
    
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(executor, _search)


async def load_bands(item, bbox: list) -> dict:
    """Load required bands for index calculation"""
    
    def _load():
        bands = {}
        band_names = {
            'B02': 'blue',
            'B03': 'green', 
            'B04': 'red',
            'B05': 'rededge1',
            'B08': 'nir',
            'B11': 'swir16'
        }
        
        reference = None
        for band_id, name in band_names.items():
            href = planetary_computer.sign(item.assets[band_id].href)

            # Load and clip to bbox
            da = rioxarray.open_rasterio(href, chunks="auto")

            # Sentinel-2 products are stored in UTM; reproject the geographic bbox before clipping
            data_crs = da.rio.crs
            clip_bounds = bbox
            if data_crs and data_crs.to_epsg() != 4326:
                try:
                    clip_bounds = transform_bounds("EPSG:4326", data_crs, *bbox, densify_pts=21)
                except Exception as exc:
                    raise ValueError(f"Failed to transform bbox {bbox} to {data_crs}: {exc}")

            try:
                clipped = da.rio.clip_box(*clip_bounds)
            except Exception as exc:
                # Re-raise with clearer context so callers can log the offending bounds/asset
                raise ValueError(f"No raster data found for band {band_id} within bounds {clip_bounds}: {exc}")

            if reference is None:
                reference = clipped
            else:
                if clipped.shape != reference.shape or clipped.rio.resolution() != reference.rio.resolution():
                    clipped = clipped.rio.reproject_match(reference, resampling=Resampling.bilinear)

            # Load into memory
            bands[name] = clipped.values.astype(np.float32) / 10000.0
        
        return bands
    
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(executor, _load)