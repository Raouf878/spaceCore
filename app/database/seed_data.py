"""
Database Seeder for SpaceCore Agricultural Platform
=====================================================

Populates the database with realistic test data including:
- Users
- Farm boundaries
- Vegetation indices with disease/stress indicators
- Processing errors

This seeder creates data that corresponds to the Neo4j knowledge graph,
with vegetation indices showing various stress conditions like:
- Water stress (mild, moderate, severe)
- Nitrogen deficiency
- Fungal disease
- Heat stress
"""

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4
import random
from typing import Dict, Any, List

sys.path.insert(0, '.')

from app.database.database import supabase
from app.config.config import settings


# ═══════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════

def generate_polygon_bbox(center_lat: float, center_lng: float, size_hectares: float):
    """
    Generate a rectangular polygon and bbox for a farm boundary.

    Args:
        center_lat: Center latitude
        center_lng: Center longitude
        size_hectares: Farm size in hectares

    Returns:
        tuple: (geometry_dict, bbox_array)
    """
    # Approximate degrees per km at this latitude
    lat_km = 0.009  # ~1km
    lng_km = 0.0145  # ~1km at 55°N latitude

    # Calculate rectangle dimensions
    area_km2 = size_hectares / 100
    side_km = area_km2 ** 0.5

    lat_offset = (side_km / 2) * lat_km
    lng_offset = (side_km / 2) * lng_km

    # Create rectangle coordinates
    coordinates = [[
        [center_lng - lng_offset, center_lat - lat_offset],  # SW
        [center_lng + lng_offset, center_lat - lat_offset],  # SE
        [center_lng + lng_offset, center_lat + lat_offset],  # NE
        [center_lng - lng_offset, center_lat + lat_offset],  # NW
        [center_lng - lng_offset, center_lat - lat_offset],  # Close polygon
    ]]

    geometry = {
        "type": "Polygon",
        "coordinates": coordinates
    }

    bbox = [
        center_lng - lng_offset,  # min_lng
        center_lat - lat_offset,  # min_lat
        center_lng + lng_offset,  # max_lng
        center_lat + lat_offset,  # max_lat
    ]

    return geometry, bbox


