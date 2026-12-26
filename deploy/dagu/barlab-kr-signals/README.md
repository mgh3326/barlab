# barlab-kr-signals (미등록 사본 / unregistered copy)

평일 07:30 KST, 데스크톱 워커에서 직전 KRX 확정 세션의 KR 확정 신호 v1 3종을
계산해 pi DB(`public.kr_signal_definitions`/`kr_signal_runs`/`kr_signal_events`)에
기록한다. AT의 `deploy/dagu/at-kr-signals`와 같은 스케줄이며, 이 사본은 등록하지
않는다 — 컷오버는 운영자가 Dagu에 등록할 때 결정한다.

Runs the three KR confirmed signals v1 for the previous settled KRX session on
the desktop worker, weekdays 07:30 KST, and writes the same rows AT writes to
`public.kr_signal_*` on pi. Same schedule as AT's `at-kr-signals`; this copy is
**not registered** — cutover is the operator's call.

## 실행 방식 / How it runs

uv로 고정 잠금 실행한다 (Docker 대신 — 데스크톱은 저장소 체크아웃을 그대로 쓴다):

```sh
uv run --locked --project "$BARLAB_HOME" python -m barlab.signals --commit
```

드라이런(쓰기 없이 계획과 계수만 출력)은 `--commit`을 빼면 되고, AT가 저장한
결과와 대조하는 읽기 전용 점검은:

```sh
uv run --locked --project "$BARLAB_HOME" python -m barlab.signals --compare --date YYYY-MM-DD
```

## 환경 / Environment

워커 프로세스 환경에 아래 두 변수를 주입한다. 저장소(.env 포함)에 값을 두지 않는다.

- `AT_PI_READ_DSN` — `at_barlab_reader` 로그인 DSN (읽기 전용 트랜잭션)
- `AT_PI_WRITE_DSN` — `at_barlab_writer` 로그인 DSN (신호 3표 SELECT+INSERT)
- `BARLAB_HOME` — barlab 체크아웃 경로 (yaml의 env에 기본값 있음)

커밋은 한 트랜잭션이다: 정의 확인·삽입 → 실행 행(`computed_at`은 DB 시계) →
이벤트(`first_captured_at`은 실행 행의 `computed_at`). 재실행은 이미 포착된
이벤트를 0행 추가한다. 종료 코드 0 정상, 2 거부(`not_a_session`,
`session_not_settled`, `calendar_unknown`, `collection_incomplete`,
`definition_drift`)·실행 실패(DB 연결 등), 1은 `--compare` 불일치.
