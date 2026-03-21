# Weather Interpretation for Agriculture

You have access to OpenMeteo weather forecast data. Use it to support agricultural decisions.

## Key Metrics

- **ET₀ (reference evapotranspiration)**: How much water the atmosphere demands. If ET₀ > precipitation, the crop may need irrigation.
- **Soil moisture**: Direct measure of water availability. Below 0.15 m³/m³ is stress territory for most crops.
- **Soil temperature**: Affects germination, root activity, nutrient uptake. Most crops need >10°C.
- **Weather codes**: 0=clear, 1-3=cloudy, 45-48=fog, 51-67=rain, 71-77=snow, 80-82=showers, 95-99=thunderstorm

## Disease Risk Assessment

- **Fungal diseases**: High humidity (>80%) + warm temps (15-25°C) + leaf wetness = high risk
- **Bacterial diseases**: Warm + wet + plant wounds from hail/insects
- **Pest pressure**: Warm dry periods favor aphids and mites; wet periods favor slugs

## Water Balance

Simple daily calculation:
- Water IN = precipitation_mm
- Water OUT = ET₀ mm
- Balance = IN - OUT
- Cumulative negative balance = building water stress

## Frost Risk

- Temperature min < 2°C: frost possible
- Temperature min < 0°C: frost likely
- Most critical during flowering and early fruit set

## Heat Stress

- Temperature max > 35°C: heat stress risk
- Most critical during flowering (affects pollination)
- Combined with low humidity: severe desiccation risk
