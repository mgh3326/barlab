# Confluence study: DEV and reused VALIDATION

These are descriptive results from DEV (2020-12-01 through 2024-03-31)
and reused VALIDATION (2024-04-01 through 2026-06-30). TEST remains sealed;
no TEST bars were read and no TEST verdict is made. Version 1 results were
withdrawn following review and replaced by the corrected version 2 runs.

- Sealed version 2 manifest canonical SHA-256: `dfb8444d4e77b94284389d181e8995ce9aae851a69492189bc8203fd6c2330ea`
- Previous version 1 manifest canonical SHA-256: `f05e5a1c0165c50d8f8267ffccaa9736ea9d0620f044481ccd2341b7cfeee65d`
- Dataset manifest canonical SHA-256: `301e6e872f6e90c0846aca17376d96ae20a10a732822c49d0c37f40daa1497fb`
- Archive snapshot SHA-256: `e7cd4ec524ad4b96b8478292fd9398bc6b8b9fa69be0c8d4a4d7f925188d89b1`
- Study code commit: `e2e8481852d9a98b2d601e5972410707d6f220b4`
- Universe: 15 Binance USDT spot symbols listed with first and last archived
  minutes in `dataset-manifest.json`. Coverage of delisted symbols is not
  independently established; these results describe the supplied archive.
- One fixed configuration was used. Entry, exit, 25 bps cost, eight-day purge
  and gap, and all decision rules are in `PREREG.md`. Each window uses up to
  400 days of earlier closed bars for causal context only; warmup events and
  outcomes are not counted. No TEST data was used to fit or tune anything.
- Translated control events and their zones are excluded. Missing scheduled
  entry bars and incomplete outcome paths are unknown. The 10,000 bootstrap
  draws cluster events by UTC decision week. The 20 synthetic seeds sample
  moving blocks within contiguous hourly spans, preserving observed gap price
  ratios; blocks are shortened when a span has fewer than five returns.
- Incomplete minutes and hours are excluded from aggregate bars. Existing event
  detectors can carry state across missing bars, so an event sequence can span
  a gap in observed bars.
- The pre-test snapshot is pinned above. The TEST registry entry and any
  eventual TEST data acquisition and look are separate work.

# Confluence study: dev

DEV and reused VALIDATION are descriptive; no TEST verdict is made.

UTC-week bootstrap: 10000 resamples, seed 9258. Synthetic baseline: 20 seeds, five 1h bars per block. Primary family: 8 bucket × timeframe cells; luck line |t| = 1.7834.

Hit rates are the shares of closed trades reaching T1 and T2.

Outcome counts: closed=782507, missing_bar=3104, tiny_risk=1202

## primary triggers

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 57561 | -0.1910 | -0.2139 to -0.1696 | 0.4850 | 0.2486 |
| 1h | B1 | 25357 | -0.2377 | -0.2743 to -0.2043 | 0.4587 | 0.2314 |
| 1h | B2 | 377776 | -0.2743 | -0.2919 to -0.2561 | 0.4722 | 0.2381 |
| 1h | B3 | 164256 | -0.2748 | -0.2996 to -0.2496 | 0.4698 | 0.2386 |
| 1h | B3 − B0 | — | -0.0838 | -0.1157 to -0.0507 | — | — |
| 4h | B0 | 11636 | -0.0995 | -0.1349 to -0.0659 | 0.4801 | 0.2552 |
| 4h | B1 | 5208 | -0.1796 | -0.2430 to -0.1201 | 0.4435 | 0.2225 |
| 4h | B2 | 93129 | -0.1428 | -0.1646 to -0.1214 | 0.4761 | 0.2447 |
| 4h | B3 | 39518 | -0.1563 | -0.1931 to -0.1194 | 0.4702 | 0.2472 |
| 4h | B3 − B0 | — | -0.0568 | -0.1114 to -0.0019 | — | — |

1h: 12 events have unknown trend_structure_1d or zone context.
1h B3: t=-102.4974.
4h: 1 events have unknown trend_structure_1d or zone context.
4h B3: t=-28.9524.

Synthetic null baseline (mean net R across available seeds):

