# Rule entries and exits in DEV

This rerun covers the same 14 Binance USDT spot symbols and DEV dates
(2020-12-01 through 2024-03-31) as [#33](combos-dev-report.md). Each
candidate still belongs to the exact set of overlapping evidence known at
its confirming close. Only candidates anchored by an order block (OB),
fair value gap (FVG), or sweep can trade under the rule model. Other
anchors still count as candidates and can add evidence to a combination.
The #33 rows use the original shared entry and exit model and include
trades on those other anchors.

## What changed under the rule model

- **OB+sweep still had a higher mean net R than OB alone in both
  timeframes and both known regimes.** In 1h trend, the rule means
  were −0.6959R and −1.1618R, compared with −0.2011R and −0.4150R in
  #33. In 4h trend, the means were −0.2828R and −0.5812R, compared
  with −0.0304R and −0.1892R. Both sets had negative means in all
  four rule-model comparisons.
- **OB+channel had mixed results relative to OB alone.** In #33 its
  mean was lower in all four cells with known regime. Under the rule
  model its mean was higher in 1h trend and both 4h regimes, and
  lower in 1h range. The 4h range means were close (−0.5514R and
  −0.5583R).
- **Exact FVG+sweep still had zero candidates, so there was not
  enough data.** FVG alone in 4h trend fell from +0.0156R in #33
  to −3.3947R under the rule model. The FVG stop sits at the far
  edge. A narrow gap leaves a small risk denominator, so the
  25 bps fee can cost more than 1R.
- **None of the 74 cells with a reported mean had a 95% interval
  with a lower bound above zero.** The 778,724 candidates matched
  #33 cell by cell. The rule model entered 141,061 and closed 140,901
  trades, compared with 777,148 and 774,454 in #33. Of the rule
  candidates, 439,786 had no entry rule and 182,937 missed the 1.5R
  cutoff. A further 178 OB/FVG candidates had a missing formation bar and
  stayed in the candidate count without a trade. Among 153,280 posted
  ladders, 90.4% filled the near level,
  78.2% the midpoint, and 70.1% the far level.

Some FVG synthetic means are dominated by numerical artifacts. For
example, the rule-model 4h trend FVG null mean was about −3.54 billion R.
One synthetic 4h ADAUSDT gap was about `1.39e-17` in price (seed 925812,
decision at 2023-01-03 04:00 UTC). At that scale, dividing the 25 bps fee
by planned risk dominates the result even when the simulator computes
the positive risk from price differences at full precision. The table
retains the preregistered
estimates. The affected FVG null means provide a poor comparison for the
real-data estimates.

## Reading the table

- **Skipped by R** counts plans below 1.5 gross R to the first target.
  Candidates without a rule, a known first target, or a valid plan are
  outside that count.
- **Near, mid and far fill** are the shares of posted split orders
  that filled at those three levels. The denominator is the number of
  OB/FVG plans that passed the R gate in that cell. A sweep enters at the
  reclaim close. A dash marks a fill rate with no denominator or a metric
  absent from the original model.
- **Net R** uses the planned full-order risk as its unit, charges the
  25 bps round-trip cost on filled units and counts only closed trades
  in the mean and interval. Wins, losses and breakevens are based on
  the sign of net R. Each mean and each qualifying null seed needs
  30 closed trades. The 95% interval uses 10,000 UTC decision-week
  resamples and needs at least two occupied weeks. The null columns use
  the same 20 five-hour-block seeds and report the mean and percentiles
  across qualifying seed means.
- Markets with an unknown daily trend/range regime remain visible. The
  comparisons describe historical cells whose trade mix and entry
  filters differ. The intervals describe each cell mean.

## Reproduce

The [preregistration](PREREG.md#dev-only-rule-entries-and-exits-hk-9340)
was pushed at `1fdb022` before this run. With the offline archive at
`ARCHIVE_ROOT`, run:

```sh
POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python -m barlab.confluence.rule_exits \
  --archive-root "$ARCHIVE_ROOT" --out runs/confluence-rule-exits
```

The runner writes `rule-exits-dev-summary.md`. The run computed the
DEV symbol and seed frames with the rule runner's analysis function,
then used the CLI to assemble and check the table. The archive record
SHA-256 was
`54df4321fafe9ae35b2a00cd31fbb583f9fce478398e5ae5d485ade9a392a348`.

## Full results

| TF | Exact evidence set | Regime | Model | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 | Skipped by R | Near fill | Mid fill | Far fill |
|---|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|---:|---:|---:|---:|
| 1h | channel_touch | trend | #33 | 21263 | 20865 | 20850 | 6988/13862/0 | -0.7257 | -0.7664 to -0.6844 | 20 | -0.6897 | -0.7044 to -0.6686 | — | — | — | — |
| 1h | channel_touch | trend | Rule | 21263 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch | range | #33 | 13714 | 13495 | 13484 | 4523/8961/0 | -0.7387 | -0.7839 to -0.6918 | 20 | -0.7032 | -0.7211 to -0.6833 | — | — | — | — |
| 1h | channel_touch | range | Rule | 13714 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch | unknown | #33 | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch | unknown | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout | trend | #33 | 20239 | 20206 | 20180 | 9378/10802/0 | -0.2890 | -0.3128 to -0.2655 | 20 | -0.3242 | -0.3306 to -0.3156 | — | — | — | — |
| 1h | fakeout | trend | Rule | 20239 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout | range | #33 | 13247 | 13228 | 13211 | 6136/7075/0 | -0.2874 | -0.3133 to -0.2616 | 20 | -0.3232 | -0.3392 to -0.3086 | — | — | — | — |
| 1h | fakeout | range | Rule | 13247 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg | trend | #33 | 27687 | 27676 | 27477 | 13555/13922/0 | -0.1020 | -0.1251 to -0.0791 | 20 | -0.1099 | -0.1180 to -0.1013 | — | — | — | — |
| 1h | fvg | trend | Rule | 27687 | 25354 | 25337 | 5469/19868/0 | -9.3770 | -13.0119 to -6.7841 | 20 | -345265228747.7346 | -371618411542.9625 to -325838684788.5392 | 0 | 25354/27654 (91.7%) | 21908/27654 (79.2%) | 19663/27654 (71.1%) |
| 1h | fvg | range | #33 | 18150 | 18145 | 18026 | 9013/9013/0 | -0.0987 | -0.1230 to -0.0739 | 20 | -0.1120 | -0.1268 to -0.0944 | — | — | — | — |
| 1h | fvg | range | Rule | 18150 | 16590 | 16580 | 3585/12995/0 | -6.7671 | -7.4684 to -6.1337 | 20 | -345386842710.0593 | -395667824194.0065 to -298313808185.7659 | 0 | 16590/18134 (91.5%) | 14341/18134 (79.1%) | 12874/18134 (71.0%) |
| 1h | fvg | unknown | #33 | 3 | 3 | 3 | 2/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg | unknown | Rule | 3 | 3 | 3 | 1/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 3/3 (100.0%) | 3/3 (100.0%) | 2/3 (66.7%) |
| 1h | level_touch | trend | #33 | 98067 | 98042 | 97906 | 46094/51812/0 | -0.2414 | -0.2519 to -0.2306 | 20 | -0.2973 | -0.3222 to -0.2806 | — | — | — | — |
| 1h | level_touch | trend | Rule | 98067 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch | range | #33 | 65305 | 65287 | 65193 | 30807/34386/0 | -0.2413 | -0.2546 to -0.2283 | 20 | -0.2979 | -0.3196 to -0.2813 | — | — | — | — |
| 1h | level_touch | range | Rule | 65305 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | neckline_retest | trend | #33 | 29 | 29 | 28 | 17/11/0 | not enough data | not enough data | 3 | -0.4434 | -0.5226 to -0.3867 | — | — | — | — |
| 1h | neckline_retest | trend | Rule | 29 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | neckline_retest | range | #33 | 12 | 12 | 12 | 7/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest | range | Rule | 12 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | order_block | trend | #33 | 20990 | 20889 | 20865 | 8927/11938/0 | -0.4150 | -0.4492 to -0.3798 | 20 | -0.4290 | -0.4375 to -0.4146 | — | — | — | — |
| 1h | order_block | trend | Rule | 20990 | 12837 | 12833 | 3774/9059/0 | -1.1618 | -1.2555 to -1.0671 | 20 | -1.1388 | -1.1678 to -1.1032 | 7218 | 12837/13770 (93.2%) | 11470/13770 (83.3%) | 10490/13770 (76.2%) |
| 1h | order_block | range | #33 | 13515 | 13471 | 13448 | 5724/7724/0 | -0.4190 | -0.4542 to -0.3828 | 20 | -0.4407 | -0.4626 to -0.4177 | — | — | — | — |
| 1h | order_block | range | Rule | 13515 | 8119 | 8113 | 2415/5698/0 | -1.1403 | -1.2340 to -1.0441 | 20 | -1.1708 | -1.2128 to -1.1354 | 4765 | 8119/8749 (92.8%) | 7199/8749 (82.3%) | 6579/8749 (75.2%) |
| 1h | order_block | unknown | #33 | 4 | 4 | 4 | 2/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | order_block | unknown | Rule | 4 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 1 | 1/3 (33.3%) | 1/3 (33.3%) | 1/3 (33.3%) |
| 1h | sweep | trend | #33 | 53480 | 53302 | 53062 | 24410/28652/0 | -0.2432 | -0.2630 to -0.2250 | 20 | -0.2297 | -0.2437 to -0.2189 | — | — | — | — |
| 1h | sweep | trend | Rule | 53480 | 945 | 944 | 265/679/0 | -0.5098 | -0.7174 to -0.3166 | 20 | -0.8492 | -0.9489 to -0.7414 | 52528 | — | — | — |
| 1h | sweep | range | #33 | 34821 | 34700 | 34593 | 16150/18443/0 | -0.2329 | -0.2594 to -0.2075 | 20 | -0.2282 | -0.2399 to -0.2156 | — | — | — | — |
| 1h | sweep | range | Rule | 34821 | 505 | 502 | 130/372/0 | -0.7760 | -1.0296 to -0.5537 | 20 | -0.9514 | -1.2102 to -0.6838 | 34313 | — | — | — |
| 1h | sweep | unknown | #33 | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | sweep | unknown | Rule | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | order_block+sweep | trend | #33 | 7639 | 7635 | 7614 | 3721/3893/0 | -0.2011 | -0.2390 to -0.1619 | 20 | -0.2440 | -0.2575 to -0.2264 | — | — | — | — |
| 1h | order_block+sweep | trend | Rule | 7639 | 2149 | 2149 | 740/1409/0 | -0.6959 | -0.7828 to -0.6115 | 20 | -0.8490 | -0.8950 to -0.8043 | 5236 | 2113/2366 (89.3%) | 1843/2366 (77.9%) | 1655/2366 (69.9%) |
| 1h | order_block+sweep | range | #33 | 5078 | 5076 | 5060 | 2431/2629/0 | -0.2189 | -0.2594 to -0.1782 | 20 | -0.2461 | -0.2692 to -0.2208 | — | — | — | — |
| 1h | order_block+sweep | range | Rule | 5078 | 1409 | 1409 | 479/930/0 | -0.6827 | -0.7751 to -0.5885 | 20 | -0.8467 | -0.9125 to -0.7870 | 3499 | 1401/1571 (89.2%) | 1213/1571 (77.2%) | 1110/1571 (70.7%) |
| 1h | order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+order_block | trend | #33 | 3407 | 3391 | 3389 | 1389/2000/0 | -0.4551 | -0.5186 to -0.3924 | 20 | -0.4435 | -0.4793 to -0.4198 | — | — | — | — |
| 1h | channel_touch+order_block | trend | Rule | 3407 | 1060 | 1060 | 334/726/0 | -1.0954 | -1.2311 to -0.9575 | 20 | -1.0580 | -1.1443 to -0.9316 | 439 | 1060/1128 (94.0%) | 912/1128 (80.9%) | 808/1128 (71.6%) |
| 1h | channel_touch+order_block | range | #33 | 2330 | 2318 | 2314 | 933/1381/0 | -0.4764 | -0.5428 to -0.4081 | 20 | -0.4548 | -0.4887 to -0.4009 | — | — | — | — |
| 1h | channel_touch+order_block | range | Rule | 2330 | 755 | 755 | 223/532/0 | -1.1938 | -1.3558 to -1.0305 | 20 | -1.1250 | -1.2633 to -0.9812 | 256 | 755/809 (93.3%) | 665/809 (82.2%) | 585/809 (72.3%) |
| 1h | channel_touch+order_block | unknown | #33 | 2 | 2 | 2 | 2/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+order_block | unknown | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 1 | — | — | — |
| 1h | channel_touch+order_block+sweep | trend | #33 | 1193 | 1193 | 1189 | 544/645/0 | -0.2906 | -0.3837 to -0.1969 | 20 | -0.2634 | -0.3134 to -0.1996 | — | — | — | — |
| 1h | channel_touch+order_block+sweep | trend | Rule | 1193 | 210 | 210 | 70/140/0 | -0.8251 | -1.0600 to -0.5819 | 20 | -0.7901 | -0.9507 to -0.6810 | 617 | 208/236 (88.1%) | 174/236 (73.7%) | 156/236 (66.1%) |
| 1h | channel_touch+order_block+sweep | range | #33 | 735 | 735 | 728 | 347/381/0 | -0.2099 | -0.3337 to -0.0893 | 20 | -0.2576 | -0.3316 to -0.2002 | — | — | — | — |
| 1h | channel_touch+order_block+sweep | range | Rule | 735 | 115 | 115 | 34/81/0 | -0.7042 | -0.9992 to -0.3812 | 20 | -0.7666 | -0.9872 to -0.5502 | 384 | 113/130 (86.9%) | 101/130 (77.7%) | 89/130 (68.5%) |
| 1h | channel_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+sweep | trend | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+sweep | trend | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+sweep | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+sweep | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout | trend | #33 | 1466 | 1460 | 1460 | 572/888/0 | -0.5322 | -0.6036 to -0.4595 | 20 | -0.5640 | -0.6272 to -0.5066 | — | — | — | — |
| 1h | channel_touch+fakeout | trend | Rule | 1466 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout | range | #33 | 895 | 887 | 885 | 347/538/0 | -0.5291 | -0.6103 to -0.4469 | 20 | -0.5572 | -0.6249 to -0.5058 | — | — | — | — |
| 1h | channel_touch+fakeout | range | Rule | 895 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+level_touch | trend | #33 | 143 | 143 | 143 | 57/86/0 | -0.4411 | -0.6825 to -0.1721 | 20 | -0.4813 | -0.6487 to -0.1517 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch | trend | Rule | 143 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+level_touch | range | #33 | 94 | 94 | 94 | 39/55/0 | -0.4488 | -0.7183 to -0.1920 | 20 | -0.5115 | -0.7590 to -0.1932 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch | range | Rule | 94 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block | trend | #33 | 223 | 223 | 222 | 111/111/0 | -0.2155 | -0.3889 to -0.0336 | 20 | -0.3660 | -0.5469 to -0.2402 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block | trend | Rule | 223 | 90 | 90 | 42/48/0 | -0.5338 | -0.7917 to -0.2909 | 20 | -0.8097 | -1.1199 to -0.5499 | 35 | 90/91 (98.9%) | 69/91 (75.8%) | 48/91 (52.7%) |
| 1h | channel_touch+fakeout+level_touch+order_block | range | #33 | 116 | 116 | 115 | 58/57/0 | -0.2527 | -0.5242 to 0.0289 | 20 | -0.3477 | -0.5267 to -0.2148 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block | range | Rule | 116 | 55 | 55 | 23/32/0 | -0.6659 | -0.9918 to -0.3316 | 20 | -0.7703 | -1.2311 to -0.4458 | 26 | 55/56 (98.2%) | 39/56 (69.6%) | 31/56 (55.4%) |
| 1h | channel_touch+fakeout+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | trend | #33 | 238 | 238 | 238 | 113/125/0 | -0.1794 | -0.3461 to -0.0076 | 20 | -0.1833 | -0.2925 to -0.1026 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | trend | Rule | 238 | 104 | 103 | 45/58/0 | -0.6017 | -0.8210 to -0.3827 | 20 | -0.4782 | -0.6136 to -0.3127 | 55 | 104/112 (92.9%) | 77/112 (68.8%) | 61/112 (54.5%) |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | range | #33 | 166 | 166 | 165 | 79/86/0 | -0.1700 | -0.3584 to 0.0134 | 20 | -0.1416 | -0.2768 to 0.0321 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | range | Rule | 166 | 78 | 77 | 29/48/0 | -0.5263 | -0.8455 to -0.1960 | 20 | -0.4843 | -0.6077 to -0.3654 | 31 | 78/90 (86.7%) | 61/90 (67.8%) | 49/90 (54.4%) |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+level_touch+sweep | trend | #33 | 94 | 94 | 94 | 49/45/0 | -0.0748 | -0.3745 to 0.2375 | 20 | -0.2180 | -0.3820 to 0.0473 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+sweep | trend | Rule | 94 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 24 | — | — | — |
| 1h | channel_touch+fakeout+level_touch+sweep | range | #33 | 44 | 44 | 44 | 28/16/0 | 0.1694 | -0.2633 to 0.5453 | 20 | -0.2136 | -0.4041 to 0.0047 | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+sweep | range | Rule | 44 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 7 | — | — | — |
| 1h | channel_touch+fakeout+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+order_block | trend | #33 | 971 | 970 | 968 | 418/550/0 | -0.3897 | -0.4883 to -0.2866 | 20 | -0.4756 | -0.5966 to -0.3620 | — | — | — | — |
| 1h | channel_touch+fakeout+order_block | trend | Rule | 971 | 247 | 247 | 101/146/0 | -0.8295 | -1.0004 to -0.6507 | 20 | -1.0188 | -1.2213 to -0.8271 | 104 | 247/251 (98.4%) | 191/251 (76.1%) | 154/251 (61.4%) |
| 1h | channel_touch+fakeout+order_block | range | #33 | 650 | 650 | 650 | 297/353/0 | -0.3278 | -0.4457 to -0.2080 | 20 | -0.4572 | -0.5353 to -0.3762 | — | — | — | — |
| 1h | channel_touch+fakeout+order_block | range | Rule | 650 | 157 | 157 | 59/98/0 | -1.0469 | -1.3075 to -0.7961 | 20 | -1.0526 | -1.2668 to -0.8215 | 75 | 157/166 (94.6%) | 126/166 (75.9%) | 107/166 (64.5%) |
| 1h | channel_touch+fakeout+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+order_block+sweep | trend | #33 | 1844 | 1844 | 1841 | 909/932/0 | -0.1434 | -0.2366 to -0.0478 | 20 | -0.1900 | -0.2520 to -0.1359 | — | — | — | — |
| 1h | channel_touch+fakeout+order_block+sweep | trend | Rule | 1844 | 337 | 337 | 144/193/0 | -0.5026 | -0.6457 to -0.3522 | 20 | -0.5368 | -0.6334 to -0.4668 | 604 | 335/379 (88.4%) | 254/379 (67.0%) | 210/379 (55.4%) |
| 1h | channel_touch+fakeout+order_block+sweep | range | #33 | 1311 | 1310 | 1306 | 699/607/0 | -0.0762 | -0.1810 to 0.0287 | 20 | -0.1842 | -0.2650 to -0.1394 | — | — | — | — |
| 1h | channel_touch+fakeout+order_block+sweep | range | Rule | 1311 | 247 | 247 | 118/129/0 | -0.4261 | -0.5918 to -0.2533 | 20 | -0.5104 | -0.6242 to -0.4122 | 420 | 246/279 (88.2%) | 182/279 (65.2%) | 145/279 (52.0%) |
| 1h | channel_touch+fakeout+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fakeout+sweep | trend | #33 | 1561 | 1560 | 1560 | 776/784/0 | -0.1838 | -0.2609 to -0.1059 | 20 | -0.2524 | -0.3052 to -0.2091 | — | — | — | — |
| 1h | channel_touch+fakeout+sweep | trend | Rule | 1561 | 5 | 5 | 0/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | 504 | — | — | — |
| 1h | channel_touch+fakeout+sweep | range | #33 | 1159 | 1159 | 1157 | 547/610/0 | -0.2548 | -0.3558 to -0.1634 | 20 | -0.2567 | -0.3249 to -0.2029 | — | — | — | — |
| 1h | channel_touch+fakeout+sweep | range | Rule | 1159 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 377 | — | — | — |
| 1h | channel_touch+fakeout+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fakeout+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg | trend | #33 | 747 | 744 | 742 | 312/430/0 | -0.4059 | -0.5015 to -0.3097 | 20 | -0.3498 | -0.4124 to -0.2966 | — | — | — | — |
| 1h | channel_touch+fvg | trend | Rule | 747 | 348 | 348 | 56/292/0 | -8.3913 | -10.6828 to -6.4872 | 20 | -508597221958.0314 | -922293946311.1162 to -137619489229.9995 | 0 | 348/383 (90.9%) | 313/383 (81.7%) | 289/383 (75.5%) |
| 1h | channel_touch+fvg | range | #33 | 523 | 521 | 520 | 225/295/0 | -0.3728 | -0.4946 to -0.2586 | 20 | -0.3895 | -0.4603 to -0.2629 | — | — | — | — |
| 1h | channel_touch+fvg | range | Rule | 523 | 251 | 251 | 34/217/0 | -9.1267 | -11.6827 to -6.9706 | 20 | -479633473380.5184 | -798567380023.8861 to -143048719475.9579 | 0 | 251/272 (92.3%) | 229/272 (84.2%) | 216/272 (79.4%) |
| 1h | channel_touch+fvg | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fvg | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg+level_touch | trend | #33 | 729 | 728 | 721 | 337/384/0 | -0.2099 | -0.3299 to -0.0952 | 20 | -0.2505 | -0.3162 to -0.1777 | — | — | — | — |
| 1h | channel_touch+fvg+level_touch | trend | Rule | 729 | 169 | 169 | 25/144/0 | -7.8791 | -10.8355 to -5.6636 | 20 | -612857597160.2140 | -1487782513840.6128 to -261481428092.7343 | 0 | 169/194 (87.1%) | 153/194 (78.9%) | 144/194 (74.2%) |
| 1h | channel_touch+fvg+level_touch | range | #33 | 477 | 476 | 476 | 225/251/0 | -0.2286 | -0.3522 to -0.1069 | 20 | -0.2710 | -0.3813 to -0.1906 | — | — | — | — |
| 1h | channel_touch+fvg+level_touch | range | Rule | 477 | 108 | 108 | 18/90/0 | -7.0393 | -10.4643 to -4.3601 | 20 | -488459289508.1558 | -1109287568004.4043 to 5650382350.9226 | 0 | 108/130 (83.1%) | 98/130 (75.4%) | 90/130 (69.2%) |
| 1h | channel_touch+fvg+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fvg+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg+level_touch+sweep | trend | #33 | 16 | 16 | 15 | 9/6/0 | not enough data | not enough data | 1 | -0.2427 | -0.2427 to -0.2427 | — | — | — | — |
| 1h | channel_touch+fvg+level_touch+sweep | trend | Rule | 16 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg+level_touch+sweep | range | #33 | 5 | 5 | 5 | 3/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fvg+level_touch+sweep | range | Rule | 5 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fvg+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg+sweep | trend | #33 | 19 | 19 | 19 | 9/10/0 | not enough data | not enough data | 14 | -0.2760 | -0.5395 to 0.0202 | — | — | — | — |
| 1h | channel_touch+fvg+sweep | trend | Rule | 19 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg+sweep | range | #33 | 21 | 21 | 21 | 7/14/0 | not enough data | not enough data | 2 | -0.2576 | -0.2683 to -0.2469 | — | — | — | — |
| 1h | channel_touch+fvg+sweep | range | Rule | 21 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+fvg+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+fvg+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch | trend | #33 | 17631 | 17609 | 17596 | 7711/9885/0 | -0.3540 | -0.3786 to -0.3299 | 20 | -0.3875 | -0.4159 to -0.3661 | — | — | — | — |
| 1h | channel_touch+level_touch | trend | Rule | 17631 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch | range | #33 | 11911 | 11894 | 11886 | 5299/6587/0 | -0.3413 | -0.3699 to -0.3129 | 20 | -0.3838 | -0.3975 to -0.3608 | — | — | — | — |
| 1h | channel_touch+level_touch | range | Rule | 11911 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest | trend | #33 | 4 | 4 | 4 | 0/4/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest | trend | Rule | 4 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest+order_block | trend | #33 | 4 | 4 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest+order_block | trend | Rule | 4 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 1/1 (100.0%) | 0/1 (0.0%) | 0/1 (0.0%) |
| 1h | channel_touch+level_touch+neckline_retest+order_block | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest+order_block | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+neckline_retest+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+order_block | trend | #33 | 3554 | 3547 | 3544 | 1643/1901/0 | -0.2726 | -0.3295 to -0.2170 | 20 | -0.3072 | -0.3471 to -0.2739 | — | — | — | — |
| 1h | channel_touch+level_touch+order_block | trend | Rule | 3554 | 715 | 715 | 251/464/0 | -0.8384 | -0.9762 to -0.6984 | 20 | -1.0223 | -1.1247 to -0.8856 | 167 | 715/773 (92.5%) | 599/773 (77.5%) | 523/773 (67.7%) |
| 1h | channel_touch+level_touch+order_block | range | #33 | 2368 | 2367 | 2365 | 1152/1213/0 | -0.2374 | -0.3006 to -0.1728 | 20 | -0.3098 | -0.3683 to -0.2643 | — | — | — | — |
| 1h | channel_touch+level_touch+order_block | range | Rule | 2368 | 478 | 478 | 195/283/0 | -0.6331 | -0.8244 to -0.4383 | 20 | -1.0680 | -1.2259 to -0.9285 | 113 | 478/518 (92.3%) | 394/518 (76.1%) | 331/518 (63.9%) |
| 1h | channel_touch+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+order_block+sweep | trend | #33 | 112 | 112 | 111 | 56/55/0 | -0.1726 | -0.4190 to 0.0887 | 20 | -0.1561 | -0.2915 to 0.0257 | — | — | — | — |
| 1h | channel_touch+level_touch+order_block+sweep | trend | Rule | 112 | 27 | 27 | 10/17/0 | not enough data | not enough data | 0 | not enough data | not enough data | 38 | 27/29 (93.1%) | 20/29 (69.0%) | 19/29 (65.5%) |
| 1h | channel_touch+level_touch+order_block+sweep | range | #33 | 30 | 30 | 30 | 19/11/0 | 0.0165 | -0.3764 to 0.3904 | 20 | -0.2325 | -0.4397 to -0.1028 | — | — | — | — |
| 1h | channel_touch+level_touch+order_block+sweep | range | Rule | 30 | 8 | 8 | 5/3/0 | not enough data | not enough data | 0 | not enough data | not enough data | 9 | 8/10 (80.0%) | 5/10 (50.0%) | 3/10 (30.0%) |
| 1h | channel_touch+level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+level_touch+sweep | trend | #33 | 532 | 532 | 532 | 221/311/0 | -0.3635 | -0.4636 to -0.2597 | 20 | -0.2965 | -0.3500 to -0.2064 | — | — | — | — |
| 1h | channel_touch+level_touch+sweep | trend | Rule | 532 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 118 | — | — | — |
| 1h | channel_touch+level_touch+sweep | range | #33 | 359 | 359 | 359 | 169/190/0 | -0.2450 | -0.3975 to -0.0922 | 20 | -0.2575 | -0.3400 to -0.1438 | — | — | — | — |
| 1h | channel_touch+level_touch+sweep | range | Rule | 359 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 80 | — | — | — |
| 1h | channel_touch+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+neckline_retest | trend | #33 | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+neckline_retest | trend | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+neckline_retest | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+neckline_retest | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | channel_touch+sweep | trend | #33 | 6617 | 6607 | 6603 | 2983/3620/0 | -0.3010 | -0.3408 to -0.2617 | 20 | -0.3243 | -0.3372 to -0.3052 | — | — | — | — |
| 1h | channel_touch+sweep | trend | Rule | 6617 | 41 | 41 | 14/27/0 | -0.3124 | -0.7338 to 0.2074 | 20 | -0.5661 | -0.8696 to -0.2411 | 3375 | — | — | — |
| 1h | channel_touch+sweep | range | #33 | 4308 | 4299 | 4291 | 1930/2361/0 | -0.3193 | -0.3716 to -0.2704 | 20 | -0.3268 | -0.3467 to -0.3083 | — | — | — | — |
| 1h | channel_touch+sweep | range | Rule | 4308 | 13 | 13 | 3/10/0 | not enough data | not enough data | 17 | -0.4728 | -0.9415 to -0.0710 | 2219 | — | — | — |
| 1h | channel_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | channel_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+level_touch | trend | #33 | 883 | 882 | 882 | 406/476/0 | -0.3106 | -0.4071 to -0.2115 | 20 | -0.3684 | -0.4497 to -0.3121 | — | — | — | — |
| 1h | fakeout+level_touch | trend | Rule | 883 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+level_touch | range | #33 | 615 | 614 | 612 | 275/337/0 | -0.3168 | -0.4413 to -0.1919 | 20 | -0.3760 | -0.4358 to -0.2989 | — | — | — | — |
| 1h | fakeout+level_touch | range | Rule | 615 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+level_touch+order_block | trend | #33 | 1344 | 1344 | 1343 | 625/718/0 | -0.3117 | -0.3901 to -0.2332 | 20 | -0.3283 | -0.3659 to -0.2854 | — | — | — | — |
| 1h | fakeout+level_touch+order_block | trend | Rule | 1344 | 597 | 597 | 251/346/0 | -0.7400 | -0.8691 to -0.6095 | 20 | -0.8795 | -0.9661 to -0.8057 | 298 | 597/632 (94.5%) | 464/632 (73.4%) | 373/632 (59.0%) |
| 1h | fakeout+level_touch+order_block | range | #33 | 858 | 858 | 858 | 388/470/0 | -0.3369 | -0.4270 to -0.2408 | 20 | -0.3435 | -0.4072 to -0.2719 | — | — | — | — |
| 1h | fakeout+level_touch+order_block | range | Rule | 858 | 404 | 404 | 162/242/0 | -0.7856 | -0.9385 to -0.6280 | 20 | -0.9157 | -1.0065 to -0.8009 | 194 | 404/422 (95.7%) | 318/422 (75.4%) | 270/422 (64.0%) |
| 1h | fakeout+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+level_touch+order_block+sweep | trend | #33 | 1464 | 1464 | 1455 | 700/755/0 | -0.1829 | -0.2651 to -0.1005 | 20 | -0.1633 | -0.2314 to -0.1245 | — | — | — | — |
| 1h | fakeout+level_touch+order_block+sweep | trend | Rule | 1464 | 685 | 685 | 302/383/0 | -0.3895 | -0.5154 to -0.2577 | 20 | -0.5503 | -0.6042 to -0.5077 | 356 | 685/766 (89.4%) | 532/766 (69.5%) | 433/766 (56.5%) |
| 1h | fakeout+level_touch+order_block+sweep | range | #33 | 952 | 951 | 944 | 465/479/0 | -0.1761 | -0.2609 to -0.0934 | 20 | -0.1758 | -0.2282 to -0.1322 | — | — | — | — |
| 1h | fakeout+level_touch+order_block+sweep | range | Rule | 952 | 458 | 457 | 170/287/0 | -0.6029 | -0.7345 to -0.4656 | 20 | -0.5423 | -0.6512 to -0.4715 | 229 | 458/508 (90.2%) | 362/508 (71.3%) | 314/508 (61.8%) |
| 1h | fakeout+level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout+level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+level_touch+sweep | trend | #33 | 585 | 585 | 585 | 265/320/0 | -0.2291 | -0.3710 to -0.0778 | 20 | -0.1988 | -0.2883 to -0.1276 | — | — | — | — |
| 1h | fakeout+level_touch+sweep | trend | Rule | 585 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 220 | — | — | — |
| 1h | fakeout+level_touch+sweep | range | #33 | 331 | 331 | 331 | 149/182/0 | -0.2743 | -0.4722 to -0.0766 | 20 | -0.1678 | -0.2619 to -0.0709 | — | — | — | — |
| 1h | fakeout+level_touch+sweep | range | Rule | 331 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 124 | — | — | — |
| 1h | fakeout+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+order_block | trend | #33 | 8663 | 8657 | 8644 | 3996/4648/0 | -0.2989 | -0.3349 to -0.2631 | 20 | -0.3532 | -0.3755 to -0.3289 | — | — | — | — |
| 1h | fakeout+order_block | trend | Rule | 8663 | 2184 | 2183 | 749/1434/0 | -0.9806 | -1.0692 to -0.8920 | 20 | -1.0838 | -1.1245 to -1.0338 | 1287 | 2184/2298 (95.0%) | 1833/2298 (79.8%) | 1591/2298 (69.2%) |
| 1h | fakeout+order_block | range | #33 | 5558 | 5555 | 5552 | 2649/2903/0 | -0.2773 | -0.3208 to -0.2327 | 20 | -0.3520 | -0.3790 to -0.3056 | — | — | — | — |
| 1h | fakeout+order_block | range | Rule | 5558 | 1391 | 1391 | 524/867/0 | -0.9137 | -1.0079 to -0.8194 | 20 | -1.0749 | -1.1311 to -1.0171 | 806 | 1391/1454 (95.7%) | 1110/1454 (76.3%) | 947/1454 (65.1%) |
| 1h | fakeout+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+order_block+sweep | trend | #33 | 12268 | 12268 | 12199 | 6126/6073/0 | -0.1338 | -0.1754 to -0.0936 | 20 | -0.1607 | -0.1785 to -0.1419 | — | — | — | — |
| 1h | fakeout+order_block+sweep | trend | Rule | 12268 | 2309 | 2309 | 959/1350/0 | -0.4850 | -0.5513 to -0.4209 | 20 | -0.6170 | -0.6444 to -0.5781 | 5227 | 2289/2560 (89.4%) | 1820/2560 (71.1%) | 1530/2560 (59.8%) |
| 1h | fakeout+order_block+sweep | range | #33 | 8532 | 8521 | 8485 | 4184/4301/0 | -0.1468 | -0.1884 to -0.1056 | 20 | -0.1640 | -0.1929 to -0.1406 | — | — | — | — |
| 1h | fakeout+order_block+sweep | range | Rule | 8532 | 1607 | 1605 | 629/976/0 | -0.5278 | -0.6051 to -0.4522 | 20 | -0.6122 | -0.6627 to -0.5650 | 3640 | 1598/1798 (88.9%) | 1298/1798 (72.2%) | 1108/1798 (61.6%) |
| 1h | fakeout+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fakeout+sweep | trend | #33 | 12995 | 12989 | 12953 | 6561/6392/0 | -0.1096 | -0.1494 to -0.0714 | 20 | -0.1454 | -0.1586 to -0.1299 | — | — | — | — |
| 1h | fakeout+sweep | trend | Rule | 12995 | 26 | 26 | 8/18/0 | not enough data | not enough data | 18 | -0.2567 | -0.5356 to 0.1181 | 6399 | — | — | — |
| 1h | fakeout+sweep | range | #33 | 8557 | 8549 | 8528 | 4095/4433/0 | -0.1541 | -0.1966 to -0.1109 | 20 | -0.1431 | -0.1657 to -0.1198 | — | — | — | — |
| 1h | fakeout+sweep | range | Rule | 8557 | 14 | 14 | 4/10/0 | not enough data | not enough data | 2 | 0.0887 | -0.0483 to 0.2257 | 4215 | — | — | — |
| 1h | fakeout+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fakeout+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch | trend | #33 | 25356 | 25334 | 25232 | 12418/12814/0 | -0.1270 | -0.1497 to -0.1043 | 20 | -0.1850 | -0.2034 to -0.1707 | — | — | — | — |
| 1h | fvg+level_touch | trend | Rule | 25356 | 10944 | 10935 | 2419/8516/0 | -5.9983 | -7.4005 to -4.9768 | 20 | -292296982661.4615 | -333939582004.3594 to -249082339242.8436 | 0 | 10944/12826 (85.3%) | 9426/12826 (73.5%) | 8486/12826 (66.2%) |
| 1h | fvg+level_touch | range | #33 | 16678 | 16674 | 16590 | 8064/8526/0 | -0.1475 | -0.1745 to -0.1209 | 20 | -0.1897 | -0.2133 to -0.1642 | — | — | — | — |
| 1h | fvg+level_touch | range | Rule | 16678 | 7248 | 7244 | 1631/5613/0 | -5.2128 | -5.8576 to -4.6418 | 20 | -299300480093.9630 | -362573725411.6363 to -241375820214.9687 | 0 | 7248/8423 (86.1%) | 6242/8423 (74.1%) | 5574/8423 (66.2%) |
| 1h | fvg+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+neckline_retest | trend | #33 | 13 | 13 | 13 | 7/6/0 | not enough data | not enough data | 1 | 0.0089 | 0.0089 to 0.0089 | — | — | — | — |
| 1h | fvg+level_touch+neckline_retest | trend | Rule | 13 | 4 | 4 | 0/4/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |
| 1h | fvg+level_touch+neckline_retest | range | #33 | 7 | 7 | 7 | 1/6/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+neckline_retest | range | Rule | 7 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 2/2 (100.0%) | 1/2 (50.0%) | 1/2 (50.0%) |
| 1h | fvg+level_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+neckline_retest+sweep | trend | #33 | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+neckline_retest+sweep | trend | Rule | 1 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+neckline_retest+sweep | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+neckline_retest+sweep | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+order_block | trend | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+order_block | trend | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+order_block | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+order_block | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+sweep | trend | #33 | 226 | 226 | 224 | 116/108/0 | -0.0755 | -0.2173 to 0.0661 | 20 | -0.1659 | -0.2237 to -0.1090 | — | — | — | — |
| 1h | fvg+level_touch+sweep | trend | Rule | 226 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+sweep | range | #33 | 139 | 139 | 136 | 73/63/0 | -0.0745 | -0.2499 to 0.1069 | 20 | -0.1630 | -0.2675 to -0.0609 | — | — | — | — |
| 1h | fvg+level_touch+sweep | range | Rule | 139 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+neckline_retest | trend | #33 | 19 | 19 | 19 | 8/11/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+neckline_retest | trend | Rule | 19 | 9 | 9 | 4/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 9/10 (90.0%) | 8/10 (80.0%) | 5/10 (50.0%) |
| 1h | fvg+neckline_retest | range | #33 | 16 | 16 | 16 | 6/10/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+neckline_retest | range | Rule | 16 | 7 | 7 | 2/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 7/8 (87.5%) | 6/8 (75.0%) | 5/8 (62.5%) |
| 1h | fvg+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+neckline_retest+sweep | trend | #33 | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+neckline_retest+sweep | trend | Rule | 1 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+neckline_retest+sweep | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+neckline_retest+sweep | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | fvg+neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | fvg+neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest | trend | #33 | 13 | 13 | 13 | 6/7/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest | trend | Rule | 13 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest | range | #33 | 9 | 9 | 9 | 7/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest | range | Rule | 9 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest+order_block | trend | #33 | 1 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest+order_block | trend | Rule | 1 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest+order_block | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest+order_block | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest+sweep | trend | #33 | 5 | 5 | 5 | 0/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest+sweep | trend | Rule | 5 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 2 | — | — | — |
| 1h | level_touch+neckline_retest+sweep | range | #33 | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest+sweep | range | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+order_block | trend | #33 | 21003 | 20994 | 20955 | 9877/11078/0 | -0.2440 | -0.2651 to -0.2226 | 20 | -0.2750 | -0.2910 to -0.2499 | — | — | — | — |
| 1h | level_touch+order_block | trend | Rule | 21003 | 6736 | 6733 | 2112/4621/0 | -0.9400 | -0.9987 to -0.8806 | 20 | -1.0560 | -1.0976 to -1.0198 | 2386 | 6736/7537 (89.4%) | 5851/7537 (77.6%) | 5325/7537 (70.7%) |
| 1h | level_touch+order_block | range | #33 | 13473 | 13469 | 13438 | 6275/7163/0 | -0.2621 | -0.2893 to -0.2348 | 20 | -0.2818 | -0.3124 to -0.2614 | — | — | — | — |
| 1h | level_touch+order_block | range | Rule | 13473 | 4307 | 4305 | 1292/3013/0 | -0.9942 | -1.0705 to -0.9171 | 20 | -1.0688 | -1.1101 to -1.0260 | 1556 | 4307/4772 (90.3%) | 3813/4772 (79.9%) | 3451/4772 (72.3%) |
| 1h | level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+order_block+sweep | trend | #33 | 383 | 383 | 383 | 186/197/0 | -0.2080 | -0.3263 to -0.0924 | 20 | -0.2243 | -0.3686 to -0.1030 | — | — | — | — |
| 1h | level_touch+order_block+sweep | trend | Rule | 383 | 72 | 72 | 27/45/0 | -0.7765 | -1.0770 to -0.4455 | 20 | -0.8377 | -1.1035 to -0.5903 | 218 | 72/85 (84.7%) | 61/85 (71.8%) | 51/85 (60.0%) |
| 1h | level_touch+order_block+sweep | range | #33 | 282 | 282 | 282 | 147/135/0 | -0.0963 | -0.2577 to 0.0604 | 20 | -0.1962 | -0.3275 to -0.0485 | — | — | — | — |
| 1h | level_touch+order_block+sweep | range | Rule | 282 | 71 | 71 | 27/44/0 | -0.7587 | -1.0490 to -0.4704 | 20 | -0.7863 | -1.1648 to -0.3589 | 141 | 71/76 (93.4%) | 53/76 (69.7%) | 45/76 (59.2%) |
| 1h | level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | level_touch+sweep | trend | #33 | 2855 | 2855 | 2850 | 1384/1466/0 | -0.1845 | -0.2408 to -0.1291 | 20 | -0.2171 | -0.2640 to -0.1488 | — | — | — | — |
| 1h | level_touch+sweep | trend | Rule | 2855 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 1485 | — | — | — |
| 1h | level_touch+sweep | range | #33 | 1979 | 1979 | 1976 | 1005/971/0 | -0.1366 | -0.2088 to -0.0606 | 20 | -0.2224 | -0.2721 to -0.1790 | — | — | — | — |
| 1h | level_touch+sweep | range | Rule | 1979 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 1041 | — | — | — |
| 1h | level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | neckline_retest+order_block | trend | #33 | 1 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest+order_block | trend | Rule | 1 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 1 | — | — | — |
| 1h | neckline_retest+order_block | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest+order_block | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | neckline_retest+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 1h | neckline_retest+sweep | trend | #33 | 6 | 6 | 6 | 1/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest+sweep | trend | Rule | 6 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 4 | — | — | — |
| 1h | neckline_retest+sweep | range | #33 | 6 | 6 | 6 | 2/4/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest+sweep | range | Rule | 6 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 4 | — | — | — |
| 1h | neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 1h | neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch | trend | #33 | 5732 | 5724 | 5712 | 2296/3416/0 | -0.3994 | -0.4418 to -0.3598 | 20 | -0.3629 | -0.3842 to -0.3355 | — | — | — | — |
| 4h | channel_touch | trend | Rule | 5732 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch | range | #33 | 3667 | 3661 | 3656 | 1429/2227/0 | -0.4389 | -0.4828 to -0.3963 | 20 | -0.3682 | -0.3926 to -0.3352 | — | — | — | — |
| 4h | channel_touch | range | Rule | 3667 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout | trend | #33 | 4419 | 4413 | 4390 | 2118/2272/0 | -0.1546 | -0.1867 to -0.1216 | 20 | -0.1850 | -0.2069 to -0.1605 | — | — | — | — |
| 4h | fakeout | trend | Rule | 4419 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout | range | #33 | 3017 | 3017 | 3003 | 1459/1544/0 | -0.1515 | -0.1913 to -0.1107 | 20 | -0.1900 | -0.2185 to -0.1599 | — | — | — | — |
| 4h | fakeout | range | Rule | 3017 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg | trend | #33 | 7222 | 7221 | 7010 | 3631/3379/0 | 0.0156 | -0.0246 to 0.0547 | 20 | -0.0299 | -0.0602 to -0.0093 | — | — | — | — |
| 4h | fvg | trend | Rule | 7222 | 6440 | 6411 | 1441/4970/0 | -3.3947 | -3.8023 to -3.0494 | 20 | -3539590404.7673 | -9905606777.4412 to -4.6545 | 0 | 6440/7177 (89.7%) | 5539/7177 (77.2%) | 4960/7177 (69.1%) |
| 4h | fvg | range | #33 | 4785 | 4781 | 4678 | 2394/2284/0 | -0.0146 | -0.0628 to 0.0318 | 20 | -0.0343 | -0.0547 to -0.0109 | — | — | — | — |
| 4h | fvg | range | Rule | 4785 | 4304 | 4293 | 1035/3258/0 | -3.2283 | -3.8969 to -2.7685 | 20 | -2423693599.2352 | -13715983776.8694 to -4.8828 | 0 | 4304/4764 (90.3%) | 3664/4764 (76.9%) | 3249/4764 (68.2%) |
| 4h | fvg | unknown | #33 | 1 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg | unknown | Rule | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) |
| 4h | level_touch | trend | #33 | 23112 | 23088 | 22990 | 10990/12000/0 | -0.1444 | -0.1611 to -0.1276 | 20 | -0.1694 | -0.1835 to -0.1558 | — | — | — | — |
| 4h | level_touch | trend | Rule | 23112 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch | range | #33 | 15688 | 15678 | 15614 | 7596/8018/0 | -0.1325 | -0.1525 to -0.1125 | 20 | -0.1716 | -0.1884 to -0.1598 | — | — | — | — |
| 4h | level_touch | range | Rule | 15688 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | neckline_retest | trend | #33 | 27 | 27 | 25 | 10/15/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest | trend | Rule | 27 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | neckline_retest | range | #33 | 15 | 15 | 14 | 6/8/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest | range | Rule | 15 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | order_block | trend | #33 | 5956 | 5949 | 5917 | 2827/3090/0 | -0.1892 | -0.2254 to -0.1527 | 20 | -0.2168 | -0.2380 to -0.1877 | — | — | — | — |
| 4h | order_block | trend | Rule | 5956 | 3572 | 3563 | 1089/2474/0 | -0.5812 | -0.6546 to -0.5077 | 20 | -0.5831 | -0.6278 to -0.5330 | 2043 | 3572/3909 (91.4%) | 3223/3909 (82.5%) | 2955/3909 (75.6%) |
| 4h | order_block | range | #33 | 3753 | 3748 | 3735 | 1823/1912/0 | -0.1727 | -0.2108 to -0.1343 | 20 | -0.2181 | -0.2442 to -0.1902 | — | — | — | — |
| 4h | order_block | range | Rule | 3753 | 2240 | 2236 | 679/1557/0 | -0.5583 | -0.6607 to -0.4403 | 20 | -0.5907 | -0.6384 to -0.5288 | 1307 | 2240/2443 (91.7%) | 2055/2443 (84.1%) | 1889/2443 (77.3%) |
| 4h | order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | sweep | trend | #33 | 13113 | 13086 | 12963 | 6100/6863/0 | -0.1613 | -0.1874 to -0.1346 | 20 | -0.1437 | -0.1553 to -0.1314 | — | — | — | — |
| 4h | sweep | trend | Rule | 13113 | 491 | 482 | 133/349/0 | -0.2730 | -0.4649 to -0.0661 | 20 | -0.4175 | -0.5101 to -0.2830 | 12621 | — | — | — |
| 4h | sweep | range | #33 | 8452 | 8434 | 8375 | 4080/4295/0 | -0.1225 | -0.1579 to -0.0885 | 20 | -0.1432 | -0.1643 to -0.1238 | — | — | — | — |
| 4h | sweep | range | Rule | 8452 | 292 | 290 | 72/218/0 | -0.4439 | -0.6494 to -0.2352 | 20 | -0.4246 | -0.5175 to -0.2677 | 8158 | — | — | — |
| 4h | sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | order_block+sweep | trend | #33 | 2068 | 2062 | 2041 | 1074/967/0 | -0.0304 | -0.0957 to 0.0346 | 20 | -0.1393 | -0.1722 to -0.1054 | — | — | — | — |
| 4h | order_block+sweep | trend | Rule | 2068 | 621 | 620 | 224/396/0 | -0.2828 | -0.4144 to -0.1505 | 20 | -0.4927 | -0.5877 to -0.3989 | 1371 | 593/669 (88.6%) | 539/669 (80.6%) | 469/669 (70.1%) |
| 4h | order_block+sweep | range | #33 | 1392 | 1392 | 1383 | 640/743/0 | -0.1736 | -0.2480 to -0.0980 | 20 | -0.1398 | -0.1839 to -0.0818 | — | — | — | — |
| 4h | order_block+sweep | range | Rule | 1392 | 413 | 412 | 130/282/0 | -0.4856 | -0.6474 to -0.3213 | 20 | -0.4835 | -0.5752 to -0.3853 | 924 | 398/452 (88.1%) | 354/452 (78.3%) | 314/452 (69.5%) |
| 4h | order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+order_block | trend | #33 | 936 | 932 | 924 | 409/515/0 | -0.2584 | -0.3424 to -0.1712 | 20 | -0.2536 | -0.3343 to -0.1913 | — | — | — | — |
| 4h | channel_touch+order_block | trend | Rule | 936 | 285 | 283 | 104/179/0 | -0.3657 | -0.5775 to -0.1401 | 20 | -0.5792 | -0.7313 to -0.3246 | 120 | 285/311 (91.6%) | 250/311 (80.4%) | 223/311 (71.7%) |
| 4h | channel_touch+order_block | range | #33 | 625 | 624 | 624 | 283/341/0 | -0.2721 | -0.3795 to -0.1587 | 20 | -0.2135 | -0.2857 to -0.1314 | — | — | — | — |
| 4h | channel_touch+order_block | range | Rule | 625 | 200 | 200 | 68/132/0 | -0.5514 | -0.7521 to -0.3354 | 20 | -0.4596 | -0.5929 to -0.2791 | 80 | 200/214 (93.5%) | 174/214 (81.3%) | 154/214 (72.0%) |
| 4h | channel_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+order_block+sweep | trend | #33 | 274 | 274 | 273 | 111/162/0 | -0.3091 | -0.4782 to -0.1342 | 20 | -0.1697 | -0.2701 to -0.0385 | — | — | — | — |
| 4h | channel_touch+order_block+sweep | trend | Rule | 274 | 46 | 45 | 17/28/0 | -0.4784 | -0.8470 to -0.0954 | 20 | -0.5122 | -0.7924 to -0.2724 | 138 | 45/51 (88.2%) | 36/51 (70.6%) | 31/51 (60.8%) |
| 4h | channel_touch+order_block+sweep | range | #33 | 239 | 239 | 238 | 120/118/0 | -0.1236 | -0.3341 to 0.0940 | 20 | -0.1562 | -0.2699 to 0.0060 | — | — | — | — |
| 4h | channel_touch+order_block+sweep | range | Rule | 239 | 34 | 34 | 10/24/0 | -0.7434 | -1.0684 to -0.3775 | 20 | -0.3968 | -0.7501 to -0.0227 | 129 | 34/42 (81.0%) | 29/42 (69.0%) | 25/42 (59.5%) |
| 4h | channel_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+sweep | trend | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+sweep | trend | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+sweep | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+sweep | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout | trend | #33 | 297 | 297 | 297 | 119/178/0 | -0.3862 | -0.5447 to -0.2296 | 20 | -0.3163 | -0.4198 to -0.2364 | — | — | — | — |
| 4h | channel_touch+fakeout | trend | Rule | 297 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout | range | #33 | 184 | 184 | 184 | 77/107/0 | -0.3187 | -0.5135 to -0.1204 | 20 | -0.3401 | -0.4989 to -0.2280 | — | — | — | — |
| 4h | channel_touch+fakeout | range | Rule | 184 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+level_touch | trend | #33 | 21 | 21 | 21 | 9/12/0 | not enough data | not enough data | 1 | -0.3410 | -0.3410 to -0.3410 | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch | trend | Rule | 21 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+level_touch | range | #33 | 13 | 13 | 13 | 4/9/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch | range | Rule | 13 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block | trend | #33 | 29 | 29 | 29 | 16/13/0 | not enough data | not enough data | 5 | -0.2844 | -0.4567 to -0.0851 | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block | trend | Rule | 29 | 19 | 19 | 10/9/0 | not enough data | not enough data | 0 | not enough data | not enough data | 5 | 19/19 (100.0%) | 14/19 (73.7%) | 8/19 (42.1%) |
| 4h | channel_touch+fakeout+level_touch+order_block | range | #33 | 22 | 22 | 22 | 11/11/0 | not enough data | not enough data | 1 | -0.5573 | -0.5573 to -0.5573 | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block | range | Rule | 22 | 8 | 8 | 6/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | 3 | 8/8 (100.0%) | 5/8 (62.5%) | 3/8 (37.5%) |
| 4h | channel_touch+fakeout+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | trend | #33 | 42 | 42 | 42 | 23/19/0 | 0.0574 | -0.4203 to 0.5267 | 20 | -0.0671 | -0.3089 to 0.1722 | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | trend | Rule | 42 | 25 | 25 | 10/15/0 | not enough data | not enough data | 14 | -0.1403 | -0.4096 to 0.1468 | 6 | 25/28 (89.3%) | 19/28 (67.9%) | 16/28 (57.1%) |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | range | #33 | 23 | 23 | 22 | 9/13/0 | not enough data | not enough data | 18 | -0.1288 | -0.3464 to 0.1818 | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | range | Rule | 23 | 13 | 12 | 7/5/0 | not enough data | not enough data | 2 | -0.5507 | -0.6660 to -0.4353 | 4 | 13/14 (92.9%) | 8/14 (57.1%) | 5/14 (35.7%) |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+level_touch+sweep | trend | #33 | 21 | 21 | 21 | 4/17/0 | not enough data | not enough data | 1 | 0.3039 | 0.3039 to 0.3039 | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+sweep | trend | Rule | 21 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 4 | — | — | — |
| 4h | channel_touch+fakeout+level_touch+sweep | range | #33 | 5 | 5 | 5 | 4/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+sweep | range | Rule | 5 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 1 | — | — | — |
| 4h | channel_touch+fakeout+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+order_block | trend | #33 | 189 | 189 | 188 | 80/108/0 | -0.2884 | -0.4875 to -0.0781 | 20 | -0.2524 | -0.4281 to -0.0343 | — | — | — | — |
| 4h | channel_touch+fakeout+order_block | trend | Rule | 189 | 41 | 40 | 14/26/0 | -0.7529 | -1.0791 to -0.3925 | 17 | -0.5929 | -0.8868 to -0.2581 | 26 | 41/42 (97.6%) | 33/42 (78.6%) | 26/42 (61.9%) |
| 4h | channel_touch+fakeout+order_block | range | #33 | 132 | 132 | 132 | 57/75/0 | -0.2971 | -0.5480 to -0.0511 | 20 | -0.2532 | -0.4776 to -0.0633 | — | — | — | — |
| 4h | channel_touch+fakeout+order_block | range | Rule | 132 | 41 | 41 | 17/24/0 | -0.3476 | -0.8203 to 0.2476 | 0 | not enough data | not enough data | 10 | 41/43 (95.3%) | 33/43 (76.7%) | 28/43 (65.1%) |
| 4h | channel_touch+fakeout+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+order_block+sweep | trend | #33 | 477 | 476 | 472 | 219/253/0 | -0.1692 | -0.3434 to 0.0052 | 20 | -0.1140 | -0.2051 to -0.0234 | — | — | — | — |
| 4h | channel_touch+fakeout+order_block+sweep | trend | Rule | 477 | 94 | 93 | 40/53/0 | -0.3164 | -0.5515 to -0.0817 | 20 | -0.2975 | -0.4469 to -0.1208 | 152 | 94/105 (89.5%) | 73/105 (69.5%) | 61/105 (58.1%) |
| 4h | channel_touch+fakeout+order_block+sweep | range | #33 | 337 | 336 | 335 | 178/157/0 | 0.0226 | -0.2108 to 0.2618 | 20 | -0.0999 | -0.2084 to 0.0373 | — | — | — | — |
| 4h | channel_touch+fakeout+order_block+sweep | range | Rule | 337 | 64 | 64 | 27/37/0 | -0.2043 | -0.5533 to 0.1528 | 20 | -0.2616 | -0.4284 to -0.0791 | 103 | 64/77 (83.1%) | 46/77 (59.7%) | 43/77 (55.8%) |
| 4h | channel_touch+fakeout+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fakeout+sweep | trend | #33 | 330 | 330 | 330 | 145/185/0 | -0.2028 | -0.3838 to -0.0173 | 20 | -0.1474 | -0.2768 to -0.0402 | — | — | — | — |
| 4h | channel_touch+fakeout+sweep | trend | Rule | 330 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 107 | — | — | — |
| 4h | channel_touch+fakeout+sweep | range | #33 | 254 | 254 | 254 | 130/124/0 | -0.0441 | -0.2655 to 0.1658 | 20 | -0.1627 | -0.2578 to -0.0220 | — | — | — | — |
| 4h | channel_touch+fakeout+sweep | range | Rule | 254 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 81 | — | — | — |
| 4h | channel_touch+fakeout+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fakeout+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg | trend | #33 | 230 | 230 | 228 | 108/120/0 | -0.1729 | -0.3415 to 0.0079 | 20 | -0.1653 | -0.2893 to -0.0207 | — | — | — | — |
| 4h | channel_touch+fvg | trend | Rule | 230 | 103 | 103 | 9/94/0 | -7.1830 | -9.9533 to -4.8224 | 20 | -10.7089 | -15.3453 to -2.7427 | 0 | 103/116 (88.8%) | 99/116 (85.3%) | 94/116 (81.0%) |
| 4h | channel_touch+fvg | range | #33 | 108 | 108 | 107 | 47/60/0 | -0.2353 | -0.4821 to 0.0303 | 20 | -0.1362 | -0.3986 to 0.0830 | — | — | — | — |
| 4h | channel_touch+fvg | range | Rule | 108 | 49 | 49 | 5/44/0 | -8.2685 | -12.6007 to -4.8953 | 20 | -23.4086 | -64.9263 to -2.8469 | 0 | 49/53 (92.5%) | 44/53 (83.0%) | 44/53 (83.0%) |
| 4h | channel_touch+fvg | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg+level_touch | trend | #33 | 142 | 142 | 142 | 61/81/0 | -0.2725 | -0.5067 to -0.0262 | 20 | -0.1761 | -0.3195 to -0.0238 | — | — | — | — |
| 4h | channel_touch+fvg+level_touch | trend | Rule | 142 | 32 | 32 | 2/30/0 | -5.1664 | -8.5728 to -2.9308 | 20 | -9.7265 | -37.1389 to -1.2554 | 0 | 32/36 (88.9%) | 30/36 (83.3%) | 30/36 (83.3%) |
| 4h | channel_touch+fvg+level_touch | range | #33 | 97 | 97 | 96 | 46/50/0 | -0.1500 | -0.4758 to 0.1644 | 20 | -0.1961 | -0.3987 to 0.0593 | — | — | — | — |
| 4h | channel_touch+fvg+level_touch | range | Rule | 97 | 23 | 22 | 2/20/0 | not enough data | not enough data | 14 | -102143341294.6512 | -500502372325.3918 to -2.3203 | 0 | 23/27 (85.2%) | 20/27 (74.1%) | 20/27 (74.1%) |
| 4h | channel_touch+fvg+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg+level_touch+sweep | trend | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg+level_touch+sweep | trend | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg+level_touch+sweep | range | #33 | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg+level_touch+sweep | range | Rule | 1 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg+sweep | trend | #33 | 4 | 4 | 4 | 2/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg+sweep | trend | Rule | 4 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg+sweep | range | #33 | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg+sweep | range | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+fvg+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+fvg+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch | trend | #33 | 4154 | 4150 | 4139 | 1889/2250/0 | -0.2197 | -0.2611 to -0.1776 | 20 | -0.2185 | -0.2386 to -0.1965 | — | — | — | — |
| 4h | channel_touch+level_touch | trend | Rule | 4154 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch | range | #33 | 2730 | 2730 | 2720 | 1251/1469/0 | -0.2090 | -0.2669 to -0.1505 | 20 | -0.2210 | -0.2561 to -0.1618 | — | — | — | — |
| 4h | channel_touch+level_touch | range | Rule | 2730 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest | trend | #33 | 4 | 4 | 4 | 4/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest | trend | Rule | 4 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest | range | #33 | 3 | 3 | 3 | 3/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest | range | Rule | 3 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest+order_block | trend | #33 | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest+order_block | trend | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest+order_block | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest+order_block | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+neckline_retest+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+order_block | trend | #33 | 741 | 739 | 737 | 343/394/0 | -0.1806 | -0.3051 to -0.0548 | 20 | -0.1672 | -0.2372 to -0.1076 | — | — | — | — |
| 4h | channel_touch+level_touch+order_block | trend | Rule | 741 | 136 | 136 | 52/84/0 | -0.4165 | -0.7081 to -0.0954 | 20 | -0.5407 | -0.6927 to -0.3181 | 42 | 136/152 (89.5%) | 117/152 (77.0%) | 102/152 (67.1%) |
| 4h | channel_touch+level_touch+order_block | range | #33 | 566 | 566 | 560 | 286/274/0 | -0.0711 | -0.2106 to 0.0676 | 20 | -0.1542 | -0.2699 to 0.0126 | — | — | — | — |
| 4h | channel_touch+level_touch+order_block | range | Rule | 566 | 108 | 107 | 36/71/0 | -0.4845 | -0.8419 to -0.1290 | 20 | -0.5576 | -0.9317 to -0.1981 | 33 | 108/121 (89.3%) | 96/121 (79.3%) | 85/121 (70.2%) |
| 4h | channel_touch+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+order_block+sweep | trend | #33 | 16 | 16 | 16 | 5/11/0 | not enough data | not enough data | 1 | -0.2324 | -0.2324 to -0.2324 | — | — | — | — |
| 4h | channel_touch+level_touch+order_block+sweep | trend | Rule | 16 | 3 | 3 | 1/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | 6 | 3/5 (60.0%) | 2/5 (40.0%) | 2/5 (40.0%) |
| 4h | channel_touch+level_touch+order_block+sweep | range | #33 | 7 | 7 | 7 | 5/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+order_block+sweep | range | Rule | 7 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 5 | 1/1 (100.0%) | 1/1 (100.0%) | 0/1 (0.0%) |
| 4h | channel_touch+level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+level_touch+sweep | trend | #33 | 85 | 85 | 84 | 45/39/0 | 0.0364 | -0.2089 to 0.2827 | 20 | -0.1617 | -0.3459 to 0.0114 | — | — | — | — |
| 4h | channel_touch+level_touch+sweep | trend | Rule | 85 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 18 | — | — | — |
| 4h | channel_touch+level_touch+sweep | range | #33 | 60 | 60 | 60 | 21/39/0 | -0.3505 | -0.6643 to -0.0308 | 20 | -0.1764 | -0.3771 to 0.0433 | — | — | — | — |
| 4h | channel_touch+level_touch+sweep | range | Rule | 60 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 9 | — | — | — |
| 4h | channel_touch+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+neckline_retest | trend | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+neckline_retest | trend | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+neckline_retest | range | #33 | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+neckline_retest | range | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | channel_touch+sweep | trend | #33 | 1680 | 1680 | 1671 | 741/930/0 | -0.2147 | -0.2945 to -0.1351 | 20 | -0.1887 | -0.2277 to -0.1503 | — | — | — | — |
| 4h | channel_touch+sweep | trend | Rule | 1680 | 20 | 20 | 5/15/0 | not enough data | not enough data | 19 | -0.1744 | -0.5377 to 0.4307 | 842 | — | — | — |
| 4h | channel_touch+sweep | range | #33 | 1013 | 1013 | 1012 | 472/540/0 | -0.1795 | -0.2663 to -0.0841 | 20 | -0.1888 | -0.2390 to -0.1172 | — | — | — | — |
| 4h | channel_touch+sweep | range | Rule | 1013 | 9 | 9 | 4/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | 501 | — | — | — |
| 4h | channel_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | channel_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+level_touch | trend | #33 | 145 | 145 | 145 | 59/86/0 | -0.3369 | -0.5610 to -0.0997 | 20 | -0.2268 | -0.3365 to -0.0942 | — | — | — | — |
| 4h | fakeout+level_touch | trend | Rule | 145 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+level_touch | range | #33 | 83 | 83 | 83 | 43/40/0 | -0.1519 | -0.4142 to 0.1280 | 19 | -0.2440 | -0.4682 to -0.0522 | — | — | — | — |
| 4h | fakeout+level_touch | range | Rule | 83 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+level_touch+order_block | trend | #33 | 253 | 253 | 252 | 108/144/0 | -0.2615 | -0.4384 to -0.0780 | 20 | -0.2007 | -0.3379 to -0.0843 | — | — | — | — |
| 4h | fakeout+level_touch+order_block | trend | Rule | 253 | 113 | 113 | 49/64/0 | -0.4802 | -0.6931 to -0.2601 | 20 | -0.4984 | -0.6835 to -0.3462 | 80 | 113/115 (98.3%) | 87/115 (75.7%) | 76/115 (66.1%) |
| 4h | fakeout+level_touch+order_block | range | #33 | 145 | 145 | 144 | 64/80/0 | -0.2319 | -0.4661 to 0.0130 | 20 | -0.1919 | -0.3572 to -0.0124 | — | — | — | — |
| 4h | fakeout+level_touch+order_block | range | Rule | 145 | 78 | 77 | 30/47/0 | -0.6153 | -0.8919 to -0.3259 | 20 | -0.5167 | -0.8144 to -0.3289 | 32 | 78/78 (100.0%) | 66/78 (84.6%) | 52/78 (66.7%) |
| 4h | fakeout+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+level_touch+order_block+sweep | trend | #33 | 223 | 222 | 221 | 103/118/0 | -0.1392 | -0.3371 to 0.0703 | 20 | -0.0934 | -0.1933 to 0.0102 | — | — | — | — |
| 4h | fakeout+level_touch+order_block+sweep | trend | Rule | 223 | 117 | 117 | 50/67/0 | -0.3042 | -0.5134 to -0.0842 | 20 | -0.2787 | -0.4815 to -0.1111 | 52 | 117/129 (90.7%) | 89/129 (69.0%) | 73/129 (56.6%) |
| 4h | fakeout+level_touch+order_block+sweep | range | #33 | 148 | 148 | 147 | 65/82/0 | -0.2409 | -0.4410 to -0.0320 | 20 | -0.0794 | -0.2490 to 0.0424 | — | — | — | — |
| 4h | fakeout+level_touch+order_block+sweep | range | Rule | 148 | 84 | 84 | 29/55/0 | -0.3716 | -0.6730 to -0.0433 | 20 | -0.2614 | -0.4376 to -0.1339 | 36 | 83/91 (91.2%) | 74/91 (81.3%) | 62/91 (68.1%) |
| 4h | fakeout+level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout+level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+level_touch+sweep | trend | #33 | 46 | 46 | 46 | 19/27/0 | -0.2022 | -0.7068 to 0.3551 | 20 | -0.1455 | -0.4153 to 0.0727 | — | — | — | — |
| 4h | fakeout+level_touch+sweep | trend | Rule | 46 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 17 | — | — | — |
| 4h | fakeout+level_touch+sweep | range | #33 | 32 | 32 | 32 | 13/19/0 | -0.1448 | -0.7255 to 0.4576 | 17 | -0.1460 | -0.3555 to 0.1138 | — | — | — | — |
| 4h | fakeout+level_touch+sweep | range | Rule | 32 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 12 | — | — | — |
| 4h | fakeout+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+order_block | trend | #33 | 1954 | 1952 | 1945 | 944/1001/0 | -0.1440 | -0.2121 to -0.0733 | 20 | -0.2002 | -0.2461 to -0.1599 | — | — | — | — |
| 4h | fakeout+order_block | trend | Rule | 1954 | 474 | 474 | 176/298/0 | -0.4614 | -0.5911 to -0.3244 | 20 | -0.6271 | -0.7414 to -0.5402 | 311 | 474/504 (94.0%) | 406/504 (80.6%) | 354/504 (70.2%) |
| 4h | fakeout+order_block | range | #33 | 1342 | 1342 | 1339 | 654/685/0 | -0.1494 | -0.2241 to -0.0735 | 20 | -0.2180 | -0.2599 to -0.1448 | — | — | — | — |
| 4h | fakeout+order_block | range | Rule | 1342 | 341 | 340 | 130/210/0 | -0.5640 | -0.7011 to -0.4258 | 20 | -0.5957 | -0.6642 to -0.4528 | 215 | 341/357 (95.5%) | 282/357 (79.0%) | 244/357 (68.3%) |
| 4h | fakeout+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+order_block+sweep | trend | #33 | 3171 | 3148 | 3131 | 1537/1594/0 | -0.0709 | -0.1409 to 0.0007 | 20 | -0.0978 | -0.1447 to -0.0578 | — | — | — | — |
| 4h | fakeout+order_block+sweep | trend | Rule | 3171 | 631 | 630 | 250/380/0 | -0.2870 | -0.4157 to -0.1618 | 20 | -0.3388 | -0.4087 to -0.2279 | 1330 | 622/705 (88.2%) | 503/705 (71.3%) | 429/705 (60.9%) |
| 4h | fakeout+order_block+sweep | range | #33 | 2108 | 2099 | 2073 | 971/1102/0 | -0.1370 | -0.2141 to -0.0574 | 20 | -0.0980 | -0.1355 to -0.0647 | — | — | — | — |
| 4h | fakeout+order_block+sweep | range | Rule | 2108 | 410 | 406 | 151/255/0 | -0.3070 | -0.4624 to -0.1459 | 20 | -0.3448 | -0.4266 to -0.2611 | 896 | 406/461 (88.1%) | 345/461 (74.8%) | 295/461 (64.0%) |
| 4h | fakeout+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fakeout+sweep | trend | #33 | 2828 | 2822 | 2784 | 1392/1392/0 | -0.0491 | -0.1188 to 0.0215 | 20 | -0.0931 | -0.1265 to -0.0633 | — | — | — | — |
| 4h | fakeout+sweep | trend | Rule | 2828 | 17 | 15 | 8/7/0 | not enough data | not enough data | 1 | -0.0640 | -0.0640 to -0.0640 | 1394 | — | — | — |
| 4h | fakeout+sweep | range | #33 | 1904 | 1898 | 1884 | 984/900/0 | -0.0168 | -0.0905 to 0.0580 | 20 | -0.0913 | -0.1451 to -0.0540 | — | — | — | — |
| 4h | fakeout+sweep | range | Rule | 1904 | 5 | 5 | 3/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | 936 | — | — | — |
| 4h | fakeout+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fakeout+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch | trend | #33 | 5633 | 5629 | 5567 | 2852/2715/0 | -0.0351 | -0.0835 to 0.0139 | 20 | -0.0994 | -0.1296 to -0.0705 | — | — | — | — |
| 4h | fvg+level_touch | trend | Rule | 5633 | 2396 | 2392 | 543/1849/0 | -3.1760 | -4.4619 to -2.4121 | 20 | -3522114699.8459 | -18211151669.5680 to -4.6362 | 0 | 2396/2838 (84.4%) | 2064/2838 (72.7%) | 1846/2838 (65.0%) |
| 4h | fvg+level_touch | range | #33 | 3632 | 3630 | 3587 | 1801/1786/0 | -0.0603 | -0.1221 to 0.0006 | 20 | -0.0946 | -0.1223 to -0.0598 | — | — | — | — |
| 4h | fvg+level_touch | range | Rule | 3632 | 1548 | 1544 | 337/1207/0 | -2.9420 | -3.4386 to -2.4956 | 20 | -5115951023.3356 | -22725203925.4723 to -3.5652 | 0 | 1548/1825 (84.8%) | 1332/1825 (73.0%) | 1205/1825 (66.0%) |
| 4h | fvg+level_touch | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+neckline_retest | trend | #33 | 3 | 3 | 3 | 0/3/0 | not enough data | not enough data | 1 | -0.1164 | -0.1164 to -0.1164 | — | — | — | — |
| 4h | fvg+level_touch+neckline_retest | trend | Rule | 3 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) |
| 4h | fvg+level_touch+neckline_retest | range | #33 | 6 | 6 | 6 | 0/6/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+neckline_retest | range | Rule | 6 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 2/2 (100.0%) | 1/2 (50.0%) | 1/2 (50.0%) |
| 4h | fvg+level_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+neckline_retest+sweep | trend | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+neckline_retest+sweep | trend | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+neckline_retest+sweep | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+neckline_retest+sweep | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+order_block | trend | #33 | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+order_block | trend | Rule | 2 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+order_block | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+order_block | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+sweep | trend | #33 | 35 | 35 | 35 | 12/23/0 | -0.3533 | -0.6597 to -0.0349 | 18 | -0.0377 | -0.3034 to 0.2485 | — | — | — | — |
| 4h | fvg+level_touch+sweep | trend | Rule | 35 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+sweep | range | #33 | 18 | 18 | 18 | 6/12/0 | not enough data | not enough data | 7 | -0.2112 | -0.3893 to 0.0108 | — | — | — | — |
| 4h | fvg+level_touch+sweep | range | Rule | 18 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+neckline_retest | trend | #33 | 14 | 14 | 14 | 6/8/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+neckline_retest | trend | Rule | 14 | 7 | 7 | 2/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 7/7 (100.0%) | 5/7 (71.4%) | 5/7 (71.4%) |
| 4h | fvg+neckline_retest | range | #33 | 8 | 8 | 8 | 6/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+neckline_retest | range | Rule | 8 | 4 | 4 | 0/4/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |
| 4h | fvg+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+neckline_retest+sweep | trend | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+neckline_retest+sweep | trend | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+neckline_retest+sweep | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+neckline_retest+sweep | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | fvg+neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | fvg+neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest | trend | #33 | 5 | 5 | 5 | 1/4/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest | trend | Rule | 5 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest+order_block | trend | #33 | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest+order_block | trend | Rule | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) |
| 4h | level_touch+neckline_retest+order_block | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest+order_block | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest+sweep | trend | #33 | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest+sweep | trend | Rule | 1 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest+sweep | range | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest+sweep | range | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+order_block | trend | #33 | 4722 | 4714 | 4702 | 2301/2401/0 | -0.1178 | -0.1653 to -0.0683 | 20 | -0.1530 | -0.1999 to -0.1058 | — | — | — | — |
| 4h | level_touch+order_block | trend | Rule | 4722 | 1487 | 1486 | 485/1001/0 | -0.4788 | -0.5763 to -0.3794 | 20 | -0.5672 | -0.6411 to -0.4755 | 563 | 1487/1680 (88.5%) | 1326/1680 (78.9%) | 1190/1680 (70.8%) |
| 4h | level_touch+order_block | range | #33 | 3047 | 3041 | 3029 | 1583/1446/0 | -0.0582 | -0.1134 to -0.0021 | 20 | -0.1522 | -0.1875 to -0.1191 | — | — | — | — |
| 4h | level_touch+order_block | range | Rule | 3047 | 973 | 970 | 342/628/0 | -0.3049 | -0.4261 to -0.1781 | 20 | -0.5741 | -0.6524 to -0.4831 | 351 | 973/1098 (88.6%) | 860/1098 (78.3%) | 780/1098 (71.0%) |
| 4h | level_touch+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+order_block+sweep | trend | #33 | 47 | 45 | 45 | 23/22/0 | 0.0040 | -0.4186 to 0.4391 | 20 | -0.1383 | -0.3123 to -0.0026 | — | — | — | — |
| 4h | level_touch+order_block+sweep | trend | Rule | 47 | 14 | 14 | 7/7/0 | not enough data | not enough data | 0 | not enough data | not enough data | 18 | 14/19 (73.7%) | 13/19 (68.4%) | 8/19 (42.1%) |
| 4h | level_touch+order_block+sweep | range | #33 | 40 | 40 | 40 | 21/19/0 | -0.1137 | -0.5057 to 0.2693 | 19 | -0.1681 | -0.4867 to 0.1728 | — | — | — | — |
| 4h | level_touch+order_block+sweep | range | Rule | 40 | 11 | 11 | 3/8/0 | not enough data | not enough data | 0 | not enough data | not enough data | 21 | 11/11 (100.0%) | 9/11 (81.8%) | 8/11 (72.7%) |
| 4h | level_touch+order_block+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+order_block+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | level_touch+sweep | trend | #33 | 436 | 436 | 434 | 193/241/0 | -0.1944 | -0.3560 to -0.0280 | 20 | -0.1352 | -0.2193 to -0.0517 | — | — | — | — |
| 4h | level_touch+sweep | trend | Rule | 436 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 233 | — | — | — |
| 4h | level_touch+sweep | range | #33 | 215 | 215 | 215 | 96/119/0 | -0.1864 | -0.3492 to -0.0093 | 20 | -0.1401 | -0.2338 to -0.0303 | — | — | — | — |
| 4h | level_touch+sweep | range | Rule | 215 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 113 | — | — | — |
| 4h | level_touch+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | level_touch+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | neckline_retest+order_block | trend | #33 | 10 | 10 | 9 | 1/8/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest+order_block | trend | Rule | 10 | 5 | 5 | 1/4/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 5/5 (100.0%) | 5/5 (100.0%) | 4/5 (80.0%) |
| 4h | neckline_retest+order_block | range | #33 | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest+order_block | range | Rule | 2 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) |
| 4h | neckline_retest+order_block | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest+order_block | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
| 4h | neckline_retest+sweep | trend | #33 | 7 | 7 | 7 | 2/5/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest+sweep | trend | Rule | 7 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 4 | — | — | — |
| 4h | neckline_retest+sweep | range | #33 | 6 | 6 | 6 | 4/2/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest+sweep | range | Rule | 6 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 3 | — | — | — |
| 4h | neckline_retest+sweep | unknown | #33 | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | — | — | — | — |
| 4h | neckline_retest+sweep | unknown | Rule | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data | 0 | — | — | — |
