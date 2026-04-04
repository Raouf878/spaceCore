# app/main.py
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, date, timedelta
import json
import logging

from app.config.config import settings
from app.database.database import supabase
from app.redis.redis_client import redis_client, FARM_QUEUE
from app.AI_AGENTS_V2.api.router import router as v2_router
from app.AI_AGENTS_V2.channels.router import router as channels_router
from app.AI_AGENTS_V2.channels.telegram_webhook import router as telegram_router
from app.AI_AGENTS_V2.graph_db.client import neo4j_client as neo4j_v2_client
from app.AI_AGENTS_V2.config import agent_config as v2_config
from app.AI_AGENTS_V2.core.diagnosis_store import diagnosis_store
from app.AI_AGENTS_V2.core.thread_cache import thread_cache

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ============================================
# MODELS
# ============================================

class Farm(BaseModel):
    farm_name: str
    geometry: dict  # GeoJSON polygon
    season_start: Optional[date] = None
    season_end: Optional[date] = None

class ProcessRequest(BaseModel):
    date: Optional[str] = None
    farm_ids: Optional[list[str]] = None

class BackfillRequest(BaseModel):
    season_start: Optional[date] = None   # override DB value
    season_end: Optional[date] = None     # defaults to today
    interval_days: int = 5

# ============================================
# LIFESPAN
# ============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 Starting FastAPI application...")

    try:
        await redis_client.ping()
        logger.info("✅ Redis connected")
    except Exception as e:
        logger.warning(f"⚠️ Redis not available: {e}")

    try:
        supabase.table('farm_boundaries').select('id').limit(1).execute()
        logger.info("✅ Supabase connected")
    except Exception as e:
        logger.warning(f"⚠️ Supabase error: {e}")
    try:
        await neo4j_v2_client.connect()
        print('✅ Neo4j V2 client connected')
    except Exception as e:
        print(f'⚠️ Neo4j V2 connection error: {e}')

    try:
        v2_config.validate()
    except ValueError as e:
        logger.error(f"⚠️ V2 Agent config error: {e}")

    # V2 persistence layers
    if await thread_cache.health_check():
        logger.info("✅ V2 Thread cache (Redis L1) connected")
    else:
        logger.warning("⚠️ V2 Thread cache unavailable — falling back to Supabase only")

    try:
        await diagnosis_store.ensure_collection()
        logger.info("✅ V2 Diagnosis store (Qdrant L3) ready")
    except Exception as e:
        logger.warning(f"⚠️ V2 Diagnosis store unavailable: {e}")

    yield

    # Cleanup
    await neo4j_v2_client.close()
    logger.info("👋 Shutting down...")

# ============================================
# APP
# ============================================

app = FastAPI(
    title="Crop Monitoring API",
    description="Satellite-based vegetation indices monitoring system",
    version="1.0.0",
    lifespan=lifespan
)
app.include_router(v2_router, tags=["AI Agents V2"])
app.include_router(channels_router)
app.include_router(telegram_router)


# ============================================
# MIDDLEWARE
# ============================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, replace with specific origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================
# BASIC ENDPOINTS
# ============================================

@app.get("/")
async def root():
    return {
        "message": "Crop Monitoring API is running!",
        "mode": "debug" if settings.debug else "production",
        "version": "1.0.0"
    }

@app.get("/health")
async def health():
    """Health check endpoint"""
    status = {"api": "healthy"}

    try:
        await redis_client.ping()
        queue_size = await redis_client.llen(FARM_QUEUE)
        status["redis"] = "connected"
        status["queue_size"] = queue_size
    except:
        status["redis"] = "disconnected"
        status["queue_size"] = 0

    try:
        supabase.table('farm_boundaries').select('id').limit(1).execute()
        status["supabase"] = "connected"
    except:
        status["supabase"] = "disconnected"

    return status

# ============================================
# FARM ENDPOINTS
# ============================================