def calculate_stressed_indices(
    stress_type: str,
    severity: str,
    base_date: datetime,
    growth_stage: str = "bbch_21_30"
) -> List[Dict[str, Any]]:
    """
    Generate vegetation index values for different stress conditions.

    Args:
        stress_type: Type of stress (water_stress, nitrogen_deficiency, fungal_disease, heat_stress, healthy)
        severity: Severity level (mild, moderate, severe)
        base_date: Starting date for time series
        growth_stage: BBCH growth stage

    Returns:
        List of vegetation index records
    """
    indices = []

    # Define optimal ranges for Tillering stage (bbch_21_30)
    optimal = {
        "ndvi": (0.45, 0.75),
        "ndre": (0.20, 0.40),
        "ndwi": (-0.10, 0.15),
        "ndmi": (-0.05, 0.20),
        "gndvi": (0.35, 0.65),
        "evi": (0.30, 0.60),
        "savi": (0.35, 0.65),
        "msavi": (0.35, 0.65),
    }

    # Define stress patterns based on knowledge graph
    stress_patterns = {
        "healthy": {
            "ndvi": 0.0,
            "ndre": 0.0,
            "ndwi": 0.0,
            "ndmi": 0.0,
            "gndvi": 0.0,
        },
        "water_stress": {
            "mild": {"ndvi": -0.10, "ndwi": -0.25, "ndmi": -0.20, "gndvi": -0.08, "ndre": -0.05},
            "moderate": {"ndvi": -0.20, "ndwi": -0.40, "ndmi": -0.35, "gndvi": -0.15, "ndre": -0.10},
            "severe": {"ndvi": -0.35, "ndwi": -0.55, "ndmi": -0.50, "gndvi": -0.25, "ndre": -0.18},
        },
        "nitrogen_deficiency": {
            "mild": {"ndvi": -0.08, "ndre": -0.25, "gndvi": -0.20, "ndwi": -0.02, "ndmi": -0.02},
            "moderate": {"ndvi": -0.18, "ndre": -0.40, "gndvi": -0.35, "ndwi": -0.05, "ndmi": -0.05},
            "severe": {"ndvi": -0.30, "ndre": -0.55, "gndvi": -0.50, "ndwi": -0.08, "ndmi": -0.08},
        },
        "fungal_disease": {
            "mild": {"ndvi": -0.12, "ndre": -0.08, "gndvi": -0.10, "ndwi": -0.05, "ndmi": -0.05},
            "moderate": {"ndvi": -0.22, "ndre": -0.15, "gndvi": -0.18, "ndwi": -0.10, "ndmi": -0.10},
            "severe": {"ndvi": -0.38, "ndre": -0.25, "gndvi": -0.30, "ndwi": -0.15, "ndmi": -0.15},
        },
        "heat_stress": {
            "mild": {"ndvi": -0.08, "ndwi": -0.15, "ndmi": -0.12, "gndvi": -0.06, "ndre": -0.05},
            "moderate": {"ndvi": -0.15, "ndwi": -0.30, "ndmi": -0.25, "gndvi": -0.12, "ndre": -0.10},
            "severe": {"ndvi": -0.25, "ndwi": -0.45, "ndmi": -0.40, "gndvi": -0.20, "ndre": -0.15},
        },
    }

    # Get stress adjustments
    if stress_type == "healthy":
        adjustments = stress_patterns["healthy"]
    else:
        adjustments = stress_patterns.get(stress_type, {}).get(severity, {})

    # Generate 5 observations over 30 days showing progression
    for day_offset in [0, 7, 14, 21, 28]:
        date = base_date + timedelta(days=day_offset)

        # Progressive worsening for stress conditions
        progression_factor = 1.0 + (day_offset / 28.0) * 0.5  # Up to 50% worse by day 28

        # Calculate index values
        ndvi_base = random.uniform(*optimal["ndvi"])
        ndvi_adjustment = adjustments.get("ndvi", 0) * progression_factor
        ndvi_mean = max(-1, min(1, ndvi_base + ndvi_adjustment))

        ndre_base = random.uniform(*optimal["ndre"])
        ndre_adjustment = adjustments.get("ndre", 0) * progression_factor
        ndre_mean = max(-1, min(1, ndre_base + ndre_adjustment))

        ndwi_base = random.uniform(*optimal["ndwi"])
        ndwi_adjustment = adjustments.get("ndwi", 0) * progression_factor
        ndwi_mean = max(-1, min(1, ndwi_base + ndwi_adjustment))

        ndmi_base = random.uniform(*optimal["ndmi"])
        ndmi_adjustment = adjustments.get("ndmi", 0) * progression_factor
        ndmi_mean = max(-1, min(1, ndmi_base + ndmi_adjustment))

        gndvi_base = random.uniform(*optimal["gndvi"])
        gndvi_adjustment = adjustments.get("gndvi", 0) * progression_factor
        gndvi_mean = max(-1, min(1, gndvi_base + gndvi_adjustment))

        # Calculate other derived indices
        evi_mean = ndvi_mean * 0.75
        savi_mean = ndvi_mean * 0.85
        msavi_mean = ndvi_mean * 0.88

        # LAI estimate based on NDVI
        lai_estimate = max(0, (ndvi_mean - 0.1) * 6)

        record = {
            "date": date.strftime("%Y-%m-%d"),
            "cloud_cover": random.uniform(0, 15),
            "item_id": f"sentinel-2-l2a_{date.strftime('%Y%m%d')}",
            "provider": "planetary-computer",

            # NDVI
            "ndvi_mean": round(ndvi_mean, 4),
            "ndvi_std": round(random.uniform(0.02, 0.08), 4),
            "ndvi_min": round(max(-1, ndvi_mean - random.uniform(0.1, 0.2)), 4),
            "ndvi_max": round(min(1, ndvi_mean + random.uniform(0.05, 0.15)), 4),
            "ndvi_p25": round(ndvi_mean - random.uniform(0.02, 0.05), 4),
            "ndvi_p50": round(ndvi_mean, 4),
            "ndvi_p75": round(ndvi_mean + random.uniform(0.02, 0.05), 4),

            # EVI
            "evi_mean": round(evi_mean, 4),
            "evi_std": round(random.uniform(0.02, 0.06), 4),

            # SAVI
            "savi_mean": round(savi_mean, 4),
            "savi_std": round(random.uniform(0.02, 0.06), 4),

            # MSAVI
            "msavi_mean": round(msavi_mean, 4),
            "msavi_std": round(random.uniform(0.02, 0.06), 4),

            # GNDVI
            "gndvi_mean": round(gndvi_mean, 4),
            "gndvi_std": round(random.uniform(0.02, 0.06), 4),

            # NDRE
            "ndre_mean": round(ndre_mean, 4),
            "ndre_std": round(random.uniform(0.02, 0.06), 4),

            # NDWI
            "ndwi_mean": round(ndwi_mean, 4),
            "ndwi_std": round(random.uniform(0.02, 0.06), 4),

            # NDMI
            "ndmi_mean": round(ndmi_mean, 4),
            "ndmi_std": round(random.uniform(0.02, 0.06), 4),

            # CIG, CIRE, ARVI (simplified)
            "cig_mean": round(max(0, gndvi_mean * 2), 4),
            "cig_std": round(random.uniform(0.02, 0.06), 4),
            "cire_mean": round(max(0, ndre_mean * 2.5), 4),
            "cire_std": round(random.uniform(0.02, 0.06), 4),
            "arvi_mean": round(ndvi_mean * 0.95, 4),

            # LAI
            "lai_estimate": round(lai_estimate, 2),

            # Quality metrics
            "pixel_count": random.randint(8000, 12000),
            "valid_pixel_percentage": round(random.uniform(85, 99), 2),

            # Heatmap URLs (simulated)
            "ndvi_heatmap_url": f"https://storage.example.com/heatmaps/ndvi_{date.strftime('%Y%m%d')}.tif",
            "evi_heatmap_url": f"https://storage.example.com/heatmaps/evi_{date.strftime('%Y%m%d')}.tif",
            "ndre_heatmap_url": f"https://storage.example.com/heatmaps/ndre_{date.strftime('%Y%m%d')}.tif",
            "ndwi_heatmap_url": f"https://storage.example.com/heatmaps/ndwi_{date.strftime('%Y%m%d')}.tif",
            "savi_heatmap_url": f"https://storage.example.com/heatmaps/savi_{date.strftime('%Y%m%d')}.tif",

            # Georeferencing
            "bbox": None,  # Will be set per farm
            "raster_width": 1024,
            "raster_height": 1024,
        }

        indices.append(record)

    return indices