| tf | bucket | seeds | mean | p5 | p95 |
|---|---|---:|---:|---:|---:|
| 1h | B0 | 20 | -0.2657 | -0.2927 | -0.2464 |
| 1h | B1 | 20 | -0.2369 | -0.2679 | -0.2051 |
| 1h | B2 | 20 | -0.2805 | -0.2881 | -0.2714 |
| 1h | B3 | 20 | -0.2745 | -0.2861 | -0.2665 |
| 4h | B0 | 20 | -0.1671 | -0.1889 | -0.1441 |
| 4h | B1 | 20 | -0.1044 | -0.1491 | -0.0575 |
| 4h | B2 | 20 | -0.1633 | -0.1753 | -0.1522 |
| 4h | B3 | 20 | -0.1501 | -0.1650 | -0.1311 |

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 48815 | -0.2023 | -0.2326 to -0.1727 | 0.4824 | 0.2454 |
| 1h | B1 | 32909 | -0.2076 | -0.2470 to -0.1697 | 0.4694 | 0.2408 |
| 1h | B2 | 351818 | -0.2769 | -0.2961 to -0.2578 | 0.4716 | 0.2368 |
| 1h | B3 | 190016 | -0.2700 | -0.3015 to -0.2379 | 0.4714 | 0.2410 |
| 1h | B3 − B0 | — | -0.0678 | -0.1121 to -0.0224 | — | — |
| 4h | B0 | 9890 | -0.1338 | -0.1771 to -0.0906 | 0.4690 | 0.2410 |
| 4h | B1 | 6749 | -0.1114 | -0.1858 to -0.0402 | 0.4676 | 0.2511 |
| 4h | B2 | 87688 | -0.1532 | -0.1798 to -0.1271 | 0.4728 | 0.2409 |
| 4h | B3 | 44928 | -0.1344 | -0.1795 to -0.0895 | 0.4773 | 0.2544 |
| 4h | B3 − B0 | — | -0.0006 | -0.0699 to 0.0685 | — | — |

1h: 1404 events have unknown trend_sma_1d or zone context.
4h: 237 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 56254 | -0.2009 | -0.2261 to -0.1756 | 0.4803 | 0.2464 |
| 1h | B1 | 26420 | -0.2143 | -0.2576 to -0.1744 | 0.4699 | 0.2370 |
| 1h | B2 | 383683 | -0.2788 | -0.2968 to -0.2607 | 0.4709 | 0.2370 |
| 1h | B3 | 158349 | -0.2640 | -0.2891 to -0.2389 | 0.4729 | 0.2412 |
| 1h | B3 − B0 | — | -0.0631 | -0.0986 to -0.0281 | — | — |
| 4h | B0 | 11427 | -0.1168 | -0.1534 to -0.0772 | 0.4720 | 0.2498 |
| 4h | B1 | 5380 | -0.1397 | -0.2194 to -0.0664 | 0.4619 | 0.2359 |
| 4h | B2 | 93712 | -0.1570 | -0.1769 to -0.1365 | 0.4705 | 0.2436 |
| 4h | B3 | 38935 | -0.1223 | -0.1638 to -0.0813 | 0.4837 | 0.2500 |
| 4h | B3 − B0 | — | -0.0055 | -0.0689 to 0.0549 | — | — |

1h: 256 events have unknown trend_structure_1w or zone context.
4h: 38 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 36454 | -0.2096 | -0.2477 to -0.1709 | 0.4845 | 0.2437 |
| 1h | B1 | 30385 | -0.2160 | -0.2590 to -0.1744 | 0.4668 | 0.2398 |
| 1h | B2 | 324213 | -0.2872 | -0.3072 to -0.2668 | 0.4711 | 0.2370 |
| 1h | B3 | 180076 | -0.2719 | -0.3011 to -0.2439 | 0.4718 | 0.2401 |
| 1h | B3 − B0 | — | -0.0623 | -0.1147 to -0.0120 | — | — |
| 4h | B0 | 7511 | -0.1547 | -0.2107 to -0.0961 | 0.4616 | 0.2362 |
| 4h | B1 | 6374 | -0.1135 | -0.1936 to -0.0375 | 0.4691 | 0.2471 |
| 4h | B2 | 81096 | -0.1564 | -0.1813 to -0.1307 | 0.4721 | 0.2441 |
| 4h | B3 | 43727 | -0.1337 | -0.1821 to -0.0866 | 0.4799 | 0.2488 |
| 4h | B3 − B0 | — | 0.0210 | -0.0683 to 0.1048 | — | — |

