# Confluence study: DEV and reused VALIDATION

These are descriptive results from DEV (2020-12-01 through 2024-03-31)
and reused VALIDATION (2024-04-01 through 2026-06-30). TEST remains sealed;
no TEST bars were read and no TEST verdict is made.

- Sealed manifest canonical SHA-256: `f05e5a1c0165c50d8f8267ffccaa9736ea9d0620f044481ccd2341b7cfeee65d`
- Dataset manifest canonical SHA-256: `301e6e872f6e90c0846aca17376d96ae20a10a732822c49d0c37f40daa1497fb`
- Archive snapshot SHA-256: `e7cd4ec524ad4b96b8478292fd9398bc6b8b9fa69be0c8d4a4d7f925188d89b1`
- Study code commit: `40ed1357bd18aea81c700437e5061526b3a38c0b`
- Universe: 15 Binance USDT spot symbols listed with first and last archived
  minutes in `dataset-manifest.json`. Coverage of delisted symbols is not
  independently established; these results describe the supplied archive.
- One fixed configuration was used. Entry, exit, 25 bps cost, eight-day
  purge and gap, and all decision rules are in `PREREG.md`. The 10,000
  bootstrap draws cluster events by their UTC decision week; the synthetic
  baseline uses 20 fixed seeds and five-hour moving blocks.
- Incomplete minutes and hours are excluded from aggregate bars; missing
  outcome bars are unknown. The existing event detectors can carry state
  across missing bars, so an event sequence can span a gap in observed bars.
- The pre-test snapshot is pinned above. The TEST registry entry and any
  eventual TEST data acquisition and look are separate work.

# Confluence study: dev

DEV and reused VALIDATION are descriptive; no TEST verdict is made.

UTC-week bootstrap: 10000 resamples, seed 9258. Synthetic baseline: 20 seeds, five 1h bars per block. Primary family: 8 bucket × timeframe cells; luck line |t| = 1.7834.

Hit rates are the shares of closed trades reaching T1 and T2.

Outcome counts: closed=830262, invalid_risk=10, missing_bar=3061, tiny_risk=1290

## primary triggers

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 65989 | -0.1953 | -0.2180 to -0.1738 | 0.4831 | 0.2435 |
| 1h | B1 | 26368 | -0.2225 | -0.2641 to -0.1844 | 0.4651 | 0.2316 |
| 1h | B2 | 399015 | -0.2710 | -0.2893 to -0.2521 | 0.4711 | 0.2374 |
| 1h | B3 | 172563 | -0.2713 | -0.2961 to -0.2464 | 0.4695 | 0.2383 |
| 1h | B3 − B0 | — | -0.0760 | -0.1084 to -0.0433 | — | — |
| 4h | B0 | 13041 | -0.0993 | -0.1321 to -0.0685 | 0.4770 | 0.2514 |
| 4h | B1 | 5369 | -0.1477 | -0.2195 to -0.0773 | 0.4558 | 0.2270 |
| 4h | B2 | 98103 | -0.1374 | -0.1599 to -0.1152 | 0.4756 | 0.2448 |
| 4h | B3 | 41748 | -0.1447 | -0.1816 to -0.1082 | 0.4725 | 0.2491 |
| 4h | B3 − B0 | — | -0.0454 | -0.0971 to 0.0070 | — | — |

1h: 17 events have unknown trend_structure_1d or zone context.
1h B3: t=-103.8207.
4h: 1 events have unknown trend_structure_1d or zone context.
4h B3: t=-27.5471.

Synthetic null baseline (mean net R across available seeds):

