# barlab-kr-swing (미등록 사본 / unregistered copy)

데스크톱 워커의 고정 체크아웃 `/home/mgh3326/run/barlab-signals`에서 AT hk 8231과 같은
두 스케줄 사본을 제공한다. 이 저장소는 스케줄을 등록하지 않는다 — 컷오버와 등록은 운영자가 결정한다.

- `barlab-kr-swing-record.yaml`: 평일 09:30 KST, 직전 KRX 세션의 `kr-swing-200d-v1` 신호 코호트를 기록
- `barlab-kr-swing-label.yaml`: 매일 08:45 KST, 정산된 진입 결정과 호라이즌/첫 도달 결과만 추가

Runs the AT hk 8231 schedule shape from the pinned desktop checkout. This copy is
**not registered**; registration and cutover are the operator's call.

## 실행 방식 / How it runs

각 step은 `/home/mgh3326/at-secrets/barlab.env`를 워커 프로세스 환경으로 읽은 뒤
`systemd-run --user --scope -p MemoryMax=6G` 안의 고정 체크아웃 `.venv/bin/python`으로 실행한다.
저장소(.env 포함)에 자격증명을 두지 않는다.

```sh
python -m barlab.kr_swing record --commit
python -m barlab.kr_swing label --commit
```

`--commit`을 빼면 dry-run(쓰기 없음)이다. AT가 저장한 행과 대조하는 읽기 전용 점검:

```sh
python -m barlab.kr_swing record --compare --date YYYY-MM-DD
python -m barlab.kr_swing label --compare --run-date YYYY-MM-DD
```

환경 변수는 `AT_PI_READ_DSN`(`at_barlab_reader`, 읽기 전용)과
`AT_PI_WRITE_DSN`(`at_barlab_writer`, `public.kr_swing_*` SELECT+INSERT, hk 9036)이다.
종료 코드 0 정상, 2 거부(`calendar_unknown`, `not_a_session`, `session_not_settled`,
`collection_incomplete`, `not_current_forward_session`, `before_forward_start`,
`run_date_in_future`)·실행 실패(DB 연결 등), 1은 `--compare` 불일치다. 재실행은 insert-only 자연키 충돌로 0행을 추가한다.
