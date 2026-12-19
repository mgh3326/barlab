# RSI, volume spike and SMA reclaim in DEV

This report covers three DEV-only studies preregistered in
[PREREG.md](PREREG.md): RSI overbought/oversold touches by action and regime,
volume spikes on support-zone touches by close location, and SMA20/50 reclaims
with or without a confirmed higher low. The universe is the same 14 Binance
USDT spot symbols and DEV dates (2020-12-01 through 2024-03-31) as
[#33](combos-dev-report.md). Only DEV and its causal warmup bars were read.
Entry, stop precedence, targets, deadline, risk exclusions and the 25 bps
round-trip cost are the shared outcome labeller throughout. The volume study
reports the matched `no_spike_below` control as well as the above-zone groups;
the SMA study compares each close with a local stable window sum at input
precision. All DEV counts, nulls and conclusions here were regenerated after
those corrections.

## What the three studies show

- **Following an RSI extreme was better than fading it in every known-regime
  cell.** RSI 70 follow had higher mean net R than RSI 70 fade in 1h trend
  (−0.2628R against −1.0243R), 1h range (−0.2418R against −1.0263R), 4h trend
  (−0.1422R against −0.7794R) and 4h range (−0.1091R against −0.8739R). The
  RSI 30 comparison had the same ordering in all four cells: follow means were
  −0.2313R to −0.0918R, fade means were −0.9458R to −0.6415R. Every fade
  interval was entirely below zero. No follow interval had a lower bound above
  zero; in 4h trend and 4h range the follow intervals crossed zero. The
  difference between trend and range was small.
- **A support-zone volume spike was associated with a less negative mean than
  no spike at both close locations, in both timeframes and both known
  regimes.** Matched above-zone pairs: in 1h trend `spike_reclaim` averaged
  −0.1888R against `no_spike_reclaim` at −0.4514R; in 1h range −0.1971R
  against −0.4680R. Matched below-zone pairs: in 4h trend `spike_below`
  averaged −0.1305R against `no_spike_below` at −0.3182R; in 4h range
  −0.1567R against −0.3010R. All eight spike/no-spike pairs had the spike
  bucket closer to zero. Where the spike bar closed made little difference to
  the mean (`spike_reclaim` −0.1888R against `spike_below` −0.2166R in 1h
  trend, for example). Every published 95% interval stayed below zero,
  including the closest one (`spike_reclaim`, 4h range: −0.1868R to
  −0.0015R).
- **A confirmed higher low did not improve an SMA reclaim.** In all eight
  timeframe × regime comparisons for SMA20 and SMA50, the `higher_low` bucket
  had a lower mean net R than the `alone` bucket. For example, 1h trend SMA20
  was −0.4062R against −0.3556R, and 4h range SMA50 was −0.2423R against
  −0.1410R. Every interval stayed below zero. The `alone` and `higher_low`
  candidate counts are close within each cell, so the contrast is not driven by
  a large count imbalance.
- **Unknown daily regime had no candidates, and no known-regime cell was
  thin.** Every known-regime row had well over 30 closed trades. The
  `unknown` rows therefore show `not enough data` for every study, timeframe
  and bucket.
- **Real means were close to the synthetic baseline.** The 20-seed
  five-hour-block null means generally sat near the real cell means. For
  instance, 1h trend `spike_reclaim` was −0.1888R against a null mean of
  −0.1971R, and 4h trend `sma20_alone` was −0.1591R against −0.1735R.

The comparison is descriptive; no setup is selected and no verdict is issued.

## Reading the table

- **Candidates** counts every preregistered event candidate, including events
  whose entry or outcome could not be scored.
- **Entered** counts candidates with an entry bar that passed the shared risk
  checks; **Closed** counts candidates whose outcome closed. W/L/BE use the
  sign of net R after cost.
- **Mean net R** and its **95% CI** require at least 30 closed trades and
  resample occupied UTC decision weeks as whole clusters, with 10,000 draws and
  seed 9258; an interval also needs at least two occupied weeks.
- **Null seeds** is the number of the 20 five-hour-block synthetic seeds that
  reached 30 closed trades in that cell. The null columns are the equal-weight
  mean and 5th/95th percentiles of those seed means, using identical event,
  regime and exit rules.
- A dash in the interval or null columns means `not enough data`.

## Reproduce

The [preregistration](PREREG.md#dev-only-rsi-overbought-and-oversold-touches-hk-9354)
was committed at `dde7d4e` before the initial run; study (b)'s bucket list was
corrected to include `no_spike_below` and the DEV run was regenerated. With the
offline archive at `ARCHIVE_ROOT`, run:

```sh
POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python -m barlab.confluence.rsi_volume_ma \
  --archive-root "$ARCHIVE_ROOT" --out runs/confluence-rsi-volume-ma
```

The runner writes `rsi-volume-ma-dev-summary.md`. The DEV archive record digest
was
`54df4321fafe9ae35b2a00cd31fbb583f9fce478398e5ae5d485ade9a392a348`,
the same snapshot as the earlier DEV reports. The run used the 14 symbols and
all 20 null seeds through the runner's study-specific per-symbol cache.

## Full results

# RSI, volume spike and SMA reclaim — DEV

Three descriptive DEV-only studies with the published shared outcome labeller and 25 bps round-trip cost. W/L/BE use the sign of net R. Entered trades may lack a closed outcome.

Means use at least 30 closed trades. The 95% interval uses 10,000 UTC-week resamples. The five-hour-block null uses 20 seeds with the same threshold per seed.

## RSI overbought and oversold touches

| TF | Regime | Bucket | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |
|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|
| 1h | trend | rsi70_follow | 3374 | 3370 | 3368 | 1549/1819/0 | -0.2628 | -0.3185 to -0.2098 | 20 | -0.2528 | -0.2772 to -0.2275 |
| 1h | trend | rsi70_fade | 3374 | 2697 | 2696 | 776/1920/0 | -1.0243 | -1.0803 to -0.9680 | 20 | -1.0577 | -1.0941 to -1.0140 |
| 1h | trend | rsi30_follow | 3043 | 3040 | 3028 | 1417/1611/0 | -0.2313 | -0.3020 to -0.1641 | 20 | -0.2401 | -0.2675 to -0.2198 |
| 1h | trend | rsi30_fade | 3043 | 2635 | 2628 | 848/1780/0 | -0.8819 | -0.9543 to -0.8075 | 20 | -0.9594 | -0.9875 to -0.9136 |
| 1h | range | rsi70_follow | 2118 | 2117 | 2116 | 972/1144/0 | -0.2418 | -0.3064 to -0.1750 | 20 | -0.2515 | -0.2726 to -0.2295 |
| 1h | range | rsi70_fade | 2118 | 1735 | 1735 | 492/1243/0 | -1.0263 | -1.0948 to -0.9591 | 20 | -1.0714 | -1.1218 to -1.0332 |
| 1h | range | rsi30_follow | 2102 | 2100 | 2096 | 991/1105/0 | -0.2239 | -0.3072 to -0.1452 | 20 | -0.2453 | -0.3058 to -0.2152 |
| 1h | range | rsi30_fade | 2102 | 1856 | 1856 | 559/1297/0 | -0.9458 | -1.0147 to -0.8726 | 20 | -0.9637 | -1.0007 to -0.9261 |
| 1h | unknown | rsi70_follow | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | rsi70_fade | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | rsi30_follow | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | rsi30_fade | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | trend | rsi70_follow | 979 | 979 | 976 | 465/511/0 | -0.1422 | -0.2275 to -0.0609 | 20 | -0.1033 | -0.1587 to -0.0386 |
| 4h | trend | rsi70_fade | 979 | 888 | 888 | 274/614/0 | -0.7794 | -0.8731 to -0.6839 | 20 | -0.8407 | -0.9031 to -0.7738 |
| 4h | trend | rsi30_follow | 715 | 715 | 711 | 354/357/0 | -0.0918 | -0.2215 to 0.0324 | 20 | -0.1317 | -0.1639 to -0.0957 |
| 4h | trend | rsi30_fade | 715 | 681 | 678 | 241/437/0 | -0.6415 | -0.7647 to -0.5062 | 20 | -0.7336 | -0.7902 to -0.6824 |
| 4h | range | rsi70_follow | 612 | 612 | 611 | 298/313/0 | -0.1091 | -0.2276 to -0.0030 | 20 | -0.1233 | -0.1811 to -0.0652 |
| 4h | range | rsi70_fade | 612 | 562 | 562 | 156/406/0 | -0.8739 | -0.9809 to -0.7630 | 20 | -0.8751 | -0.9502 to -0.7679 |
| 4h | range | rsi30_follow | 564 | 564 | 563 | 282/281/0 | -0.1050 | -0.2433 to 0.0285 | 20 | -0.1482 | -0.2139 to -0.0739 |
| 4h | range | rsi30_fade | 564 | 543 | 542 | 162/380/0 | -0.7437 | -0.8643 to -0.6173 | 20 | -0.7318 | -0.8195 to -0.6835 |
| 4h | unknown | rsi70_follow | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | rsi70_fade | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | rsi30_follow | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | rsi30_fade | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |

## Volume spike at a support-zone touch

| TF | Regime | Bucket | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |
|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|
| 1h | trend | spike_reclaim | 18320 | 18281 | 18186 | 8689/9497/0 | -0.1888 | -0.2377 to -0.1408 | 20 | -0.1971 | -0.2208 to -0.1764 |
| 1h | trend | spike_below | 16895 | 16858 | 16787 | 7815/8972/0 | -0.2166 | -0.2665 to -0.1661 | 20 | -0.2211 | -0.2319 to -0.2062 |
| 1h | trend | no_spike_reclaim | 80824 | 79803 | 79688 | 33081/46607/0 | -0.4514 | -0.4791 to -0.4246 | 20 | -0.4817 | -0.4952 to -0.4704 |
| 1h | trend | no_spike_below | 75217 | 74091 | 74015 | 30224/43791/0 | -0.4695 | -0.5036 to -0.4354 | 20 | -0.4720 | -0.4831 to -0.4605 |
| 1h | range | spike_reclaim | 11555 | 11536 | 11503 | 5494/6009/0 | -0.1971 | -0.2484 to -0.1467 | 20 | -0.1958 | -0.2113 to -0.1762 |
| 1h | range | spike_below | 11040 | 11013 | 10980 | 5133/5847/0 | -0.2137 | -0.2699 to -0.1559 | 20 | -0.2217 | -0.2385 to -0.2086 |
| 1h | range | no_spike_reclaim | 53804 | 53135 | 53047 | 21648/31399/0 | -0.4680 | -0.5017 to -0.4345 | 20 | -0.4818 | -0.5004 to -0.4653 |
| 1h | range | no_spike_below | 49351 | 48551 | 48498 | 19930/28568/0 | -0.4654 | -0.5022 to -0.4269 | 20 | -0.4718 | -0.4900 to -0.4547 |
| 1h | unknown | spike_reclaim | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | spike_below | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | no_spike_reclaim | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | no_spike_below | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | trend | spike_reclaim | 3907 | 3891 | 3852 | 1857/1995/0 | -0.1208 | -0.2099 to -0.0350 | 20 | -0.0723 | -0.1233 to -0.0325 |
| 4h | trend | spike_below | 3541 | 3535 | 3476 | 1640/1836/0 | -0.1305 | -0.2268 to -0.0368 | 20 | -0.1484 | -0.1985 to -0.1047 |
| 4h | trend | no_spike_reclaim | 18927 | 18872 | 18832 | 8435/10397/0 | -0.2692 | -0.3067 to -0.2327 | 20 | -0.2982 | -0.3157 to -0.2806 |
| 4h | trend | no_spike_below | 17076 | 17001 | 16926 | 7289/9637/0 | -0.3182 | -0.3576 to -0.2796 | 20 | -0.2903 | -0.3114 to -0.2710 |
| 4h | range | spike_reclaim | 2414 | 2411 | 2391 | 1167/1224/0 | -0.0938 | -0.1868 to -0.0015 | 20 | -0.0851 | -0.1299 to -0.0359 |
| 4h | range | spike_below | 2297 | 2283 | 2265 | 1044/1221/0 | -0.1567 | -0.2558 to -0.0547 | 20 | -0.1400 | -0.1815 to -0.1088 |
| 4h | range | no_spike_reclaim | 12641 | 12604 | 12556 | 5611/6945/0 | -0.2858 | -0.3349 to -0.2361 | 20 | -0.2974 | -0.3142 to -0.2740 |
| 4h | range | no_spike_below | 11332 | 11277 | 11233 | 4930/6303/0 | -0.3010 | -0.3471 to -0.2540 | 20 | -0.2912 | -0.3169 to -0.2703 |
| 4h | unknown | spike_reclaim | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | spike_below | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | no_spike_reclaim | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | no_spike_below | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |

## SMA reclaim and confirmed higher low

| TF | Regime | Bucket | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |
|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|
| 1h | trend | sma20_alone | 7267 | 7228 | 7216 | 3163/4053/0 | -0.3556 | -0.3993 to -0.3116 | 20 | -0.3343 | -0.3480 to -0.3199 |
| 1h | trend | sma20_higher_low | 6826 | 6761 | 6752 | 2858/3894/0 | -0.4062 | -0.4532 to -0.3591 | 20 | -0.3668 | -0.3789 to -0.3437 |
| 1h | trend | sma50_alone | 4369 | 4344 | 4340 | 1889/2451/0 | -0.3681 | -0.4149 to -0.3196 | 20 | -0.3001 | -0.3239 to -0.2785 |
| 1h | trend | sma50_higher_low | 4343 | 4306 | 4295 | 1808/2487/0 | -0.4047 | -0.4555 to -0.3531 | 20 | -0.3347 | -0.3530 to -0.3141 |
| 1h | range | sma20_alone | 4798 | 4771 | 4765 | 2110/2655/0 | -0.3621 | -0.4116 to -0.3104 | 20 | -0.3294 | -0.3466 to -0.3023 |
| 1h | range | sma20_higher_low | 4473 | 4441 | 4434 | 1899/2535/0 | -0.4131 | -0.4633 to -0.3627 | 20 | -0.3718 | -0.3970 to -0.3410 |
| 1h | range | sma50_alone | 2850 | 2836 | 2833 | 1253/1580/0 | -0.3523 | -0.4143 to -0.2898 | 20 | -0.2947 | -0.3310 to -0.2589 |
| 1h | range | sma50_higher_low | 2838 | 2824 | 2815 | 1204/1611/0 | -0.3896 | -0.4525 to -0.3266 | 20 | -0.3430 | -0.3869 to -0.3093 |
| 1h | unknown | sma20_alone | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | sma20_higher_low | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | sma50_alone | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | unknown | sma50_higher_low | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | trend | sma20_alone | 1766 | 1759 | 1754 | 857/897/0 | -0.1591 | -0.2271 to -0.0894 | 20 | -0.1735 | -0.2235 to -0.1193 |
| 4h | trend | sma20_higher_low | 1548 | 1548 | 1544 | 755/789/0 | -0.1697 | -0.2488 to -0.0888 | 20 | -0.1810 | -0.2313 to -0.1412 |
| 4h | trend | sma50_alone | 1050 | 1049 | 1045 | 501/544/0 | -0.1694 | -0.2674 to -0.0694 | 20 | -0.1579 | -0.2010 to -0.0979 |
| 4h | trend | sma50_higher_low | 1040 | 1039 | 1039 | 485/554/0 | -0.2276 | -0.3156 to -0.1385 | 20 | -0.1822 | -0.2248 to -0.1365 |
| 4h | range | sma20_alone | 1080 | 1077 | 1069 | 517/552/0 | -0.1726 | -0.2688 to -0.0716 | 20 | -0.1703 | -0.2265 to -0.1315 |
| 4h | range | sma20_higher_low | 1093 | 1092 | 1089 | 508/581/0 | -0.2197 | -0.3108 to -0.1230 | 20 | -0.1818 | -0.2226 to -0.1294 |
| 4h | range | sma50_alone | 581 | 580 | 576 | 284/292/0 | -0.1410 | -0.2656 to -0.0152 | 20 | -0.1669 | -0.2395 to -0.1091 |
| 4h | range | sma50_higher_low | 636 | 635 | 632 | 282/350/0 | -0.2423 | -0.3520 to -0.1337 | 20 | -0.1709 | -0.2258 to -0.0964 |
| 4h | unknown | sma20_alone | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | sma20_higher_low | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | sma50_alone | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | unknown | sma50_higher_low | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