| tf | bucket | seeds | mean | p5 | p95 |
|---|---|---:|---:|---:|---:|
| 1h | B0 | 20 | -0.2772 | -0.2865 | -0.2650 |
| 1h | B1 | 20 | -0.2728 | -0.2882 | -0.2515 |
| 1h | B2 | 20 | -0.2674 | -0.2753 | -0.2583 |
| 1h | B3 | 20 | -0.2670 | -0.2751 | -0.2552 |
| 4h | B0 | 20 | -0.1659 | -0.1798 | -0.1471 |
| 4h | B1 | 20 | -0.1488 | -0.1900 | -0.1188 |
| 4h | B2 | 20 | -0.1566 | -0.1665 | -0.1401 |
| 4h | B3 | 20 | -0.1590 | -0.1765 | -0.1409 |

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 45622 | -0.2135 | -0.2487 to -0.1788 | 0.4806 | 0.2382 |
| 1h | B1 | 30218 | -0.2053 | -0.2531 to -0.1602 | 0.4695 | 0.2391 |
| 1h | B2 | 366466 | -0.2758 | -0.2963 to -0.2556 | 0.4698 | 0.2353 |
| 1h | B3 | 198404 | -0.2655 | -0.2973 to -0.2331 | 0.4721 | 0.2415 |
| 1h | B3 − B0 | — | -0.0520 | -0.1020 to -0.0022 | — | — |
| 4h | B0 | 9289 | -0.1329 | -0.1806 to -0.0851 | 0.4683 | 0.2365 |
| 4h | B1 | 6224 | -0.1078 | -0.1926 to -0.0239 | 0.4663 | 0.2463 |
| 4h | B2 | 91477 | -0.1484 | -0.1760 to -0.1207 | 0.4719 | 0.2412 |
| 4h | B3 | 47197 | -0.1245 | -0.1709 to -0.0771 | 0.4796 | 0.2553 |
| 4h | B3 − B0 | — | 0.0085 | -0.0648 to 0.0807 | — | — |

1h: 23572 events have unknown trend_sma_1d or zone context.
4h: 4212 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 74584 | -0.1836 | -0.2042 to -0.1653 | 0.4830 | 0.2446 |
| 1h | B1 | 15813 | -0.2857 | -0.3362 to -0.2344 | 0.4551 | 0.2200 |
| 1h | B2 | 422221 | -0.2695 | -0.2878 to -0.2517 | 0.4700 | 0.2366 |
| 1h | B3 | 149239 | -0.2756 | -0.3030 to -0.2484 | 0.4723 | 0.2406 |
| 1h | B3 − B0 | — | -0.0920 | -0.1246 to -0.0585 | — | — |
| 4h | B0 | 14768 | -0.0953 | -0.1249 to -0.0667 | 0.4784 | 0.2501 |
| 4h | B1 | 3314 | -0.1982 | -0.2838 to -0.1124 | 0.4378 | 0.2124 |
| 4h | B2 | 102426 | -0.1422 | -0.1626 to -0.1213 | 0.4732 | 0.2463 |
| 4h | B3 | 37409 | -0.1328 | -0.1769 to -0.0884 | 0.4785 | 0.2454 |
| 4h | B3 − B0 | — | -0.0375 | -0.0900 to 0.0148 | — | — |

1h: 2097 events have unknown trend_structure_1w or zone context.
4h: 345 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 14134 | -0.2677 | -0.3135 to -0.2229 | 0.4798 | 0.2319 |
| 1h | B1 | 9692 | -0.3052 | -0.3762 to -0.2353 | 0.4524 | 0.2317 |
| 1h | B2 | 259696 | -0.3025 | -0.3262 to -0.2795 | 0.4693 | 0.2352 |
| 1h | B3 | 138735 | -0.2952 | -0.3304 to -0.2592 | 0.4730 | 0.2396 |
| 1h | B3 − B0 | — | -0.0275 | -0.0860 to 0.0322 | — | — |
| 4h | B0 | 3308 | -0.1351 | -0.2091 to -0.0570 | 0.4810 | 0.2379 |
| 4h | B1 | 2078 | -0.1766 | -0.2813 to -0.0691 | 0.4466 | 0.2228 |
| 4h | B2 | 67613 | -0.1561 | -0.1853 to -0.1262 | 0.4746 | 0.2437 |
| 4h | B3 | 34696 | -0.1434 | -0.1996 to -0.0853 | 0.4785 | 0.2465 |
| 4h | B3 − B0 | — | -0.0084 | -0.1149 to 0.0972 | — | — |

1h: 243279 events have unknown trend_sma_1w or zone context.
4h: 51648 events have unknown trend_sma_1w or zone context.

