# Clear Air Window

A Delhi cricket captain has to book a ground before the team arrives. One monitor is next to campus. Another is several kilometres away and last reported hours ago. Comparing their latest numbers can give the captain a false sense of certainty.

Clear Air Window compares North Campus and DTU across three two-hour practice windows. Four forecasting models estimate hourly PM2.5. A decision engine checks station freshness, distance, historical errors and simulated outages before recommending a slot. If the evidence is weak, the app explains why the captain should wait.

Try Historical replay and switch from Normal to Distant & stale. The same morning changes from a DTU afternoon recommendation to a request for fresher evidence. In a historical stress test with one local report removed, the updated policy answered 315 of 615 comparisons. On those same 315 cases, wrong-ground selections fell from 114 to 25. The remaining 300 went to review.

AWS Amplify hosts the dashboard. EventBridge schedules Lambda jobs for OpenAQ collection and winter forecasting. Parameter Store protects the API key. DynamoDB stores results and API Gateway serves them. The first AWS backfill produced 14 hourly estimates using 22 matched stations. The evening reconstruction is labeled separately from prospective forecasts. Fire counts were unavailable in that run. The app compares expected exposure without declaring outdoor practice safe.
