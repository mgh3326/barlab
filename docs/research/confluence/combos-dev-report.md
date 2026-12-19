# Single evidence and evidence combinations in DEV

The study covers 14 Binance USDT spot symbols with archived DEV bars from
2020-12-01 through 2024-03-31. The table reconciles to 778,724 primary
candidates, 777,148 entered trades and 774,454 closed trades. Thirteen
candidates had unknown daily market regime. The existing exit and 25 bps
round-trip cost apply throughout. Only DEV and its causal warmup were used.

## What the comparison shows

- **OB+sweep had higher average net R than OB alone in both 1h regimes.**
  In trend the means were −0.2011R and −0.4150R, respectively. In range
  they were −0.2189R and −0.4190R. Both OB+sweep intervals were entirely
  below zero. At 4h, OB+sweep improved the trend mean from −0.1892R to
  −0.0304R across 2,041 closed trades, with a 95% interval of −0.0957R
  to +0.0346R. In 4h range the two means were nearly equal, at −0.1736R
  and −0.1727R.
- **OB+channel had lower mean net R than OB alone in every timeframe
  and regime with known context.** The three-way OB+sweep+channel set
  improved on OB alone in both 1h regimes and in 4h range. In 4h trend
  it averaged −0.3091R against −0.1892R for OB alone and −0.1697R for
  its corresponding synthetic baseline. Its best mean was −0.1236R in
  4h range across 238 closed trades, with a 95% interval of −0.3341R
  to +0.0940R.
- **Exact FVG+sweep had insufficient data.** No candidate had exactly those
  two evidence types. They appeared together in 488 candidates that had
  additional evidence and are counted under their respective exact sets.
  FVG alone averaged +0.0156R in 4h trend across 7,010 closed trades, with
  a 95% interval of −0.0246R to +0.0547R and a synthetic mean of −0.0299R.
- **No reported 95% interval had a lower bound above zero.** The comparisons
  are descriptive. Combination cells can contain a different mix of entry
  events from singleton cells, and multiple candidates can share an entry.
  The intervals describe individual cell means. The null percentiles
  describe variation across synthetic seeds.

## Reproduce the table

