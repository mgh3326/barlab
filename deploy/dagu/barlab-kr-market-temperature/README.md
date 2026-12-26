# barlab-kr-market-temperature (미등록 사본 / unregistered copy)

평일 07:40 KST, 데스크톱 워커에서 직전 KRX 정착 세션의 `kr-market-temperature/v1`을
계산해 pi DB `public.kr_market_temperature`에 기록한다. AT의
`deploy/dagu/at-kr-market-temperature`와 같은 스케줄·재시도 창(10분 간격 최대 20회)이다.
이 사본은 등록하지 않는다 — 컷오버는 운영자가 Dagu에 등록할 때 결정한다.

Computes `kr-market-temperature/v1` for the previous settled KRX session on the desktop
worker, weekdays 07:40 KST, and inserts the row AT inserts into
`public.kr_market_temperature` on pi. Same schedule and retry window as AT's copy
(every 10 minutes, up to 20 times, past the 10:30 official collection). This copy is
**not registered** — cutover is the operator's call.

## 실행 방식 / How it runs

```sh
uv run --locked --project "$BARLAB_HOME" python -m barlab.temperature --commit
```

`--commit`을 빼면 드라이런(쓰기 없음)이다. AT가 저장한 행과 대조하는 읽기 전용 점검:

```sh
uv run --locked --project "$BARLAB_HOME" python -m barlab.temperature --compare --date YYYY-MM-DD
```

## 환경 / Environment

- `AT_PI_READ_DSN` — `at_barlab_reader` 로그인 DSN (읽기 전용 트랜잭션)
- `AT_PI_WRITE_DSN` — `at_barlab_writer` 로그인 DSN (`public.kr_market_temperature` SELECT+INSERT, hk 9031)
- `BARLAB_HOME` — barlab 체크아웃 경로 (yaml의 env에 기본값 있음)

저장소(.env 포함)에 값을 두지 않는다. 메모리 상한은 `barlab-kr-signals` 사본과 같이 yaml에서
두지 않고 `timeout_sec`만 둔다 (신호 사본에도 별도 상한이 없다).

종료 코드 0 정상(`dry_run`, `committed`, `already_recorded`), 2 거부(`calendar_unknown`,
`not_settled_session`, `settled_inputs_unavailable`, `collection_incomplete`)·실행 실패(DB 연결 등), 1은 `--compare` 불일치.
`--commit`은 활성 종목 전부에 해당 세션의 정착 봉 또는 문서화된 결손 근거가 있을 때만 쓴다.
