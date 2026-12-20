# Clear Air Window

**Which cricket ground should we book, and when?** A Delhi campus captain has two grounds, three practice windows and monitors that report at different times. Clear Air Window compares estimated PM2.5 exposure for all six options. When the difference is too uncertain, it tells the captain to wait.

[Open the dashboard](https://clear-air-window-b0ttvn.amplify.app/) · [Download the 2:56 demo (MP4)](https://github.com/Ak2005github/clear-air-window/raw/refs/heads/main/docs/Clear-Air-Window.mp4) · [Submission writeup](docs/Submission.md) · [Deploy on AWS](docs/Deployment.md)

![Historical replay showing DTU from 14:00 to 16:00 and the uncertainty ranges for both grounds](docs/replay.webp)

**Winter Hacks 2026 · Clear Air Window · Solo project by [Akshith Kasimsetty](https://github.com/Ak2005github)**

[How the project evolved](#how-the-project-evolved) · [Historical results](#historical-evaluation) · [AWS architecture](#aws-architecture) · [Commit history](https://github.com/Ak2005github/clear-air-window/commits/main/)

## Demo guide

| Time | What to watch for |
|---|---|
| 0:00 | The captain’s decision and the five-hour-old reading |
| 0:22 | Live station reports and mismatched timestamps |
| 0:45 | Hourly forecasts, uncertainty ranges and two-hour windows |
| 1:14 | Normal coverage, a distant stale monitor and a blackout |
| 1:49 | Historical forecast errors and decisions sent to review |
| 2:14 | AWS architecture and the December reconstruction |

## Try it in one minute

1. **Historical replay → Normal.** At 08:00 IST on 11 November 2025, the planner picks DTU from 14:00 to 16:00. Its session forecast is 85 µg/m³. The same window at North Campus is 181.
2. **Distant & stale.** Keep the date fixed and change the station evidence. DTU has only one reporting neighbor, 12.7 km away and five hours old. The planner withholds a cross-ground choice. **Blackout** shows what happens when nearby evidence disappears.
3. **Live readings.** Compare observation times with the collection time. The app flags unequal timestamps and expires readings older than six hours. A new poll can still contain old measurements.
4. **V5.1 forecast.** Inspect the latest stored model run, including input warnings, hourly ranges and the 08:00 comparison when available. A reconstruction uses data retrieved later. A lower estimate does not establish that outdoor activity is safe.

## How the project evolved

I developed the early experiments locally and published the working system together in [the implementation commit](https://github.com/Ak2005github/clear-air-window/commit/834e462f7a3c74a240cd730419df25b9e12a888c). The stages below describe the engineering decisions behind that snapshot. The [demo update](https://github.com/Ak2005github/clear-air-window/commit/74c6a9610245771e05d3298f7839d71280a60092) added my own narration and deployed dashboard walkthrough.

| Stage | Bottleneck | What I changed |
|---|---|---|
| V1 and V2 | A current reading cannot tell a captain what to expect several hours later. | Built an hourly forecasting baseline using station history and regional conditions. |
| V3 | Forecasts varied in reliability across locations. | Added local calibration and compared two-hour practice sessions. |
| V4 to V5 | A larger ensemble made inference more complex for modest accuracy gains. | Reduced the forecast stack to four models. [Monitored MAE](evaluation/scorecard.csv) fell from 34.59 to 33.45 µg/m³. |
| V5.1 | The ground with less reliable evidence could still appear to win. | Kept V5 forecasts fixed and added [evidence checks](kit/worker/bundle/evidence_policy.json), outage tests and the option to withhold a choice. |
| AWS deployment | Backfilling and computing a forecast took about 165 seconds. | Separated scheduled computation from the two public read endpoints so each visitor reads a stored result. |

## What changes the decision?

Each ground gets its own evidence assessment. The engine considers local measurement age, nearby monitor distance, freshness, completeness and agreement. It checks up to six neighbors within 25 km. A distant report has less influence, and sparse evidence can block a recommendation.

Four frozen histogram gradient boosting models use regional and local PM history, weather, time and transport features. The pipeline calibrates forecasts with prior observations. It evaluates the two-hour windows separately, so their estimates can differ from simple averages of the displayed hourly numbers. For a firm choice, the preferred session must retain an advantage over every alternative after simulated outages and an error allowance calibrated for that comparison.

**A real example of review.** On 20 December 2026, the evening Lambda run reconstructed the 08:00 issue. North Campus and DTU scored 107.29 and 116.00 µg/m³ for the afternoon. The 8.71 difference was below the approximate 39.36 comparison allowance. Both grounds had data, yet neither received a firm recommendation. Fire counts were missing and some reports may have arrived after 08:00.

<details><summary>See the deployed observation and forecast views</summary>

![Live dashboard distinguishing different measurement times](docs/live.webp)

![Forecast reconstruction with limited input warning](docs/forecast.webp)

</details>

## Historical evaluation

| Hourly input profile | V4 MAE | V5 and V5.1 MAE | Relative reduction |
|---|---:|---:|---:|
| No local history | 43.69 | 42.51 | 2.68% |
| Local history through yesterday | 37.08 | 35.86 | 3.28% |
| Monitored | 34.59 | 33.45 | 3.28% |

MAE is in µg/m³, with 52,556 labeled hourly rows per profile. V5.1 retains the V5 point forecasts and changes decision handling. The monitored historical interval covered 82.94% of observations, with a mean width of 109.41 µg/m³. Wide intervals matter when choosing between similar sessions.

| Simulated evidence | Firm comparisons | Sent to review | V5 errors on answered cases | V5.1 errors on answered cases |
|---|---:|---:|---:|---:|
| Normal | 328/615 | 287 | 11 | 11 |
| One local report removed | 315/615 | 300 | 114 | 25 |
| Single distant, stale report | 0/615 | 615 | N/A | N/A |

Each scenario covers 205 days and three same-time ground comparisons per day. An error means selecting the ground with the higher observed proxy-station PM2.5. The 25 vs 114 comparison is conditional on the same 315 cases. The latest period alone had 19 vs 23 errors on 79 answered cases. The rows are correlated and these historical tests do not establish prospective accuracy or personal exposure.

[Hourly scorecard](evaluation/scorecard.csv) · [Scenario results](evaluation/scenario_summary.csv) · [Period breakdown](evaluation/by_period.csv) · [Second pair](evaluation/second_pair_summary.csv)

### Verify the reported figures

From the repository root, run `python checks/verify_results.py` with Python 3.12. No AWS account, API key or third-party package is needed. The [check](checks/verify_results.py) recalculates relative MAE reductions and cross-checks the answered, review and wrong-ground counts against the individual periods. It verifies the exported summaries. Rebuilding the full evaluation would require the original training and test archives.

## AWS architecture

```mermaid
flowchart TD
  A[EventBridge every 15 minutes] --> B[Observation Lambda]
  C[OpenAQ] --> B
  D[Parameter Store SecureString] --> B
  B --> E[(Observation DynamoDB)]
  F[EventBridge winter mornings] --> G[Forecast Lambda]
  D --> G
  C --> G
  H[Open-Meteo and regional fire data] --> G
  G --> I[(Forecast DynamoDB)]
  E --> J[Observation reader]
  I --> K[Forecast reader]
  J --> L[API Gateway]
  K --> L
  L --> M[Amplify dashboard]
  N[Bundled historical replay] --> M
```

The two Lambda readers expose [GET /live](https://ddyn5h3pf8.execute-api.ap-south-1.amazonaws.com/live) and [GET /forecast](https://ddyn5h3pf8.execute-api.ap-south-1.amazonaws.com/forecast). Opening the website reads cached results. The website never needs an OpenAQ key. CloudWatch records function logs.

The forecast worker is scheduled hourly from 06:03 to 12:03 IST in October through February. The 08:00 issue also evaluates bookings. The first manual AWS backfill matched 22 of 23 target and donor stations and returned 14 hourly rows in about 165 seconds. The evening run verifies reconstruction. Scheduled prospective performance remains to be measured.

## Run locally

Use Python 3.12. From the repository root on Windows PowerShell run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe check.py
.\.venv\Scripts\python.exe checks/test_collect.py
.\.venv\Scripts\python.exe checks/integration.py
.\.venv\Scripts\python.exe -m http.server 8000 --directory website
```

Open [localhost](http://localhost:8000) and select **Historical replay**. The hosted API allows the deployed origin, so live tabs can be unavailable locally. The offline checks need no credentials. The first should return 14 rows and `site_118@14`. The integration test simulates network and AWS calls. With Node 18+, run `node checks/test_views.js` for dashboard logic.

## Source and limits

- [Forecast worker](kit/worker/run51.py), [input adapters](kit/worker/inputs51.py), [forecast and decision code](kit/worker/bundle/inference.py) and [numeric model export](kit/worker/bundle/) reproduce inference. Original training notebooks and full training archives are outside this repository.
- [AWS observation handlers](aws/), [observation stack](live-stack.yaml), [forecast stack generator](makeconsole.py) and [frontend](website/) support deployment.
- [Data sources and attribution](website/SOURCES.md) cover OpenAQ, CPCB, IMD, DPCC, weather, fire data and historical datasets. The live weather grid, reporting delays and source mappings differ from historical evaluation. Missing predictors can change accuracy. Revalidate before operational use.
- Built for WeMakeDevs Winter Hacks, Clear Air Window. ChatGPT and Codex assisted with implementation, testing and documentation. The demo pairs the project creator’s own narration with a screen recording of the deployed dashboard.