The [preregistration](PREREG.md#dev-only-evidence-combinations-hk-9338) was
committed at `c88d42c` before computing combination results. With the offline
archive at `ARCHIVE_ROOT`, run:

```sh
POLARS_MAX_THREADS=4 OPENBLAS_NUM_THREADS=1 python -m barlab.confluence.combos \
  --archive-root "$ARCHIVE_ROOT" --out runs/confluence-combos
```

The runner writes `runs/confluence-combos/combos-dev-summary.md`. The DEV
archive record digest was
`54df4321fafe9ae35b2a00cd31fbb583f9fce478398e5ae5d485ade9a392a348`.
This execution reused the original study's matching-key DEV event and
outcome cache for the actual market and 20 null seeds. Seven freshly
recomputed ADAUSDT frames matched the corresponding cached frames, covering
hourly bars, actual outcomes and five null seeds. The combination grouping
and all reported statistics were computed for this run.

## Full results

Exact sets by confirming timeframe and causal 1d market regime. W/L/BE use the sign of net R after the 25 bps round-trip cost. Entered trades may lack a closed outcome.

Means use at least 30 closed trades. The 95% interval uses 10,000 UTC-week resamples. The five-hour-block null uses 20 seeds with the same threshold per seed.

| TF | Exact evidence set | Regime | Candidates | Entered | Closed | W/L/BE | Mean net R | 95% CI | Null seeds | Null mean net R | Null p5–p95 |
|---|---|---|---:|---:|---:|---|---:|---|---:|---:|---|
| 1h | channel_touch | trend | 21263 | 20865 | 20850 | 6988/13862/0 | -0.7257 | -0.7664 to -0.6844 | 20 | -0.6897 | -0.7044 to -0.6686 |
| 1h | channel_touch | range | 13714 | 13495 | 13484 | 4523/8961/0 | -0.7387 | -0.7839 to -0.6918 | 20 | -0.7032 | -0.7211 to -0.6833 |
| 1h | channel_touch | unknown | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout | trend | 20239 | 20206 | 20180 | 9378/10802/0 | -0.2890 | -0.3128 to -0.2655 | 20 | -0.3242 | -0.3306 to -0.3156 |
| 1h | fakeout | range | 13247 | 13228 | 13211 | 6136/7075/0 | -0.2874 | -0.3133 to -0.2616 | 20 | -0.3232 | -0.3392 to -0.3086 |
| 1h | fakeout | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg | trend | 27687 | 27676 | 27477 | 13555/13922/0 | -0.1020 | -0.1251 to -0.0791 | 20 | -0.1099 | -0.1180 to -0.1013 |
| 1h | fvg | range | 18150 | 18145 | 18026 | 9013/9013/0 | -0.0987 | -0.1230 to -0.0739 | 20 | -0.1120 | -0.1268 to -0.0944 |
| 1h | fvg | unknown | 3 | 3 | 3 | 2/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch | trend | 98067 | 98042 | 97906 | 46094/51812/0 | -0.2414 | -0.2519 to -0.2306 | 20 | -0.2973 | -0.3222 to -0.2806 |
| 1h | level_touch | range | 65305 | 65287 | 65193 | 30807/34386/0 | -0.2413 | -0.2546 to -0.2283 | 20 | -0.2979 | -0.3196 to -0.2813 |
| 1h | level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest | trend | 29 | 29 | 28 | 17/11/0 | not enough data | not enough data | 3 | -0.4434 | -0.5226 to -0.3867 |
| 1h | neckline_retest | range | 12 | 12 | 12 | 7/5/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | order_block | trend | 20990 | 20889 | 20865 | 8927/11938/0 | -0.4150 | -0.4492 to -0.3798 | 20 | -0.4290 | -0.4375 to -0.4146 |
| 1h | order_block | range | 13515 | 13471 | 13448 | 5724/7724/0 | -0.4190 | -0.4542 to -0.3828 | 20 | -0.4407 | -0.4626 to -0.4177 |
| 1h | order_block | unknown | 4 | 4 | 4 | 2/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | sweep | trend | 53480 | 53302 | 53062 | 24410/28652/0 | -0.2432 | -0.2630 to -0.2250 | 20 | -0.2297 | -0.2437 to -0.2189 |
| 1h | sweep | range | 34821 | 34700 | 34593 | 16150/18443/0 | -0.2329 | -0.2594 to -0.2075 | 20 | -0.2282 | -0.2399 to -0.2156 |
| 1h | sweep | unknown | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | order_block+sweep | trend | 7639 | 7635 | 7614 | 3721/3893/0 | -0.2011 | -0.2390 to -0.1619 | 20 | -0.2440 | -0.2575 to -0.2264 |
| 1h | order_block+sweep | range | 5078 | 5076 | 5060 | 2431/2629/0 | -0.2189 | -0.2594 to -0.1782 | 20 | -0.2461 | -0.2692 to -0.2208 |
| 1h | order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+order_block | trend | 3407 | 3391 | 3389 | 1389/2000/0 | -0.4551 | -0.5186 to -0.3924 | 20 | -0.4435 | -0.4793 to -0.4198 |
| 1h | channel_touch+order_block | range | 2330 | 2318 | 2314 | 933/1381/0 | -0.4764 | -0.5428 to -0.4081 | 20 | -0.4548 | -0.4887 to -0.4009 |
| 1h | channel_touch+order_block | unknown | 2 | 2 | 2 | 2/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+order_block+sweep | trend | 1193 | 1193 | 1189 | 544/645/0 | -0.2906 | -0.3837 to -0.1969 | 20 | -0.2634 | -0.3134 to -0.1996 |
| 1h | channel_touch+order_block+sweep | range | 735 | 735 | 728 | 347/381/0 | -0.2099 | -0.3337 to -0.0893 | 20 | -0.2576 | -0.3316 to -0.2002 |
| 1h | channel_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+sweep | trend | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+sweep | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout | trend | 1466 | 1460 | 1460 | 572/888/0 | -0.5322 | -0.6036 to -0.4595 | 20 | -0.5640 | -0.6272 to -0.5066 |
| 1h | channel_touch+fakeout | range | 895 | 887 | 885 | 347/538/0 | -0.5291 | -0.6103 to -0.4469 | 20 | -0.5572 | -0.6249 to -0.5058 |
| 1h | channel_touch+fakeout | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout+level_touch | trend | 143 | 143 | 143 | 57/86/0 | -0.4411 | -0.6825 to -0.1721 | 20 | -0.4813 | -0.6487 to -0.1517 |
| 1h | channel_touch+fakeout+level_touch | range | 94 | 94 | 94 | 39/55/0 | -0.4488 | -0.7183 to -0.1920 | 20 | -0.5115 | -0.7590 to -0.1932 |
| 1h | channel_touch+fakeout+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout+level_touch+order_block | trend | 223 | 223 | 222 | 111/111/0 | -0.2155 | -0.3889 to -0.0336 | 20 | -0.3660 | -0.5469 to -0.2402 |
| 1h | channel_touch+fakeout+level_touch+order_block | range | 116 | 116 | 115 | 58/57/0 | -0.2527 | -0.5242 to 0.0289 | 20 | -0.3477 | -0.5267 to -0.2148 |
| 1h | channel_touch+fakeout+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | trend | 238 | 238 | 238 | 113/125/0 | -0.1794 | -0.3461 to -0.0076 | 20 | -0.1833 | -0.2925 to -0.1026 |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | range | 166 | 166 | 165 | 79/86/0 | -0.1700 | -0.3584 to 0.0134 | 20 | -0.1416 | -0.2768 to 0.0321 |
| 1h | channel_touch+fakeout+level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout+level_touch+sweep | trend | 94 | 94 | 94 | 49/45/0 | -0.0748 | -0.3745 to 0.2375 | 20 | -0.2180 | -0.3820 to 0.0473 |
| 1h | channel_touch+fakeout+level_touch+sweep | range | 44 | 44 | 44 | 28/16/0 | 0.1694 | -0.2633 to 0.5453 | 20 | -0.2136 | -0.4041 to 0.0047 |
| 1h | channel_touch+fakeout+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout+order_block | trend | 971 | 970 | 968 | 418/550/0 | -0.3897 | -0.4883 to -0.2866 | 20 | -0.4756 | -0.5966 to -0.3620 |
| 1h | channel_touch+fakeout+order_block | range | 650 | 650 | 650 | 297/353/0 | -0.3278 | -0.4457 to -0.2080 | 20 | -0.4572 | -0.5353 to -0.3762 |
| 1h | channel_touch+fakeout+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout+order_block+sweep | trend | 1844 | 1844 | 1841 | 909/932/0 | -0.1434 | -0.2366 to -0.0478 | 20 | -0.1900 | -0.2520 to -0.1359 |
| 1h | channel_touch+fakeout+order_block+sweep | range | 1311 | 1310 | 1306 | 699/607/0 | -0.0762 | -0.1810 to 0.0287 | 20 | -0.1842 | -0.2650 to -0.1394 |
| 1h | channel_touch+fakeout+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fakeout+sweep | trend | 1561 | 1560 | 1560 | 776/784/0 | -0.1838 | -0.2609 to -0.1059 | 20 | -0.2524 | -0.3052 to -0.2091 |
| 1h | channel_touch+fakeout+sweep | range | 1159 | 1159 | 1157 | 547/610/0 | -0.2548 | -0.3558 to -0.1634 | 20 | -0.2567 | -0.3249 to -0.2029 |
| 1h | channel_touch+fakeout+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fvg | trend | 747 | 744 | 742 | 312/430/0 | -0.4059 | -0.5015 to -0.3097 | 20 | -0.3498 | -0.4124 to -0.2966 |
| 1h | channel_touch+fvg | range | 523 | 521 | 520 | 225/295/0 | -0.3728 | -0.4946 to -0.2586 | 20 | -0.3895 | -0.4603 to -0.2629 |
| 1h | channel_touch+fvg | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fvg+level_touch | trend | 729 | 728 | 721 | 337/384/0 | -0.2099 | -0.3299 to -0.0952 | 20 | -0.2505 | -0.3162 to -0.1777 |
| 1h | channel_touch+fvg+level_touch | range | 477 | 476 | 476 | 225/251/0 | -0.2286 | -0.3522 to -0.1069 | 20 | -0.2710 | -0.3813 to -0.1906 |
| 1h | channel_touch+fvg+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fvg+level_touch+sweep | trend | 16 | 16 | 15 | 9/6/0 | not enough data | not enough data | 1 | -0.2427 | -0.2427 to -0.2427 |
| 1h | channel_touch+fvg+level_touch+sweep | range | 5 | 5 | 5 | 3/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fvg+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+fvg+sweep | trend | 19 | 19 | 19 | 9/10/0 | not enough data | not enough data | 14 | -0.2760 | -0.5395 to 0.0202 |
| 1h | channel_touch+fvg+sweep | range | 21 | 21 | 21 | 7/14/0 | not enough data | not enough data | 2 | -0.2576 | -0.2683 to -0.2469 |
| 1h | channel_touch+fvg+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch | trend | 17631 | 17609 | 17596 | 7711/9885/0 | -0.3540 | -0.3786 to -0.3299 | 20 | -0.3875 | -0.4159 to -0.3661 |
| 1h | channel_touch+level_touch | range | 11911 | 11894 | 11886 | 5299/6587/0 | -0.3413 | -0.3699 to -0.3129 | 20 | -0.3838 | -0.3975 to -0.3608 |
| 1h | channel_touch+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+neckline_retest | trend | 4 | 4 | 4 | 0/4/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+neckline_retest | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+neckline_retest+order_block | trend | 4 | 4 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+neckline_retest+order_block | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+neckline_retest+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+order_block | trend | 3554 | 3547 | 3544 | 1643/1901/0 | -0.2726 | -0.3295 to -0.2170 | 20 | -0.3072 | -0.3471 to -0.2739 |
| 1h | channel_touch+level_touch+order_block | range | 2368 | 2367 | 2365 | 1152/1213/0 | -0.2374 | -0.3006 to -0.1728 | 20 | -0.3098 | -0.3683 to -0.2643 |
| 1h | channel_touch+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+order_block+sweep | trend | 112 | 112 | 111 | 56/55/0 | -0.1726 | -0.4190 to 0.0887 | 20 | -0.1561 | -0.2915 to 0.0257 |
| 1h | channel_touch+level_touch+order_block+sweep | range | 30 | 30 | 30 | 19/11/0 | 0.0165 | -0.3764 to 0.3904 | 20 | -0.2325 | -0.4397 to -0.1028 |
| 1h | channel_touch+level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+level_touch+sweep | trend | 532 | 532 | 532 | 221/311/0 | -0.3635 | -0.4636 to -0.2597 | 20 | -0.2965 | -0.3500 to -0.2064 |
| 1h | channel_touch+level_touch+sweep | range | 359 | 359 | 359 | 169/190/0 | -0.2450 | -0.3975 to -0.0922 | 20 | -0.2575 | -0.3400 to -0.1438 |
| 1h | channel_touch+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+neckline_retest | trend | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+neckline_retest | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | channel_touch+sweep | trend | 6617 | 6607 | 6603 | 2983/3620/0 | -0.3010 | -0.3408 to -0.2617 | 20 | -0.3243 | -0.3372 to -0.3052 |
| 1h | channel_touch+sweep | range | 4308 | 4299 | 4291 | 1930/2361/0 | -0.3193 | -0.3716 to -0.2704 | 20 | -0.3268 | -0.3467 to -0.3083 |
| 1h | channel_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout+level_touch | trend | 883 | 882 | 882 | 406/476/0 | -0.3106 | -0.4071 to -0.2115 | 20 | -0.3684 | -0.4497 to -0.3121 |
| 1h | fakeout+level_touch | range | 615 | 614 | 612 | 275/337/0 | -0.3168 | -0.4413 to -0.1919 | 20 | -0.3760 | -0.4358 to -0.2989 |
| 1h | fakeout+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout+level_touch+order_block | trend | 1344 | 1344 | 1343 | 625/718/0 | -0.3117 | -0.3901 to -0.2332 | 20 | -0.3283 | -0.3659 to -0.2854 |
| 1h | fakeout+level_touch+order_block | range | 858 | 858 | 858 | 388/470/0 | -0.3369 | -0.4270 to -0.2408 | 20 | -0.3435 | -0.4072 to -0.2719 |
| 1h | fakeout+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout+level_touch+order_block+sweep | trend | 1464 | 1464 | 1455 | 700/755/0 | -0.1829 | -0.2651 to -0.1005 | 20 | -0.1633 | -0.2314 to -0.1245 |
| 1h | fakeout+level_touch+order_block+sweep | range | 952 | 951 | 944 | 465/479/0 | -0.1761 | -0.2609 to -0.0934 | 20 | -0.1758 | -0.2282 to -0.1322 |
| 1h | fakeout+level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout+level_touch+sweep | trend | 585 | 585 | 585 | 265/320/0 | -0.2291 | -0.3710 to -0.0778 | 20 | -0.1988 | -0.2883 to -0.1276 |
| 1h | fakeout+level_touch+sweep | range | 331 | 331 | 331 | 149/182/0 | -0.2743 | -0.4722 to -0.0766 | 20 | -0.1678 | -0.2619 to -0.0709 |
| 1h | fakeout+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout+order_block | trend | 8663 | 8657 | 8644 | 3996/4648/0 | -0.2989 | -0.3349 to -0.2631 | 20 | -0.3532 | -0.3755 to -0.3289 |
| 1h | fakeout+order_block | range | 5558 | 5555 | 5552 | 2649/2903/0 | -0.2773 | -0.3208 to -0.2327 | 20 | -0.3520 | -0.3790 to -0.3056 |
| 1h | fakeout+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout+order_block+sweep | trend | 12268 | 12268 | 12199 | 6126/6073/0 | -0.1338 | -0.1754 to -0.0936 | 20 | -0.1607 | -0.1785 to -0.1419 |
| 1h | fakeout+order_block+sweep | range | 8532 | 8521 | 8485 | 4184/4301/0 | -0.1468 | -0.1884 to -0.1056 | 20 | -0.1640 | -0.1929 to -0.1406 |
| 1h | fakeout+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fakeout+sweep | trend | 12995 | 12989 | 12953 | 6561/6392/0 | -0.1096 | -0.1494 to -0.0714 | 20 | -0.1454 | -0.1586 to -0.1299 |
| 1h | fakeout+sweep | range | 8557 | 8549 | 8528 | 4095/4433/0 | -0.1541 | -0.1966 to -0.1109 | 20 | -0.1431 | -0.1657 to -0.1198 |
| 1h | fakeout+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch | trend | 25356 | 25334 | 25232 | 12418/12814/0 | -0.1270 | -0.1497 to -0.1043 | 20 | -0.1850 | -0.2034 to -0.1707 |
| 1h | fvg+level_touch | range | 16678 | 16674 | 16590 | 8064/8526/0 | -0.1475 | -0.1745 to -0.1209 | 20 | -0.1897 | -0.2133 to -0.1642 |
| 1h | fvg+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+neckline_retest | trend | 13 | 13 | 13 | 7/6/0 | not enough data | not enough data | 1 | 0.0089 | 0.0089 to 0.0089 |
| 1h | fvg+level_touch+neckline_retest | range | 7 | 7 | 7 | 1/6/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+neckline_retest+sweep | trend | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+neckline_retest+sweep | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+order_block | trend | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+order_block | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+level_touch+sweep | trend | 226 | 226 | 224 | 116/108/0 | -0.0755 | -0.2173 to 0.0661 | 20 | -0.1659 | -0.2237 to -0.1090 |
| 1h | fvg+level_touch+sweep | range | 139 | 139 | 136 | 73/63/0 | -0.0745 | -0.2499 to 0.1069 | 20 | -0.1630 | -0.2675 to -0.0609 |
| 1h | fvg+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+neckline_retest | trend | 19 | 19 | 19 | 8/11/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+neckline_retest | range | 16 | 16 | 16 | 6/10/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+neckline_retest+sweep | trend | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+neckline_retest+sweep | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | fvg+neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest | trend | 13 | 13 | 13 | 6/7/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest | range | 9 | 9 | 9 | 7/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest+order_block | trend | 1 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest+order_block | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest+sweep | trend | 5 | 5 | 5 | 0/5/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest+sweep | range | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+order_block | trend | 21003 | 20994 | 20955 | 9877/11078/0 | -0.2440 | -0.2651 to -0.2226 | 20 | -0.2750 | -0.2910 to -0.2499 |
| 1h | level_touch+order_block | range | 13473 | 13469 | 13438 | 6275/7163/0 | -0.2621 | -0.2893 to -0.2348 | 20 | -0.2818 | -0.3124 to -0.2614 |
| 1h | level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+order_block+sweep | trend | 383 | 383 | 383 | 186/197/0 | -0.2080 | -0.3263 to -0.0924 | 20 | -0.2243 | -0.3686 to -0.1030 |
| 1h | level_touch+order_block+sweep | range | 282 | 282 | 282 | 147/135/0 | -0.0963 | -0.2577 to 0.0604 | 20 | -0.1962 | -0.3275 to -0.0485 |
| 1h | level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | level_touch+sweep | trend | 2855 | 2855 | 2850 | 1384/1466/0 | -0.1845 | -0.2408 to -0.1291 | 20 | -0.2171 | -0.2640 to -0.1488 |
| 1h | level_touch+sweep | range | 1979 | 1979 | 1976 | 1005/971/0 | -0.1366 | -0.2088 to -0.0606 | 20 | -0.2224 | -0.2721 to -0.1790 |
| 1h | level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest+order_block | trend | 1 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest+order_block | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest+sweep | trend | 6 | 6 | 6 | 1/5/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest+sweep | range | 6 | 6 | 6 | 2/4/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 1h | neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch | trend | 5732 | 5724 | 5712 | 2296/3416/0 | -0.3994 | -0.4418 to -0.3598 | 20 | -0.3629 | -0.3842 to -0.3355 |
| 4h | channel_touch | range | 3667 | 3661 | 3656 | 1429/2227/0 | -0.4389 | -0.4828 to -0.3963 | 20 | -0.3682 | -0.3926 to -0.3352 |
| 4h | channel_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout | trend | 4419 | 4413 | 4390 | 2118/2272/0 | -0.1546 | -0.1867 to -0.1216 | 20 | -0.1850 | -0.2069 to -0.1605 |
| 4h | fakeout | range | 3017 | 3017 | 3003 | 1459/1544/0 | -0.1515 | -0.1913 to -0.1107 | 20 | -0.1900 | -0.2185 to -0.1599 |
| 4h | fakeout | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg | trend | 7222 | 7221 | 7010 | 3631/3379/0 | 0.0156 | -0.0246 to 0.0547 | 20 | -0.0299 | -0.0602 to -0.0093 |
| 4h | fvg | range | 4785 | 4781 | 4678 | 2394/2284/0 | -0.0146 | -0.0628 to 0.0318 | 20 | -0.0343 | -0.0547 to -0.0109 |
| 4h | fvg | unknown | 1 | 1 | 1 | 1/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch | trend | 23112 | 23088 | 22990 | 10990/12000/0 | -0.1444 | -0.1611 to -0.1276 | 20 | -0.1694 | -0.1835 to -0.1558 |
| 4h | level_touch | range | 15688 | 15678 | 15614 | 7596/8018/0 | -0.1325 | -0.1525 to -0.1125 | 20 | -0.1716 | -0.1884 to -0.1598 |
| 4h | level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest | trend | 27 | 27 | 25 | 10/15/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest | range | 15 | 15 | 14 | 6/8/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | order_block | trend | 5956 | 5949 | 5917 | 2827/3090/0 | -0.1892 | -0.2254 to -0.1527 | 20 | -0.2168 | -0.2380 to -0.1877 |
| 4h | order_block | range | 3753 | 3748 | 3735 | 1823/1912/0 | -0.1727 | -0.2108 to -0.1343 | 20 | -0.2181 | -0.2442 to -0.1902 |
| 4h | order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | sweep | trend | 13113 | 13086 | 12963 | 6100/6863/0 | -0.1613 | -0.1874 to -0.1346 | 20 | -0.1437 | -0.1553 to -0.1314 |
| 4h | sweep | range | 8452 | 8434 | 8375 | 4080/4295/0 | -0.1225 | -0.1579 to -0.0885 | 20 | -0.1432 | -0.1643 to -0.1238 |
| 4h | sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | order_block+sweep | trend | 2068 | 2062 | 2041 | 1074/967/0 | -0.0304 | -0.0957 to 0.0346 | 20 | -0.1393 | -0.1722 to -0.1054 |
| 4h | order_block+sweep | range | 1392 | 1392 | 1383 | 640/743/0 | -0.1736 | -0.2480 to -0.0980 | 20 | -0.1398 | -0.1839 to -0.0818 |
| 4h | order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+order_block | trend | 936 | 932 | 924 | 409/515/0 | -0.2584 | -0.3424 to -0.1712 | 20 | -0.2536 | -0.3343 to -0.1913 |
| 4h | channel_touch+order_block | range | 625 | 624 | 624 | 283/341/0 | -0.2721 | -0.3795 to -0.1587 | 20 | -0.2135 | -0.2857 to -0.1314 |
| 4h | channel_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+order_block+sweep | trend | 274 | 274 | 273 | 111/162/0 | -0.3091 | -0.4782 to -0.1342 | 20 | -0.1697 | -0.2701 to -0.0385 |
| 4h | channel_touch+order_block+sweep | range | 239 | 239 | 238 | 120/118/0 | -0.1236 | -0.3341 to 0.0940 | 20 | -0.1562 | -0.2699 to 0.0060 |
| 4h | channel_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+sweep | trend | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+sweep | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout | trend | 297 | 297 | 297 | 119/178/0 | -0.3862 | -0.5447 to -0.2296 | 20 | -0.3163 | -0.4198 to -0.2364 |
| 4h | channel_touch+fakeout | range | 184 | 184 | 184 | 77/107/0 | -0.3187 | -0.5135 to -0.1204 | 20 | -0.3401 | -0.4989 to -0.2280 |
| 4h | channel_touch+fakeout | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+level_touch | trend | 21 | 21 | 21 | 9/12/0 | not enough data | not enough data | 1 | -0.3410 | -0.3410 to -0.3410 |
| 4h | channel_touch+fakeout+level_touch | range | 13 | 13 | 13 | 4/9/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+level_touch+order_block | trend | 29 | 29 | 29 | 16/13/0 | not enough data | not enough data | 5 | -0.2844 | -0.4567 to -0.0851 |
| 4h | channel_touch+fakeout+level_touch+order_block | range | 22 | 22 | 22 | 11/11/0 | not enough data | not enough data | 1 | -0.5573 | -0.5573 to -0.5573 |
| 4h | channel_touch+fakeout+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | trend | 42 | 42 | 42 | 23/19/0 | 0.0574 | -0.4203 to 0.5267 | 20 | -0.0671 | -0.3089 to 0.1722 |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | range | 23 | 23 | 22 | 9/13/0 | not enough data | not enough data | 18 | -0.1288 | -0.3464 to 0.1818 |
| 4h | channel_touch+fakeout+level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+level_touch+sweep | trend | 21 | 21 | 21 | 4/17/0 | not enough data | not enough data | 1 | 0.3039 | 0.3039 to 0.3039 |
| 4h | channel_touch+fakeout+level_touch+sweep | range | 5 | 5 | 5 | 4/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+order_block | trend | 189 | 189 | 188 | 80/108/0 | -0.2884 | -0.4875 to -0.0781 | 20 | -0.2524 | -0.4281 to -0.0343 |
| 4h | channel_touch+fakeout+order_block | range | 132 | 132 | 132 | 57/75/0 | -0.2971 | -0.5480 to -0.0511 | 20 | -0.2532 | -0.4776 to -0.0633 |
| 4h | channel_touch+fakeout+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+order_block+sweep | trend | 477 | 476 | 472 | 219/253/0 | -0.1692 | -0.3434 to 0.0052 | 20 | -0.1140 | -0.2051 to -0.0234 |
| 4h | channel_touch+fakeout+order_block+sweep | range | 337 | 336 | 335 | 178/157/0 | 0.0226 | -0.2108 to 0.2618 | 20 | -0.0999 | -0.2084 to 0.0373 |
| 4h | channel_touch+fakeout+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fakeout+sweep | trend | 330 | 330 | 330 | 145/185/0 | -0.2028 | -0.3838 to -0.0173 | 20 | -0.1474 | -0.2768 to -0.0402 |
| 4h | channel_touch+fakeout+sweep | range | 254 | 254 | 254 | 130/124/0 | -0.0441 | -0.2655 to 0.1658 | 20 | -0.1627 | -0.2578 to -0.0220 |
| 4h | channel_touch+fakeout+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg | trend | 230 | 230 | 228 | 108/120/0 | -0.1729 | -0.3415 to 0.0079 | 20 | -0.1653 | -0.2893 to -0.0207 |
| 4h | channel_touch+fvg | range | 108 | 108 | 107 | 47/60/0 | -0.2353 | -0.4821 to 0.0303 | 20 | -0.1362 | -0.3986 to 0.0830 |
| 4h | channel_touch+fvg | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg+level_touch | trend | 142 | 142 | 142 | 61/81/0 | -0.2725 | -0.5067 to -0.0262 | 20 | -0.1761 | -0.3195 to -0.0238 |
| 4h | channel_touch+fvg+level_touch | range | 97 | 97 | 96 | 46/50/0 | -0.1500 | -0.4758 to 0.1644 | 20 | -0.1961 | -0.3987 to 0.0593 |
| 4h | channel_touch+fvg+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg+level_touch+sweep | trend | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg+level_touch+sweep | range | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg+sweep | trend | 4 | 4 | 4 | 2/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg+sweep | range | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+fvg+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch | trend | 4154 | 4150 | 4139 | 1889/2250/0 | -0.2197 | -0.2611 to -0.1776 | 20 | -0.2185 | -0.2386 to -0.1965 |
| 4h | channel_touch+level_touch | range | 2730 | 2730 | 2720 | 1251/1469/0 | -0.2090 | -0.2669 to -0.1505 | 20 | -0.2210 | -0.2561 to -0.1618 |
| 4h | channel_touch+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+neckline_retest | trend | 4 | 4 | 4 | 4/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+neckline_retest | range | 3 | 3 | 3 | 3/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+neckline_retest+order_block | trend | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+neckline_retest+order_block | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+neckline_retest+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+order_block | trend | 741 | 739 | 737 | 343/394/0 | -0.1806 | -0.3051 to -0.0548 | 20 | -0.1672 | -0.2372 to -0.1076 |
| 4h | channel_touch+level_touch+order_block | range | 566 | 566 | 560 | 286/274/0 | -0.0711 | -0.2106 to 0.0676 | 20 | -0.1542 | -0.2699 to 0.0126 |
| 4h | channel_touch+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+order_block+sweep | trend | 16 | 16 | 16 | 5/11/0 | not enough data | not enough data | 1 | -0.2324 | -0.2324 to -0.2324 |
| 4h | channel_touch+level_touch+order_block+sweep | range | 7 | 7 | 7 | 5/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+level_touch+sweep | trend | 85 | 85 | 84 | 45/39/0 | 0.0364 | -0.2089 to 0.2827 | 20 | -0.1617 | -0.3459 to 0.0114 |
| 4h | channel_touch+level_touch+sweep | range | 60 | 60 | 60 | 21/39/0 | -0.3505 | -0.6643 to -0.0308 | 20 | -0.1764 | -0.3771 to 0.0433 |
| 4h | channel_touch+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+neckline_retest | trend | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+neckline_retest | range | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | channel_touch+sweep | trend | 1680 | 1680 | 1671 | 741/930/0 | -0.2147 | -0.2945 to -0.1351 | 20 | -0.1887 | -0.2277 to -0.1503 |
| 4h | channel_touch+sweep | range | 1013 | 1013 | 1012 | 472/540/0 | -0.1795 | -0.2663 to -0.0841 | 20 | -0.1888 | -0.2390 to -0.1172 |
| 4h | channel_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout+level_touch | trend | 145 | 145 | 145 | 59/86/0 | -0.3369 | -0.5610 to -0.0997 | 20 | -0.2268 | -0.3365 to -0.0942 |
| 4h | fakeout+level_touch | range | 83 | 83 | 83 | 43/40/0 | -0.1519 | -0.4142 to 0.1280 | 19 | -0.2440 | -0.4682 to -0.0522 |
| 4h | fakeout+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout+level_touch+order_block | trend | 253 | 253 | 252 | 108/144/0 | -0.2615 | -0.4384 to -0.0780 | 20 | -0.2007 | -0.3379 to -0.0843 |
| 4h | fakeout+level_touch+order_block | range | 145 | 145 | 144 | 64/80/0 | -0.2319 | -0.4661 to 0.0130 | 20 | -0.1919 | -0.3572 to -0.0124 |
| 4h | fakeout+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout+level_touch+order_block+sweep | trend | 223 | 222 | 221 | 103/118/0 | -0.1392 | -0.3371 to 0.0703 | 20 | -0.0934 | -0.1933 to 0.0102 |
| 4h | fakeout+level_touch+order_block+sweep | range | 148 | 148 | 147 | 65/82/0 | -0.2409 | -0.4410 to -0.0320 | 20 | -0.0794 | -0.2490 to 0.0424 |
| 4h | fakeout+level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout+level_touch+sweep | trend | 46 | 46 | 46 | 19/27/0 | -0.2022 | -0.7068 to 0.3551 | 20 | -0.1455 | -0.4153 to 0.0727 |
| 4h | fakeout+level_touch+sweep | range | 32 | 32 | 32 | 13/19/0 | -0.1448 | -0.7255 to 0.4576 | 17 | -0.1460 | -0.3555 to 0.1138 |
| 4h | fakeout+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout+order_block | trend | 1954 | 1952 | 1945 | 944/1001/0 | -0.1440 | -0.2121 to -0.0733 | 20 | -0.2002 | -0.2461 to -0.1599 |
| 4h | fakeout+order_block | range | 1342 | 1342 | 1339 | 654/685/0 | -0.1494 | -0.2241 to -0.0735 | 20 | -0.2180 | -0.2599 to -0.1448 |
| 4h | fakeout+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout+order_block+sweep | trend | 3171 | 3148 | 3131 | 1537/1594/0 | -0.0709 | -0.1409 to 0.0007 | 20 | -0.0978 | -0.1447 to -0.0578 |
| 4h | fakeout+order_block+sweep | range | 2108 | 2099 | 2073 | 971/1102/0 | -0.1370 | -0.2141 to -0.0574 | 20 | -0.0980 | -0.1355 to -0.0647 |
| 4h | fakeout+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fakeout+sweep | trend | 2828 | 2822 | 2784 | 1392/1392/0 | -0.0491 | -0.1188 to 0.0215 | 20 | -0.0931 | -0.1265 to -0.0633 |
| 4h | fakeout+sweep | range | 1904 | 1898 | 1884 | 984/900/0 | -0.0168 | -0.0905 to 0.0580 | 20 | -0.0913 | -0.1451 to -0.0540 |
| 4h | fakeout+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch | trend | 5633 | 5629 | 5567 | 2852/2715/0 | -0.0351 | -0.0835 to 0.0139 | 20 | -0.0994 | -0.1296 to -0.0705 |
| 4h | fvg+level_touch | range | 3632 | 3630 | 3587 | 1801/1786/0 | -0.0603 | -0.1221 to 0.0006 | 20 | -0.0946 | -0.1223 to -0.0598 |
| 4h | fvg+level_touch | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+neckline_retest | trend | 3 | 3 | 3 | 0/3/0 | not enough data | not enough data | 1 | -0.1164 | -0.1164 to -0.1164 |
| 4h | fvg+level_touch+neckline_retest | range | 6 | 6 | 6 | 0/6/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+neckline_retest+sweep | trend | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+neckline_retest+sweep | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+order_block | trend | 2 | 2 | 2 | 1/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+order_block | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+level_touch+sweep | trend | 35 | 35 | 35 | 12/23/0 | -0.3533 | -0.6597 to -0.0349 | 18 | -0.0377 | -0.3034 to 0.2485 |
| 4h | fvg+level_touch+sweep | range | 18 | 18 | 18 | 6/12/0 | not enough data | not enough data | 7 | -0.2112 | -0.3893 to 0.0108 |
| 4h | fvg+level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+neckline_retest | trend | 14 | 14 | 14 | 6/8/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+neckline_retest | range | 8 | 8 | 8 | 6/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+neckline_retest+sweep | trend | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+neckline_retest+sweep | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | fvg+neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest | trend | 5 | 5 | 5 | 1/4/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest+order_block | trend | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest+order_block | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest+sweep | trend | 1 | 1 | 1 | 0/1/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest+sweep | range | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+order_block | trend | 4722 | 4714 | 4702 | 2301/2401/0 | -0.1178 | -0.1653 to -0.0683 | 20 | -0.1530 | -0.1999 to -0.1058 |
| 4h | level_touch+order_block | range | 3047 | 3041 | 3029 | 1583/1446/0 | -0.0582 | -0.1134 to -0.0021 | 20 | -0.1522 | -0.1875 to -0.1191 |
| 4h | level_touch+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+order_block+sweep | trend | 47 | 45 | 45 | 23/22/0 | 0.0040 | -0.4186 to 0.4391 | 20 | -0.1383 | -0.3123 to -0.0026 |
| 4h | level_touch+order_block+sweep | range | 40 | 40 | 40 | 21/19/0 | -0.1137 | -0.5057 to 0.2693 | 19 | -0.1681 | -0.4867 to 0.1728 |
| 4h | level_touch+order_block+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | level_touch+sweep | trend | 436 | 436 | 434 | 193/241/0 | -0.1944 | -0.3560 to -0.0280 | 20 | -0.1352 | -0.2193 to -0.0517 |
| 4h | level_touch+sweep | range | 215 | 215 | 215 | 96/119/0 | -0.1864 | -0.3492 to -0.0093 | 20 | -0.1401 | -0.2338 to -0.0303 |
| 4h | level_touch+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest+order_block | trend | 10 | 10 | 9 | 1/8/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest+order_block | range | 2 | 2 | 2 | 0/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest+order_block | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest+sweep | trend | 7 | 7 | 7 | 2/5/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest+sweep | range | 6 | 6 | 6 | 4/2/0 | not enough data | not enough data | 0 | not enough data | not enough data |
| 4h | neckline_retest+sweep | unknown | 0 | 0 | 0 | 0/0/0 | not enough data | not enough data | 0 | not enough data | not enough data |
