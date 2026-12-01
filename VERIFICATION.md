# Evidence of verification

## 1. Manual checks against the original source (30 November 2026)

For each series, one recent observation was read from the dashboard's data feed and compared with the agency that originally publishes it. IBGE is the original publisher of IPCA, GDP and unemployment. BCB is the original publisher of the Selic target, PTAX, IBC-Br and reserves.

| # | Series | Observation | Value in dashboard feed | Value at original source | Original source checked | Match |
|---|---|---|---|---|---|---|
| 1 | IPCA, 12-month % | Oct 2026 | 4.63 (monthly: 0.14) | 4.63 (monthly: 0.14) | IBGE SIDRA table 1737, vars 2265 and 63 – https://sidra.ibge.gov.br/tabela/1737 | ✅ |
| 2 | Selic target, % p.a. | 30 Nov 2026 | 13.75 | 13.75 – "282ª reunião – Copom mantém a taxa Selic em 13,75% a.a.", 4 Nov 2026 | BCB Copom statements – https://www.bcb.gov.br/api/servico/sitebcb/copom/comunicados?quantidade=3 | ✅ |
| 3 | PTAX, BRL per USD (sell) | 30 Nov 2026 | 5.5501 | 5.5501 sell (buy 5.5495) | BCB closing quotation – https://ptax.bcb.gov.br/ptax_internet/consultarUltimaCotacaoDolar.do | ✅ |
| 4 | IBC-Br, SA index | Sep 2026 | 109.77734 (Aug 110.04903) → −0.25% m/m | −0.25% m/m, seasonally adjusted, released by BCB 16 Nov 2026 | BCB release (−0.25% figure as reported by the press on release day; also visible in BCB's SGS viewer, series 24364) | ✅ |
| 5 | Real GDP, % y/y and % q/q SA | 2026 Q2 | 2.0 y/y; 0.5 q/q | 2.0 y/y; 0.5 q/q | IBGE SIDRA table 5932, vars 6561 and 6564 – https://sidra.ibge.gov.br/tabela/5932 | ✅ |
| 6 | Unemployment rate, % | Aug–Oct 2026 | 5.1 | 5.1 | IBGE SIDRA table 6381, var 4099 – https://sidra.ibge.gov.br/tabela/6381 | ✅ |
| 7 | International reserves, US$ million | 26 Nov 2026 | 362,498 (= US$ 362.5 bn) | **To check by hand:** BCB's reserves page only loads in a browser | https://www.bcb.gov.br/estatisticas/reservasinternacionais | ☐ |

**Two findings from these checks changed the build:**

- **Unemployment.** BCB's copy (SGS 24369) still ended at Jul–Sep 2026 (5.2%), but IBGE had already published Aug–Oct (5.1%). The dashboard therefore takes unemployment, IPCA and GDP straight from IBGE.
- **Selic target.** BCB's series 432 carries the current rate forward into future dates (rows dated 5–9 Dec 2026 already existed on 30 Nov). The script drops any row dated after the day of the refresh.

**After the first GitHub run:** open the live dashboard and confirm that each chart's headline value and latest-observation date match the table above. They will differ only if an agency has published newer data in the meantime.

## 2. Automated checks on every refresh

Each run also compares the dashboard's data with a second official copy. The results are printed in the run log and shown in the table at the bottom of the dashboard. Each check passes if the two values agree within the tolerance shown.

| Check | Compared with | Tolerance |
|---|---|---|
| IPCA 12-month (IBGE) | BCB SGS 13522 | 0.005 pp |
| IPCA 12-month (IBGE) | Recomputed by compounding IBGE's 12 latest monthly rates | 0.02 pp (rounding) |
| Unemployment (IBGE) | BCB SGS 24369, latest month in both | exact |
| PTAX sell (SGS 1) | BCB PTAX OData service for the same date | 0.00005 |
| Selic target (SGS 432) | Rate in the latest Copom statement | exact |

## 3. Evidence of a successful refresh

Attach after the first runs on GitHub:

- **Screenshot A – Actions run.** The *Actions* tab showing a green ✓ on "Refresh Brazil dashboard", with the *Show run log* step expanded. It prints each series as `OK`, its latest observation date, the five `CHECK PASS` lines and `Refresh finished: SUCCESS`.
- **Screenshot B – dashboard header.** The *Last successful refresh* box (date and time of the run) beside each chart's *Latest observation* date, which shows the two are tracked separately.
- **Screenshot C – a second, later run.** The scheduled run, or another click on *Run workflow*. The *Refresh log* table at the bottom of the dashboard now lists two runs with different timestamps. Values may be identical if no new data came out between runs, which still counts as a successful refresh.
- **Log file.** `logs/last_run.txt` and `logs/refresh_log.csv` in the repository hold the full text of every run.

## 4. Pre-deployment testing (done while building)

The pipeline was dry-run with stand-in API responses shaped exactly like the BCB and IBGE replies (using the real recent values above). The tests confirmed:

- All seven series load, transform and chart correctly.
- Daily series are fetched in 5-year chunks, which stays within BCB's 10-year request limit.
- All five automated checks return PASS on matching data.
- With the PTAX feed made to fail on purpose, the script kept the saved PTAX data, flagged that chart as stale and logged a FAIL line. The last-successful-refresh time stayed put and the job was marked as failed.
