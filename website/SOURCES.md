| Input | Transformation and attribution |
|---|---|
| [XKDR India Air Quality Database](https://airquality.xkdr.org/) and CPCB | Delhi winter hours from Oct 2020 through Dec 2024, reshaped station series. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Missing hours stay missing. |
| [OpenCity Delhi hourly data](https://data.opencity.in/dataset/delhi-hourly-air-quality-reports), CPCB and contributors | Jan–Feb and Oct–Dec 2025. At least three quarter-hour readings per hourly aggregate. The upstream IST interpretation is provisional. |
| [Team Clauders, DiwaliSense training archive](https://github.com/adityadhariwal007/diwalisense/tree/c2206cdac928b5774b149b702b84cf4b8479ccfc/data/processed/multiyear_training) | Pinned tables for the above sources and ECMWF ERA5 via Open-Meteo. Median across donor weather grids per hour. Regional temperature, RH, wind speed and boundary layer height. ERA5 time is about 30 minutes before the station clock. |
| [Reclaim Chennai, Stubble Fire Watch (2026)](https://github.com/reclaimchennai/stubble-fire-watch/tree/1036baa628396fd55a5b1eaeb381e07b81a19432/datasets) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). NASA FIRMS VIIRS S-NPP detections and summed fire radiative power in Punjab and Haryana. A missing state row on a day with Indian detections means zero reported hits. No Indian data means unknown. Counts are satellite pixels. |
| [Reclaim Chennai daily city context](https://github.com/reclaimchennai/stubble-fire-watch/blob/1036baa628396fd55a5b1eaeb381e07b81a19432/datasets/south/README.md) | Delhi's ERA5 wind direction and rain, Copernicus CAMS 550 nm aerosol optical depth (AOD) and dust via Open-Meteo. CAMS AOD is a model product. No city PM values enter the pipeline. |


All timestamps for PM are treated as IST. Reporting latency and revisions are simulated. These archives do not establish what an operator actually saw at each historical instant.

### Forecast weather and submitted model

All supplied JMA forecast blocks are embedded. The archive contains the previous-day forecasts from [Open-Meteo](https://open-meteo.com/en/docs/previous-runs-api) and [JMA](https://open-meteo.com/en/docs/jma-api). Forecast timestamps are UTC. We floor the IST target converted to UTC and enforce the archived issue and assumed delivery time. Reanalysis remains delayed. The 18 previously masked rain readings stay missing. See [licensing](https://open-meteo.com/en/licence). Review provider and dataset terms before commercial deployment.
### Station observations

OpenAQ Explorer data are from the [North Campus IMD](https://explore.openaq.org/locations/5610), [DTU CPCB](https://explore.openaq.org/locations/5626), [Pusa DPCC](https://explore.openaq.org/locations/6356) and [Rohini DPCC](https://explore.openaq.org/locations/10831) monitors. See [OpenAQ](https://openaq.org/) and the original providers for terms and attribution. This view reports each station's latest PM2.5 mass concentration in µg/m³, measured time and availability. Poll times are separate from measurement times.

### V5.1 forecast tab

Regional PM2.5 comes from [OpenAQ hourly averages](https://docs.openaq.org/resources/measurements) supplied by Delhi CPCB, IMD and DPCC stations. The forecast endpoint lists the matched sensor IDs. Missing values remain missing. Weather uses [Open-Meteo ERA5](https://open-meteo.com/en/docs/historical-weather-api) for a central Delhi grid and [previous-day JMA forecasts](https://open-meteo.com/en/docs/previous-runs-api). Fire counts, when available, come from [Reclaim Chennai](https://github.com/reclaimchennai/stubble-fire-watch), NASA FIRMS VIIRS S-NPP. Processing includes hourly alignment, regional features and historical calibration. Archive coverage, station mapping and actual delivery times differ from training. The uncertainty ranges have not been validated on this feed.
