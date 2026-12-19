# Confluence study pre-registration

## Question and universe

For Binance USDT spot symbols present in the supplied minute-store archive,
do 1h and 4h trigger events whose direction agrees with the higher-timeframe
trend and whose price is inside a higher-timeframe zone earn better net R
than triggers with neither property? The dataset manifest identifies every
symbol, its first and last archived minute, and the archive snapshot. Later
listings enter only when bars exist. The universe is limited to that archive;
it is not a claim about all historical or delisted Binance symbols. Bearish
results are hypothetical directional outcomes, not a claim that spot allows
short selling.

## Events and buckets

The primary triggers are order_block, fvg, fakeout, sweep, level_touch,
channel_touch and neckline_retest. Completed `pattern:<kind>` events are
reported separately as secondary results. Translated control events and their
zones are excluded from both the trigger population and zone context. Events
and context use the existing point-in-time confluence definitions. A bullish event agrees with an `up`
trend and a bearish event agrees with a `down` trend. Other known trend states
are disagreement; missing trend or zone context is unknown and excluded from
the affected comparison, with its count reported.

The primary trend is `trend_structure_1d`: B0 has neither agreement nor a
zone, B1 has agreement only, B2 has a zone only, and B3 has both. Repeat the
same classification as secondary analysis with `trend_sma_1d`,
`trend_structure_1w` and `trend_sma_1w`. `in_htf_zone` uses the existing
higher-timeframe zone definition.

## Entry, exit and cost

Use the same outcome labeller for all events. Enter at the open of the first
scheduled bar whose start is at or after `available_at`; if that bar is missing,
the outcome is unknown rather than delayed. Risk is the absolute difference
between entry and invalidation. Count and exclude zero or invalid risk and
risk below 0.1% of entry. The initial stop is the invalidation price. A stop
is touched by the bar's low for a bullish event or high for a bearish event;
if the bar opens beyond the active stop, exit at that open. T1 is 1R in the
event direction: close half and move the stop to entry. T2 is 2R: close the
remainder. The stop active at the start of a bar takes priority over any
target touched in that bar; a stop moved by T1 becomes active on the next bar.
If neither exit completes the trade, close the remainder at the close of the
48th bar, counting the entry bar. Deduct a 25-basis-point round-trip cost of
entry notional, converted to R using initial risk. Missing bars and incomplete
outcome windows are unknown, excluded and counted; they are never treated as
zero-return trades.

## Windows and isolation

Dates are inclusive in UTC. DEV is 2020-12-01 through 2024-03-31. VALIDATION
is 2024-04-01 through 2026-06-30 and is **reused** by earlier single-evidence
studies. TEST is 2026-07-01 through 2026-12-31 and remains sealed. Do not read
its bars until 2027-01-02 UTC or later, a sealed manifest is present and its
canonical SHA-256 is supplied to `--test-look`. A registry look must also be
recorded by the registry owner before a test evaluation.

At each boundary use an eight-UTC-day purge plus an eight-UTC-day gap, each at
least 48 four-hour bars. For uniform treatment the first eight days and the
last sixteen days of each window do not supply eligible events; an outcome
must remain within its window. For every window, up to 400 days of prior raw
bars provide causal context warmup. A context value at time t uses only bars
closed at or before t, including prior-window history; it never uses a later
bar. Warmup bars produce no counted event or outcome. No parameter or transform
is fitted on TEST data. This policy was fixed before TEST was opened. A missing
minute prevents its aggregate hour from being used; a missing hour prevents
its containing 4h, 1d or 1w bar from being used.

## Estimation and decision

For each timeframe and bucket report the number of closed outcomes, mean
net R, a 95% percentile interval from 10,000 UTC-week cluster bootstrap
resamples, and T1/T2 hit rates. The primary comparison is B3 mean net R minus
B0 mean net R, using the same resampled weeks for both buckets. The bootstrap
interval is undefined if any resample has no observations for a required
bucket. The bootstrap seed is 9258. A synthetic baseline uses the existing five-bar moving-block
price bootstrap separately on each contiguous span of each symbol's 1h bars,
preserving the original across-gap price ratio and never sampling a cross-gap
return into a contiguous hour. It rebuilds higher timeframes and
rerunning the same event and outcome definitions for seeds 925800–925819.
Report its B3 mean distribution and the existing expected-maximum-|t| luck
line over the eight primary bucket × timeframe cells.

Only TEST receives a verdict, separately by timeframe. It is INCONCLUSIVE if
B3 or B0 has fewer than 30 outcomes. Otherwise it is SUPPORTED only if B3 mean
net R is positive and its lower 95% bound exceeds zero, B3 minus B0 is at
least 0.10R and its lower 95% bound exceeds zero, and B3's t statistic is above
the luck line. Otherwise it is NOT_SUPPORTED. Missing or undefined intervals
or t statistics cannot satisfy the support conditions. DEV and reused
VALIDATION describe estimates only, never a verdict.

