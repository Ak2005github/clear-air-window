# Clear Air Window V5.1 | CPU inference

Use a trusted export and the Python version in spec.json. Install requirements.txt, then run `python inference.py` to check the sample forecast. The supplied request is a historical example. The example files do not update themselves.

For an application, import inference and call load(folder, pm, weather, daily, forecasts) once per process. Replace all sample tables together. Retain only the observations delivered by the issue. Use source=pm for dates outside the historical windows. The files show required columns, time conventions and units.

* Supply 55 days of hourly station PM2.5 in µg/m³ with naive IST timestamps and station IDs as columns. The final available PM timestamp is the hour before issue. Represent missing reports as NaN. Never invent a site column for grounds with no local feedback.
* Supply regional weather with temperature in °C, relative humidity in %, wind speed in m/s and boundary layer height in m in the example order. Allow 70 days of history. Daily data includes wind direction and fire counts through two days before the decision.
* Day-ahead forecast columns are valid_utc, issued_utc and available_utc, followed by temperature in °C, humidity in %, speed in m/s, direction in degrees, precipitation in mm, pressure in hPa and cloud cover in %. Supply one forecast issued at least 24 hours earlier per valid UTC hour.
* Use forecast_at for 06 to 12 IST winter hourly forecasts. Use plan_practice for 08 IST bookings. Register a new ground with register_ground before requesting it. By default the evidence at each site is detected independently. Use allowed=['site_105@11','site_118@11'] for 11 IST. Pass booking='site_105@11' for a change request. Scenario masks are only for testing.
* A review retains an existing booking. With no booking, within_ground can list a supported time at a single site. A review never establishes which ground is cleaner. Keep research=False. The diagnostic advisory rule did poorly in the final winter.
* This is a historical evaluation. Validate incoming station IDs, reporting delays, uncertainty and error rates prospectively before using for operational decisions.