1h: 54208 events have unknown trend_sma_1w or zone context.
4h: 11028 events have unknown trend_sma_1w or zone context.

## secondary patterns

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 580 | -0.0602 | -0.1498 to 0.0304 | 0.5000 | 0.2345 |
| 1h | B1 | 271 | -0.0707 | -0.2058 to 0.0732 | 0.5055 | 0.2399 |
| 1h | B2 | 4040 | -0.1636 | -0.2046 to -0.1215 | 0.4572 | 0.2089 |
| 1h | B3 | 1829 | -0.1148 | -0.1722 to -0.0584 | 0.4751 | 0.2340 |
| 1h | B3 − B0 | — | -0.0546 | -0.1580 to 0.0483 | — | — |
| 4h | B0 | 123 | -0.1074 | -0.3047 to 0.1020 | 0.4715 | 0.2358 |
| 4h | B1 | 62 | -0.1096 | -0.3326 to 0.0924 | 0.4839 | 0.1774 |
| 4h | B2 | 822 | -0.1618 | -0.2510 to -0.0728 | 0.4477 | 0.2238 |
| 4h | B3 | 326 | -0.1088 | -0.2341 to 0.0162 | 0.4571 | 0.2485 |
| 4h | B3 − B0 | — | -0.0014 | -0.2551 to 0.2464 | — | — |

1h: 0 events have unknown trend_structure_1d or zone context.
4h: 0 events have unknown trend_structure_1d or zone context.

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 445 | -0.0771 | -0.1643 to 0.0111 | 0.4876 | 0.2270 |
| 1h | B1 | 384 | -0.0341 | -0.1524 to 0.0784 | 0.5234 | 0.2474 |
| 1h | B2 | 3817 | -0.1584 | -0.2040 to -0.1140 | 0.4572 | 0.2109 |
| 1h | B3 | 2050 | -0.1309 | -0.1944 to -0.0669 | 0.4727 | 0.2273 |
| 1h | B3 − B0 | — | -0.0537 | -0.1641 to 0.0567 | — | — |
| 4h | B0 | 83 | -0.1700 | -0.3745 to 0.0411 | 0.4819 | 0.1807 |
| 4h | B1 | 101 | -0.0479 | -0.2601 to 0.1506 | 0.4752 | 0.2475 |
| 4h | B2 | 711 | -0.1774 | -0.2717 to -0.0838 | 0.4430 | 0.2138 |
| 4h | B3 | 435 | -0.0924 | -0.2146 to 0.0313 | 0.4644 | 0.2598 |
| 4h | B3 − B0 | — | 0.0776 | -0.1742 to 0.3197 | — | — |

1h: 24 events have unknown trend_sma_1d or zone context.
4h: 3 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 538 | -0.0319 | -0.1068 to 0.0437 | 0.5186 | 0.2416 |
| 1h | B1 | 310 | -0.1136 | -0.2376 to 0.0059 | 0.4742 | 0.2290 |
| 1h | B2 | 4183 | -0.1410 | -0.1821 to -0.0998 | 0.4662 | 0.2171 |
| 1h | B3 | 1686 | -0.1667 | -0.2304 to -0.1045 | 0.4543 | 0.2159 |
| 1h | B3 − B0 | — | -0.1348 | -0.2338 to -0.0370 | — | — |
| 4h | B0 | 114 | -0.1277 | -0.3116 to 0.0632 | 0.4649 | 0.2193 |
| 4h | B1 | 71 | -0.0767 | -0.3384 to 0.1724 | 0.4930 | 0.2113 |
| 4h | B2 | 833 | -0.1846 | -0.2715 to -0.0977 | 0.4310 | 0.2161 |
| 4h | B3 | 315 | -0.0466 | -0.1814 to 0.0913 | 0.5016 | 0.2698 |
| 4h | B3 − B0 | — | 0.0811 | -0.1599 to 0.3182 | — | — |

