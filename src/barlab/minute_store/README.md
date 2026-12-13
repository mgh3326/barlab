# 분봉 저장소 / Minute store

데스크톱 TimescaleDB에 장기 분봉을 적재합니다. 연결은 `RESEARCH_PG_DSN`을 사용합니다.
fillwire도 아래 테이블에 씁니다. 별도 서비스 DB 연결은 루트 README를 참고하세요.

## 스키마 준비

Goose v3.26.0과 TimescaleDB를 사용합니다. 새 연구 DB는 승인된 마이그레이션
작업에서 baseline을 적용합니다. Goose에는 `GOOSE_DRIVER=postgres`와
`GOOSE_DBSTRING`을 환경으로 주입하고, 자동 환경 파일 로딩을 끕니다.

```sh
GOOSE_DBSTRING="${RESEARCH_PG_DSN:?}" GOOSE_DRIVER=postgres \
  goose -env=none -dir db/migrations up-to 1
```

기존 연구 DB는 운영자가 네 테이블의 카탈로그와 두 hypertable의 차원 및 청크
간격이 원본 스키마와 일치하는지 확인한 후, 승인된 작업에서 baseline을 등록합니다.
Goose `status`로 버전 테이블을 초기화하고, 버전이 0인 기존 설치에서 아래 SQL로
버전 1만 등록합니다. 연구 테이블은 그대로 유지됩니다.

```sql
INSERT INTO public.goose_db_version (version_id, is_applied)
SELECT 1, TRUE
WHERE (SELECT max(version_id) FROM public.goose_db_version) = 0;
```

과거 자료 대량 적재 후 압축 정책이 아직 없다면 별도 승인된 작업에서
`up-to 2`를 실행합니다. 기존에 원본 압축 정책을 설치했다면 운영자가 두 테이블의
압축 설정과 30일 정책이 동일한지 확인하고 해당 버전의 등록을 결정합니다.
마이그레이션은 순방향입니다.

## 적재 명령

```sh
uv run --locked barlab load-us-corpus --root "$US_CORPUS_ROOT" --freq 1m
uv run --locked barlab load-toss --root "$TOSS_STAGING_ROOT"
```

두 명령 모두 `--dry-run` 및 `--limit N`을 지원합니다. Toss는 `--symbols`로
대상을 선택할 수 있습니다. 이 문서와 코드의 출처는 [이관 결정](../../../docs/decisions/minute-store-ownership.md)에 기록했습니다.

## 테이블 (fillwire도 같은 컬럼을 씁니다 — 이름·타입 변경 금지)

모든 insert는 `ON CONFLICT (<unique key>) DO NOTHING`입니다. `time_utc`는 항상 **봉 시작** 시각(UTC)입니다.
`batch_id`는 `'%backfill%'`을 포함해야 합니다(DB CHECK; writer 계약의 과거 적재 표지).

### `kr_minute_bars` — unique `(venue, symbol, time_utc, source)`, hypertable(`time_utc`, 30일 청크)

| 컬럼 | 타입 | 의미 |
|---|---|---|
| `venue` | text | `KRX` \| `NXT` \| `COMBINED`(Toss 단일 피드) |
| `symbol` | text | KRX 6자리 코드 |
| `time_utc` | timestamptz | 봉 시작 (Toss는 봉 끝 − 1분으로 변환해 저장) |
| `session_date` | date | KST 거래일 |
| `open`,`high`,`low`,`close` | double precision | 반환된 값 그대로 |
| `volume` | double precision | |
| `value` | double precision NULL | 봉 단위 거래대금. 증명되지 않으면 NULL |
| `value_reason` | text NULL | `value`가 NULL인 이유 (예: `cumulative_chain_unproven`) |
| `value_basis` | text NULL | `KIS_ACML_DIFF`(누적 차분) \| `CLOSE_X_VOLUME_SYNTHETIC`(Toss) |
| `session_segment` | text | `session_segment_of` 어휘 (`KRX_REGULAR`, `KRX_AFTER`, `NXT_PRE`, `NXT_OVERLAP`, `NXT_POST`, `UNKNOWN`) |
| `source` | text | `KIS` \| `TOSS` |
| `adjustment` | text NULL | 가격 조정 기준(소스가 밝힌 대로) |
| `is_padding` | boolean NULL | Toss 거래량 0 placeholder 표지 |
| `venue_pure` | boolean | false = KRX·NXT 합산 피드(Toss, 2025-03-04 이후) |
| `batch_id` | text | `backfill` 포함 |
| `fetched_at` | timestamptz | 소스에서 받은 시각 |

### `us_minute_bars` — unique `(symbol, time_utc, source)`, hypertable(`time_utc`, 30일 청크)

