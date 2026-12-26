# barlab-technical-rating (미등록 사본 / unregistered copy)

데스크톱 워커에서 KR(직전 KRX 세션)과 US(마감이 지난 마지막 XNYS 세션)의
`technical-rating/v1`을 계산해 pi DB `public.technical_rating`에 기록한다. AT에는 이 배치의
스케줄이 없다(요청 시 기록). 07:50 KST 평일은 제안값이며 이 사본은 등록하지 않는다 —
스케줄과 컷오버는 운영자가 Dagu에 등록할 때 결정한다.

Rates every symbol/listing of the previous KR session and the latest closed US session
with `technical-rating/v1` and inserts the rows AT inserts into `public.technical_rating`
on pi. AT has no schedule for this batch (it is recorded on request); weekdays 07:50 KST
is a proposal. This copy is **not registered**.

## 실행 방식 / How it runs

```sh
uv run --locked --project "$BARLAB_HOME" python -m barlab.technical_rating --market kr --commit
uv run --locked --project "$BARLAB_HOME" python -m barlab.technical_rating --market us --commit
```

`--commit`을 빼면 미리보기(쓰기 없음)다. `--date YYYY-MM-DD`로 세션을 지정할 수 있다.
AT가 저장한 행과 대조하는 읽기 전용 점검:

```sh
uv run --locked --project "$BARLAB_HOME" python -m barlab.technical_rating --market kr|us --compare --date YYYY-MM-DD
```

## 환경 / Environment

- `AT_PI_READ_DSN` — `at_barlab_reader` 로그인 DSN (읽기 전용 트랜잭션)
- `AT_PI_WRITE_DSN` — `at_barlab_writer` 로그인 DSN (`public.technical_rating` SELECT+INSERT, hk 9031)
- `BARLAB_HOME` — barlab 체크아웃 경로 (yaml의 env에 기본값 있음)

저장소(.env 포함)에 값을 두지 않는다. 메모리 상한은 `barlab-kr-signals` 사본과 같이 두지 않고
`timeout_sec`만 둔다.

종료 코드 0 정상(`preview`, `recorded_or_already_present`), 2 마감 전이거나 정착 입력 없음
(`settled_inputs_unavailable`) 또는 `calendar_unknown`, 실행 실패(DB 연결 등), 1은 `--compare` 불일치.
