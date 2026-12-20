# Deploy in Mumbai

The checked-in frontend points to the public demo API. For a new account use your own API ID and origin. AWS services may incur charges.

1. In ap-south-1, create a Standard SecureString parameter named `/clear-air/openaq-key` with your OpenAQ key and the default AWS managed key. Never commit the value.
2. Create an Amplify app by uploading a ZIP containing the contents of `website/` at its root. Keep `amplify.jsonc` at the root and enable Build. Copy the HTTPS origin without a trailing slash.
3. In CloudFormation create `clear-air-window` with `live-stack.yaml`. Enter the origin for SiteOrigin. Review permissions and acknowledge IAM creation. After CREATE_COMPLETE run the CollectorName Lambda with `{}`. Inspect LiveJSON and copy the API ID before the first dot of the hostname.
4. Install requirements per the README. Run `python makeconsole.py` in the repo root to generate `v51-console.yaml`. It embeds the frozen bundle and worker for the console, loads the AWS SDK for pandas layer in Mumbai and creates its own forecast table. The generator uses the console stack path rather than the build directory in the source template.
5. Create a separate stack named `clear-air-v51` from this generated YAML. Override Api with your own ID. Choose ENABLED for recurring jobs or DISABLED for manual tests. Review the IAM roles. Test the ComputeFunction output with `{"test":true}` for the frozen self-check, then `{}` for the provider pull. Allow several minutes. Check ForecastURL. Outside the winter period the worker skips inference.
6. Replace the demo API ID in both website/live.js and website/forecast.js with your ID. Package the website contents again and deploy to the same Amplify production environment. Verify all three tabs and timestamps.
7. If troubleshooting, inspect CloudFormation Events, then CloudWatch logs for the compute function. A zero-row result indicates missing regional evidence. The worker requires at least five recent donors and five with 360 or more observations over 30 days. It requests up to 55 days of PM history per site. Avoid repeated manual calls that can exhaust source quotas.
8. To remove the deployment, delete the forecast stack first, then the observation stack and Amplify app. This removes stored forecasts and observations. Remove the parameter only if no other workloads need it. Check for retained artifacts and billing.

The forecast Lambda is packaged with the NumPy implementation of the exported trees. The wrapper substitutes a NumPy haversine function and uses one OpenBLAS thread. The offline parity check compares output to the bundled reference before live testing. For a different AWS region select a compatible Python 3.12 x86_64 layer and change both website hostnames.