| 컬럼 | 타입 | 의미 |
|---|---|---|
| `venue` | text | Alpaca SIP는 통합 시세라 `SIP` |
| `symbol` | text | DB 표기(`BRK.B`) |
| `time_utc` | timestamptz | 봉 시작 |
| `session_date` | date | America/New_York 거래일 |
| `open`,`high`,`low`,`close`,`volume` | double precision | |
| `trade_count` | bigint NULL | |
| `vwap` | double precision NULL | |
| `session_segment` | text | `US_PRE` \| `US_REGULAR` \| `US_POST` \| `UNKNOWN` |
| `source` | text | `ALPACA` |
| `batch_id` | text | `backfill` 포함 |
| `fetched_at` | timestamptz | |

### `backfill_manifest` — fillwire가 symbol × venue × day 한 번의 fetch마다 한 행 (append-only 이력)

`id`(bigserial), `source`, `tr_id`, `symbol`, `venue`, `day`(date), `status`(`ok`\|`empty`\|`error`), `reason`,
`rows`, `rows_inserted`, `calls`, `pages`, `rows_raw`, `rows_other_date`, `oldest_date_any`, `end_reason`,
`first_bar`, `last_bar`, `segments`(jsonb), `null_value`, `skipped_invalid`, `sha256`, `bytes`, `params`(jsonb),
`adjustment_basis`, `batch_id`, `fetched_at`. 재시도하면 같은 키에 새 행이 추가됩니다. resume은
`status IN ('ok','empty')`인 행을 완료로 봅니다(빈 날 `empty`와 실패 `error`를 구분).

### `load_manifest` — 로더가 파일(또는 심볼) 단위로 한 행씩 기록

`corpus`, `file_key`(코퍼스 루트 기준 경로 / `symbol=<code>/artifact=<digest>`), `target_table`, `status`(`done`\|`error`),
`rows_expected`(parquet 푸터), `rows_read`, `rows_inserted`, `reason`, `batch_id`, `loaded_at`.

## 로더

공통: 파일 하나 = 재시작 단위. `load_manifest`에 `done`인 파일은 다시 읽지 않습니다. 파일이 실패하면 `error`
행을 남기고 다음 파일로 계속하며 종료 코드는 1입니다. 테이블 insert가 `ON CONFLICT DO NOTHING`이라
`load_manifest`를 잃고 다시 돌려도 중복이 생기지 않습니다(`rows_inserted`=0). DB 쓰기는 최대 50,000행 단위입니다. Toss는 staging 계약에 따라 한 심볼 안의 중복 시각을 오류로 처리합니다. DB의 기존 키와 충돌한 행 수는 `duplicates_ignored`로 기록합니다. Toss 완료 키는 배치와 파일 목록에 묶입니다. 이전 심볼 전용 완료 기록이 있거나 배치에 페이지가 추가되면 해당 심볼을 다시 읽으며, DB 고유 키로 중복 삽입을 피합니다.
`--dry-run`은 DB 없이 읽기·검증·행 수만 계산합니다.

| 코퍼스 | 대상 | 행 수 검사 |
|---|---|---|
| `us-intraday-corpus-v1` | `<root>/dataset/freq=1m/**/*.parquet` → `us_minute_bars` (`ALPACA`/`SIP`) | 파일: 푸터 행 수 = 읽은 행 수. 전체: 모든 파일이 끝났을 때 현재 1m 파일의 완료 기록에서 읽은 행 합 = `manifest.json`의 `phases[timeframe=1m].rows_exploration` (일부만 적재했으면 비교하지 않고 `partial_load_not_compared`) |
| `toss-phase2-staging` | `<root>/data/symbol=*/` → `kr_minute_bars` (`TOSS`/`COMBINED`) | 심볼: 읽은 행 = 푸터 합, 모든 `session_date_kst`가 manifest 창 안, manifest `symbol_count` = 디스크 심볼 수. Toss manifest에는 행 합계가 없어 푸터 합이 기준입니다 |

- 🔴 **sealed holdout은 읽지 않습니다.** US 코퍼스는 `dataset/`만 읽고, 경로에 `holdout`이 있거나 어떤 행이든
  `session_date`가 holdout 창(2025-01-01~2026-07-31)에 들면 적재 전체를 중단(종료 코드 2)합니다. 선언된 거래일과 봉 시작 시각의 ET 날짜를 모두 검사합니다.
- US `session_segment`는 `session_segment_of("us", ...)`와 같은 라벨을 XNYS 달력(조기 폐장 반영)으로 벡터화해
  계산합니다(`segments.py`, 동등성 테스트 있음). 소스에 봉 단위 거래소가 없어 `venue`는 `SIP`입니다.
  `fetched_at`은 봉별 수신 시각이 아니라 코퍼스 `manifest.json`의 `generated_at`입니다.
- Toss: `volume`/`value`는 2022-11-23 이전에 주식 수가 아닌 경우가 있고, 15:30 봉은 종가 단일가 체결량이 빠져
  있으며 `value`는 `close × volume` 합성값입니다(`value_basis`로 구분). 적재할 때 걸러내지 않고 그대로 둡니다.
  `is_padding=true` 행도 모두 보존하므로 거래량 유효 여부와 padding은 [순도 계약](../../../contracts/minute-bars.md)에 따라 판정합니다.
