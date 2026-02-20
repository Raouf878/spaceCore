# Database Seeder Documentation

This directory contains database seeding scripts for the SpaceCore Agricultural Platform.

## Overview

The seeder creates realistic test data that corresponds with the Neo4j knowledge graph, including:

- **Users**: 3 Lithuanian farmers
- **Farm Boundaries**: 7 wheat farms across Lithuania
- **Vegetation Indices**: Time-series data showing various plant stress conditions
- **Processing Errors**: Sample error records

## Stress Conditions in Test Data

The seeder creates farms with different stress conditions to test the AI diagnostic agent:

| Farm Name | Stress Type | Severity | Description |
|-----------|-------------|----------|-------------|
| Kaunas North Field | Water Stress | Moderate | Experiencing water deficit during tillering stage |
| Kaunas South Field | Nitrogen Deficiency | Mild | Shows signs of nitrogen limitation |
| Vilnius East Farm | Fungal Disease | Moderate | Fungal infection detected in flowering stage |
| Vilnius West Farm | Healthy | - | Control farm with optimal conditions |
| Klaipeda Coastal Field | Water Stress | Severe | Critical water stress during grain development |
| Panevezys Valley | Heat Stress | Moderate | Heat stress affecting grain fill |
| Siauliai Plains | Nitrogen Deficiency | Moderate | N deficiency in stem elongation stage |

## Vegetation Index Patterns

The seeder generates realistic vegetation index values based on the stress type:

### Water Stress
- **NDWI** ↓ (primary indicator)
- **NDMI** ↓ (high sensitivity)
- **NDVI** ↓ (moderate decrease)
- **GNDVI** ↓ (moderate decrease)
- **NDRE** ↓ (slight decrease)

### Nitrogen Deficiency
- **NDRE** ↓↓ (primary indicator)
- **GNDVI** ↓↓ (high sensitivity)
- **NDVI** ↓ (moderate decrease)
- **NDWI/NDMI** ↔ (minimal change)

### Fungal Disease
- **NDVI** ↓ (general vigor decline)
- **GNDVI** ↓ (chlorophyll degradation)
- **NDRE** ↓ (slight decrease)
- **NDWI** ↓ (slight decrease)

### Heat Stress
- **NDWI** ↓ (water stress component)
- **NDMI** ↓ (moisture stress)
- **NDVI** ↓ (moderate decrease)
- **GNDVI** ↓ (moderate decrease)

## Usage

### 1. Prerequisites

Ensure your `.env` file has the correct Supabase credentials:

```env
SUPABASE_URL=your_supabase_url
SUPABASE_KEY=your_supabase_anon_key
```

### 2. Clear Existing Data (Optional)

To start fresh, clear all existing data:

```bash
python app/database/clear_data.py
```

### 3. Seed the Database

Run the seeder to populate the database:

```bash
python app/database/seed_data.py
```

### 4. Verify the Data

You can verify the seeded data in your Supabase dashboard or by running queries.

## Data Structure

### Users
- 3 Lithuanian farmers with realistic names
- Default password for all users: `password123` (hashed with bcrypt)

### Farm Boundaries
- 7 farms with realistic coordinates in Lithuania
- Farm sizes range from 38.2 to 72.1 hectares
- All farms growing wheat (Triticum aestivum)
- Rectangular polygon geometries with bbox

### Vegetation Indices
- 5 observations per farm (spanning 28 days)
- Shows progressive worsening of stress conditions
- Includes all major indices: NDVI, NDRE, NDWI, NDMI, GNDVI, EVI, SAVI, MSAVI
- Realistic statistical distributions (mean, std, min, max, percentiles)
- LAI estimates derived from NDVI
- Simulated heatmap URLs
- Quality metrics (pixel counts, valid percentage)

### Processing Errors
- Sample cloud coverage and data availability errors
- Linked to specific farms and dates

## Testing the AI Diagnostic Agent

After seeding, you can test the diagnostic agent with farms that have known stress conditions:

```python
from app.AI_AGENTS.agents.diagnostic.graph import diagnostic_graph

# Test with a farm that has moderate water stress
farm_id = "kaunas_north_field_id"
result = await diagnostic_graph.ainvoke({
    "farm_id": farm_id,
    "crop_id": "wheat",
    "growth_stage_id": "bbch_21_30",
    "region_id": "lithuania"
})

# Expected diagnosis: Water stress (moderate)
# Expected interventions: Full irrigation, timing: immediate
```

## Knowledge Graph Alignment

The seeder creates data that aligns with the Neo4j knowledge graph:

- **Crops**: Wheat (Triticum aestivum)
- **Growth Stages**: BBCH stages (Tillering, Stem Elongation, etc.)
- **Stress Conditions**:
  - `water_stress_mild`, `water_stress_moderate`, `water_stress_severe`
  - `nitrogen_deficiency_mild`, `nitrogen_deficiency_moderate`
  - `heat_stress`
  - `disease_fungal`
- **Regions**: Lithuania
- **Indices**: NDVI, NDRE, NDWI, NDMI, GNDVI

## Customization

You can modify the seeder to:

1. **Add more farms**: Edit the `farm_configs` list in `seed_data.py`
2. **Change stress types**: Modify the `stress_type` and `severity` in farm configs
3. **Adjust time range**: Change `base_date` and observation intervals
4. **Add more crops**: Extend the knowledge graph and update `crop_type`

## Troubleshooting

### Error: "Foreign key constraint violation"
- Run `clear_data.py` first to remove existing data
- Ensure Supabase RLS policies allow the operations

### Error: "Table not found"
- Verify all tables exist in your Supabase database
- Run the SQL migration scripts to create tables

### Error: "Authentication failed"
- Check your Supabase credentials in `.env`
- Ensure the service role key is used if RLS is enabled

## Next Steps

After seeding:

1. Run the knowledge graph builder: `python app/AI_AGENTS/scripts/build_knowledge_graph.py`
2. Test the diagnostic agent with seeded farms
3. Verify the agent correctly identifies stress conditions
4. Check intervention recommendations match expected treatments

## Notes

- All dates are generated relative to the current date
- Passwords are hashed using bcrypt (cost factor: 12)
- UUIDs are generated for all primary keys
- Cloud cover is kept below 15% for successful processing
- Vegetation index values follow realistic distributions and constraints
- Time-series data shows progressive stress development over 28 days
