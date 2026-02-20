# Database Seeder - Quick Start Guide

Get your database populated with realistic test data in 4 simple steps!

## 🚀 Quick Start (4 Steps)

### Step 1: Verify Configuration

Make sure you have a `.env` file in the project root with:

```env
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your-service-role-key
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=your-password
```

### Step 2: Ensure You Have Service Role Key

**IMPORTANT**: The seeder will create test users in the Supabase Auth system. Make sure your `.env` file has:
- `SUPABASE_KEY` set to your **service_role** key (not the anon key)

The service role key allows the seeder to create auth users programmatically.

### Step 3: Run the Seeder

```bash
# Option A: Fresh start (clears old data + seeds new data)
python app/database/reset_database.py

# Option B: Just seed (keeps existing data)
python app/database/seed_data.py

# Option C: Just clear (removes all data)
python app/database/clear_data.py
```

### Step 4: Build Knowledge Graph

```bash
python app/AI_AGENTS/scripts/build_knowledge_graph.py
```

## ✅ What You Get

After seeding, your database will have:

- **3 Test Users** - Created in both auth.users and public.Users (email/password: TestPassword123!)
  - test.jonas@farmtech.lt
  - test.marija@agritech.lt
  - test.petras@grain.lt
- **7 Farms** - Realistic wheat farms across Lithuania
- **35 Vegetation Index Records** - Time-series data showing stress progression
- **Multiple Stress Conditions** - For testing the AI diagnostic agent

## 🧪 Test the AI Agent

After seeding, test the diagnostic agent:

```python
from app.AI_AGENTS.agents.diagnostic.graph import diagnostic_graph

# Test with water stress farm
result = await diagnostic_graph.ainvoke({
    "farm_id": "kaunas_north_field_id",  # Get from DB
    "crop_id": "wheat",
    "growth_stage_id": "bbch_21_30",
    "region_id": "lithuania"
})

print(result['diagnoses'])
# Expected: [{"stress_name": "Moderate Water Stress", "confidence": 0.75, ...}]

print(result['interventions'])
# Expected: [{"name": "Full Irrigation", "timing": "immediate", ...}]
```

## 🎯 Stress Conditions in Test Data

| Farm | Condition | What to Test |
|------|-----------|--------------|
| Kaunas North Field | Water Stress (Moderate) | NDWI/NDMI decline detection |
| Kaunas South Field | Nitrogen Deficiency (Mild) | NDRE decline detection |
| Vilnius East Farm | Fungal Disease (Moderate) | Uniform index decline |
| Vilnius West Farm | **Healthy** | Baseline comparison |
| Klaipeda Coastal | Water Stress (Severe) | Critical threshold alerts |
| Panevezys Valley | Heat Stress (Moderate) | Co-occurring conditions |
| Siauliai Plains | Nitrogen Deficiency (Moderate) | Severity assessment |

## 📊 Expected Diagnoses

### Kaunas North Field (Water Stress)
```json
{
  "stress_name": "Moderate Water Stress",
  "category": "water",
  "severity": "moderate",
  "confidence": 0.72,
  "matching_evidence": [
    "NDWI: -0.32 (stress_low, declining)",
    "NDMI: -0.22 (stress_low, declining)",
    "NDVI: 0.42 (low, stable)"
  ]
}
```

### Kaunas South Field (Nitrogen Deficiency)
```json
{
  "stress_name": "Mild Nitrogen Deficiency",
  "category": "nutrient",
  "severity": "mild",
  "confidence": 0.78,
  "matching_evidence": [
    "NDRE: 0.12 (stress_low, declining)",
    "GNDVI: 0.25 (stress_low, declining)",
    "NDVI: 0.48 (low, stable)"
  ]
}
```

## 🔍 Verification

Check the seeded data:

```sql
-- Count records
SELECT 'users' as table_name, COUNT(*) FROM users
UNION ALL
SELECT 'farm_boundaries', COUNT(*) FROM farm_boundaries
UNION ALL
SELECT 'vegetation_indices', COUNT(*) FROM vegetation_indices;

-- View stressed farms
SELECT
  fb.farm_name,
  AVG(vi.ndvi_mean) as avg_ndvi,
  AVG(vi.ndwi_mean) as avg_ndwi,
  AVG(vi.ndre_mean) as avg_ndre
FROM farm_boundaries fb
JOIN vegetation_indices vi ON fb.id = vi.farm_id
GROUP BY fb.id, fb.farm_name
ORDER BY avg_ndvi ASC;

-- Check time series for a specific farm
SELECT
  date,
  ndvi_mean,
  ndwi_mean,
  ndre_mean,
  gndvi_mean
FROM vegetation_indices
WHERE farm_id = 'your_farm_id'
ORDER BY date;
```

## 🐛 Troubleshooting

### "Foreign key constraint violation" error on user_id
**Solution**: Make sure you're using the service_role key
- The seeder creates users in the Supabase Auth system (auth.users)
- This requires the **service_role** key, not the anon key
- Check your `.env` file has `SUPABASE_KEY=your-service-role-key`
- The service role key has admin privileges to create auth users

### "Table not found" error
**Solution**: Create the database tables first
```bash
# Run your migration scripts or create tables manually
```

### "Authentication failed" error
**Solution**: Check your SUPABASE_KEY in `.env`
- Make sure you're using the **service_role** key, not the anon key
- Verify the URL doesn't have trailing slashes

### "No stress detected" error
**Solution**: Verify the knowledge graph is built
```bash
python app/AI_AGENTS/scripts/build_knowledge_graph.py
```

### "Foreign key violation" error
**Solution**: Clear the database first
```bash
python app/database/clear_data.py
python app/database/seed_data.py
```

## 📁 File Structure

```
app/database/
├── seed_data.py           # Main seeder script
├── clear_data.py          # Cleanup script
├── reset_database.py      # Combined clear + seed
├── README.md              # Full documentation
├── QUICKSTART.md          # This file
├── SEEDER_ARCHITECTURE.md # Technical architecture
└── .env.example           # Environment template
```

## 🔗 Related Scripts

- **Build Knowledge Graph**: `app/AI_AGENTS/scripts/build_knowledge_graph.py`
- **Run Diagnostic Agent**: `app/AI_AGENTS/agents/diagnostic/graph.py`
- **Farm Services**: `app/AI_AGENTS/services/farm_services.py`

## 💡 Tips

1. **Run reset_database.py** for a clean start every time
2. **Check the logs** to verify all records were created
3. **Use Vilnius West Farm** as a healthy baseline for comparison
4. **Test severe conditions** with Klaipeda Coastal Field
5. **Verify time series** shows progressive worsening over 28 days

## 📚 Next Steps

After seeding and testing:

1. **Customize farms**: Edit `farm_configs` in `seed_data.py`
2. **Add more stress types**: Update `stress_patterns` dictionary
3. **Adjust severity**: Modify stress adjustment factors
4. **Extend time range**: Change observation intervals
5. **Add more crops**: Update knowledge graph and seeder

## 🎉 Success Indicators

You'll know everything is working when:

- ✅ Seeder creates all records without errors
- ✅ Knowledge graph has matching stress conditions
- ✅ Diagnostic agent identifies correct stress types
- ✅ Intervention recommendations are appropriate
- ✅ Confidence scores are reasonable (0.6-0.9)
- ✅ Time series shows progressive trends

---

**Need Help?** Check the full documentation in `README.md` and `SEEDER_ARCHITECTURE.md`