The tuning budget is at most 12 configurations. The single fixed
configuration above is the only configuration to be run; no search or
post-outcome rule changes are planned. No models or preprocessing are fitted.

## DEV-only evidence combinations (hk 9338)

Use the same Binance USDT spot archive, DEV dates, warmup, eligibility gap and
purge, 1h and 4h timeframes, outcome labeller and 25 bps round-trip cost.
The combination runner reads only DEV and its causal warmup bars. This
appendix has no effect on the original sealed study's rules.

Each eligible primary evidence event is one candidate, even if its outcome
cannot be scored. For each candidate, use the set of distinct primary evidence
types including its own. A peer must have the same market, symbol, timeframe,
direction and confirming bar (`decision_at`, zero bars before or after).
It must be available at or before the candidate's `available_at`, and its closed
price interval must overlap the candidate's closed interval directly, including
a shared boundary. Missing intervals provide no links. Controls and secondary
patterns supply neither candidates nor evidence. Multiple events on the same
bar can each be candidates and can share an entry. Keep each candidate's own
invalidation and exit. This is an event-level comparison with no portfolio
position limits or trade deduplication.

Compare exact sets. Report all seven singletons, OB+sweep, OB+channel,
OB+sweep+channel and FVG+sweep, and any other exact sets observed in real DEV.
OB means `order_block` and channel means `channel_touch`. A singleton has no
other matched type. A combination cell pools candidates anchored by any of
its member types, so its mix of entry events can differ from that of a
singleton. Report separately by timeframe and by `trend_structure_1d` at
the confirming close. Both `up` and `down` are trend, `range` is range,
and missing or unrecognized values are unknown. Keep unknown rows visible.

Count candidates, entered trades and closed trades. A trade entered if the
scheduled entry was present and passed the labeller's risk checks, even if
later data are incomplete. Among closed trades, classify strictly positive,
negative and exactly zero net R as wins, losses and breakevens. Report average
net R and a 95% percentile interval for cells with at least 30 closed trades.
Resample occupied UTC decision weeks within each cell as whole clusters,
with 10,000 draws and seed 9258. An interval requires at least two weeks.
Report insufficient data explicitly.

For the same cells, run the existing five-hour-block synthetic baseline with
all seeds 925800–925819 and the identical candidate, regime and exit rules.
Report the equal-weight mean and 5th/95th percentiles of seed-level net R
means, with the count of seeds meeting the same 30-closed-trade threshold.
The DEV study is descriptive and does not select a setup or issue a verdict.

## DEV-only rule entries and exits (hk 9340)

Reuse hk 9338's archive, eligibility, exact sets, regimes, null seeds and
statistics. Keep all primary events in the candidate counts. Apply the new
trade model only to candidates anchored by OB, FVG or sweep. Other evidence
still contributes to exact sets. All archived inputs must be DEV or warmup.

For a long OB or FVG, place 25%, 25% and 50% of planned units at the near
edge, midpoint and far edge, starting on the bar after the signal closes.
Use the OB candle's wick or the FVG's far edge as the common stop. T1 is the
highest high in the two-bar OB formation or three-bar FVG formation. For a
sweep enter at the reclaim close, with the sweep wick as stop. T1 is the
closest confirmed opposite swing level strictly beyond entry. Use the
existing sweep events, including horizontal-level sweeps, which represent
zones of prior confirmed swings. Mirror all prices for shorts.

Use the existing strict pivot definition. T2 is the closest confirmed
opposite swing level strictly beyond T1, known when the signal closes. If
T2 is unavailable, manage the remainder with the moved stop and deadline.
If a sweep has no T1, leave it unscored. Require strictly positive planned
risk and at least 1.5 gross R to T1 using the full-fill weighted entry.
Size the full order for 1% planned risk. Measure partial positions against
the same full-order risk and charge 25 bps of filled entry notional.

On a bar with both stop and target touches, execute the active stop first.
For a working ladder, count limits reached on the way to the initial stop,
including the coincident FVG far-edge fill, and stop them at that level.
A bar that adds a limit fill can stop the position but cannot take profit.
At T1 exit half the filled units and cancel the unfilled limits. The stop
moves to the weighted filled entry starting on the following bar. T2 can
execute on the T1 bar if the initial stop was untouched. Fill at quoted
levels on threshold touches. Use hk 9338's 48 bars following the signal
close for entry and management, including for sweeps. At the deadline close
any remainder at the bar close and expire outstanding orders. A missing
bar before resolution leaves the outcome unscored.

