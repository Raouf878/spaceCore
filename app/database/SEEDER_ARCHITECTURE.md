# Seeder Architecture & Knowledge Graph Mapping

## Overview

This document explains how the database seeder creates data that corresponds to the Neo4j knowledge graph, enabling comprehensive testing of the AI diagnostic agent.

## Data Flow Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         DATABASE SEEDER                          │
└────────────┬────────────────────────────────────────────────────┘
             │
             ├─► PostgreSQL (Supabase)
             │   ├─► users (3 Lithuanian farmers)
             │   ├─► farm_boundaries (7 wheat farms)
             │   ├─► farms (simplified farm data)
             │   ├─► vegetation_indices (35 time-series records)
             │   └─► processing_errors (2 sample errors)
             │
             └─► Corresponds to Neo4j Knowledge Graph
                 ├─► Crops: wheat
                 ├─► Growth Stages: BBCH stages
                 ├─► Stress Conditions: 7 types
                 ├─► Vegetation Indices: 5 main indices
                 └─► Regions: Lithuania
```

## Knowledge Graph Alignment

### 1. Crops & Varieties

**PostgreSQL (`farm_boundaries.crop_type`)**
```json
{
  "crop_type": "wheat"
}
```

**Neo4j (`Crop` nodes)**
```cypher
(:Crop {id: 'wheat', name: 'Wheat', scientific_name: 'Triticum aestivum'})
```

### 2. Growth Stages

**PostgreSQL (Implicit in vegetation index dates)**
- Data generated for Tillering stage (`bbch_21_30`)
- Time-series spans 28 days

**Neo4j (`GrowthStage` nodes)**
```cypher
(:GrowthStage {id: 'bbch_21_30', name: 'Tillering'})
(:GrowthStage {id: 'bbch_31_39', name: 'Stem Elongation'})
(:GrowthStage {id: 'bbch_61_69', name: 'Flowering'})
...
```

### 3. Stress Conditions

**PostgreSQL (`vegetation_indices` with abnormal values)**

| Farm | Stress Type | PostgreSQL Indices | Neo4j Condition |
|------|-------------|-------------------|-----------------|
| Kaunas North | Water Stress (Moderate) | NDWI ↓↓, NDMI ↓, NDVI ↓ | `water_stress_moderate` |
| Kaunas South | N Deficiency (Mild) | NDRE ↓↓, GNDVI ↓↓ | `nitrogen_deficiency_mild` |
| Vilnius East | Fungal Disease (Moderate) | NDVI ↓, GNDVI ↓, uniform decline | `disease_fungal` |
| Vilnius West | Healthy | All indices optimal | - |
| Klaipeda Coastal | Water Stress (Severe) | NDWI ↓↓↓, NDMI ↓↓, NDVI ↓↓ | `water_stress_severe` |
| Panevezys Valley | Heat Stress (Moderate) | NDWI ↓, NDMI ↓, NDVI ↓ | `heat_stress` |
| Siauliai Plains | N Deficiency (Moderate) | NDRE ↓↓, GNDVI ↓↓, NDVI ↓ | `nitrogen_deficiency_moderate` |

**Neo4j (`StressCondition` nodes)**
```cypher
(:StressCondition {
  id: 'water_stress_moderate',
  name: 'Moderate Water Stress',
  category: 'water',
  severity_level: 3,
  yield_impact_percent: [8, 15]
})
```

### 4. Vegetation Indices

**PostgreSQL (`vegetation_indices` columns)**
```sql
ndvi_mean, ndvi_std, ndvi_min, ndvi_max,
ndre_mean, ndre_std,
ndwi_mean, ndwi_std,
ndmi_mean, ndmi_std,
gndvi_mean, gndvi_std,
...
```

**Neo4j (`VegetationIndex` nodes)**
```cypher
(:VegetationIndex {
  id: 'ndvi',
  name: 'NDVI',
  full_name: 'Normalized Difference Vegetation Index',
  primary_sensitivity: ['chlorophyll', 'leaf_area']
})
```

### 5. Index-Stress Relationships

**PostgreSQL (Implicit in value patterns)**
- NDWI decline → Water stress
- NDRE decline → Nitrogen deficiency
- Uniform decline → Multiple stress

**Neo4j (`RESPONDS_TO` relationships)**
```cypher
(:VegetationIndex {id: 'ndwi'})
  -[:RESPONDS_TO {
    sensitivity: 0.95,
    specificity: 0.75,
    response_type: 'decrease'
  }]->
(:StressCondition {id: 'water_stress_moderate'})
```

## Diagnostic Agent Testing Flow

```
1. Seeder creates vegetation_indices
   ├─► NDWI: -0.30 (declining)
   ├─► NDMI: -0.20 (declining)
   └─► NDVI: 0.40 (below optimal)

2. Diagnostic Agent queries PostgreSQL
   └─► Retrieves indices for farm

3. Agent classifies indices
   ├─► NDWI: status='stress_low', trend='declining'
   ├─► NDMI: status='stress_low', trend='declining'
   └─► NDVI: status='low', trend='stable'

4. Agent queries Neo4j
   └─► Finds matching anomaly pattern: 'ndwi_decline_ndvi_stable'

5. Neo4j returns stress conditions
   └─► SUGGESTS: water_stress_moderate (probability: 0.75)

6. Agent queries for interventions
   └─► Neo4j returns: full_irrigation (effectiveness: 0.9)

7. Agent generates summary
   └─► "Moderate water stress detected. Recommend full irrigation immediately."
