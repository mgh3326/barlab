# RSI divergence on confirmed swings in DEV

The study covers the same 14 Binance USDT spot symbols and DEV dates
(2020-12-01 through 2024-03-31) as
[#33](combos-dev-report.md). Only DEV and its causal warmup were read. The
existing shared exit model and 25 bps round-trip cost apply to every group.
Entered trades may lack a closed outcome. Unknown daily regimes stay visible.

## What the comparison shows

- **Every group had a negative mean net R in every timeframe and regime with
  data.** All 16 reported 95% intervals had an upper bound below zero; the
  closest upper bound was −0.0114R for `level+divergence` in 4h trend.
  Divergence did not turn a level touch into a positive-expectancy trade.
- **`level+divergence` had a higher mean net R than `level_touch` alone in
  three of the four timeframe × regime cells, and slightly lower in one.**
  The means were −0.2056R against −0.2297R in 1h trend, −0.1763R against
  −0.2331R in 1h range, and −0.0942R against −0.1349R in 4h trend. In 4h
  range they were −0.1222R against −0.1201R. The improvements were at most
  0.0568R, both cell intervals were below zero in every case, and their
  intervals overlap. This run does not report a paired difference interval,
  so these cell means do not establish that divergence adds over the level
  alone.
- **Adding the rejection wick made the mean lower in all four cells.** The
  `level+divergence+wick` means were −0.2424R, −0.2066R, −0.1836R and
  −0.2275R for 1h trend, 1h range, 4h trend and 4h range, against −0.2056R,
  −0.1763R, −0.0942R and −0.1222R for `level+divergence`. That is a
  consistent deterioration relative to the level-plus-divergence group in
  this sample.
- **`divergence` alone was also negative in every cell.** Its means were
  −0.2138R in 1h trend, −0.1822R in 1h range, −0.1069R in 4h trend and
  −0.0981R in 4h range. It was similar to `level+divergence` in the two 1h
  cells and 4h trend, and slightly higher in 4h range.
- **The synthetic null was negative too.** Real means were less negative than
  their five-hour-block nulls in most cells, but the 4h range
  `level+divergence` mean was slightly below its null (−0.1222R against
  −0.1209R), and the wick group was below its null in both 4h regimes
  (−0.1836R against −0.1333R in trend and −0.2275R against −0.1075R in
  range). Both groups still had negative means and lower bounds below zero.
- **Data volume was not the limitation for the level comparison.** The
  `level_touch` group had 135,114 and 89,709 candidates in 1h trend and range,
  and 31,226 and 20,941 in 4h. `level+divergence` had 3,585, 2,287, 886 and
  603 candidates, with 3,561, 2,272, 880 and 597 closed trades;
  `level+divergence+wick` had 1,710, 1,106, 415 and 292 candidates, with
  1,700, 1,102, 414 and 289 closed. `divergence` alone had 5,683, 3,583,
  1,473 and 959 candidates. No reported cell fell below 30 closed trades;
  the unknown-regime cells had zero candidates and are marked "not enough
  data".

These are descriptive DEV estimates. They do not select a setup and make no
verdict.

## Reproduce

The [preregistration](PREREG.md#dev-only-rsi-divergence-on-confirmed-swings-hk-9353)
was committed at `9edd29b` before this run. With the offline archive at
`ARCHIVE_ROOT`, run:

```sh
POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python -m barlab.confluence.divergence \
  --archive-root "$ARCHIVE_ROOT" --out runs/confluence-divergence
```

The runner writes `runs/confluence-divergence/divergence-dev-summary.md`. The
DEV archive record digest was
`54df4321fafe9ae35b2a00cd31fbb583f9fce478398e5ae5d485ade9a392a348`.
Groups overlap: one divergence candidate can appear in several groups. The
`level_touch` group is the existing `level_touch` evidence events, including
events that had other coincident evidence in the earlier combination report.
Regime is `trend_structure_1d` at the confirming close. The 95% interval uses
10,000 UTC-week resamples and needs at least 30 closed trades and two occupied
weeks. The null uses the 20 five-hour-block seeds 925800–925819 with the same
threshold per seed.

## Full results

Groups overlap: one divergence candidate can appear in several groups. Level touch is the existing level_touch evidence. Direction fades the prior move; the existing shared exit and 25 bps round-trip cost apply. W/L/BE use the sign of net R after cost. Entered trades may lack a closed outcome. Regime is trend_structure_1d at the confirming close.

Means use at least 30 closed trades. The 95% interval uses 10,000 UTC-week resamples. The five-hour-block null uses 20 seeds with the same threshold per seed.

| Group | TF | Regime | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |
|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|
| level_touch | 1h | trend | 135114 | 135074 | 134876 | 63938/70938/0 | -0.2297 | -0.2391 to -0.2201 | 20 | -0.2874 | -0.3087 to -0.2716 |
| level_touch | 1h | range | 89709 | 89686 | 89548 | 42531/47017/0 | -0.2331 | -0.2457 to -0.2206 | 20 | -0.2888 | -0.3105 to -0.2719 |
| level_touch | 1h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| level_touch | 4h | trend | 31226 | 31192 | 31067 | 14953/16114/0 | -0.1349 | -0.1500 to -0.1196 | 20 | -0.1637 | -0.1794 to -0.1519 |
| level_touch | 4h | range | 20941 | 20927 | 20842 | 10224/10618/0 | -0.1201 | -0.1387 to -0.1020 | 20 | -0.1650 | -0.1862 to -0.1553 |
| level_touch | 4h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| level+divergence | 1h | trend | 3585 | 3576 | 3561 | 1726/1835/0 | -0.2056 | -0.2483 to -0.1608 | 20 | -0.2483 | -0.2654 to -0.2225 |
| level+divergence | 1h | range | 2287 | 2278 | 2272 | 1130/1142/0 | -0.1763 | -0.2277 to -0.1229 | 20 | -0.2546 | -0.2875 to -0.2255 |
| level+divergence | 1h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| level+divergence | 4h | trend | 886 | 886 | 880 | 447/433/0 | -0.0942 | -0.1746 to -0.0114 | 20 | -0.1485 | -0.1767 to -0.1196 |
| level+divergence | 4h | range | 603 | 602 | 597 | 292/305/0 | -0.1222 | -0.2207 to -0.0243 | 20 | -0.1209 | -0.1843 to -0.0756 |
| level+divergence | 4h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| level+divergence+wick | 1h | trend | 1710 | 1703 | 1700 | 794/906/0 | -0.2424 | -0.2969 to -0.1871 | 20 | -0.2450 | -0.2706 to -0.2186 |
| level+divergence+wick | 1h | range | 1106 | 1103 | 1102 | 533/569/0 | -0.2066 | -0.2818 to -0.1285 | 20 | -0.2478 | -0.2873 to -0.2070 |
| level+divergence+wick | 1h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| level+divergence+wick | 4h | trend | 415 | 415 | 414 | 193/221/0 | -0.1836 | -0.2887 to -0.0723 | 20 | -0.1333 | -0.1789 to -0.1051 |
| level+divergence+wick | 4h | range | 292 | 292 | 289 | 128/161/0 | -0.2275 | -0.3540 to -0.1024 | 20 | -0.1075 | -0.2030 to -0.0274 |
| level+divergence+wick | 4h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| divergence | 1h | trend | 5683 | 5667 | 5645 | 2708/2937/0 | -0.2138 | -0.2480 to -0.1783 | 20 | -0.2478 | -0.2622 to -0.2310 |
| divergence | 1h | range | 3583 | 3573 | 3565 | 1765/1800/0 | -0.1822 | -0.2279 to -0.1370 | 20 | -0.2499 | -0.2744 to -0.2311 |
| divergence | 1h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| divergence | 4h | trend | 1473 | 1473 | 1459 | 724/735/0 | -0.1069 | -0.1746 to -0.0389 | 20 | -0.1464 | -0.1797 to -0.1192 |
| divergence | 4h | range | 959 | 957 | 950 | 477/473/0 | -0.0981 | -0.1837 to -0.0119 | 20 | -0.1379 | -0.1750 to -0.0773 |
| divergence | 4h | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
