"""
Weather API Client
==================
Weather forecast integration for task scheduling.
"""

from typing import Dict, Any, Optional
from datetime import date, timedelta
import httpx

from app.config.config import get_settings

settings = get_settings()


class WeatherClient:
    """
    Weather API client for agricultural planning.
    
    Provides forecasts for:
    - Precipitation probability and amount
    - Temperature ranges
    - Wind speed
    - Humidity
    """
    
    def __init__(self):
        self.api_key = settings.weather_api_key
        self.base_url = settings.weather_api_url
    
    async def get_forecast(
        self,
        lat: float,
        lon: float,
        days: int = 7
    ) -> Dict[str, Any]:
        """
        Get weather forecast for a location.
        
        Args:
            lat: Latitude
            lon: Longitude
            days: Number of forecast days (1-14)
        
        Returns:
            Forecast data organized by date
        """
        if not self.api_key:
            return self._get_mock_forecast(days)
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.base_url}/forecast.json",
                    params={
                        "key": self.api_key,
                        "q": f"{lat},{lon}",
                        "days": min(days, 14),
                        "aqi": "no",
                        "alerts": "no"
                    },
                    timeout=10.0
                )
                response.raise_for_status()
                data = response.json()
                
                return self._parse_forecast(data)
                
        except Exception as e:
            print(f"Weather API error: {e}")
            return self._get_mock_forecast(days)
    
    def _parse_forecast(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Parse weather API response into structured format."""
        forecast_days = data.get("forecast", {}).get("forecastday", [])
        
        daily = []
        for day in forecast_days:
            day_data = day.get("day", {})
            
            daily.append({
                "date": day.get("date"),
                "temperature_max": day_data.get("maxtemp_c"),
                "temperature_min": day_data.get("mintemp_c"),
                "precipitation_mm": day_data.get("totalprecip_mm", 0),
                "precipitation_probability": day_data.get("daily_chance_of_rain", 0),
                "humidity": day_data.get("avghumidity"),
                "wind_speed_kmh": day_data.get("maxwind_kph"),
                "condition": day_data.get("condition", {}).get("text"),
                "uv_index": day_data.get("uv")
            })
        
        return {
            "location": {
                "name": data.get("location", {}).get("name"),
                "region": data.get("location", {}).get("region"),
                "country": data.get("location", {}).get("country")
            },
            "daily": daily
        }
    
    def _get_mock_forecast(self, days: int) -> Dict[str, Any]:
        """Generate mock forecast when API is unavailable."""
        daily = []
        start_date = date.today()
        
        for i in range(days):
            forecast_date = start_date + timedelta(days=i)
            
            daily.append({
                "date": forecast_date.isoformat(),
                "temperature_max": 25 + (i % 5),
                "temperature_min": 15 + (i % 3),
                "precipitation_mm": 0 if i % 3 != 0 else 5,
                "precipitation_probability": 20 if i % 3 != 0 else 60,
                "humidity": 65,
                "wind_speed_kmh": 10 + (i % 10),
                "condition": "Partly cloudy" if i % 3 != 0 else "Light rain",
                "uv_index": 5
            })
        
        return {
            "location": {
                "name": "Mock Location",
                "region": "Mock Region",
                "country": "Mock Country"
            },
            "daily": daily,
            "_mock": True
        }
    
    def analyze_for_task_scheduling(
        self,
        forecast: Dict[str, Any],
        planning_days: int
    ) -> Dict[str, Dict[str, bool]]:
        """
        Analyze weather for task scheduling suitability.
        
        Returns a dict of date -> task suitability flags.
        """
        suitability = {}
        
        for day in forecast.get("daily", [])[:planning_days]:
            date_str = day.get("date")
            
            precip_prob = day.get("precipitation_probability", 0)
            precip_mm = day.get("precipitation_mm", 0)
            wind = day.get("wind_speed_kmh", 0)
            temp_max = day.get("temperature_max", 25)
            temp_min = day.get("temperature_min", 15)
            
            suitability[date_str] = {
                # Spraying not suitable in rain or high wind
                "spraying_suitable": precip_prob < 30 and wind < 15,
                
                # Irrigation less urgent if rain expected
                "irrigation_needed": precip_mm < 5,
                
                # Field work not suitable in heavy rain
                "field_work_suitable": precip_prob < 50 and precip_mm < 10,
                
                # Fertilization best before light rain (for incorporation)
                "fertilization_optimal": 20 < precip_prob < 60 and precip_mm < 15,
                
                # Harvest needs dry conditions
                "harvest_suitable": precip_prob < 20 and precip_mm < 2,
                
                # Scouting always possible unless extreme
                "scouting_suitable": precip_prob < 80,
                
                # General outdoor work
                "outdoor_suitable": (
                    precip_prob < 60 and 
                    temp_max < 40 and 
                    temp_min > 0
                ),
                
                # Raw data for reference
                "precipitation_probability": precip_prob,
                "precipitation_mm": precip_mm,
                "temperature_max": temp_max,
                "temperature_min": temp_min,
                "wind_speed": wind
            }
        
        return suitability


# Singleton instance
weather_client = WeatherClient()
