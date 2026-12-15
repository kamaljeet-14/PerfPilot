# PerfPilot

A Streamlit dashboard for comparing Apache JMeter results, checking SLAs and reviewing retests. Built by Kamaljeet Sahu.

**How can a payment flow stay stable and still fail?** In the synthetic demo, Payment P95 holds at 313 ms while 400 of 10,000 requests fail. PerfPilot separates response-time changes from error-rate compliance.

![PerfPilot overview](screenshots/overview.png)

## Run on Windows

Install Python 3.12, extract the project and open PowerShell in the folder containing `dashboard.py`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run dashboard.py
```

On Linux or macOS use `python3.12 -m venv .venv` and replace the Windows interpreter path with `.venv/bin/python`.

## Try the demo

Select **Synthetic demo** in the sidebar. Leave all transactions and executions selected. The bundled files simulate 15 transactions across three runs of 100,000 samples each. No live target or JMeter installation is required.

1. In **SLA Validation**, use 600 ms maximum P95 and 1% maximum errors. Expect 41 passes, 4 failures and 0 incomplete checks.
2. In **Regression & Recovery**, leave tolerance at 10%. Compare these P95 values in milliseconds.

| Transaction | Baseline | Current | Recovery | Interpretation |
|---|---:|---:|---:|---|
| Checkout | 286 | 796 | 295 | Recovered within tolerance |
| Search | 301 | 722 | 662 | Still above the SLA |
| Payment | 313 | 313 | 313 | Stable P95, current error rate 4% |

3. Export selected rows in **Detailed Metrics**. **Report Center** includes all loaded runs for the selected transactions. Compare with the [sample PDF](reports/Expected_Report.pdf).

[SLA screenshot](screenshots/sla.png) · [Recovery screenshot](screenshots/recovery.png)

## Analyze your own test

Run JMeter separately. Choose **Upload JTL files** and supply comma-separated JTL or CSV files with headers `timeStamp` (start in epoch milliseconds), `elapsed` (ms), `label` and `success` (true or false). Load baseline and current for comparison. Recovery is optional. Match workloads and transaction names. Avoid mixing controller totals with individual requests.

Percentiles include failures and use linear interpolation. TPS uses each label's first start through its last completion. Stability compares current P95 to baseline. Recovery checks whether an earlier regression returned within the upper tolerance. Missing or zero baselines prevent percentage comparisons.

## Optional local chat
![PerfPilot overview](https://github.com/kamaljeet-14/PerfPilot/blob/main/perf3img.png)
Start Ollama on the same machine with a local model installed. Click **Connect / refresh local models**, select a model, then open **Ask PerfPilot**. Try “Why is Payment stable despite failing the SLA?” Recognized status questions use calculated values. Open-ended questions use the model. Chat requires model selection. Core reporting works offline without Ollama.

Transaction chat sends the selected label, calculated summary, question and recent conversation to localhost port 11434. General chat omits run metrics. Optional PDF suggestions cover up to two selected transactions. Treat suggestions as hypotheses. Keep sensitive data out of prompts, reports and commits.

## Architecture
![PerfPilot overview](https://github.com/kamaljeet-14/PerfPilot/blob/main/perf1img.png)
![JMeter results and demo data flow into Python calculations, dashboard, reports and optional Ollama chat](architecture/flow.png)

## Verification

Run `python -m unittest discover -s tests` in the activated environment. The smoke test checks dashboard totals, PDF generation and deterministic Payment routing with a simulated model selection.

[Reference metrics](reports/expected.csv) and [JMeter 5.6.3 comparison](reports/comparison.csv) cover all 45 transaction/run pairs. Counts matched. Maximum absolute differences were 0.8 ms for P90, 0.9 ms for P95 and 5.88 ms for P99. These are synthetic dataset results. To reproduce the native current report, run `jmeter -g sample_data/current.jtl -o current-html` with JMeter on PATH and a fresh output directory.
