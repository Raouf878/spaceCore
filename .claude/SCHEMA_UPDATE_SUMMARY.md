# Code Update Summary - SQL Schema Alignment

## Overview
Updated the entire codebase to match the SQL schema from `supabase/migrations/20240101000000_initial_schema.sql`

## Changes Made

### 1. Data Models ([app/model/indices.py](app/model/indices.py))
**Created comprehensive Pydantic models matching the SQL schema:**

- `VegetationIndices` - Maps to `vegetation_indices` table with all fields:
  - Basic info: farm_id, date, cloud_cover, item_id, provider
  - NDVI stats with percentiles (p25, p50, p75)
  - EVI, SAVI, MSAVI, GNDVI, NDRE, NDWI stats
  - CIG, CIRE, ARVI, NDMI stats
  - LAI estimate
  - Quality metrics: pixel_count, valid_pixel_percentage
  - Heatmap URLs for NDVI, EVI, NDRE, NDWI, SAVI
  - Georeferencing: bbox, raster dimensions

- `ProcessingError` - Maps to `processing_errors` table
- `JobExecution` - Maps to `job_executions` table

### 2. Main API ([app/main.py](app/main.py))
**Updated table names and added new endpoints:**

**Table Name Changes:**
- `farms` → `farm_boundaries`
- `crop_indices` → `vegetation_indices`
- `processing_jobs` → `job_executions`

**New Endpoints:**
- `GET /farms/{farm_id}/indices/latest` - Uses SQL function `get_farm_latest_indices()`
- `GET /farms/{farm_id}/indices/timeseries` - Uses SQL function `get_farm_time_series()`
- `GET /farms/{farm_id}/health` - Uses SQL function `get_farm_health()`
- `GET /farms/{farm_id}/errors` - Lists processing errors for a farm
- `GET /jobs` - Lists recent job executions

**Updated Endpoints:**
- `/farms` - Now queries `farm_boundaries` with `is_active` filter
- `/process/start` - Creates `job_executions` records
- `/process/status/{job_id}` - Returns full job execution details

### 3. Vegetation Indices Calculation ([app/controller/indices.py](app/controller/indices.py))
**Added all vegetation indices from SQL schema:**

**New Indices:**
- SAVI - Soil Adjusted Vegetation Index
- MSAVI - Modified Soil Adjusted Vegetation Index
- GNDVI - Green Normalized Difference Vegetation Index
- CIG - Chlorophyll Index Green
- CIRE - Chlorophyll Index Red Edge
- ARVI - Atmospherically Resistant Vegetation Index
- NDMI - Normalized Difference Moisture Index
- LAI - Leaf Area Index estimation

**Enhanced Statistics:**
- Added percentile calculations (p25, p50, p75) for NDVI
- Added quality metrics computation
- Added georeferencing metadata support
- Improved heatmap generation with configurable ranges

### 4. Worker Process ([app/controller/worker.py](app/controller/worker.py))
**Updated to match complete schema:**

**Database Record Structure:**
- Now saves all 13 vegetation indices with their statistics
- Includes NDVI percentiles (p25, p50, p75)
- Stores quality metrics (pixel_count, valid_pixel_percentage)
- Saves georeferencing metadata (bbox, raster dimensions)
- Records item_id and provider information

**Error Handling:**
- Added `log_processing_error()` function
- Logs errors to `processing_errors` table with structured details
- Handles NO_IMAGE_FOUND and PROCESSING_ERROR types

**Storage:**
- Updated bucket name: `crop-heatmaps` → `crop-monitoring` (matching SQL)
- Uploads 5 heatmap types: NDVI, EVI, NDRE, NDWI, SAVI

**Job Tracking:**
- Uses RPC functions for atomic updates when available
- Fallback to manual updates if RPC functions don't exist

## SQL Functions Used

The API now integrates with these PostgreSQL functions from the schema:

1. **`get_farm_latest_indices(farm_uuid, days)`**
   - Returns latest indices with heatmap URLs
   - Used in: `GET /farms/{farm_id}/indices/latest`

2. **`get_farm_time_series(farm_uuid, start_date, end_date)`**
   - Returns time series data for charts
   - Used in: `GET /farms/{farm_id}/indices/timeseries`

3. **`get_farm_health(farm_uuid)`**
   - Returns farm health assessment
   - Used in: `GET /farms/{farm_id}/health`

## Database Schema Alignment

### Tables
- ✅ `vegetation_indices` - All 40+ fields mapped
- ✅ `processing_errors` - Full error logging support
- ✅ `job_executions` - Complete job tracking

### Storage
- ✅ Bucket: `crop-monitoring` (public read access)
- ✅ Heatmap paths: `heatmaps/{farm_id}/{date}/{index}.png`

### Indices Used
- `idx_veg_indices_farm_date` - Farm + date queries
- `idx_veg_indices_date` - Date-based queries
- `idx_processing_errors_farm` - Error lookups
- `idx_job_executions_date` - Job history

## Testing Recommendations

1. **Test SQL Functions:**
   ```bash
   # Make sure these RPC functions exist in your database
   SELECT get_farm_latest_indices('farm-uuid', 30);
   SELECT get_farm_time_series('farm-uuid', '2024-01-01', '2024-12-31');
   SELECT get_farm_health('farm-uuid');
   ```

2. **Test Storage Bucket:**
   ```bash
   # Verify crop-monitoring bucket exists and has correct policies
   ```

3. **Test API Endpoints:**
   ```bash
   # Health check
   curl http://localhost:8000/health

   # List farms
   curl http://localhost:8000/farms

   # Get farm health
   curl http://localhost:8000/farms/{farm_id}/health

   # Get time series
   curl http://localhost:8000/farms/{farm_id}/indices/timeseries?start_date=2024-01-01&end_date=2024-12-31
   ```

## Migration Notes

### Required Database Objects
The code expects these to exist in your database:

1. **RPC Functions (optional, but recommended):**
   - `increment_job_processed(job_uuid UUID)`
   - `increment_job_failed(job_uuid UUID)`
   - `insert_farm(farm_name TEXT, geojson TEXT)`

2. **Storage Bucket:**
   - Name: `crop-monitoring`
   - Public: true
   - Policies: Set as per SQL schema

### Breaking Changes
- Table name changes require existing data migration
- Old `crop_indices` records need migration to `vegetation_indices`
- Storage bucket name changed (may need file migration)

## New Features

1. **Comprehensive Indices:** 13 vegetation indices vs 4 previously
2. **Quality Metrics:** Pixel count and valid pixel percentage tracking
3. **Error Tracking:** Structured error logging with details
4. **Job Monitoring:** Enhanced job execution tracking
5. **Health Assessment:** Farm health status via SQL function
6. **Time Series:** Built-in time series queries for dashboards

## Files Modified

- ✅ [app/model/indices.py](app/model/indices.py) - New file with complete models
- ✅ [app/main.py](app/main.py) - Updated table names and endpoints
- ✅ [app/controller/indices.py](app/controller/indices.py) - All indices implemented
- ✅ [app/controller/worker.py](app/controller/worker.py) - Complete schema support