```

## Stress Signature Patterns

### Water Stress
```
Primary Indicators:
├─► NDWI ↓↓↓ (highest sensitivity)
├─► NDMI ↓↓  (high sensitivity)
└─► NDVI ↓   (moderate decrease)

Knowledge Graph Pattern:
├─► AnomalyPattern: 'ndwi_decline_ndvi_stable'
├─► SUGGESTS: water_stress_moderate (0.75)
└─► TREATS: full_irrigation (0.9 effectiveness)
```

### Nitrogen Deficiency
```
Primary Indicators:
├─► NDRE ↓↓↓ (highest sensitivity)
├─► GNDVI ↓↓ (high sensitivity)
└─► NDVI ↓   (moderate decrease)

Knowledge Graph Pattern:
├─► AnomalyPattern: 'ndre_decline_ndvi_decline'
├─► SUGGESTS: nitrogen_deficiency_mild (0.8)
└─► TREATS: foliar_nitrogen (0.8 effectiveness)
```

### Fungal Disease
```
Primary Indicators:
├─► NDVI ↓↓  (general vigor decline)
├─► GNDVI ↓↓ (chlorophyll degradation)
└─► Uniform decline across indices

Knowledge Graph Pattern:
├─► StressCondition: disease_fungal
└─► TREATS: fungicide_foliar (0.75 effectiveness)
```

## Time Series Progression

The seeder creates 5 observations over 28 days showing progressive worsening:

```
Day 0:   Mild symptoms (1.0x severity)
Day 7:   Slight worsening (1.125x)
Day 14:  Moderate symptoms (1.25x)
Day 21:  Significant decline (1.375x)
Day 28:  Severe symptoms (1.5x severity)
```

This allows testing of:
- **Trend detection**: declining_rapid, declining, stable, rising
- **Temporal reasoning**: Stress progression chains
- **Intervention windows**: Optimal timing for treatments

## Testing Scenarios

### 1. Single Stress Detection
**Farm**: Kaunas North Field
**Expected**: Water stress (moderate)
**Test**: Agent should identify declining NDWI/NDMI pattern

### 2. Differential Diagnosis
**Farm**: Kaunas South Field vs Klaipeda Coastal Field
**Expected**: Distinguish N deficiency from water stress
**Test**: NDRE vs NDWI as primary indicators

### 3. Co-occurring Conditions
**Farm**: Panevezys Valley
**Expected**: Heat stress + water stress
**Test**: Agent should detect both and check for co-occurrence

### 4. Healthy Baseline
**Farm**: Vilnius West Farm
**Expected**: No stress detected
**Test**: All indices in optimal range

### 5. Severity Progression
**Farm**: Klaipeda Coastal Field
**Expected**: Severe water stress
**Test**: Critical thresholds exceeded, urgent intervention needed

## Expected Interventions

| Stress Condition | Intervention | Effectiveness | Timing |
|------------------|--------------|---------------|--------|
| Water Stress (Mild) | Deficit Irrigation | 0.85 | this_week |
| Water Stress (Moderate) | Full Irrigation | 0.9 | immediate |
| N Deficiency (Mild) | Foliar Nitrogen | 0.8 | this_week |
| N Deficiency (Moderate) | Granular Nitrogen | 0.85 | this_week |
| Fungal Disease | Foliar Fungicide | 0.75 | immediate |
| Heat Stress | - | - | Monitor + irrigation |

## Validation Checklist

After seeding, verify:

- [ ] All 7 farms created with unique IDs
- [ ] Each farm has 5 vegetation index records
- [ ] Stressed farms show abnormal index values
- [ ] Healthy farm shows optimal values
- [ ] Index values respect constraints (-1 to 1, etc.)
- [ ] Time series shows progressive worsening
- [ ] Knowledge graph has matching stress conditions
- [ ] Diagnostic agent correctly identifies stress types
- [ ] Recommended interventions match Neo4j graph

## Extending the Seeder

To add new stress conditions:

1. **Update Knowledge Graph**
   ```cypher
   MERGE (s:StressCondition {id: 'pest_infestation'})
   SET s.name = 'Pest Infestation', s.category = 'pest'
   ```

2. **Add Stress Pattern to Seeder**
   ```python
   "pest_infestation": {
       "mild": {"ndvi": -0.10, "gndvi": -0.12, ...},
       ...
   }
   ```

3. **Add Test Farm**
   ```python
   {
       "farm_name": "Test Pest Farm",
       "stress_type": "pest_infestation",
       "severity": "moderate",
       ...
   }
   ```

4. **Add Expected Indices Response**
   ```cypher
   MATCH (idx:VegetationIndex {id: 'ndvi'})
   MATCH (s:StressCondition {id: 'pest_infestation'})
   MERGE (idx)-[r:RESPONDS_TO]->(s)
   SET r.sensitivity = 0.7, r.response_type = 'decrease'
   ```

## Troubleshooting

### Issue: Agent doesn't detect stress

**Check**:
1. Vegetation index values are outside optimal range
2. Knowledge graph has matching stress condition
3. Thresholds are defined for the growth stage
4. Index-stress relationships exist in Neo4j

### Issue: Wrong stress type detected

**Check**:
1. Primary indicator is most affected (e.g., NDWI for water stress)
2. Anomaly pattern matches observed behavior
3. Confounding conditions are properly differentiated
4. Specificity values are set correctly

### Issue: No interventions recommended

**Check**:
1. Interventions exist for the stress condition in Neo4j
2. Region matches (Lithuania)
3. Growth stage is not in "avoid during" list
4. TREATS relationships exist with effectiveness scores