1h: 3 events have unknown trend_structure_1w or zone context.
4h: 0 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 314 | -0.0339 | -0.1385 to 0.0723 | 0.5191 | 0.2357 |
| 1h | B1 | 359 | -0.0845 | -0.2046 to 0.0286 | 0.4875 | 0.2396 |
| 1h | B2 | 3580 | -0.1652 | -0.2082 to -0.1213 | 0.4581 | 0.2117 |
| 1h | B3 | 2041 | -0.1307 | -0.1992 to -0.0628 | 0.4684 | 0.2215 |
| 1h | B3 − B0 | — | -0.0968 | -0.2263 to 0.0293 | — | — |
| 4h | B0 | 62 | -0.1406 | -0.4112 to 0.1360 | 0.4839 | 0.1935 |
| 4h | B1 | 87 | -0.1282 | -0.3480 to 0.0709 | 0.4483 | 0.2184 |
| 4h | B2 | 713 | -0.1861 | -0.2840 to -0.0884 | 0.4320 | 0.2286 |
| 4h | B3 | 374 | -0.0636 | -0.1921 to 0.0654 | 0.4866 | 0.2487 |
| 4h | B3 − B0 | — | 0.0770 | -0.2404 to 0.3962 | — | — |

1h: 429 events have unknown trend_sma_1w or zone context.
4h: 99 events have unknown trend_sma_1w or zone context.

# Confluence study: validation

VALIDATION is reused by earlier single-evidence studies.

DEV and reused VALIDATION are descriptive; no TEST verdict is made.

UTC-week bootstrap: 10000 resamples, seed 9258. Synthetic baseline: 20 seeds, five 1h bars per block. Primary family: 8 bucket × timeframe cells; luck line |t| = 1.7834.

Hit rates are the shares of closed trades reaching T1 and T2.

Outcome counts: closed=746542, invalid_risk=2, tiny_risk=1177

## primary triggers

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 59211 | -0.3024 | -0.3250 to -0.2807 | 0.4834 | 0.2461 |
| 1h | B1 | 27583 | -0.2864 | -0.3300 to -0.2460 | 0.4800 | 0.2443 |
| 1h | B2 | 361011 | -0.3322 | -0.3490 to -0.3159 | 0.4736 | 0.2422 |
| 1h | B3 | 151760 | -0.3172 | -0.3494 to -0.2858 | 0.4785 | 0.2494 |
| 1h | B3 − B0 | — | -0.0148 | -0.0530 to 0.0245 | — | — |
| 4h | B0 | 13328 | -0.1716 | -0.2041 to -0.1392 | 0.4688 | 0.2402 |
| 4h | B1 | 6088 | -0.1592 | -0.2223 to -0.0978 | 0.4699 | 0.2397 |
| 4h | B2 | 85350 | -0.1682 | -0.1941 to -0.1427 | 0.4770 | 0.2487 |
| 4h | B3 | 35440 | -0.1556 | -0.2076 to -0.1044 | 0.4828 | 0.2579 |
| 4h | B3 − B0 | — | 0.0160 | -0.0496 to 0.0806 | — | — |

1h: 18 events have unknown trend_structure_1d or zone context.
1h B3: t=-112.0827.
4h: 1 events have unknown trend_structure_1d or zone context.
4h B3: t=-27.0547.

Synthetic null baseline (mean net R across available seeds):

| tf | bucket | seeds | mean | p5 | p95 |
|---|---|---:|---:|---:|---:|
| 1h | B0 | 20 | -0.3598 | -0.3772 | -0.3434 |
| 1h | B1 | 20 | -0.3596 | -0.3894 | -0.3325 |
| 1h | B2 | 20 | -0.3482 | -0.3565 | -0.3419 |
| 1h | B3 | 20 | -0.3435 | -0.3508 | -0.3298 |
| 4h | B0 | 20 | -0.1963 | -0.2246 | -0.1749 |
| 4h | B1 | 20 | -0.1967 | -0.2356 | -0.1599 |
| 4h | B2 | 20 | -0.1926 | -0.1991 | -0.1816 |
| 4h | B3 | 20 | -0.1880 | -0.2053 | -0.1696 |

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 53241 | -0.3032 | -0.3321 to -0.2742 | 0.4809 | 0.2421 |
| 1h | B1 | 32392 | -0.2887 | -0.3331 to -0.2476 | 0.4844 | 0.2508 |
| 1h | B2 | 338022 | -0.3327 | -0.3523 to -0.3139 | 0.4739 | 0.2413 |
| 1h | B3 | 174435 | -0.3179 | -0.3557 to -0.2823 | 0.4773 | 0.2503 |
| 1h | B3 − B0 | — | -0.0147 | -0.0666 to 0.0352 | — | — |
| 4h | B0 | 12304 | -0.1804 | -0.2195 to -0.1402 | 0.4644 | 0.2346 |
| 4h | B1 | 6945 | -0.1449 | -0.2110 to -0.0829 | 0.4789 | 0.2492 |
| 4h | B2 | 80519 | -0.1655 | -0.1964 to -0.1358 | 0.4785 | 0.2482 |
| 4h | B3 | 40218 | -0.1622 | -0.2201 to -0.1063 | 0.4790 | 0.2578 |
| 4h | B3 − B0 | — | 0.0182 | -0.0620 to 0.0966 | — | — |