## secondary patterns

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 622 | -0.0766 | -0.1624 to 0.0069 | 0.4904 | 0.2347 |
| 1h | B1 | 258 | -0.0359 | -0.1753 to 0.1080 | 0.5194 | 0.2519 |
| 1h | B2 | 4016 | -0.1618 | -0.2038 to -0.1192 | 0.4582 | 0.2092 |
| 1h | B3 | 1822 | -0.1181 | -0.1757 to -0.0615 | 0.4742 | 0.2322 |
| 1h | B3 − B0 | — | -0.0415 | -0.1414 to 0.0582 | — | — |
| 4h | B0 | 131 | -0.1202 | -0.3101 to 0.0797 | 0.4733 | 0.2214 |
| 4h | B1 | 56 | -0.1058 | -0.3554 to 0.1254 | 0.4821 | 0.1964 |
| 4h | B2 | 814 | -0.1596 | -0.2506 to -0.0677 | 0.4484 | 0.2248 |
| 4h | B3 | 329 | -0.1087 | -0.2306 to 0.0117 | 0.4590 | 0.2462 |
| 4h | B3 − B0 | — | 0.0115 | -0.2369 to 0.2436 | — | — |

1h: 0 events have unknown trend_structure_1d or zone context.
4h: 0 events have unknown trend_structure_1d or zone context.

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 400 | -0.0649 | -0.1579 to 0.0260 | 0.4975 | 0.2250 |
| 1h | B1 | 335 | -0.0793 | -0.2075 to 0.0419 | 0.4985 | 0.2358 |
| 1h | B2 | 3759 | -0.1655 | -0.2107 to -0.1198 | 0.4544 | 0.2075 |
| 1h | B3 | 2030 | -0.1251 | -0.1888 to -0.0594 | 0.4754 | 0.2296 |
| 1h | B3 − B0 | — | -0.0602 | -0.1736 to 0.0573 | — | — |
| 4h | B0 | 65 | -0.1734 | -0.3980 to 0.0517 | 0.4769 | 0.1846 |
| 4h | B1 | 85 | -0.0670 | -0.3018 to 0.1404 | 0.4824 | 0.2235 |
| 4h | B2 | 698 | -0.1865 | -0.2760 to -0.0920 | 0.4398 | 0.2092 |
| 4h | B3 | 430 | -0.0734 | -0.1996 to 0.0549 | 0.4721 | 0.2674 |
| 4h | B3 − B0 | — | 0.1001 | -0.1669 to 0.3628 | — | — |

1h: 202 events have unknown trend_sma_1d or zone context.
4h: 55 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 678 | -0.0198 | -0.0932 to 0.0498 | 0.5221 | 0.2493 |
| 1h | B1 | 174 | -0.2306 | -0.3896 to -0.0688 | 0.4195 | 0.1954 |
| 1h | B2 | 4279 | -0.1415 | -0.1820 to -0.1011 | 0.4651 | 0.2180 |
| 1h | B3 | 1556 | -0.1663 | -0.2335 to -0.0989 | 0.4582 | 0.2121 |
| 1h | B3 − B0 | — | -0.1465 | -0.2430 to -0.0508 | — | — |
| 4h | B0 | 153 | -0.1161 | -0.2781 to 0.0350 | 0.4771 | 0.2092 |
| 4h | B1 | 34 | -0.1149 | -0.5191 to 0.2828 | 0.4706 | 0.2353 |
| 4h | B2 | 859 | -0.1773 | -0.2611 to -0.0919 | 0.4342 | 0.2154 |
| 4h | B3 | 283 | -0.0521 | -0.1940 to 0.0909 | 0.5018 | 0.2756 |
| 4h | B3 − B0 | — | 0.0640 | -0.1382 to 0.2786 | — | — |

1h: 31 events have unknown trend_structure_1w or zone context.
4h: 1 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 139 | -0.1017 | -0.2733 to 0.0560 | 0.4964 | 0.1799 |
| 1h | B1 | 108 | -0.2371 | -0.4428 to -0.0278 | 0.4352 | 0.1759 |
| 1h | B2 | 2875 | -0.1817 | -0.2299 to -0.1359 | 0.4515 | 0.2042 |
| 1h | B3 | 1618 | -0.1440 | -0.2266 to -0.0642 | 0.4642 | 0.2163 |
| 1h | B3 − B0 | — | -0.0424 | -0.2179 to 0.1477 | — | — |
| 4h | B0 | 31 | -0.2100 | -0.5840 to 0.1279 | 0.4194 | 0.1935 |
| 4h | B1 | 16 | -0.1339 | -0.7033 to 0.4645 | 0.4375 | 0.3125 |
| 4h | B2 | 597 | -0.1813 | -0.2908 to -0.0667 | 0.4389 | 0.2345 |
| 4h | B3 | 276 | -0.0673 | -0.2204 to 0.0934 | 0.4855 | 0.2572 |
| 4h | B3 − B0 | — | 0.1427 | -0.2565 to 0.5753 | — | — |

