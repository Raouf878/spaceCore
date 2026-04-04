# app/controller/worker.py
import asyncio
import json
from datetime import datetime
from app.redis.redis_client import redis_client, FARM_QUEUE
from app.database.database import supabase
from app.controller.planetary import search_sentinel_images, load_bands
from app.controller.indices import process_farm_indices
from app.config.config import settings
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def upload_heatmap(farm_id: str, index_name: str, date: str, image_bytes: bytes) -> str:
    """Upload heatmap to Supabase Storage and return public URL"""
    path = f"heatmaps/{farm_id}/{date}/{index_name}.png"

    try:
        # Upload to storage
        supabase.storage.from_("crop-monitoring").upload(
            path,
            image_bytes,
            {"content-type": "image/png", "upsert": "true"}
        )

        # Get public URL
        url = supabase.storage.from_("crop-monitoring").get_public_url(path)
        return url
    
    except Exception as e:
        logger.error(f"Failed to upload heatmap {index_name}: {e}")
        raise


def log_processing_error(farm_id: str, error_type: str, error_message: str, error_details: dict = None):
    """Log processing error to database"""
    try:
        supabase.table('processing_errors').insert({
            'farm_id': farm_id,
            'error_type': error_type,
            'error_message': error_message,
            'error_details': error_details or {}
        }).execute()
    except Exception as e:
        logger.error(f"Failed to log error to database: {e}")


async def process_single_farm(farm_data: dict, date: str, job_id: str):
    """Process indices for a single farm"""
    farm_id = farm_data['id']
    raw_bbox = farm_data.get('bbox')
    
    if not raw_bbox or len(raw_bbox) != 4:
        raise ValueError(f"Farm {farm_id} is missing a valid bbox")

    try:
        bbox = [float(coord) for coord in raw_bbox]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Farm {farm_id} bbox contains non-numeric values: {raw_bbox}") from exc

    try:
        logger.info(f"🌱 Processing farm {farm_id}")
        logger.debug(f"Using bbox {bbox}")

        # 1. Search for satellite image
        item = await search_sentinel_images(bbox, date, settings.max_cloud_cover)

        if not item:
            logger.warning(f"No image found for farm {farm_id}")
            log_processing_error(
                farm_id,
                'NO_IMAGE_FOUND',
                f'No Sentinel-2 image found for date {date}',
                {'date': date, 'bbox': bbox}
            )
            return {'status': 'no_image', 'farm_id': farm_id}

        cloud_cover = item.properties.get("eo:cloud_cover", 0)
        item_id = item.id
        logger.info(f"🛰️ Found scene {item_id} (cloud: {cloud_cover:.1f}%)")

        # 2. Load bands
        bands = await load_bands(item, bbox)
        logger.info(f"📥 Loaded {len(bands)} bands")

        # 3. Calculate indices
        results = await process_farm_indices(bands, generate_heatmaps=True, bbox=bbox)
        logger.info(f"📊 Calculated indices - NDVI mean: {results['ndvi']['mean']:.3f}")

        # 4. Upload heatmaps to Supabase Storage
        heatmap_urls = {}
        for index_name in ['ndvi', 'evi', 'ndre', 'ndwi', 'savi']:
            if index_name in results and results[index_name].get('heatmap'):
                try:
                    url = await upload_heatmap(
                        farm_id=farm_id,
                        index_name=index_name,
                        date=date,
                        image_bytes=results[index_name]['heatmap']
                    )
                    heatmap_urls[f"{index_name}_heatmap_url"] = url
                    logger.info(f"📸 Uploaded {index_name} heatmap")
                except Exception as e:
                    logger.warning(f"Failed to upload {index_name} heatmap: {e}")
                finally:
                    # Remove bytes (don't store raw bytes in database)
                    results[index_name].pop('heatmap', None)

        # 5. Build database record
        record = {
            'farm_id': farm_id,
            'date': date,
            'cloud_cover': cloud_cover,
            'item_id': item_id,
            'provider': 'planetary-computer',

            # NDVI
            'ndvi_mean': results['ndvi']['mean'],
            'ndvi_std': results['ndvi']['std'],
            'ndvi_min': results['ndvi']['min'],
            'ndvi_max': results['ndvi']['max'],
            'ndvi_p25': results['ndvi'].get('p25'),
            'ndvi_p50': results['ndvi'].get('p50'),
            'ndvi_p75': results['ndvi'].get('p75'),

            # EVI
            'evi_mean': results['evi']['mean'],
            'evi_std': results['evi']['std'],

            # SAVI
            'savi_mean': results['savi']['mean'],
            'savi_std': results['savi']['std'],

            # MSAVI
            'msavi_mean': results['msavi']['mean'],
            'msavi_std': results['msavi']['std'],

            # GNDVI
            'gndvi_mean': results['gndvi']['mean'],
            'gndvi_std': results['gndvi']['std'],

            # NDRE
            'ndre_mean': results['ndre']['mean'],
            'ndre_std': results['ndre']['std'],

            # NDWI
            'ndwi_mean': results['ndwi']['mean'],
            'ndwi_std': results['ndwi']['std'],

            # CIG
            'cig_mean': results['cig']['mean'],
            'cig_std': results['cig']['std'],

            # CIRE
            'cire_mean': results['cire']['mean'],
            'cire_std': results['cire']['std'],

            # ARVI
            'arvi_mean': results['arvi']['mean'],

            # NDMI
            'ndmi_mean': results['ndmi']['mean'],
            'ndmi_std': results['ndmi']['std'],

            # LAI
            'lai_estimate': results['lai']['estimate'],

            # Quality
            'pixel_count': results['quality']['pixel_count'],
            'valid_pixel_percentage': results['quality']['valid_pixel_percentage'],

            # Heatmap URLs (uploaded to storage)
            **heatmap_urls,

            # Georeferencing
            'bbox': results.get('georef', {}).get('bbox', bbox),
            'raster_width': results.get('georef', {}).get('raster_width'),
            'raster_height': results.get('georef', {}).get('raster_height'),
        }

        # 6. Save to database
        supabase.table('vegetation_indices').upsert(record).execute()

        logger.info(f"✅ Completed farm {farm_id}")
        return {'status': 'success', 'farm_id': farm_id}

    except Exception as e:
        logger.exception(f"❌ Error processing farm {farm_id}")

        log_processing_error(
            farm_id,
            'PROCESSING_ERROR',
            str(e),
            {'date': date, 'bbox': bbox, 'job_id': job_id}
        )

        return {'status': 'error', 'farm_id': farm_id, 'error': str(e)}


