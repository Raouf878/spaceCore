"""Knowledge Graph Builder v2 - Complete agricultural ontology."""
import asyncio, json, sys
sys.path.insert(0, '.')
from app.AI_AGENTS.graph_db.client import neo4j_client

async def build_knowledge_graph():
    print("\n🌱 Building Agricultural Knowledge Graph v2\n")
    await neo4j_client.connect()
    
    # Constraints
    for c in ["Crop", "Variety", "GrowthStage", "Region", "SoilType", "VegetationIndex", "AnomalyPattern", "StressCondition", "Intervention", "Product", "ThresholdProfile", "IndexSignature"]:
        try:
            await neo4j_client.execute_write(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{c}) REQUIRE n.id IS UNIQUE")
        except: pass
    print("✅ Constraints")
    
    # Vegetation Indices
    indices = [
        {"id": "ndvi", "name": "NDVI", "full_name": "Normalized Difference Vegetation Index", "primary_sensitivity": ["chlorophyll", "leaf_area"]},
        {"id": "ndre", "name": "NDRE", "full_name": "Normalized Difference Red Edge", "primary_sensitivity": ["nitrogen_status"]},
        {"id": "ndwi", "name": "NDWI", "full_name": "Normalized Difference Water Index", "primary_sensitivity": ["leaf_water_content"]},
        {"id": "ndmi", "name": "NDMI", "full_name": "Normalized Difference Moisture Index", "primary_sensitivity": ["vegetation_moisture"]},
        {"id": "gndvi", "name": "GNDVI", "full_name": "Green NDVI", "primary_sensitivity": ["chlorophyll"]},
    ]
    for i in indices:
        await neo4j_client.execute_write("MERGE (n:VegetationIndex {id: $id}) SET n += $props", {"id": i["id"], "props": i})
    print(f"✅ {len(indices)} indices")
    
    # Growth Stages
    stages = [("bbch_00_09", "Germination"), ("bbch_10_19", "Leaf Development"), ("bbch_21_30", "Tillering"),
              ("bbch_31_39", "Stem Elongation"), ("bbch_51_59", "Heading"), ("bbch_61_69", "Flowering"),
              ("bbch_71_79", "Grain Development"), ("bbch_83_89", "Ripening")]
    for sid, name in stages:
        await neo4j_client.execute_write("MERGE (g:GrowthStage {id: $id}) SET g.name = $name", {"id": sid, "name": name})
    transitions = [("bbch_00_09", "bbch_10_19", 10), ("bbch_10_19", "bbch_21_30", 18), ("bbch_21_30", "bbch_31_39", 28),
                   ("bbch_31_39", "bbch_51_59", 18), ("bbch_51_59", "bbch_61_69", 8), ("bbch_61_69", "bbch_71_79", 18), ("bbch_71_79", "bbch_83_89", 28)]
    for f, t, d in transitions:
        await neo4j_client.execute_write("MATCH (a:GrowthStage {id:$f}),(b:GrowthStage {id:$t}) MERGE (a)-[r:TRANSITIONS_TO]->(b) SET r.typical_duration_days=$d", {"f":f,"t":t,"d":d})
    print(f"✅ {len(stages)} stages with transitions")
    
    # Stress Conditions
    conditions = [
        {"id": "water_stress_mild", "name": "Mild Water Stress", "category": "water", "severity_level": 2, "yield_impact_percent": [3, 8]},
        {"id": "water_stress_moderate", "name": "Moderate Water Stress", "category": "water", "severity_level": 3, "yield_impact_percent": [8, 15]},
        {"id": "water_stress_severe", "name": "Severe Water Stress", "category": "water", "severity_level": 4, "yield_impact_percent": [15, 30]},
        {"id": "nitrogen_deficiency_mild", "name": "Mild Nitrogen Deficiency", "category": "nutrient", "severity_level": 2, "yield_impact_percent": [5, 10]},
        {"id": "nitrogen_deficiency_moderate", "name": "Moderate N Deficiency", "category": "nutrient", "severity_level": 3, "yield_impact_percent": [10, 20]},
        {"id": "heat_stress", "name": "Heat Stress", "category": "temperature", "severity_level": 3, "yield_impact_percent": [5, 15]},
        {"id": "disease_fungal", "name": "Fungal Disease", "category": "disease", "severity_level": 3, "yield_impact_percent": [10, 25]},
    ]
    for c in conditions:
        await neo4j_client.execute_write("MERGE (s:StressCondition {id: $id}) SET s += $props", {"id": c["id"], "props": c})
    
    # RESPONDS_TO
    for idx, cond, sens, spec in [("ndwi","water_stress_mild",0.9,0.7),("ndwi","water_stress_moderate",0.95,0.75),("ndmi","water_stress_mild",0.85,0.7),
                                   ("ndvi","water_stress_moderate",0.7,0.5),("ndre","nitrogen_deficiency_mild",0.9,0.8),("gndvi","nitrogen_deficiency_mild",0.85,0.75)]:
        await neo4j_client.execute_write("MATCH (i:VegetationIndex {id:$idx}),(s:StressCondition {id:$cond}) MERGE (i)-[r:RESPONDS_TO]->(s) SET r.sensitivity=$sens,r.specificity=$spec,r.response_type='decrease'",
                                         {"idx":idx,"cond":cond,"sens":sens,"spec":spec})
    
    # PROGRESSES_TO
    for f, t, d, w in [("water_stress_mild","water_stress_moderate",5,7),("water_stress_moderate","water_stress_severe",4,5),("nitrogen_deficiency_mild","nitrogen_deficiency_moderate",10,14)]:
        await neo4j_client.execute_write("MATCH (a:StressCondition {id:$f}),(b:StressCondition {id:$t}) MERGE (a)-[r:PROGRESSES_TO]->(b) SET r.typical_days=$d,r.intervention_window_days=$w",{"f":f,"t":t,"d":d,"w":w})
    
    # CONFUSED_WITH
    for c1, c2, freq, diffs in [("water_stress_mild","nitrogen_deficiency_mild",0.4,["Check NDRE","Check rainfall"]),("water_stress_moderate","heat_stress",0.3,["Check temperature"])]:
        await neo4j_client.execute_write("MATCH (a:StressCondition {id:$c1}),(b:StressCondition {id:$c2}) MERGE (a)-[r:CONFUSED_WITH]->(b) SET r.confusion_frequency=$freq,r.key_differentiators=$diffs",{"c1":c1,"c2":c2,"freq":freq,"diffs":diffs})
    
    # CO_OCCURS_WITH
    for c1, c2, freq, mech in [("water_stress_moderate","heat_stress",0.6,"Heat increases water demand"),("nitrogen_deficiency_mild","water_stress_mild",0.3,"Water affects nutrient uptake")]:
        await neo4j_client.execute_write("MATCH (a:StressCondition {id:$c1}),(b:StressCondition {id:$c2}) MERGE (a)-[r:CO_OCCURS_WITH]->(b) SET r.frequency=$freq,r.mechanism=$mech",{"c1":c1,"c2":c2,"freq":freq,"mech":mech})
    print(f"✅ {len(conditions)} stress conditions with relationships")
    
    # Anomaly Patterns
    patterns = [("ndwi_decline_ndvi_stable","Water Index Decline (NDVI stable)",0.8),("ndre_decline_ndvi_decline","N-Index and Vegetation Decline",0.7),("uniform_decline_all","Uniform Decline",0.5)]
    for pid, name, dp in patterns:
        await neo4j_client.execute_write("MERGE (p:AnomalyPattern {id:$id}) SET p.name=$name,p.differentiating_power=$dp",{"id":pid,"name":name,"dp":dp})
    for pat, cond, prob in [("ndwi_decline_ndvi_stable","water_stress_mild",0.75),("ndwi_decline_ndvi_stable","water_stress_moderate",0.6),
                            ("ndre_decline_ndvi_decline","nitrogen_deficiency_mild",0.8),("uniform_decline_all","water_stress_severe",0.6)]:
        await neo4j_client.execute_write("MATCH (p:AnomalyPattern {id:$pat}),(c:StressCondition {id:$cond}) MERGE (p)-[r:SUGGESTS]->(c) SET r.probability=$prob",{"pat":pat,"cond":cond,"prob":prob})
    for pat, idx, beh in [("ndwi_decline_ndvi_stable","ndwi","declining"),("ndwi_decline_ndvi_stable","ndvi","stable"),("ndre_decline_ndvi_decline","ndre","declining")]:
        await neo4j_client.execute_write("MATCH (p:AnomalyPattern {id:$pat}),(i:VegetationIndex {id:$idx}) MERGE (p)-[r:REQUIRES_INDEX_BEHAVIOR]->(i) SET r.behavior=$beh",{"pat":pat,"idx":idx,"beh":beh})
    print(f"✅ {len(patterns)} anomaly patterns")
    
    # Interventions
    interventions = [("deficit_irrigation","Deficit Irrigation","irrigation"),("full_irrigation","Full Irrigation","irrigation"),
                     ("foliar_nitrogen","Foliar N Application","fertilization"),("granular_nitrogen","Granular N Application","fertilization"),("fungicide_foliar","Foliar Fungicide","chemical")]
    for iid, name, typ in interventions:
        await neo4j_client.execute_write("MERGE (i:Intervention {id:$id}) SET i.name=$name,i.type=$type",{"id":iid,"name":name,"type":typ})
    for interv, cond, eff, timing, cost in [("deficit_irrigation","water_stress_mild",0.85,"this_week",35),("full_irrigation","water_stress_moderate",0.9,"immediate",50),
                                             ("foliar_nitrogen","nitrogen_deficiency_mild",0.8,"this_week",25),("granular_nitrogen","nitrogen_deficiency_moderate",0.85,"this_week",45),("fungicide_foliar","disease_fungal",0.75,"immediate",60)]:
        await neo4j_client.execute_write("MATCH (i:Intervention {id:$interv}),(c:StressCondition {id:$cond}) MERGE (i)-[r:TREATS]->(c) SET r.effectiveness=$eff,r.optimal_timing=$timing,r.cost_per_hectare=$cost",
                                         {"interv":interv,"cond":cond,"eff":eff,"timing":timing,"cost":cost})
    for i1, i2, sev, reason, gap in [("deficit_irrigation","fungicide_foliar","high","Irrigation washes off fungicide",24),("full_irrigation","fungicide_foliar","high","Irrigation washes off fungicide",48)]:
        await neo4j_client.execute_write("MATCH (a:Intervention {id:$i1}),(b:Intervention {id:$i2}) MERGE (a)-[r:CONFLICTS_WITH]->(b) SET r.severity=$sev,r.reason=$reason,r.minimum_gap_hours=$gap",{"i1":i1,"i2":i2,"sev":sev,"reason":reason,"gap":gap})
    await neo4j_client.execute_write("MATCH (a:Intervention {id:'deficit_irrigation'}),(b:Intervention {id:'granular_nitrogen'}) MERGE (a)-[r:SYNERGIZES_WITH]->(b) SET r.benefit='Moisture helps N uptake',r.combined_effectiveness=0.95")
    print(f"✅ {len(interventions)} interventions with relationships")
    
    # Regions & Crop
    await neo4j_client.execute_write("MERGE (r:Region {id:'lithuania'}) SET r.name='Lithuania'")
    await neo4j_client.execute_write("MERGE (c:Crop {id:'wheat'}) SET c.name='Wheat',c.scientific_name='Triticum aestivum'")
    print("✅ Regions and crops")
    
    # Thresholds (legacy HAS_EXPECTED_RANGE relationships)
    for idx, stage, opt_min, opt_max, stress, critical in [("ndvi","bbch_21_30",0.45,0.75,0.35,0.25),("ndvi","bbch_31_39",0.55,0.85,0.45,0.35),
                                                            ("ndre","bbch_21_30",0.20,0.40,0.15,0.10),("ndwi","bbch_21_30",-0.10,0.15,-0.20,-0.30)]:
        await neo4j_client.execute_write("""MATCH (i:VegetationIndex {id:$idx}),(s:GrowthStage {id:$stage}) MERGE (i)-[r:HAS_EXPECTED_RANGE]->(s)
            SET r.optimal_min=$opt_min,r.optimal_max=$opt_max,r.stress_threshold_low=$stress,r.critical_threshold_low=$critical""",
            {"idx":idx,"stage":stage,"opt_min":opt_min,"opt_max":opt_max,"stress":stress,"critical":critical})
    print("✅ Contextual thresholds (legacy)")

    # ThresholdProfile nodes - required by diagnostic agent
    # Define base thresholds for wheat at tillering stage
    wheat_bbch_21_30_thresholds = json.dumps({
        "ndvi": {"optimal_min": 0.45, "optimal_max": 0.75, "stress_min": 0.35, "critical_below": 0.25},
        "ndre": {"optimal_min": 0.20, "optimal_max": 0.40, "stress_min": 0.15, "critical_below": 0.10},
        "ndwi": {"optimal_min": -0.10, "optimal_max": 0.15, "stress_min": -0.20, "critical_below": -0.30},
        "ndmi": {"optimal_min": -0.05, "optimal_max": 0.20, "stress_min": -0.15, "critical_below": -0.25},
        "gndvi": {"optimal_min": 0.35, "optimal_max": 0.65, "stress_min": 0.25, "critical_below": 0.15},
    })
    wheat_bbch_31_39_thresholds = json.dumps({
        "ndvi": {"optimal_min": 0.55, "optimal_max": 0.85, "stress_min": 0.45, "critical_below": 0.35},
        "ndre": {"optimal_min": 0.25, "optimal_max": 0.45, "stress_min": 0.18, "critical_below": 0.12},
        "ndwi": {"optimal_min": -0.05, "optimal_max": 0.20, "stress_min": -0.15, "critical_below": -0.25},
        "ndmi": {"optimal_min": 0.00, "optimal_max": 0.25, "stress_min": -0.10, "critical_below": -0.20},
        "gndvi": {"optimal_min": 0.40, "optimal_max": 0.70, "stress_min": 0.30, "critical_below": 0.20},
    })

    threshold_profiles = [
        # Lithuania-specific profiles
        {
            "id": "wheat_bbch_21_30_lithuania",
            "crop_id": "wheat",
            "growth_stage_id": "bbch_21_30",
            "region_id": "lithuania",
            "thresholds": wheat_bbch_21_30_thresholds,
            "expected_trajectory": json.dumps({"ndvi": "stable_to_rising", "ndre": "stable"}),
            "calibration_source": "regional_research",
            "confidence_level": "high"
        },
        {
            "id": "wheat_bbch_31_39_lithuania",
            "crop_id": "wheat",
            "growth_stage_id": "bbch_31_39",
            "region_id": "lithuania",
            "thresholds": wheat_bbch_31_39_thresholds,
            "expected_trajectory": json.dumps({"ndvi": "rising", "ndre": "stable_to_rising"}),
            "calibration_source": "regional_research",
            "confidence_level": "high"
        },
        # Default fallback profiles (for when region_id is not set)
        {
            "id": "wheat_bbch_21_30_default",
            "crop_id": "wheat",
            "growth_stage_id": "bbch_21_30",
            "region_id": "default",
            "thresholds": wheat_bbch_21_30_thresholds,
            "expected_trajectory": json.dumps({"ndvi": "stable_to_rising", "ndre": "stable"}),
            "calibration_source": "general",
            "confidence_level": "medium"
        },
        {
            "id": "wheat_bbch_31_39_default",
            "crop_id": "wheat",
            "growth_stage_id": "bbch_31_39",
            "region_id": "default",
            "thresholds": wheat_bbch_31_39_thresholds,
            "expected_trajectory": json.dumps({"ndvi": "rising", "ndre": "stable_to_rising"}),
            "calibration_source": "general",
            "confidence_level": "medium"
        },
    ]
    for tp in threshold_profiles:
        await neo4j_client.execute_write(
            "MERGE (t:ThresholdProfile {id: $id}) SET t += $props",
            {"id": tp["id"], "props": tp}
        )
    print(f"✅ {len(threshold_profiles)} ThresholdProfile nodes")

    # IndexSignature nodes - define what index patterns indicate each stress
    index_signatures = [
        {
            "id": "sig_water_stress_mild",
            "index_conditions": json.dumps([
                {"index_id": "ndwi", "direction": "low", "weight": 1.5, "required": True},
                {"index_id": "ndmi", "direction": "low", "weight": 1.2, "required": False},
                {"index_id": "ndvi", "direction": "declining", "weight": 0.8, "required": False},
            ]),
            "min_conditions_for_match": 1,
            "confidence_threshold": 0.5,
            "differentiating_indices": ["ndwi", "ndmi"],
            "confounding_conditions": ["nitrogen_deficiency_mild"]
        },
        {
            "id": "sig_water_stress_moderate",
            "index_conditions": json.dumps([
                {"index_id": "ndwi", "direction": "low", "weight": 1.5, "required": True},
                {"index_id": "ndmi", "direction": "low", "weight": 1.3, "required": False},
                {"index_id": "ndvi", "direction": "low", "weight": 1.0, "required": False},
                {"index_id": "gndvi", "direction": "declining", "weight": 0.7, "required": False},
            ]),
            "min_conditions_for_match": 2,
            "confidence_threshold": 0.55,
            "differentiating_indices": ["ndwi", "ndmi"],
            "confounding_conditions": ["heat_stress"]
        },
        {
            "id": "sig_water_stress_severe",
            "index_conditions": json.dumps([
                {"index_id": "ndwi", "direction": "low", "weight": 1.5, "required": True},
                {"index_id": "ndmi", "direction": "low", "weight": 1.5, "required": True},
                {"index_id": "ndvi", "direction": "low", "weight": 1.2, "required": False},
                {"index_id": "gndvi", "direction": "low", "weight": 1.0, "required": False},
            ]),
            "min_conditions_for_match": 2,
            "confidence_threshold": 0.6,
            "differentiating_indices": ["ndwi", "ndmi", "ndvi"],
            "confounding_conditions": []
        },
        {
            "id": "sig_nitrogen_deficiency_mild",
            "index_conditions": json.dumps([
                {"index_id": "ndre", "direction": "low", "weight": 1.5, "required": True},
                {"index_id": "gndvi", "direction": "low", "weight": 1.2, "required": False},
                {"index_id": "ndvi", "direction": "declining", "weight": 0.8, "required": False},
            ]),
            "min_conditions_for_match": 1,
            "confidence_threshold": 0.5,
            "differentiating_indices": ["ndre", "gndvi"],
            "confounding_conditions": ["water_stress_mild"]
        },
        {
            "id": "sig_nitrogen_deficiency_moderate",
            "index_conditions": json.dumps([
                {"index_id": "ndre", "direction": "low", "weight": 1.5, "required": True},
                {"index_id": "gndvi", "direction": "low", "weight": 1.3, "required": False},
                {"index_id": "ndvi", "direction": "low", "weight": 1.0, "required": False},
            ]),
            "min_conditions_for_match": 2,
            "confidence_threshold": 0.55,
            "differentiating_indices": ["ndre", "gndvi"],
            "confounding_conditions": []
        },
        {
            "id": "sig_heat_stress",
            "index_conditions": json.dumps([
                {"index_id": "ndwi", "direction": "low", "weight": 1.2, "required": False},
                {"index_id": "ndmi", "direction": "low", "weight": 1.2, "required": False},
                {"index_id": "ndvi", "direction": "declining", "weight": 1.0, "required": False},
                {"index_id": "gndvi", "direction": "declining", "weight": 0.8, "required": False},
            ]),
            "min_conditions_for_match": 2,
            "confidence_threshold": 0.5,
            "differentiating_indices": ["ndwi", "ndmi"],
            "confounding_conditions": ["water_stress_moderate"]
        },
        {
            "id": "sig_disease_fungal",
            "index_conditions": json.dumps([
                {"index_id": "ndvi", "direction": "low", "weight": 1.3, "required": True},
                {"index_id": "ndre", "direction": "low", "weight": 1.0, "required": False},
                {"index_id": "gndvi", "direction": "low", "weight": 1.0, "required": False},
            ]),
            "min_conditions_for_match": 2,
            "confidence_threshold": 0.5,
            "differentiating_indices": ["ndvi", "ndre"],
            "confounding_conditions": []
        },
    ]
    for sig in index_signatures:
        await neo4j_client.execute_write(
            "MERGE (s:IndexSignature {id: $id}) SET s += $props",
            {"id": sig["id"], "props": sig}
        )
    print(f"✅ {len(index_signatures)} IndexSignature nodes")

    # INDICATED_BY relationships - connect stress conditions to their signatures
    indicated_by_rels = [
        ("water_stress_mild", "sig_water_stress_mild"),
        ("water_stress_moderate", "sig_water_stress_moderate"),
        ("water_stress_severe", "sig_water_stress_severe"),
        ("nitrogen_deficiency_mild", "sig_nitrogen_deficiency_mild"),
        ("nitrogen_deficiency_moderate", "sig_nitrogen_deficiency_moderate"),
        ("heat_stress", "sig_heat_stress"),
        ("disease_fungal", "sig_disease_fungal"),
    ]
    for stress_id, sig_id in indicated_by_rels:
        await neo4j_client.execute_write(
            "MATCH (s:StressCondition {id: $stress_id}), (sig:IndexSignature {id: $sig_id}) MERGE (s)-[:INDICATED_BY]->(sig)",
            {"stress_id": stress_id, "sig_id": sig_id}
        )
    print(f"✅ {len(indicated_by_rels)} INDICATED_BY relationships")
    
    # Stage Sensitivities
    for stage, cond, sens, mult in [("bbch_21_30","water_stress_mild",0.7,1.2),("bbch_21_30","nitrogen_deficiency_mild",0.9,1.5),
                                     ("bbch_61_69","water_stress_mild",0.95,2.0),("bbch_61_69","heat_stress",0.9,1.8)]:
        await neo4j_client.execute_write("MATCH (s:GrowthStage {id:$stage}),(c:StressCondition {id:$cond}) MERGE (s)-[r:SENSITIVE_TO]->(c) SET r.sensitivity=$sens,r.yield_impact_multiplier=$mult",
                                         {"stage":stage,"cond":cond,"sens":sens,"mult":mult})
    print("✅ Stage sensitivities")
    
    # Summary
    stats = await neo4j_client.execute_query("MATCH (n) RETURN labels(n)[0] as label, count(*) as count ORDER BY count DESC")
    rels = await neo4j_client.execute_query("MATCH ()-[r]->() RETURN type(r) as type, count(*) as count ORDER BY count DESC")
    print("\n" + "="*50 + "\n📊 SUMMARY\n" + "="*50)
    print("\nNodes:", sum(s['count'] for s in stats))
    for s in stats: print(f"  {s['label']}: {s['count']}")
    print("\nRelationships:", sum(r['count'] for r in rels))
    for r in rels: print(f"  {r['type']}: {r['count']}")
    await neo4j_client.close()
    print("\n✅ Knowledge graph built successfully!")

if __name__ == "__main__":
    asyncio.run(build_knowledge_graph())