1h: 1996 events have unknown trend_sma_1w or zone context.
4h: 424 events have unknown trend_sma_1w or zone context.


# Confluence study: validation

VALIDATION is reused by earlier single-evidence studies.

DEV and reused VALIDATION are descriptive; no TEST verdict is made.

UTC-week bootstrap: 10000 resamples, seed 9258. Synthetic baseline: 20 seeds, five 1h bars per block. Primary family: 8 bucket × timeframe cells; luck line |t| = 1.7834.

Hit rates are the shares of closed trades reaching T1 and T2.

Outcome counts: closed=732294, invalid_risk=15, tiny_risk=1252

## primary triggers

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 77092 | -0.3014 | -0.3242 to -0.2802 | 0.4796 | 0.2441 |
| 1h | B1 | 32454 | -0.3003 | -0.3411 to -0.2604 | 0.4722 | 0.2390 |
| 1h | B2 | 341184 | -0.3337 | -0.3515 to -0.3163 | 0.4715 | 0.2404 |
| 1h | B3 | 140803 | -0.3215 | -0.3543 to -0.2885 | 0.4763 | 0.2467 |
| 1h | B3 − B0 | — | -0.0201 | -0.0594 to 0.0203 | — | — |
| 4h | B0 | 16677 | -0.1534 | -0.1903 to -0.1163 | 0.4726 | 0.2429 |
| 4h | B1 | 7027 | -0.1537 | -0.2100 to -0.0975 | 0.4653 | 0.2406 |
| 4h | B2 | 78493 | -0.1651 | -0.1916 to -0.1396 | 0.4769 | 0.2485 |
| 4h | B3 | 31793 | -0.1584 | -0.2138 to -0.1020 | 0.4800 | 0.2559 |
| 4h | B3 − B0 | — | -0.0050 | -0.0754 to 0.0643 | — | — |

1h: 21 events have unknown trend_structure_1d or zone context.
1h B3: t=-109.6560.
4h: 1 events have unknown trend_structure_1d or zone context.
4h B3: t=-26.1554.

Synthetic null baseline (mean net R across available seeds):

| tf | bucket | seeds | mean | p5 | p95 |
|---|---|---:|---:|---:|---:|
| 1h | B0 | 20 | -0.3391 | -0.3552 | -0.3224 |
| 1h | B1 | 20 | -0.3266 | -0.3451 | -0.3055 |
| 1h | B2 | 20 | -0.3331 | -0.3418 | -0.3243 |
| 1h | B3 | 20 | -0.3377 | -0.3521 | -0.3284 |
| 4h | B0 | 20 | -0.1902 | -0.2125 | -0.1690 |
| 4h | B1 | 20 | -0.1684 | -0.2167 | -0.1362 |
| 4h | B2 | 20 | -0.1835 | -0.1962 | -0.1681 |
| 4h | B3 | 20 | -0.1860 | -0.2113 | -0.1722 |

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 59776 | -0.3112 | -0.3375 to -0.2847 | 0.4744 | 0.2399 |
| 1h | B1 | 35925 | -0.2815 | -0.3253 to -0.2407 | 0.4824 | 0.2495 |
| 1h | B2 | 314244 | -0.3323 | -0.3533 to -0.3115 | 0.4729 | 0.2400 |
| 1h | B3 | 157748 | -0.3232 | -0.3641 to -0.2838 | 0.4731 | 0.2472 |
| 1h | B3 − B0 | — | -0.0120 | -0.0666 to 0.0401 | — | — |
| 4h | B0 | 13143 | -0.1546 | -0.2015 to -0.1074 | 0.4710 | 0.2410 |
| 4h | B1 | 7662 | -0.1319 | -0.1945 to -0.0721 | 0.4790 | 0.2478 |
| 4h | B2 | 73066 | -0.1659 | -0.1979 to -0.1348 | 0.4771 | 0.2469 |
| 4h | B3 | 35206 | -0.1582 | -0.2208 to -0.0964 | 0.4783 | 0.2572 |
| 4h | B3 − B0 | — | -0.0037 | -0.0948 to 0.0833 | — | — |

