# app/model/indices.py
from pydantic import BaseModel, Field
from typing import Optional
from datetime import date, datetime
from uuid import UUID

class VegetationIndices(BaseModel):
    """Model matching vegetation_indices table schema"""
    id: Optional[UUID] = None
    farm_id: UUID
    date: date
    cloud_cover: Optional[float] = Field(None, ge=0, le=100)
    item_id: Optional[str] = None
    provider: str = 'planetary-computer'

    # NDVI statistics
    ndvi_mean: Optional[float] = Field(None, ge=-1, le=1)
    ndvi_std: Optional[float] = None
    ndvi_min: Optional[float] = Field(None, ge=-1, le=1)
    ndvi_max: Optional[float] = Field(None, ge=-1, le=1)
    ndvi_p25: Optional[float] = None
    ndvi_p50: Optional[float] = None
    ndvi_p75: Optional[float] = None

    # EVI statistics
    evi_mean: Optional[float] = Field(None, ge=-3, le=3)
    evi_std: Optional[float] = None

    # SAVI statistics
    savi_mean: Optional[float] = Field(None, ge=-1, le=1)
    savi_std: Optional[float] = None

    # MSAVI statistics
    msavi_mean: Optional[float] = Field(None, ge=-1, le=1)
    msavi_std: Optional[float] = None

    # GNDVI statistics
    gndvi_mean: Optional[float] = Field(None, ge=-1, le=1)
    gndvi_std: Optional[float] = None

    # NDRE statistics
    ndre_mean: Optional[float] = Field(None, ge=-1, le=1)
    ndre_std: Optional[float] = None

    # NDWI statistics
    ndwi_mean: Optional[float] = Field(None, ge=-1, le=1)
    ndwi_std: Optional[float] = None

    # CIG statistics
    cig_mean: Optional[float] = Field(None, ge=0)
    cig_std: Optional[float] = None

    # CIRE statistics
    cire_mean: Optional[float] = Field(None, ge=0)
    cire_std: Optional[float] = None

    # ARVI statistics
    arvi_mean: Optional[float] = Field(None, ge=-1, le=1)

    # NDMI statistics
    ndmi_mean: Optional[float] = Field(None, ge=-1, le=1)
    ndmi_std: Optional[float] = None

    # LAI estimate
    lai_estimate: Optional[float] = Field(None, ge=0)

    # Quality metrics
    pixel_count: Optional[int] = None
    valid_pixel_percentage: Optional[float] = None

    # Heatmap URLs
    ndvi_heatmap_url: Optional[str] = None
    evi_heatmap_url: Optional[str] = None
    ndre_heatmap_url: Optional[str] = None
    ndwi_heatmap_url: Optional[str] = None
    savi_heatmap_url: Optional[str] = None

    # Georeferencing metadata
    bbox: Optional[list[float]] = Field(None, max_length=4)
    raster_width: Optional[int] = None
    raster_height: Optional[int] = None

    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ProcessingError(BaseModel):
    """Model matching processing_errors table schema"""
    id: Optional[UUID] = None
    farm_id: UUID
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    error_details: Optional[dict] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class JobExecution(BaseModel):
    """Model matching job_executions table schema"""
    id: Optional[UUID] = None
    job_name: str
    status: str = 'running'
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    farms_processed: int = 0
    farms_failed: int = 0
    execution_time_ms: Optional[int] = None
    metadata: Optional[dict] = None

    class Config:
        from_attributes = True
