# 분봉 계약 / Minute-bar contract

`time_utc`는 봉 시작 시각입니다. 거래일은 시장 현지 날짜를 사용합니다.
`barlab.session`은 잠금 파일로 고정한 거래소 달력과 명시된 특수일 규칙을 사용합니다.
달력은 2000-01-01부터로 고정하며, 공지로 추가된 KRX 휴장일(`KRX_CLOSED_DATES`)은 모든 모듈이 함께 씁니다.
NXT 메인장의 09:00:30 개장은 09:00 시작 봉에 속합니다. KRX 16:00–20:00
애프터장은 2026-09-14부터 라벨을 부여합니다.

`barlab.purity`의 `venue`, `session_segment`, `venue_pure`, `value_basis`,
`price_basis`는 원본 저장 컬럼과 함께 해석합니다. 세션은 시간대 분류입니다.
NXT 종가매매처럼 시간이 겹치는 매매방식의 순도는 수집 근거로 확인합니다.
KIS J/NX는 거래소 식별의 출발점이며 실제 반환 범위와 매매방식은 확인이 필요합니다.
Alpaca SIP는 미국 통합시장용입니다.

Toss의 원본 venue는 `COMBINED`로 유지합니다. 2025-03-04부터 `venue_pure=false`이며
시간으로 걸러도 순도가 바뀌지 않습니다. 이전 자료는 NXT 개장일을 근거로 별도
연구 집합에서 사용할 수 있습니다. 2022-11-23 이전 Toss 거래량은 거래량 필터와
체결량 모델에서 제외합니다. `close × volume` 거래대금과 조정 기준 미확인 상태를
보존합니다.

무거래, 수집 실패, 거래정지, padding은 각각 다른 관측 상태입니다. 합성 봉은
체결에 사용할 수 없습니다. 부적격 상태는 `MIXED_VENUE`, `UNKNOWN_PRICE_BASIS`,
`UNSUPPORTED_SESSION`, `INSUFFICIENT_DATA`로 표현합니다. 성과 수치와는 별도로
저장합니다.

실험은 종목·일자별 소스를 고정하고, 기업행위 및 가격·거래량 기준을 기록합니다.
상위 시간봉 기준 시각, 마지막 짧은 봉 처리, 장을 넘는 인접 봉 정의는 사전등록합니다.

## Crypto minute bars

`crypto_minute_bars`의 키는 `(venue, market, symbol, time_utc)`입니다.

| 컬럼 | 계약 |
| --- | --- |
| `venue` | `BINANCE_SPOT` 또는 `UPBIT` |
| `market` | 호가 통화 코드. 예: `USDT`, `KRW` |
| `symbol` | 거래소 원본 종목 코드. 예: `BTCUSDT`, `KRW-BTC` |
| `time_utc` | UTC 분봉 시작 시각. 초와 소수 초는 0 |
| `open, high, low, close` | 호가 통화 기준 원본 가격. PostgreSQL `numeric` |
| `volume, quote_volume` | 각각 기준 자산 거래량과 호가 통화 거래대금. PostgreSQL `numeric` |
| `trade_count` | 체결 건수. 원본에서 제공하지 않으면 NULL |
| `source` | 수집 출처. Binance 공개 아카이브는 `BINANCE_ARCHIVE`, Upbit REST는 `UPBIT_REST` |
| `fetched_at` | 수집기가 원본을 받은 시각. Binance는 ZIP manifest 시각 |
| `first_received_at` | 저장소에 처음 삽입할 때 DB가 기록하는 시각. 중복 적재 시 보존 |

마감된 분봉만 적재합니다. 거래소가 반환한 관측값을 사용하고, 누락된 분에는
padding 또는 합성 봉을 추가하지 않습니다. 재시도와 중복 키는 최초 적재 행을 보존합니다.