async def worker_loop():
    """Main worker loop"""
    logger.info("🔄 Worker started, waiting for jobs...")

    while True:
        try:
            result = await redis_client.brpop(FARM_QUEUE, timeout=30)

            if result is None:
                continue

            _, job_json = result
            job = json.loads(job_json)

            farm_data = job['farm']
            date = job['date']
            job_id = job['job_id']

            process_result = await process_single_farm(farm_data, date, job_id)

            # Update job progress
            try:
                if process_result['status'] == 'success':
                    supabase.rpc('increment_job_processed', {'job_uuid': job_id}).execute()
                else:
                    supabase.rpc('increment_job_failed', {'job_uuid': job_id}).execute()
            except Exception as e:
                logger.warning(f"RPC not available, updating manually")
                try:
                    job_data = supabase.table('job_executions').select('*').eq('id', job_id).single().execute()
                    if job_data.data:
                        if process_result['status'] == 'success':
                            count = (job_data.data.get('farms_processed') or 0) + 1
                            supabase.table('job_executions').update({'farms_processed': count}).eq('id', job_id).execute()
                        else:
                            count = (job_data.data.get('farms_failed') or 0) + 1
                            supabase.table('job_executions').update({'farms_failed': count}).eq('id', job_id).execute()
                except Exception as update_error:
                    logger.error(f"Failed to update job: {update_error}")

            # Check if job is complete and mark it as finished
            try:
                job_record = supabase.table('job_executions').select('farms_processed, farms_failed, metadata').eq('id', job_id).single().execute()
                if job_record.data:
                    total = job_record.data.get('metadata', {}).get('total_farms', 0)
                    done = (job_record.data.get('farms_processed') or 0) + (job_record.data.get('farms_failed') or 0)
                    if total > 0 and done >= total:
                        supabase.table('job_executions').update({
                            'status': 'completed',
                            'completed_at': datetime.now().isoformat()
                        }).eq('id', job_id).execute()
                        logger.info(f"🏁 Job {job_id} completed ({done}/{total})")
            except Exception as e:
                logger.warning(f"Failed to check job completion: {e}")

        except Exception as e:
            logger.error(f"Worker error: {e}")
            await asyncio.sleep(5)


async def run_workers(num_workers: int = 10):
    """Run multiple workers"""
    logger.info(f"🚀 Starting {num_workers} workers...")
    workers = [worker_loop() for _ in range(num_workers)]
    await asyncio.gather(*workers)


if __name__ == "__main__":
    asyncio.run(run_workers(settings.max_workers))