# ═══════════════════════════════════════════════════════════════════════
# SEED DATA
# ═══════════════════════════════════════════════════════════════════════

async def seed_database():
    """Main seeder function."""
    print("\n🌱 Starting database seeding...\n")
    print("⚠️  This will add TEST data alongside your existing data")
    print("    Test farms will be prefixed with 'TEST_'\n")

    # ───────────────────────────────────────────────────────────────────
    # 1. USERS - Create test users in auth system AND Users table
    # ───────────────────────────────────────────────────────────────────
    print("👤 Creating test users in auth system...")

    test_users = [
        {
            "email": "test.jonas@farmtech.lt",
            "password": "TestPassword123!",
            "first_name": "Jonas",
            "last_name": "Petrauskas",
        },
        {
            "email": "test.marija@agritech.lt",
            "password": "TestPassword123!",
            "first_name": "Marija",
            "last_name": "Kazlauskienė",
        },
        {
            "email": "test.petras@grain.lt",
            "password": "TestPassword123!",
            "first_name": "Petras",
            "last_name": "Jankauskas",
        },
    ]

    user_ids = []

    # First, try to delete existing test users to avoid duplicates
    print("  🗑️  Cleaning up old test users...")
    for test_user in test_users:
        try:
            # Delete from public.Users table
            supabase.table("Users").delete().eq('email', test_user['email']).execute()
        except:
            pass

    # Create users in Supabase Auth (this creates entries in auth.users)
    for test_user in test_users:
        try:
            # Try to create user via Supabase Auth Admin API
            response = supabase.auth.admin.create_user({
                "email": test_user["email"],
                "password": test_user["password"],
                "email_confirm": True,
                "user_metadata": {
                    "first_name": test_user["first_name"],
                    "last_name": test_user["last_name"]
                }
            })

            if response.user:
                user_id = response.user.id
                user_ids.append(user_id)
                print(f"  ✅ Created auth user: {test_user['email']} (ID: {user_id[:8]}...)")

                # Also create entry in public.Users table for profile data
                try:
                    supabase.table("Users").insert({
                        "id": user_id,
                        "email": test_user["email"],
                        "first_name": test_user["first_name"],
                        "last_name": test_user["last_name"],
                        "role": "farmer",
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    }).execute()
                    print(f"  ✅ Created profile in Users table for {test_user['email']}")
                except Exception as e:
                    print(f"  ⚠️  Note: Could not create Users profile: {e}")

        except Exception as e:
            # User might already exist, try to get existing user
            print(f"  ⚠️  Could not create {test_user['email']}: {e}")
            print(f"  🔍 Trying to find existing user...")

            try:
                # Try to list auth users and find by email
                users_response = supabase.auth.admin.list_users()
                if users_response and hasattr(users_response, '__iter__'):
                    for auth_user in users_response:
                        if hasattr(auth_user, 'email') and auth_user.email == test_user["email"]:
                            user_id = auth_user.id
                            user_ids.append(user_id)
                            print(f"  ✅ Found existing auth user: {test_user['email']} (ID: {user_id[:8]}...)")

                            # Ensure user exists in public.Users table too
                            try:
                                supabase.table("Users").upsert({
                                    "id": user_id,
                                    "email": test_user["email"],
                                    "first_name": test_user["first_name"],
                                    "last_name": test_user["last_name"],
                                    "role": "farmer",
                                    "created_at": datetime.now(timezone.utc).isoformat(),
                                }).execute()
                            except:
                                pass  # Ignore if already exists
                            break
            except Exception as e2:
                # Fallback: try public.Users table
                try:
                    result = supabase.table("Users").select("id").eq("email", test_user["email"]).execute()
                    if result.data and len(result.data) > 0:
                        user_id = result.data[0]["id"]
                        user_ids.append(user_id)
                        print(f"  ✅ Using existing user from Users table: {test_user['email']} (ID: {user_id[:8]}...)")
                except Exception as e3:
                    print(f"  ❌ Could not find existing user: {e2}")

    if not user_ids:
        print("\n❌ Failed to create or find any users!")
        print("   The seeder needs users to create farms.")
        print("\n💡 Please ensure:")
        print("   1. Your SUPABASE_KEY is the 'service_role' key (not anon key)")
        print("   2. You have proper permissions to create auth users")
        print("   3. Or create users manually via Supabase Dashboard\n")
        return

    print(f"\n✅ Ready to seed with {len(user_ids)} user(s)\n")

    # ───────────────────────────────────────────────────────────────────
    # 2. FARM BOUNDARIES & FARMS
    # ───────────────────────────────────────────────────────────────────
    print("\n🚜 Creating farms...")

    # Farm configurations with stress conditions for testing
    farm_configs = [
        {
            "user_idx": 0,
            "farm_name": "TEST_Kaunas_North_Field",
            "center_lat": 54.9837,
            "center_lng": 23.9668,
            "size_hectares": 45.5,
            "crop_type": "wheat",
            "stress_type": "water_stress",
            "severity": "moderate",
            "description": "Experiencing moderate water stress during tillering stage",
        },
        {
            "user_idx": 0,
            "farm_name": "TEST_Kaunas_South_Field",
            "center_lat": 54.8837,
            "center_lng": 23.9568,
            "size_hectares": 38.2,
            "crop_type": "wheat",
            "stress_type": "nitrogen_deficiency",
            "severity": "mild",
            "description": "Shows signs of mild nitrogen deficiency",
        },
        {
            "user_idx": 1,
            "farm_name": "TEST_Vilnius_East_Farm",
            "center_lat": 54.7237,
            "center_lng": 25.3418,
            "size_hectares": 62.8,
            "crop_type": "wheat",
            "stress_type": "fungal_disease",
            "severity": "moderate",
            "description": "Fungal infection detected in flowering stage",
        },
        {
            "user_idx": 1,
            "farm_name": "TEST_Vilnius_West_Farm",
            "center_lat": 54.7137,
            "center_lng": 25.2218,
            "size_hectares": 55.3,
            "crop_type": "wheat",
            "stress_type": "healthy",
            "severity": "none",
            "description": "Healthy field with optimal conditions",
        },
        {
            "user_idx": 2,
            "farm_name": "TEST_Klaipeda_Coastal_Field",
            "center_lat": 55.7037,
            "center_lng": 21.1443,
            "size_hectares": 72.1,
            "crop_type": "wheat",
            "stress_type": "water_stress",
            "severity": "severe",
            "description": "Severe water stress during grain development",
        },
        {
            "user_idx": 2,
            "farm_name": "TEST_Panevezys_Valley",
            "center_lat": 55.7347,
            "center_lng": 24.3635,
            "size_hectares": 51.7,
            "crop_type": "wheat",
            "stress_type": "heat_stress",
            "severity": "moderate",
            "description": "Heat stress affecting grain fill",
        },
        {
            "user_idx": 2,
            "farm_name": "TEST_Siauliai_Plains",
            "center_lat": 55.9349,
            "center_lng": 23.3138,
            "size_hectares": 48.9,
            "crop_type": "wheat",
            "stress_type": "nitrogen_deficiency",
            "severity": "moderate",
            "description": "Moderate N deficiency in stem elongation stage",
        },
    ]

    farm_boundaries = []
    farms = []
    all_vegetation_indices = []

    for config in farm_configs:
        # Use existing user IDs in a round-robin fashion
        user_id = user_ids[config["user_idx"] % len(user_ids)]
        farm_boundary_id = str(uuid4())
        farm_id = str(uuid4())

        geometry, bbox = generate_polygon_bbox(
            config["center_lat"],
            config["center_lng"],
            config["size_hectares"]
        )

        # Farm boundary
        farm_boundary = {
            "id": farm_boundary_id,
            "user_id": user_id,
            "farm_name": config["farm_name"],
            "geometry": geometry,
            "bbox": bbox,
            "center_lat": config["center_lat"],
            "center_lng": config["center_lng"],
            "area_hectares": config["size_hectares"],
            "crop_type": config["crop_type"],
            "region_id": "lithuania",  # Required for diagnostic thresholds
            "sentinel_tile": "T35ULB",
            "is_active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        farm_boundaries.append(farm_boundary)

        # Farm (simplified table) - only include columns that exist
        farm = {
            "id": farm_id,
            "user_id": user_id,
            "farm_name": config["farm_name"],
            "farm_size": config["size_hectares"],
            "crop_types": [config["crop_type"]],
            "boundary": geometry,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        farms.append(farm)

        # Generate vegetation indices with stress patterns
        base_date = datetime.now(timezone.utc) - timedelta(days=28)
        indices = calculate_stressed_indices(
            stress_type=config["stress_type"],
            severity=config["severity"],
            base_date=base_date
        )

        # Add farm_id and bbox to each index record
        for index_record in indices:
            index_record["id"] = str(uuid4())
            index_record["farm_id"] = farm_boundary_id
            index_record["bbox"] = bbox
            all_vegetation_indices.append(index_record)

    # Delete existing test farms first (cascades to vegetation_indices and processing_errors)
    print("  🗑️  Removing old test data...")
    try:
        supabase.table("farm_boundaries").delete().like('farm_name', 'TEST_%').execute()
        supabase.table("farms").delete().like('farm_name', 'TEST_%').execute()
        print("  ✅ Cleaned up old test farms")
    except Exception as e:
        print(f"  ⚠️  Note: {e}")

    # Insert farm boundaries
    try:
        result = supabase.table("farm_boundaries").insert(farm_boundaries).execute()
        print(f"✅ Created {len(farm_boundaries)} farm boundaries")
    except Exception as e:
        print(f"❌ Error creating farm boundaries: {e}")
        return  # Exit if farm boundaries fail

    # Insert farms
    try:
        result = supabase.table("farms").insert(farms).execute()
        print(f"✅ Created {len(farms)} farms")
    except Exception as e:
        print(f"❌ Error creating farms: {e}")

    # ───────────────────────────────────────────────────────────────────
    # 3. VEGETATION INDICES
    # ───────────────────────────────────────────────────────────────────
    print(f"\n📊 Creating {len(all_vegetation_indices)} vegetation index records...")

    # Insert in batches of 50 to avoid request limits
    batch_size = 50
    for i in range(0, len(all_vegetation_indices), batch_size):
        batch = all_vegetation_indices[i:i+batch_size]
        try:
            result = supabase.table("vegetation_indices").insert(batch).execute()
            print(f"  ✅ Inserted batch {i//batch_size + 1}/{(len(all_vegetation_indices)-1)//batch_size + 1}")
        except Exception as e:
            print(f"  ❌ Error inserting vegetation indices batch: {e}")

    print(f"✅ Created {len(all_vegetation_indices)} vegetation index records")

    # ───────────────────────────────────────────────────────────────────
    # 4. PROCESSING ERRORS
    # ───────────────────────────────────────────────────────────────────
    print("\n⚠️  Creating processing errors...")

    processing_errors = [
        {
            "id": str(uuid4()),
            "farm_id": farm_boundaries[0]["id"],
            "error_type": "CLOUD_COVERAGE_TOO_HIGH",
            "error_message": "Cloud coverage exceeded 80% threshold",
            "error_details": {"cloud_percentage": 85.3, "date": "2025-01-08"},
            "created_at": (datetime.now(timezone.utc) - timedelta(days=5)).isoformat(),
        },
        {
            "id": str(uuid4()),
            "farm_id": farm_boundaries[2]["id"],
            "error_type": "SENTINEL_DATA_UNAVAILABLE",
            "error_message": "Sentinel-2 data not available for requested date",
            "error_details": {"date": "2025-01-03", "reason": "Satellite offline"},
            "created_at": (datetime.now(timezone.utc) - timedelta(days=10)).isoformat(),
        },
    ]

    try:
        result = supabase.table("processing_errors").insert(processing_errors).execute()
        print(f"✅ Created {len(processing_errors)} processing error records")
    except Exception as e:
        print(f"❌ Error creating processing errors: {e}")

    # ───────────────────────────────────────────────────────────────────
    # 5. SUMMARY
    # ───────────────────────────────────────────────────────────────────
    print("\n" + "="*60)
    print("📊 SEEDING SUMMARY")
    print("="*60)
    print(f"✅ Existing Users Used: {len(user_ids)}")
    print(f"✅ Test Farm Boundaries: {len(farm_boundaries)}")
    print(f"✅ Test Farms: {len(farms)}")
    print(f"✅ Vegetation Indices: {len(all_vegetation_indices)}")
    print(f"✅ Processing Errors: {len(processing_errors)}")
    print("\n🎯 STRESS CONDITIONS IN TEST DATA:")
    print("="*60)
    for config in farm_configs:
        status = f"{config['stress_type']} ({config['severity']})" if config['stress_type'] != 'healthy' else 'HEALTHY'
        print(f"  • {config['farm_name']}: {status}")
    print("\n✅ Database seeding completed successfully!\n")
    print("ℹ️  All test data is prefixed with 'TEST_' for easy identification")
    print("   Your existing data remains untouched.\n")
    print("🧪 You can now test the AI diagnostic agent with these farms:")
    print("   The agent should detect:")
    print("   - Water stress (moderate & severe)")
    print("   - Nitrogen deficiency (mild & moderate)")
    print("   - Fungal disease (moderate)")
    print("   - Heat stress (moderate)")
    print("   - One healthy field as control\n")
    print("💡 To remove test data, run:")
    print("   python app/database/clear_test_data.py\n")


# ═══════════════════════════════════════════════════════════════════════
# MAIN ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    asyncio.run(seed_database())