1h: 23923 events have unknown trend_sma_1d or zone context.
4h: 4917 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 86557 | -0.3047 | -0.3282 to -0.2819 | 0.4766 | 0.2422 |
| 1h | B1 | 22760 | -0.2894 | -0.3375 to -0.2430 | 0.4798 | 0.2431 |
| 1h | B2 | 355623 | -0.3316 | -0.3508 to -0.3124 | 0.4738 | 0.2437 |
| 1h | B3 | 126364 | -0.3259 | -0.3593 to -0.2937 | 0.4702 | 0.2381 |
| 1h | B3 − B0 | — | -0.0213 | -0.0631 to 0.0192 | — | — |
| 4h | B0 | 18730 | -0.1606 | -0.1965 to -0.1241 | 0.4679 | 0.2404 |
| 4h | B1 | 4937 | -0.1285 | -0.2027 to -0.0547 | 0.4805 | 0.2487 |
| 4h | B2 | 81394 | -0.1631 | -0.1884 to -0.1375 | 0.4789 | 0.2507 |
| 4h | B3 | 28892 | -0.1634 | -0.2218 to -0.1066 | 0.4745 | 0.2504 |
| 4h | B3 − B0 | — | -0.0028 | -0.0780 to 0.0682 | — | — |

1h: 250 events have unknown trend_structure_1w or zone context.
4h: 38 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 26591 | -0.3259 | -0.3653 to -0.2862 | 0.4766 | 0.2385 |
| 1h | B1 | 17760 | -0.2926 | -0.3407 to -0.2478 | 0.5010 | 0.2578 |
| 1h | B2 | 197804 | -0.3442 | -0.3702 to -0.3186 | 0.4685 | 0.2379 |
| 1h | B3 | 94232 | -0.3418 | -0.3879 to -0.2953 | 0.4781 | 0.2427 |
| 1h | B3 − B0 | — | -0.0158 | -0.0832 to 0.0512 | — | — |
| 4h | B0 | 6075 | -0.1663 | -0.2225 to -0.1100 | 0.4731 | 0.2357 |
| 4h | B1 | 3945 | -0.1382 | -0.2225 to -0.0599 | 0.4821 | 0.2441 |
| 4h | B2 | 47308 | -0.1876 | -0.2308 to -0.1449 | 0.4698 | 0.2421 |
| 4h | B3 | 22037 | -0.1590 | -0.2371 to -0.0830 | 0.4812 | 0.2581 |
| 4h | B3 − B0 | — | 0.0073 | -0.1007 to 0.1141 | — | — |

1h: 255628 events have unknown trend_sma_1w or zone context.
4h: 54639 events have unknown trend_sma_1w or zone context.

## secondary patterns

### trend_structure_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 847 | -0.1460 | -0.2362 to -0.0535 | 0.4734 | 0.2078 |
| 1h | B1 | 334 | -0.1443 | -0.2689 to -0.0184 | 0.4431 | 0.2455 |
| 1h | B2 | 3329 | -0.1291 | -0.1763 to -0.0832 | 0.4758 | 0.2241 |
| 1h | B3 | 1333 | -0.0984 | -0.1772 to -0.0193 | 0.4996 | 0.2273 |
| 1h | B3 − B0 | — | 0.0476 | -0.0671 to 0.1649 | — | — |
| 4h | B0 | 102 | -0.2341 | -0.4262 to -0.0369 | 0.4020 | 0.1863 |
| 4h | B1 | 58 | 0.0954 | -0.1794 to 0.3674 | 0.5517 | 0.3103 |
| 4h | B2 | 534 | -0.0913 | -0.2073 to 0.0172 | 0.4794 | 0.2528 |
| 4h | B3 | 212 | -0.1206 | -0.3000 to 0.0495 | 0.4670 | 0.2311 |
| 4h | B3 − B0 | — | 0.1135 | -0.1498 to 0.3647 | — | — |