Report skipped-by-R counts and per-level touches that filled as a fraction
of posted split orders in each cell. Sweep entries are excluded from the
split-order denominator. Pair each result with the published hk 9338 cell,
which used a different entry, exit and anchor mix. The comparison is
descriptive and makes no setup selection or verdict.

## DEV-only RSI divergence on confirmed swings (hk 9353)

Use the same Binance USDT spot archive, DEV dates (2020-12-01 through
2024-03-31), up to 400 days of prior causal warmup bars, eligibility gap and
purge, 1h and 4h timeframes, shared outcome labeller, risk checks, 48-bar
horizon and 25 bps round-trip cost as the original study. Only DEV bars and
their causal warmup are read; sealed windows are untouched.

The swing definition is the existing strict pivot with two bars on each side.
Consecutive confirmed swings of the same kind are adjacent pivots of that kind
(highs among highs, lows among lows) in the same symbol and timeframe. A pivot
is confirmed at the close of its second right-side bar. RSI14 is Wilder's
smoothed RSI on the timeframe closes: average gain and loss over the first 14
changes seed the series, then each average is updated as
`(previous * 13 + current) / 14`. It is read at the close of the swing bar
(not the confirmation bar). A swing before 14 changes has no RSI14. If the
average loss is zero, RSI14 is 100 when the average gain is positive and 50
when both averages are zero.

A bearish divergence is a swing high whose price is above the previous swing
high while its RSI14 is below the previous swing high's RSI14. A bullish
divergence is a swing low whose price is below the previous swing low while
its RSI14 is above the previous swing low's RSI14. Both swings must have an
RSI14. Each divergence event is one candidate, dated and available at the
close of swing 2's confirmation bar. Direction fades the prior move: bearish
divergences trade short (`bear`) and bullish divergences trade long (`bull`).
The event's invalidation is swing 2's extreme (its high for a bearish
divergence, its low for a bullish divergence); the shared outcome labeller
uses it as the initial stop and applies the existing entry, T1/T2, stop
priority, deadline, risk and cost rules.

The level condition holds when swing 2's price lies inside a level zone of the
matching side that is active at swing 2's confirmation close: resistance for a
swing high, support for a swing low. Level zones are the existing causal
`_cluster_levels` zones with the same 0.3 ATR Wilder14 tolerance, created
from confirmed pivots; a zone is active when its `available_at` is at or
before the event's decision time. The rejection wick condition is read from
swing 2's bar (its pivot bar, not the confirmation bar): the wick on the swing
side is at least half of the bar's high-low range, with a positive range. For
a swing high that is `high - max(open, close)`; for a swing low that is
`min(open, close) - low`.

Four groups are compared. `level_touch` alone is the existing `level_touch`
evidence events with their existing direction, zone and invalidation. The
other three come from divergence events: `level+divergence` has the level
condition; `level+divergence+wick` has both the level and wick conditions;
`divergence` is every divergence event, regardless of those conditions. The
groups overlap: one divergence candidate may appear in several groups. There
is no deduplication, portfolio limit or trade-count filter. Missing outcomes
stay in candidate counts and are never treated as zero-return trades.

Regime is read from the existing `trend_structure_1d` at the confirming close:
`up` and `down` are `trend`, `range` is `range`, and missing or unrecognized
values are `unknown`. Unknown rows remain visible. Report separately by group,
timeframe and regime: candidates, entered trades, closed trades, wins/losses/
breakevens by the sign of closed net R, mean net R, a 95% percentile interval
and the synthetic null. Entered means the scheduled entry existed and passed
the labeller's risk checks, even when later data are incomplete.

Cells need at least 30 closed trades for a mean and interval. The interval
resamples occupied UTC decision weeks within each cell as whole clusters,
10,000 draws, seed 9258, and needs at least two weeks. The null uses the
existing five-hour-block price bootstrap for seeds 925800 through 925819, with
the identical candidate, group, regime and exit rules. A seed qualifies for a
cell with at least 30 closed trades; report the count of qualifying seeds,
their equal-weight mean and the 5th and 95th percentiles of seed-level mean
net R. Report insufficient data explicitly as "not enough data". This is a
descriptive DEV comparison with no setup selection and no verdict. The only
configuration is fixed here before results; there is no tuning budget or
post-outcome rule change.

## DEV-only RSI overbought and oversold touches (hk 9354)

Reuse the hk 9338 archive, DEV dates, eight-day eligibility gap and purge,
400-day causal warmup, 1h and 4h timeframes, `trend_structure_1d` regime
classes (`up` and `down` are trend, `range` is range, missing is unknown),
shared outcome labeller and 25 bps round-trip cost. Only DEV and its causal
warmup bars are read. This study uses the same completed-bar timestamps:
`decision_at` is the UTC close of the confirming bar and `available_at` equals
`decision_at`.