1h: 1493 events have unknown trend_sma_1d or zone context.
4h: 222 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 61206 | -0.3015 | -0.3256 to -0.2783 | 0.4813 | 0.2450 |
| 1h | B1 | 25386 | -0.2884 | -0.3319 to -0.2477 | 0.4843 | 0.2463 |
| 1h | B2 | 366530 | -0.3272 | -0.3458 to -0.3087 | 0.4758 | 0.2460 |
| 1h | B3 | 146241 | -0.3292 | -0.3599 to -0.2989 | 0.4730 | 0.2402 |
| 1h | B3 − B0 | — | -0.0276 | -0.0664 to 0.0115 | — | — |
| 4h | B0 | 13729 | -0.1715 | -0.2066 to -0.1362 | 0.4676 | 0.2380 |
| 4h | B1 | 5659 | -0.1594 | -0.2247 to -0.0929 | 0.4732 | 0.2447 |
| 4h | B2 | 86489 | -0.1657 | -0.1900 to -0.1406 | 0.4794 | 0.2503 |
| 4h | B3 | 34301 | -0.1614 | -0.2156 to -0.1068 | 0.4768 | 0.2541 |
| 4h | B3 − B0 | — | 0.0101 | -0.0632 to 0.0806 | — | — |

1h: 220 events have unknown trend_structure_1w or zone context.
4h: 29 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 53122 | -0.2833 | -0.3100 to -0.2588 | 0.4850 | 0.2495 |
| 1h | B1 | 28627 | -0.3282 | -0.3659 to -0.2934 | 0.4784 | 0.2382 |
| 1h | B2 | 343147 | -0.3224 | -0.3439 to -0.3013 | 0.4741 | 0.2451 |
| 1h | B3 | 158218 | -0.3402 | -0.3742 to -0.3063 | 0.4768 | 0.2434 |
| 1h | B3 − B0 | — | -0.0569 | -0.1007 to -0.0117 | — | — |
| 4h | B0 | 12073 | -0.1608 | -0.2005 to -0.1218 | 0.4721 | 0.2424 |
| 4h | B1 | 6402 | -0.1853 | -0.2415 to -0.1312 | 0.4630 | 0.2338 |
| 4h | B2 | 81028 | -0.1611 | -0.1942 to -0.1277 | 0.4782 | 0.2518 |
| 4h | B3 | 37353 | -0.1702 | -0.2253 to -0.1157 | 0.4803 | 0.2517 |
| 4h | B3 − B0 | — | -0.0094 | -0.0826 to 0.0653 | — | — |

1h: 16476 events have unknown trend_sma_1w or zone context.
4h: 3352 events have unknown trend_sma_1w or zone context.

## secondary patterns

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 617 | -0.1658 | -0.2567 to -0.0706 | 0.4684 | 0.1945 |
| 1h | B1 | 273 | -0.1911 | -0.3315 to -0.0508 | 0.4359 | 0.2381 |
| 1h | B2 | 3530 | -0.1260 | -0.1738 to -0.0802 | 0.4771 | 0.2249 |
| 1h | B3 | 1423 | -0.0940 | -0.1700 to -0.0179 | 0.4968 | 0.2305 |
| 1h | B3 − B0 | — | 0.0717 | -0.0449 to 0.1874 | — | — |
| 4h | B0 | 77 | -0.2355 | -0.4659 to -0.0054 | 0.4156 | 0.1818 |
| 4h | B1 | 48 | 0.1790 | -0.1781 to 0.5234 | 0.5833 | 0.3333 |
| 4h | B2 | 558 | -0.1016 | -0.2131 to 0.0045 | 0.4713 | 0.2491 |
| 4h | B3 | 226 | -0.1055 | -0.2752 to 0.0596 | 0.4735 | 0.2389 |
| 4h | B3 − B0 | — | 0.1300 | -0.1525 to 0.4148 | — | — |