1h: 0 events have unknown trend_structure_1d or zone context.
4h: 0 events have unknown trend_structure_1d or zone context.

### trend_sma_1d

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 611 | -0.1442 | -0.2422 to -0.0478 | 0.4664 | 0.2029 |
| 1h | B1 | 390 | -0.1797 | -0.3034 to -0.0565 | 0.4410 | 0.2385 |
| 1h | B2 | 3027 | -0.1293 | -0.1811 to -0.0791 | 0.4777 | 0.2177 |
| 1h | B3 | 1501 | -0.1044 | -0.1861 to -0.0254 | 0.4943 | 0.2378 |
| 1h | B3 − B0 | — | 0.0399 | -0.0788 to 0.1529 | — | — |
| 4h | B0 | 69 | -0.0998 | -0.3362 to 0.1366 | 0.4493 | 0.2029 |
| 4h | B1 | 68 | -0.1093 | -0.3699 to 0.1517 | 0.4706 | 0.2500 |
| 4h | B2 | 466 | -0.1176 | -0.2449 to 0.0045 | 0.4592 | 0.2446 |
| 4h | B3 | 263 | -0.0633 | -0.2506 to 0.1115 | 0.5057 | 0.2548 |
| 4h | B3 − B0 | — | 0.0365 | -0.2737 to 0.3420 | — | — |

1h: 314 events have unknown trend_sma_1d or zone context.
4h: 40 events have unknown trend_sma_1d or zone context.

### trend_structure_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 931 | -0.1433 | -0.2285 to -0.0560 | 0.4672 | 0.2127 |
| 1h | B1 | 240 | -0.1604 | -0.3129 to -0.0090 | 0.4542 | 0.2375 |
| 1h | B2 | 3455 | -0.1317 | -0.1774 to -0.0857 | 0.4744 | 0.2237 |
| 1h | B3 | 1207 | -0.0880 | -0.1720 to -0.0082 | 0.5062 | 0.2287 |
| 1h | B3 − B0 | — | 0.0553 | -0.0579 to 0.1670 | — | — |
| 4h | B0 | 125 | -0.1316 | -0.3305 to 0.0697 | 0.4560 | 0.2320 |
| 4h | B1 | 35 | -0.0540 | -0.4007 to 0.2816 | 0.4571 | 0.2286 |
| 4h | B2 | 539 | -0.1125 | -0.2293 to 0.0026 | 0.4712 | 0.2523 |
| 4h | B3 | 207 | -0.0661 | -0.2528 to 0.1156 | 0.4879 | 0.2319 |
| 4h | B3 − B0 | — | 0.0655 | -0.2057 to 0.3260 | — | — |

1h: 10 events have unknown trend_structure_1w or zone context.
4h: 0 events have unknown trend_structure_1w or zone context.

### trend_sma_1w

| tf | bucket | n | mean net R | 95% CI | T1 hit | T2 hit |
|---|---|---:|---:|---|---:|---:|
| 1h | B0 | 294 | -0.1407 | -0.3022 to 0.0122 | 0.4388 | 0.2279 |
| 1h | B1 | 220 | -0.0910 | -0.2589 to 0.0723 | 0.4864 | 0.2636 |
| 1h | B2 | 1949 | -0.1814 | -0.2451 to -0.1165 | 0.4546 | 0.2083 |
| 1h | B3 | 968 | -0.0759 | -0.1822 to 0.0233 | 0.5072 | 0.2314 |
| 1h | B3 − B0 | — | 0.0648 | -0.1183 to 0.2482 | — | — |
| 4h | B0 | 31 | -0.2736 | -0.5741 to 0.0565 | 0.4194 | 0.0968 |
| 4h | B1 | 26 | -0.4448 | -0.7764 to -0.0503 | 0.3077 | 0.1154 |
| 4h | B2 | 318 | -0.1291 | -0.2919 to 0.0285 | 0.4686 | 0.2296 |
| 4h | B3 | 143 | -0.1293 | -0.3270 to 0.0698 | 0.4336 | 0.2657 |
| 4h | B3 − B0 | — | 0.1442 | -0.2420 to 0.4999 | — | — |

1h: 2412 events have unknown trend_sma_1w or zone context.
4h: 388 events have unknown trend_sma_1w or zone context.

