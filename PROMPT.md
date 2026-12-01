# Prompt used to build the dashboard

**AI coding agent:** Claude (Anthropic), Claude Opus 5.5, in a chat session with code execution.
**Date:** 30 November 2026

## 1. Initial prompt (verbatim)

> Choose one country whose economy you would like to monitor. Use ChatGPT Codex, Claude Code, or another AI coding agent to build a dashboard that helps answer your question and updates automatically as new data become available.
>
> 1. Select and present your data
>
> Choose 4–8 relevant indicators that will help you visualize the country's performance. Use reliable primary sources, such as central banks, national statistical agencies, or international organizations. Avoid secondary sources such as social media.
> For each chart, report the units, data frequency, source, and latest observation date. Specify exchange rate quotation conventions and explain any transformations, such as growth rates or rebasing an index. Choose a sample period that provides enough context to interpret recent developments.
>
> 2. Automate and verify the refresh
>
> Configure the dashboard to retrieve data and update its charts on a regular schedule. Display the date and time of the last successful refresh separately from the latest observation date.
> Check at least one observation from each series against its original source. Demonstrate a successful refresh using a screenshot or log. A successful refresh need not produce different values if the source has released no new data.
>
> 3. Submit your work
>
> Submit: Your dashboard: an example of the dashboard you produced. Your prompt: the instructions you used to produce the dashboard. Evidence of verification: document your data checks and successful refresh.

## 2. Follow-up instructions (my answers to the agent's questions)

- **Country:** Brazil.
- **Where the scheduled refresh runs:** GitHub Actions, with the dashboard published as a web page (GitHub Pages).

## 3. Design decisions the agent made and I accepted

- **Question:** Has the Banco Central do Brasil's tightening cycle brought inflation back toward its 3% target, and at what cost to growth, jobs and the real?
- **Seven indicators, primary sources only:**
  - IPCA inflation (IBGE)
  - Selic target (BCB)
  - PTAX BRL/USD exchange rate (BCB)
  - IBC-Br monthly activity index (BCB)
  - Real GDP growth (IBGE)
  - PNAD unemployment rate (IBGE)
  - International reserves (BCB)
- **Data access:** public, keyless APIs only (BCB SGS and PTAX, IBGE SIDRA). Series that IBGE originally publishes are pulled from IBGE, not from BCB's copies. BCB's copy of the unemployment rate was a month behind IBGE's.
- **Sample:** January 2015 onward (IBC-Br from 2018), which covers the 2015–16 recession, the pandemic, and the 2021–22 and 2024–25 hiking cycles.
- **Transformations:**
  - Ex-post real policy rate (Fisher formula)
  - IBC-Br rebased so 2019 average = 100
  - Reserves converted from US$ million to US$ billion
  - Year-by-year CMN inflation targets drawn as a band
  - Everything else shown as published
- **Schedule:** twice daily (10:17 and 14:17 Brasília), plus a manual trigger.
- **Automated verification on every run:**
  - IPCA 12-month rate from IBGE vs. BCB's copy
  - IPCA 12-month rate recomputed from the 12 monthly rates
  - Unemployment from IBGE vs. BCB's copy
  - PTAX from SGS vs. BCB's separate PTAX service
  - Selic from SGS vs. the latest Copom statement
- **Refresh time vs. data date:** the last successful refresh timestamp is shown apart from each chart's latest observation date, and it only advances when every series updates.
