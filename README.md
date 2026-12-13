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
