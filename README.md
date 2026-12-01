# Brazil Macro Monitor

**Question:** Has the Banco Central do Brasil's tightening cycle brought inflation back toward its 3% target, and at what cost to growth, jobs and the real?

A dashboard with seven charts that updates itself. GitHub Actions pulls fresh data from the Banco Central do Brasil (BCB) and IBGE twice a day, checks the numbers against a second official source, logs every run, and republishes the page on GitHub Pages.

| # | Indicator | Source (primary) | Frequency | Units / transformation |
|---|---|---|---|---|
| 1 | IPCA consumer inflation vs. CMN target | IBGE, SIDRA table 1737 | Monthly | % over 12 months, as published; plus target ± tolerance band for each year |
| 2 | Selic policy rate + ex-post real rate | BCB SGS 432 | Daily | % p.a.; real rate = (1+Selic)/(1+IPCA 12m) − 1 (calculated) |
| 3 | Exchange rate, PTAX | BCB SGS 1 | Daily | BRL per 1 USD (a rise = real depreciates) |
| 4 | Economic activity, IBC-Br (seasonally adjusted) | BCB SGS 24364 | Monthly | Index rebased so 2019 average = 100 |
| 5 | Real GDP growth | IBGE, SIDRA table 5932 | Quarterly | % y/y and % q/q SA, as published |
| 6 | Unemployment rate, PNAD Contínua | IBGE, SIDRA table 6381 | Monthly (rolling quarter) | % of labor force |
| 7 | International reserves | BCB SGS 13621 | Daily | US$ billion (published in US$ million ÷ 1,000) |

The sample starts in January 2015 (IBC-Br starts in 2018).

## Repository layout

```
.github/workflows/refresh.yml   schedule: 10:17 and 14:17 Brasília daily, plus a manual "Run workflow" button
scripts/refresh.py              fetch → transform → cross-check → log → build docs/index.html
data/                           one CSV per series, metadata.json (latest observations, last refresh), checks.json
logs/refresh_log.csv            append-only log, one row per series per run
logs/last_run.txt               full text log of the most recent run
docs/index.html                 the dashboard (GitHub Pages serves this folder)
PROMPT.md                       the instructions used to build this
VERIFICATION.md                 manual data checks + how the refresh was demonstrated
```

## Setup (about 10 minutes, free)

1. **Create a repository.** On github.com click **New repository**, name it `brazil-macro-dashboard`, and make it **Public** (needed for free GitHub Pages). Don't add a README.
2. **Upload the files.** Click **uploading an existing file** and drag in everything from this folder. The `.github` folder is hidden on Mac and Windows, so it often gets left out. If you don't see `.github/workflows/refresh.yml` in the repo afterwards, click **Add file → Create new file**, type `.github/workflows/refresh.yml` as the name, paste in the file's contents and commit.
3. **Allow the workflow to save data.** Go to **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions** and click **Save**.
4. **Run the first refresh.** Open the **Actions** tab, enable workflows if GitHub asks, click **Refresh Brazil dashboard → Run workflow**, and wait 1–2 minutes for a green check.
5. **Publish the page.** Go to **Settings → Pages**. Under Source pick **Deploy from a branch**, then branch `main` and folder `/docs`, and click **Save**. About a minute later the dashboard is live at `https://<your-username>.github.io/brazil-macro-dashboard/`.

After that it refreshes by itself twice a day. Every run commits updated data and a new log line, which keeps the repository active, so GitHub won't pause the schedule.

## Run locally

```
pip install -r requirements.txt
python scripts/refresh.py      # then open docs/index.html
```

## How failures are handled

If a source is down, the script keeps the series' last saved data and flags that chart "latest fetch failed". The **last successful refresh** time stays at the last run where every series updated. The run is still committed and logged, and the Actions job is marked failed so it stands out.
