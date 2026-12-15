# barlab

barlab은 세션별 분봉을 사용해 차트 패턴을 연구하는 공개 저장소입니다. fillwire가
데이터를 수집하고, barlab이 데스크톱에서 장기 분봉을 적재하고 연구합니다.

barlab is a public repository for chart-pattern research using session-aware
minute bars. fillwire collects the data. barlab loads long-history minute bars
and runs research on the desktop.

## 공개와 비공개 / Public and private

- 코드, 계약, 합성 테스트 자료, 공개 가능한 집계 보고서를 Git에 둡니다. 원본 시세, 상세
  결과, 실행 파일, 자격증명은 비공개로 보관합니다. `data/`, `runs/`, `artifacts/`는
  Git에서 제외합니다. 파생 결과의 공개는 공급자의 재배포 조건을 따릅니다.
- 데스크톱 연구 DB에는 장기 분봉 이력과 연구 결과를 보관합니다. 적재는
  `RESEARCH_PG_DSN`을 사용합니다.
- 일봉, KRX 공식 일봉, 최근 공개 분봉, 종목 마스터, 이벤트, 수급, 점수 회차, 레벨
  플랜 등 서비스 데이터는 pi Postgres에서 읽는 구조입니다. `AT_PI_READ_DSN`은
  `at_barlab_reader` 역할과 읽기 전용 트랜잭션에 사용합니다. 이 PR은 연결 계층까지 제공합니다.

- Git holds code, contracts, synthetic test fixtures and publishable aggregate
  reports. Raw quotes, detailed results, run outputs and credentials stay private.
  Publication of derived results follows each provider's redistribution terms.
- The desktop research database holds long-history minute bars and research
  results. Loaders use `RESEARCH_PG_DSN`.
- Service data such as daily bars, official KRX daily bars, recent public minute
  bars, instrument metadata, events, flows, score runs and level plans is read
  where it already lives in pi Postgres. `AT_PI_READ_DSN` uses the
  `at_barlab_reader` role and read-only transactions. This PR provides the
  connection layer.

## 로컬 바 미러 / Local bar mirror

일봉 조회를 pi에서 반복하지 않도록 데스크톱 로컬 DuckDB 파일
(`~/barlab-data/barlab.duckdb`, `BARLAB_DATA_DIR` 또는 `--data-dir`로 변경)에
필요한 테이블을 증분 동기화합니다. DuckDB 한 파일을 고른 이유는 원자적 트랜잭션,
자연키 기준 멱등 upsert, 기존 읽기 SQL 재사용이 Parquet 파티션보다 단순하기
때문입니다. 읽기 명령은 `--source mirror|pi`를 받고, 미러가 동기화된 뒤에는
`--source`를 생략하면 미러를 사용합니다. 고정 날짜의 두 소스 출력은
`--compare-source`로 비교할 수 있습니다.

To avoid rescanning pi for daily bars, sync the needed tables incrementally into one
local DuckDB file (`~/barlab-data/barlab.duckdb`, configured by `BARLAB_DATA_DIR`
or `--data-dir`). DuckDB was chosen over Parquet partitions for atomic transactions,
idempotent natural-key upserts, and reusing the existing reader SQL unchanged.
Reader commands accept `--source mirror|pi` (default mirror once synced) and
`--compare-source` compares both sources on a fixed date.

```sh
uv run --locked python -m barlab.mirror sync --market all
uv run --locked python -m barlab.patterns --market kr --timeframe 1d --source mirror
uv run --locked python -m barlab.signals --date 2026-12-14 --compare-source
```

## 데스크톱 로더 / Desktop loaders

Python 3.13과 uv를 사용합니다. 실제 적재 전 `--dry-run`으로 로컬 코퍼스를
검사하고, 적재 프로세스에만 `RESEARCH_PG_DSN`을 주입합니다. 스키마 준비와
기존 설치의 baseline 등록 절차는 아래 분봉 저장소 문서에 있습니다.

Use Python 3.13 and uv. Validate the local corpus with `--dry-run` before
loading, and inject `RESEARCH_PG_DSN` into the loader process for writes.
The minute-store guide covers schema setup and baseline stamping.

