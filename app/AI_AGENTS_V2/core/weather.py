"""
OpenMeteo Weather Client
========================
Free weather API — no API key required.
Provides forecast data for agricultural planning.

API docs: https://open-meteo.com/en/docs
"""

from typing import Dict, Any, List, Optional
from datetime import date, timedelta
import httpx
import logging

from app.AI_AGENTS_V2.config import agent_config

logger = logging.getLogger(__name__)


class OpenMeteoClient:
    """
    OpenMeteo weather client for agricultural intelligence.

    Returns structured forecast data including:
    - Temperature (min/max)
    - Precipitation (sum + probability)
    - Wind speed
    - Humidity
    - ET₀ (reference evapotranspiration)
    - Soil moisture + temperature
    """

    def __init__(self):
        self.base_url = agent_config.openmeteo_base_url

    async def get_forecast(
        self,
        latitude: float,
        longitude: float,
        days: int = 7,
    ) -> Dict[str, Any]:
        """
        Get weather forecast for agricultural planning.

        Args:
            latitude: Field latitude
            longitude: Field longitude
            days: Forecast days (1-16)
        """
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "daily": ",".join([
                "temperature_2m_max",
                "temperature_2m_min",
                "precipitation_sum",
                "precipitation_probability_max",
                "windspeed_10m_max",
                "relative_humidity_2m_mean",
                "et0_fao_evapotranspiration",
                "uv_index_max",
                "weathercode",
            ]),
            "hourly": ",".join([
                "soil_temperature_6cm",
                "soil_moisture_3_to_9cm",
            ]),
            "forecast_days": min(days, 16),
            "timezone": "auto",
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(self.base_url, params=params)
                resp.raise_for_status()
                data = resp.json()
                return self._parse_forecast(data)
        except Exception as e:
            logger.warning(f"OpenMeteo API unreachable: {e}. Returning estimated data.")
            return self._mock_forecast(latitude, longitude, days)

    def _parse_forecast(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Parse OpenMeteo response into structured daily forecast."""
        daily = data.get("daily", {})
        hourly = data.get("hourly", {})
        dates = daily.get("time", [])

        # Aggregate hourly soil data to daily averages
        soil_temp_hourly = hourly.get("soil_temperature_6cm", [])
        soil_moisture_hourly = hourly.get("soil_moisture_3_to_9cm", [])

        forecast_days = []
        for i, dt in enumerate(dates):
            # Average soil data for this day (24 hourly values per day)
            start_h = i * 24
            end_h = start_h + 24
            soil_temps = [v for v in soil_temp_hourly[start_h:end_h] if v is not None]
            soil_moistures = [v for v in soil_moisture_hourly[start_h:end_h] if v is not None]

            forecast_days.append({
                "date": dt,
                "temperature_max_c": daily.get("temperature_2m_max", [None])[i],
                "temperature_min_c": daily.get("temperature_2m_min", [None])[i],
                "precipitation_mm": daily.get("precipitation_sum", [0])[i] or 0,
                "precipitation_probability": daily.get("precipitation_probability_max", [0])[i] or 0,
                "wind_speed_max_kmh": daily.get("windspeed_10m_max", [0])[i] or 0,
                "humidity_mean_pct": daily.get("relative_humidity_2m_mean", [None])[i],
                "et0_mm": daily.get("et0_fao_evapotranspiration", [None])[i],
                "uv_index": daily.get("uv_index_max", [None])[i],
                "weather_code": daily.get("weathercode", [None])[i],
                "soil_temperature_c": round(sum(soil_temps) / len(soil_temps), 1) if soil_temps else None,
                "soil_moisture_m3m3": round(sum(soil_moistures) / len(soil_moistures), 4) if soil_moistures else None,
            })

        return {
            "location": {
                "latitude": data.get("latitude"),
                "longitude": data.get("longitude"),
                "timezone": data.get("timezone"),
                "elevation": data.get("elevation"),
            },
            "daily": forecast_days,
        }

    def _mock_forecast(self, lat: float, lon: float, days: int) -> Dict[str, Any]:
        """Fallback mock forecast when API is unreachable."""
        today = date.today()
        daily = []
        for i in range(days):
            d = today + timedelta(days=i)
            daily.append({
                "date": d.isoformat(),
                "temperature_max_c": 24 + (i % 5),
                "temperature_min_c": 12 + (i % 3),
                "precipitation_mm": 0 if i % 3 != 0 else 4,
                "precipitation_probability": 15 if i % 3 != 0 else 55,
                "wind_speed_max_kmh": 8 + (i % 8),
                "humidity_mean_pct": 60,
                "et0_mm": 4.5,
                "uv_index": 6,
                "weather_code": 1,
                "soil_temperature_c": 18.0,
                "soil_moisture_m3m3": 0.25,
            })
        return {
            "location": {"latitude": lat, "longitude": lon, "timezone": "auto", "elevation": None},
            "daily": daily,
            "_mock": True,
        }

    def analyze_conditions(self, forecast: Dict[str, Any]) -> Dict[str, Any]:
        """
        Analyze forecast for agricultural decision-making.

        Returns per-day suitability flags + risk assessments.
        """
        analysis = {}
        for day in forecast.get("daily", []):
            dt = day["date"]
            precip_prob = day.get("precipitation_probability", 0)
            precip_mm = day.get("precipitation_mm", 0)
            wind = day.get("wind_speed_max_kmh", 0)
            temp_max = day.get("temperature_max_c", 25)
            temp_min = day.get("temperature_min_c", 15)
            humidity = day.get("humidity_mean_pct", 60)
            et0 = day.get("et0_mm", 4)
            soil_moisture = day.get("soil_moisture_m3m3", 0.25)

            # Disease risk factors
            fungal_risk = "high" if humidity > 80 and temp_max > 20 else (
                "moderate" if humidity > 65 else "low"
            )

            # Water stress
            water_balance = precip_mm - (et0 or 0)

            analysis[dt] = {
                "spraying_suitable": precip_prob < 30 and wind < 15,
                "irrigation_needed": water_balance < -3 and soil_moisture is not None and soil_moisture < 0.20,
                "field_work_suitable": precip_prob < 50 and precip_mm < 10,
                "fertilization_optimal": 20 < precip_prob < 60 and precip_mm < 15,
                "harvest_suitable": precip_prob < 20 and precip_mm < 2,
                "frost_risk": temp_min is not None and temp_min < 2,
                "heat_stress_risk": temp_max is not None and temp_max > 35,
                "fungal_disease_risk": fungal_risk,
                "water_balance_mm": round(water_balance, 1),
                "raw": day,
            }

        return analysis


# Singleton
weather_client = OpenMeteoClient()