@app.get("/farms")
async def list_farms(limit: int = 10, active_only: bool = True):
    """List all farms with bbox info"""
    try:
        query = supabase.table('farm_boundaries')\
            .select('id, farm_name, area_hectares, bbox, center_lat, center_lng, created_at, is_active, sentinel_tile')

        if active_only:
            query = query.eq('is_active', True)

        result = query.limit(limit).execute()
        
        # Add bbox status to each farm
        farms = []
        for farm in result.data:
            farm['has_bbox'] = farm.get('bbox') is not None
            farms.append(farm)
        
        return {
            "farms": farms, 
            "count": len(farms),
            "farms_with_bbox": sum(1 for f in farms if f['has_bbox'])
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/farms/{farm_id}", operation_id="get_farm_legacy")
async def get_farm_legacy(farm_id: str):
    """Get single farm details (legacy endpoint - use /farms router instead)"""
    try:
        result = supabase.table('farm_boundaries')\
            .select('*')\
            .eq('id', farm_id)\
            .single()\
            .execute()
        return result.data
    except Exception:
        raise HTTPException(status_code=404, detail="Farm not found")

@app.post("/farms")
async def create_farm(farm: Farm):
    """Create a new farm"""
    try:
        result = supabase.rpc('insert_farm', {
            'farm_name': farm.farm_name,
            'geojson': json.dumps(farm.geometry)
        }).execute()

        # Persist season dates if provided
        if farm.season_start or farm.season_end:
            farm_id = result.data[0]['id'] if isinstance(result.data, list) else result.data.get('id')
            if farm_id:
                update_payload = {}
                if farm.season_start:
                    update_payload['season_start'] = farm.season_start.isoformat()
                if farm.season_end:
                    update_payload['season_end'] = farm.season_end.isoformat()
                supabase.table('farm_boundaries').update(update_payload).eq('id', farm_id).execute()

        return {"message": "Farm created", "farm": result.data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================
# PROCESSING ENDPOINTS
# ============================================

@app.post("/process/start")
async def start_processing(request: ProcessRequest):
    """Queue farms for satellite processing"""

    process_date = request.date or datetime.now().strftime("%Y-%m-%d")

    try:
        # Get farms with bbox
        if request.farm_ids:
            farms_query = supabase.table('farm_boundaries')\
                .select('id, farm_name, bbox, geometry')\
                .in_('id', request.farm_ids)\
                .execute()
        else:
            farms_query = supabase.table('farm_boundaries')\
                .select('id, farm_name, bbox, geometry')\
                .eq('is_active', True)\
                .execute()

        farms = farms_query.data

        if not farms:
            return {"error": "No farms found"}

        # Separate farms with and without bbox
        farms_with_bbox = []
        farms_without_bbox = []
        
        for farm in farms:
            if farm.get('bbox') and len(farm['bbox']) == 4:
                farms_with_bbox.append(farm)
            else:
                farms_without_bbox.append(farm)
        
        if not farms_with_bbox:
            return {
                "error": "No farms with valid bbox found",
                "hint": "Run the bbox migration SQL or ensure farms have geometry",
                "farms_without_bbox": len(farms_without_bbox)
            }

        # Create job execution record
        job = supabase.table('job_executions').insert({
            'job_name': f'vegetation_indices_{process_date}',
            'status': 'running',
            'started_at': datetime.now().isoformat(),
            'metadata': {
                'date': process_date,
                'total_farms': len(farms_with_bbox),
                'skipped_farms': len(farms_without_bbox)
            }
        }).execute()

        job_id = job.data[0]['id']

        # Queue farms to Redis
        for farm in farms_with_bbox:
            job_data = {
                'job_id': job_id,
                'farm': {
                    'id': farm['id'],
                    'name': farm['farm_name'],
                    'bbox': farm['bbox']  # [min_lon, min_lat, max_lon, max_lat]
                },
                'date': process_date
            }
            await redis_client.lpush(FARM_QUEUE, json.dumps(job_data))

        logger.info(f"📋 Queued {len(farms_with_bbox)} farms for processing (Job: {job_id})")

        return {
            "job_id": job_id,
            "queued_farms": len(farms_with_bbox),
            "skipped_farms": len(farms_without_bbox),
            "date": process_date,
            "message": f"Queued {len(farms_with_bbox)} farms for processing"
        }

    except Exception as e:
        logger.error(f"Error starting processing: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/process/status/{job_id}")
async def get_job_status(job_id: str):
    """Get processing job status"""
    try:
        result = supabase.table('job_executions')\
            .select('*')\
            .eq('id', job_id)\
            .single()\
            .execute()

        data = result.data
        metadata = data.get('metadata', {})
        total = metadata.get('total_farms', 1)
        processed = data.get('farms_processed', 0)

        return {
            "job_id": job_id,
            "job_name": data['job_name'],
            "status": data['status'],
            "progress": f"{processed}/{total}",
            "percent": round((processed / total) * 100, 2) if total > 0 else 0,
            "started_at": data['started_at'],
            "completed_at": data['completed_at'],
            "farms_processed": processed,
            "farms_failed": data.get('farms_failed', 0),
            "execution_time_ms": data.get('execution_time_ms'),
            "metadata": metadata
        }
    except:
        raise HTTPException(status_code=404, detail="Job not found")

@app.get("/process/queue")
async def get_queue_status():
    """Check Redis queue status"""
    try:
        queue_size = await redis_client.llen(FARM_QUEUE)
        items = await redis_client.lrange(FARM_QUEUE, 0, 4)
        preview = [json.loads(item) for item in items]

        return {
            "queue_size": queue_size,
            "preview": preview
        }
    except Exception as e:
        return {"error": str(e), "queue_size": 0}

@app.delete("/process/queue/clear")
async def clear_queue():
    """Clear the processing queue"""
    try:
        await redis_client.delete(FARM_QUEUE)
        return {"message": "Queue cleared", "success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================
# BACKFILL ENDPOINTS
# ============================================

def generate_backfill_dates(start: date, end: date, interval_days: int = 5) -> list[date]:
    """Generate target dates from start to end stepping by interval_days"""
    dates = []
    current = start
    while current <= end:
        dates.append(current)
        current += timedelta(days=interval_days)
    if dates and dates[-1] < end:
        dates.append(end)
    return dates

@app.post("/farms/{farm_id}/backfill")
async def backfill_farm_indices(farm_id: str, request: BackfillRequest = BackfillRequest()):
    """
    Load all available indices from season_start to season_end (or today).
    Queues one processing job per date interval through the existing worker pipeline.
    """
    try:
        # 1. Fetch farm record
        farm_result = supabase.table('farm_boundaries')\
            .select('id, farm_name, bbox, season_start, season_end')\
            .eq('id', farm_id)\
            .single()\
            .execute()

        farm = farm_result.data
        if not farm:
            raise HTTPException(status_code=404, detail="Farm not found")

        # 2. Validate bbox
        raw_bbox = farm.get('bbox')
        if not raw_bbox or len(raw_bbox) != 4:
            raise HTTPException(status_code=400, detail="Farm is missing a valid bounding box")

        # 3. Resolve season dates (request overrides > DB values)
        season_start = request.season_start or (
            date.fromisoformat(farm['season_start']) if farm.get('season_start') else None
        )
        season_end = request.season_end or (
            date.fromisoformat(farm['season_end']) if farm.get('season_end') else None
        ) or date.today()

        if not season_start:
            raise HTTPException(
                status_code=400,
                detail="No season_start found. Provide it in the request or set it on the farm."
            )

        if season_start > date.today():
            raise HTTPException(status_code=400, detail="season_start cannot be in the future")

        if season_end > date.today():
            season_end = date.today()

        if season_start > season_end:
            raise HTTPException(status_code=400, detail="season_start must be before season_end")

        # Cap at 365 days
        if (season_end - season_start).days > 365:
            raise HTTPException(status_code=400, detail="Season range cannot exceed 365 days")

        # 4. Generate target dates
        interval = request.interval_days or settings.backfill_interval_days
        target_dates = generate_backfill_dates(season_start, season_end, interval)

        # 5. Create job execution record
        job = supabase.table('job_executions').insert({
            'job_name': f'backfill_{farm_id}_{season_start}_{season_end}',
            'status': 'running',
            'started_at': datetime.now().isoformat(),
            'metadata': {
                'type': 'backfill',
                'farm_id': farm_id,
                'season_start': season_start.isoformat(),
                'season_end': season_end.isoformat(),
                'interval_days': interval,
                'total_farms': len(target_dates)
            }
        }).execute()

        job_id = job.data[0]['id']

        # 6. Queue one item per date
        for target_date in target_dates:
            job_data = {
                'job_id': job_id,
                'farm': {
                    'id': farm['id'],
                    'name': farm['farm_name'],
                    'bbox': [float(c) for c in raw_bbox]
                },
                'date': target_date.isoformat()
            }
            await redis_client.lpush(FARM_QUEUE, json.dumps(job_data))

        logger.info(f"📋 Backfill queued {len(target_dates)} dates for farm {farm_id} (Job: {job_id})")

        return {
            "job_id": job_id,
            "farm_id": farm_id,
            "dates_queued": len(target_dates),
            "interval_days": interval,
            "season_start": season_start.isoformat(),
            "season_end": season_end.isoformat(),
            "message": f"Queued {len(target_dates)} dates for backfill processing"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error starting backfill for farm {farm_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ============================================
# INDICES ENDPOINTS
# ============================================

@app.get("/farms/{farm_id}/indices")
async def get_farm_indices(farm_id: str, limit: int = 30):
    """Get vegetation indices for a farm"""
    try:
        result = supabase.table('vegetation_indices')\
            .select('*')\
            .eq('farm_id', farm_id)\
            .order('date', desc=True)\
            .limit(limit)\
            .execute()
        return {"farm_id": farm_id, "indices": result.data, "count": len(result.data)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/farms/{farm_id}/indices/latest")
async def get_farm_latest_indices(farm_id: str, days: int = 30):
    """Get latest indices using SQL function"""
    try:
        result = supabase.rpc('get_farm_latest_indices', {
            'farm_uuid': farm_id,
            'days': days
        }).execute()

        return {
            "farm_id": farm_id,
            "days": days,
            "indices": result.data
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/farms/{farm_id}/indices/timeseries")
async def get_farm_time_series(farm_id: str, start_date: date, end_date: date):
    """Get time series data for charts"""
    try:
        result = supabase.rpc('get_farm_time_series', {
            'farm_uuid': farm_id,
            'start_date': start_date.isoformat(),
            'end_date': end_date.isoformat()
        }).execute()

        return {
            "farm_id": farm_id,
            "start_date": start_date,
            "end_date": end_date,
            "timeseries": result.data
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/farms/{farm_id}/health")
async def get_farm_health_status(farm_id: str):
    """Get farm health status"""
    try:
        result = supabase.rpc('get_farm_health', {
            'farm_uuid': farm_id
        }).execute()

        return {"farm_id": farm_id, "health": result.data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================
# ERROR & JOB TRACKING
# ============================================

@app.get("/farms/{farm_id}/errors")
async def get_farm_errors(farm_id: str, limit: int = 10):
    """Get processing errors for a farm"""
    try:
        result = supabase.table('processing_errors')\
            .select('*')\
            .eq('farm_id', farm_id)\
            .order('created_at', desc=True)\
            .limit(limit)\
            .execute()
        return {"errors": result.data, "count": len(result.data)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/jobs")
async def list_jobs(limit: int = 20):
    """List recent job executions"""
    try:
        result = supabase.table('job_executions')\
            .select('*')\
            .order('started_at', desc=True)\
            .limit(limit)\
            .execute()
        return {"jobs": result.data, "count": len(result.data)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ============================================
# TEST/DEBUG ENDPOINTS
# ============================================

@app.post("/test/simulate-processing")
async def simulate_processing(farm_id: str):
    """Simulate processing (without satellite data)"""
    import random

    try:
        fake_indices = {
            'farm_id': farm_id,
            'date': datetime.now().strftime("%Y-%m-%d"),
            'cloud_cover': round(random.uniform(0, 20), 2),
            'provider': 'test-simulation',
            'item_id': f'test_{datetime.now().strftime("%Y%m%d")}',

            # NDVI
            'ndvi_mean': round(random.uniform(0.3, 0.8), 4),
            'ndvi_min': round(random.uniform(0.1, 0.3), 4),
            'ndvi_max': round(random.uniform(0.7, 0.95), 4),
            'ndvi_std': round(random.uniform(0.05, 0.15), 4),
            'ndvi_p25': round(random.uniform(0.25, 0.4), 4),
            'ndvi_p50': round(random.uniform(0.4, 0.6), 4),
            'ndvi_p75': round(random.uniform(0.6, 0.75), 4),

            # EVI
            'evi_mean': round(random.uniform(0.2, 0.6), 4),
            'evi_std': round(random.uniform(0.05, 0.12), 4),

            # SAVI
            'savi_mean': round(random.uniform(0.2, 0.7), 4),
            'savi_std': round(random.uniform(0.05, 0.12), 4),

            # NDRE
            'ndre_mean': round(random.uniform(0.2, 0.5), 4),
            'ndre_std': round(random.uniform(0.03, 0.1), 4),

            # NDWI
            'ndwi_mean': round(random.uniform(-0.2, 0.3), 4),
            'ndwi_std': round(random.uniform(0.05, 0.15), 4),

            # GNDVI
            'gndvi_mean': round(random.uniform(0.3, 0.7), 4),
            'gndvi_std': round(random.uniform(0.05, 0.1), 4),

            # LAI
            'lai_estimate': round(random.uniform(1, 6), 2),

            # Quality
            'pixel_count': random.randint(10000, 50000),
            'valid_pixel_percentage': round(random.uniform(85, 100), 2)
        }

        result = supabase.table('vegetation_indices').upsert(fake_indices).execute()

        return {"message": "Simulated processing complete", "indices": result.data[0]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/test/recalculate-bbox")
async def recalculate_all_bbox():
    """Recalculate bbox for all farms"""
    try:
        result = supabase.rpc('recalculate_all_bbox').execute()
        return {"message": "Bbox recalculated", "result": result.data}
    except Exception as e:
        # If RPC doesn't exist, do it manually
        try:
            farms = supabase.table('farm_boundaries').select('id, geometry').execute()
            updated = 0
            for farm in farms.data:
                if farm.get('geometry'):
                    # Trigger the update to recalculate bbox
                    supabase.table('farm_boundaries')\
                        .update({'geometry': farm['geometry']})\
                        .eq('id', farm['id'])\
                        .execute()
                    updated += 1
            return {"message": f"Recalculated bbox for {updated} farms"}
        except Exception as e2:
            raise HTTPException(status_code=500, detail=str(e2))