```sh
uv sync --locked
uv run --locked barlab load-us-corpus --root "$US_CORPUS_ROOT" --freq 1m --dry-run
uv run --locked barlab load-toss --root "$TOSS_STAGING_ROOT" --dry-run
git config core.hooksPath .githooks
```

- [분봉 저장소 / Minute-store guide](src/barlab/minute_store/README.md)
- [세션·순도 계약 / Session and purity contract](contracts/minute-bars.md)
- [이관 및 출처 / Ownership and provenance](docs/decisions/minute-store-ownership.md)

### Binance 현물 1분봉

기본 아카이브 루트는 HDD의 `/mnt/research-hdd/barlab/binance`입니다.
다른 디스크나 기존 연구 아카이브를 사용하려면 두 명령에 같은 `--root`를 지정합니다.
ZIP은 루트 아래 `binance/klines_1m/<SYMBOL>/<PERIOD>.zip`에 있고,
`binance/manifest.jsonl`에 체크섬, 행 수와 수집 시각이 기록됩니다.
기존 auto_trader 아카이브의 같은 형식을 읽습니다.

```sh
barlab fetch-binance --symbols BTCUSDT,ETHUSDT --from 2024-01 --to 2025-01
barlab load-binance --dry-run
barlab load-binance
```

`--from`과 `--to`는 양 끝 월을 포함합니다. 지난 달은 월간 ZIP을, 현재 UTC 월은
어제까지의 일간 ZIP을 사용합니다. 아직 공개되지 않았거나 상장 전인 파일의 HTTP 404는
`unavailable`에 표시되며 다음 실행에서 다시 확인합니다. `--symbols`의 기본 호가 통화는
`USDT`입니다. 다른 호가 통화는 `--symbols BTC:ETHBTC`처럼 지정합니다.

`--top N`은 [정적 USDT 목록](contracts/binance/binance-usdt-top.txt)에서 상위 N개
대형 현물 페어를 선택합니다. 순서는 유지보수자가 정하며 실시간 거래대금 순위는 조회하지
않습니다. 다운로드는 `data.binance.vision`의 공개 현물 1분봉 경로만 사용합니다.

적재는 ZIP별 SHA-256과 행 수를 검증합니다. 완료 ZIP은 `load_manifest`를 기준으로
건너뛰며, 일간과 월간 ZIP의 중복 분봉은 최초 적재값을 유지합니다. 실제 적재는 기존
연구 저장소 연결을 사용합니다. 초기 대량 적재 후 압축을 켜려면 Goose의
`0004_crypto_compression.sql`을 적용합니다.

## KR 확정 신호 / KR confirmed signals

`src/barlab/signals`는 auto_trader의 KR 확정 신호 v1(52주 신고가·거래량 급증·
상대강도, hk 8600)을 Polars로 옮긴 구현입니다. 같은 정의·같은 판정·같은 거부
사유로 pi DB의 `public.kr_signal_*` 표에 같은 행을 씁니다. 읽기는
`AT_PI_READ_DSN`, 쓰기(정의·실행·이벤트 3표 INSERT)는 `AT_PI_WRITE_DSN` 한
트랜잭션입니다.

`src/barlab/signals` is a Polars port of auto_trader's KR confirmed signals v1
(52-week high, volume surge, relative strength; hk 8600). It writes the same
rows to `public.kr_signal_*` on pi with the same definitions, verdicts and
refusals. Reads use `AT_PI_READ_DSN`; writes to the three signal tables use
`AT_PI_WRITE_DSN` in one transaction.

```sh
python -m barlab.signals --date YYYY-MM-DD            # dry-run: plan + counts
python -m barlab.signals --date YYYY-MM-DD --commit   # write run + events
python -m barlab.signals --compare --date YYYY-MM-DD  # diff vs stored AT rows
```

스케줄 사본(미등록)과 환경 변수는
[deploy/dagu/barlab-kr-signals/](deploy/dagu/barlab-kr-signals/README.md)에
있습니다.
