# 분봉 저장소 소유권

barlab의 `db/migrations/`와 `src/barlab/minute_store/`가
auto_trader의 `research/minute_store/`를 대체합니다. 기존 경로의 삭제는
auto_trader의 별도 PR에서 처리합니다. fillwire의 네 테이블 중 세 테이블 쓰기 계약은
그대로 사용하며, 스키마 기준은 barlab의 `0001_baseline.sql`입니다.

원본은 `mgh3326/auto_trader@afe5a091386094f1d08182e2bd4e2cd2b834ea3c`입니다.
원본 MIT 고지는 [LICENSE](../../LICENSE)에 보존했습니다.

| 이관 대상 | 원본 경로 |
| --- | --- |
| 두 Goose 마이그레이션, 원본 스키마 픽스처, 로더 및 설명 | `research/minute_store/` |
| Toss 오프라인 검증과 읽기 | `research/toss_phase2/{contract,read}.py` |
| US 봉인 시작일·종료일 | `research/us_intraday_corpus/config.py` |
| 주식 세션 어휘와 시간창, 거래소 달력 적용 | `app/services/research_candles/session_segment.py`, `app/services/market_events/session_calendar.py` |
| 합성 로더 검증 | `tests/research/minute_store/` |

CI의 합성 writer SQL은 `mgh3326/fillwire@bded019`의
`internal/minutebackfill/postgres.go` 컬럼 목록과 충돌 키를 따릅니다.