Compute RSI(14) for each symbol and timeframe from completed bar closes with
the Wilder recurrence. For bar `i > 0`, `delta_i = close_i - close_{i-1}`,
`gain_i = max(delta_i, 0)` and `loss_i = max(-delta_i, 0)`. The first value is
available when 14 deltas exist (`i = 14`): average gain and average loss are
the means of those first 14 gains and losses. Thereafter
`average = (13 * average + current) / 14`. RSI is
`100 - 100 / (1 + average_gain / average_loss)`; when average loss is zero it
is 100 if average gain is positive and 50 if both averages are zero. RSI is
undefined before that first value.

An overbought touch is the first completed bar whose RSI is at least 70 while
the preceding completed bar has a computed RSI strictly below 70. An oversold
touch is symmetric: RSI at most 30 while the preceding computed RSI is
strictly above 30. A missing or undefined previous RSI does not qualify. For
each touch two action candidates are recorded: at RSI 70, `follow` is long and
`fade` is short; at RSI 30, `follow` is short and `fade` is long. Direction
`bull` uses the signal bar low as invalidation and `bear` uses the signal bar
high. Entry, stop precedence, targets, deadline, risk exclusions and cost are
the shared hk 9338 labeller. Report each threshold × action bucket by timeframe
and regime, keeping unknown rows visible.

## DEV-only volume spike at a support-zone touch (hk 9354)

Reuse the same archive, windows, timeframes, warmup, regime classes, shared
labeller and 25 bps cost. Support zones are the active horizontal support
levels from the existing causal `detect_level_events` definition (clustered
confirmed strict pivots), available when `zone.available_at <= decision_at` of
the completed touch bar. A touch bar intersects a zone when `low <= zone_hi`
and `high >= zone_lo`.

Volume baseline is the mean volume of the 20 completed bars immediately before
the touch bar, excluding the touch bar; the bar and baseline must exist and the
baseline must be positive. `volume_ratio = touch_volume / baseline`, and a
spike is `volume_ratio >= 2`. A close is back above the zone when
`close > zone_hi`, below the zone when `close < zone_lo`; a close inside the
zone is excluded. One candidate is recorded per (touch bar, active support
zone). Buckets are:

- `spike_reclaim`: spike and close above the zone, direction `bull`;
- `spike_below`: spike and close below the zone, direction `bear`;
- `no_spike_reclaim`: no spike and close above the zone, direction `bull`;
- `no_spike_below`: no spike and close below the zone, direction `bear`.

Round-1 review corrected the initial bucket list, which omitted the no-spike
close-below control; the DEV run was regenerated with these four buckets.
Signal bar low is invalidation for `bull`, signal bar high for `bear`. Report
buckets by timeframe and regime, keeping unknown rows visible.

## DEV-only SMA reclaim and confirmed higher low (hk 9354)

Reuse the same archive, windows, timeframes, warmup, regime classes, shared
labeller and 25 bps cost. For each timeframe compute the simple moving averages
of the last 20 and last 50 completed closes (`sma20` and `sma50`). A reclaim for
period `p` occurs on completed bar `i` when `close_i > sma_p(i)` and
`close_{i-1} < sma_p(i-1)`; both moving-average values must exist. A bar that
reclaims both periods supplies one candidate per period.

A confirmed higher low at bar `i` means that among strict pivots (order 2) on
that symbol and timeframe whose `confirmed_index <= i`, there are at least two
confirmed pivot lows and the latest confirmed low price is strictly greater
than the preceding confirmed low price. Each reclaim is assigned to the
`higher_low` bucket when that condition holds and to `alone` otherwise,
including when fewer than two pivot lows are known. The buckets are
`sma20_alone`, `sma20_higher_low`, `sma50_alone` and `sma50_higher_low`.
Direction is `bull` with the signal bar low as invalidation. Report buckets by
timeframe and regime, keeping unknown rows visible.

For all three appendices count candidates, entered trades and closed trades.
Wins, losses and breakevens use the sign of net R after cost. Report mean net R
and a 95% percentile interval for cells with at least 30 closed trades, using
10,000 UTC decision-week cluster resamples with seed 9258 and at least two
occupied weeks. On the same cells run the existing five-hour-block synthetic
baseline for seeds 925800–925819 with identical event, regime and exit rules,
and report the count of qualifying seeds, equal-weight mean and 5th/95th
percentiles of seed means. Report insufficient data explicitly. The DEV study
is descriptive and issues no verdict and selects no setup.