1h: 0 events have unknown trend_structure_1d or zone context.
4h: 0 events have unknown trend_structure_1d or zone context.

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 536 | -0.1284 | -0.2246 to -0.0330 | 0.4851 | 0.2015 |
| 1h | B1 | 333 | -0.2505 | -0.3844 to -0.1115 | 0.4114 | 0.2192 |
| 1h | B2 | 3300 | -0.1240 | -0.1748 to -0.0742 | 0.4770 | 0.2212 |
| 1h | B3 | 1651 | -0.1035 | -0.1799 to -0.0283 | 0.4936 | 0.2368 |
| 1h | B3 − B0 | — | 0.0249 | -0.0966 to 0.1458 | — | — |
| 4h | B0 | 63 | -0.1470 | -0.4070 to 0.1046 | 0.4444 | 0.2063 |
| 4h | B1 | 60 | 0.0315 | -0.2855 to 0.3476 | 0.5333 | 0.2833 |
| 4h | B2 | 497 | -0.1085 | -0.2329 to 0.0096 | 0.4608 | 0.2455 |
| 4h | B3 | 286 | -0.0893 | -0.2653 to 0.0747 | 0.4930 | 0.2483 |
| 4h | B3 − B0 | — | 0.0578 | -0.2500 to 0.3687 | — | — |

1h: 23 events have unknown trend_sma_1d or zone context.
4h: 3 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 608 | -0.1798 | -0.2742 to -0.0798 | 0.4523 | 0.1990 |
| 1h | B1 | 272 | -0.1660 | -0.3065 to -0.0241 | 0.4706 | 0.2243 |
| 1h | B2 | 3503 | -0.1215 | -0.1676 to -0.0751 | 0.4776 | 0.2255 |
| 1h | B3 | 1450 | -0.1056 | -0.1854 to -0.0286 | 0.4952 | 0.2290 |
| 1h | B3 − B0 | — | 0.0742 | -0.0478 to 0.1914 | — | — |
| 4h | B0 | 90 | -0.0955 | -0.3555 to 0.1661 | 0.4667 | 0.2444 |
| 4h | B1 | 35 | -0.0269 | -0.3920 to 0.3213 | 0.5143 | 0.2286 |
| 4h | B2 | 554 | -0.1210 | -0.2367 to -0.0083 | 0.4657 | 0.2491 |
| 4h | B3 | 230 | -0.0586 | -0.2365 to 0.1164 | 0.4870 | 0.2391 |
| 4h | B3 − B0 | — | 0.0369 | -0.2837 to 0.3484 | — | — |

1h: 10 events have unknown trend_structure_1w or zone context.
4h: 0 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 494 | -0.1463 | -0.2556 to -0.0345 | 0.4696 | 0.2085 |
| 1h | B1 | 337 | -0.2210 | -0.3424 to -0.0930 | 0.4332 | 0.2077 |
| 1h | B2 | 3283 | -0.1300 | -0.1821 to -0.0773 | 0.4749 | 0.2248 |
| 1h | B3 | 1545 | -0.0957 | -0.1757 to -0.0172 | 0.4958 | 0.2291 |
| 1h | B3 − B0 | — | 0.0506 | -0.0983 to 0.1934 | — | — |
| 4h | B0 | 72 | -0.0956 | -0.3720 to 0.1723 | 0.4861 | 0.2222 |
| 4h | B1 | 48 | -0.0277 | -0.3689 to 0.3168 | 0.5000 | 0.2708 |
| 4h | B2 | 526 | -0.0778 | -0.1992 to 0.0417 | 0.4886 | 0.2490 |
| 4h | B3 | 238 | -0.1811 | -0.3292 to -0.0347 | 0.4202 | 0.2395 |
| 4h | B3 − B0 | — | -0.0855 | -0.3957 to 0.2261 | — | — |

1h: 184 events have unknown trend_sma_1w or zone context.
4h: 25 events have unknown trend_sma_1w or zone context.
