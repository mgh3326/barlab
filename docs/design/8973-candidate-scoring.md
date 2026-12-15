# 후보 점수와 팔로워의 증분 이전 설계 (hk 8973)

기존 점수 정책과 회차 소비자를 유지하면서 후보 점수의 봉 계산과 변경 감지를 desktop `barlab`으로 옮긴다. 먼저 같은 입력으로 AT와 비교하고, 운영 회차를 계속 공급한 채 시장별로 작성자를 전환한다. 이 문서는 설계이며 코드·정책 가중치·Dagu 변경은 포함하지 않는다.

## 기준과 관측

- 코드 기준은 `auto_trader@afae3b15197f139341ccdd1390142252e4b7f268`, 최초 `barlab@b6946393c58633da18e7d0247082dfc8e2bf32da`다. 작성 중 `daily_indicators` hk 9045가 `barlab@b1fb87e6d5afdd3e8a7123efb2fc524418371437`로 합쳐져 그 구현도 별도 기준으로 표시한다. AT의 현재 설정은 `v6`이며 계약의 `v5` 잠정 요인 규칙도 그대로 적용된다. 정책 파일·해시가 다른 비교는 실패로 취급한다. [AT config:1-18,38-74][policy] · [AT contract:2801-2818][v5]
- 각 빌드는 후보 종목의 직전 75일 일봉과 필요한 개정본을 읽고 종목마다 가격 요인을 계산한다. 활성 정책이 요구하는 경우 세션 시작부터의 분봉도 읽는다. 팔로워는 30초마다 확인하지만 회차 간 최소 간격은 KR/US 5분, crypto 15분이다. 매 분봉 수신이 그때마다 감지될 수 있다는 뜻이지 30초마다 빌드한다는 뜻은 아니다. [AT inputs.py:122,666-729,899-950][inputs] · [AT build.py:39-69][build] · [AT early_store.py:125-166][early-store] · [AT follower.py:46-84,215-228][follower]
- pi `pg_stat_statements` 관측은 2026-12-11 01:30:31Z부터 12-15 01:57:44Z까지, 필터에 맞는 총 실행 시간 상위 60개다. scoring의 SQL 모양과 일치하는 **한 정규화 변형**에서 US 일봉은 28회·총 231.2초·292,510행, crypto 일봉은 236회·총 268.7초·3,325,138행이었다. 별도 US 변형은 19회·142.0초다. 종목 수에 따른 다른 SQL 변형, 다른 호출자, 실행 실패나 롤백을 배제할 수 없으므로 이 숫자는 전체 scoring 비용이나 커밋된 회차 수가 아니다. 같은 자료의 momentum 조회 155회·1,927.1초도 있으나 cache 효과에 포함하지 않는다. 관측 원문 `hk:doc/evidence/2026-12-15/hk8973-pg-stat-statements` · [AT inputs.py:62-70,328-351][input-sql]
- 별도 집계는 시작점은 같고 종료가 약 12-15 02:10Z다. 저장 회차는 KR `change=88, schedule=9`, US `49, 8`, Upbit `191, 45`, Binance `0, 49`; 시도 표도 같은 건수로 모두 `stored`였다. 주말과 12-14 pi 장애가 섞여 정상 일평균은 아니다. 이 집계와 위 SQL 통계의 종료 시각은 다르며, `pg_stat_statements`의 INSERT 호출 수를 커밋 수로 대체하지 않는다. 시장별 집계 `hk:doc/evidence/2026-12-15/hk8973-scoring-run-counts`.

## 1. 계산과 소유 경계

**선택.** `barlab`이 저장된 봉의 Polars 일괄 처리, 일봉 가격 요인, 분봉 요인, 시장·보드별 횡단면 순위와 변경 감지를 소유한다. AT는 브로커/API 수집, 정책 원본, 계좌·보유·주문·현금·기존 플랜의 비공개 입력 판정, add-on 계좌 비교, 레벨 플랜·E1·초안·HTTP/MCP·retro를 소유한다. AT의 얇은 내부 adapter는 같은 DB snapshot에서 후보 보드 membership, coverage, 비가격 관측과 필요한 판정만 반환하고, barlab의 순위 결과를 받아 기존 add-on 결과와 전체 payload를 완성한다. 이 왕복은 인증된 내부 경로와 제한된 시간 안에서만 수행하며 원시 계좌·주문 데이터는 barlab reader에 노출하지 않는다. 운영 쓰기 전에는 barlab이 완성 payload를 받아 기존 회차 표에 넣고 커밋하는 경로까지 검증한다.

기존 barlab의 KR signal도 Polars frame에서 봉을 처리하고 전용 writer로 추가형 결과를 쓴다. 이 구조는 재사용하되 그 signal의 정산 판정을 scoring 정의로 대체하지 않는다. [barlab b694639 signals/pipeline.py:1-19][barlab-pipeline] · [barlab b694639 signals/store.py:1-13][barlab-store]

- 가격 요인은 `momentum`, `distance_to_support`, **단순** 14-change `rsi`, `volatility`, `turnover`다. 윈도 길이 6/15/20, 값·결측·source·최대 수신 시각, Decimal 연산과 동률의 Fraction midrank를 보존한다. Polars가 입력 선택·그룹화를 맡고 Decimal 나눗셈·제곱근의 기존 결과를 재현할 수 없는 연산은 호환되는 정확한 kernel을 쓴다. `rsi_5m`의 Wilder 계산, `intraday_move`, 정책에서 켠 경우 `common_preferred_comovement`와 `traded_value_acceleration`은 저장된 첫 수신 분봉에서 계산한다. Binance에서 적용되지 않는 요인을 새로 만들지 않는다. [AT price_factors.py:11-108][price] · [AT ranking.py:140-219][ranking] · [AT provisional.py:6-32,93-107][provisional] · [AT early_rules.py:15-16,53-157][early-rules]
- KR의 `decision_close`는 15:31 KST 이후 공식 일봉 전에 당일 auction 분봉으로 임시 종가를 만들 수 있다. 그 이전이나 휴장일에는 직전 거래일의 종가를 고른다. 선택된 세션의 기존 봉을 꼬리에서 제거한 뒤 임시/공식 종가를 합성하고, 선택된 종가가 없으면 AT와 같이 남은 이력만 쓴다. 미확정 당일 봉은 확정 cache에 넣지 않으며 임시 종가의 turnover는 이전 일봉의 것을 쓴다. `intraday_move`의 KR 분모는 더 오래된 일봉으로 대체하지 않고 직전 XKRX 세션의 공식 종가, 없으면 같은 세션의 확정 일봉이다. [AT inputs.py:917-947][kr-overlay] · [AT reader.py:244-270][close-reader] · [AT kr_decision_close.py:14-17,29-37,68-123][kr-close] · [AT provisional.py:782-809][kr-reference]
- 비가격 입력에는 watchlist, momentum, holdings, 뉴스·이벤트·sector·investor flow와 add-on 증거가 있다. adapter는 동일 컷오프·동일 snapshot의 **값과 결측/시간 증명**을 전달하고 계좌 세부 및 add-on 계산은 AT 안에 둔다. add-on 대상 판정 후 AT가 대상 종목을 넘기면 barlab이 신규 후보와 합친 research pool을 다시 순위화하고, AT가 기존 보드에 add-on 행을 완성한다. 입력·rank·AT 완성 payload의 버전을 검증하지 못하면 운영 회차를 쓰지 않는다. [AT inputs.py:54-99,570-608][private-inputs] · [AT non_price.py:17-83][non-price] · [AT add_ons.py:67-105,108-143][add-ons] · [AT runs.py:598-650][addon-output]
- **기각: AT가 모든 봉과 순위를 계속 계산** — 이관과 일봉 반복 읽기 제거 목표를 충족하지 못한다.
- **기각: barlab에 계좌·주문 원표 전체 SELECT 부여** — 기존 reader의 비공개 경계를 넓히며 계좌 비교를 이전할 필요가 없다. [AT hk 8897 migration:1-13][reader-grant]

## 2. 확정 일봉 cache와 시점 증명

**선택.** AT 마이그레이션으로 `review.candidate_scoring_daily_factors`를 신설하고 `(market, symbol, venue/product, session_date, factor_definition_version, input_fingerprint)`별 불변 버전을 저장한다. 한 버전은 다섯 값과 결측, 각 값의 event/receipt/source, 마지막 확정 종가 및 최근 최대 20개 적격 봉의 원본 `time`·값·시간·source를 가진다. 세션마다 변경 없는 입력에 대해 한 번 계산하고 이후 build는 이 cache를 bulk 조회한다. 꼬리는 KR 임시 종가 합성, 컷오프에 따라 움직이는 75일 하한 및 부족한 이력의 정확한 판정에 쓴다. 종목 신규 진입·늦은 수신·개정·정의 변경·하한 만료는 해당 종목만 다시 계산하는 예외다. 75일 밖의 봉을 보충하거나 전체 후보의 원본 창을 재조회하지 않는다. cache miss는 그 종목만 원본을 읽어 채우며 준비 전에는 AT 경로를 유지한다.

**PIT 규칙.** cache 행은 결론만 담은 최신값이 아니다. 원본 봉 identity, event/first receipt/선택된 revision의 시각, 원본 fingerprint, 계산 시각, 입력 snapshot과 변경 이력의 검증 가능한 범위를 보관한다. 컷오프 `T`에 대해 AT와 같은 거래소 세션·정산·`is_closed`, `event_at < T`, 선택된 일봉 버전의 수신/쓰기 `< T` 및 75일 창을 만족하고, 그 snapshot에서 `T`까지 해당 창의 빠진 입력·개정이 없음을 증명한 버전만 쓴다. KR `auction_bar_provisional`의 수신 시각이 `T`와 같은 경우만 기존 예외를 허용한다. 다른 venue 후보 중 선택과 끊긴 revision chain도 AT처럼 판정한다. `computed_at`이 빠르다는 것만으로 PIT가 증명되지는 않는다. 과거 재생은 원본 개정 이력으로 `T`에 보였을 버전을 재구성해 fingerprint를 대조하고, 증명 불가 시 cache를 거부한다. 현재 build에서도 같은 DB snapshot보다 뒤의 cache나 미확인 변경을 사용하지 않는다. [AT inputs.py:371-403,406-437,650-729][daily-pit] · [AT ranking.py:28-51][observation]

일봉 INSERT/UPDATE 및 revision을 같은 트랜잭션의 append-only invalidation journal에 기록한다. 감시자는 `(market, symbol, session)`과 이전·새 버전, receipt를 추적하고 새 버전의 영향 창만 무효화한다. 트랜잭션 ID와 snapshot의 진행 중 거래를 함께 추적해 뒤늦게 commit된 낮은 journal ID를 놓치지 않는다. 순번의 최대값만 watermark로 삼지 않는다. journal에 공백·보존 범위 손실·미해결 거래·증명되지 않은 수정이 있으면 영향 종목을 원본과 revision에서 재구성하거나 build를 실패시키고 기존 AT 작성자를 유지한다. 값이 같은 재실행은 fingerprint 유일키로 중복 삽입하지 않는다. 과거 회차는 덮어쓰지 않는다.

- **기각: hk 9045 `daily_indicators` 결과를 그대로 재사용** — KR/US 전용이며 scoring의 단순 RSI와 다르게 Wilder RSI이고, scoring이 요구하는 20봉 최저가·수익률 분산·최신 turnover와 crypto가 모두 제공되지 않는다. 이를 재사용하려면 scoring 정의와 충분한 원본·revision 증거를 새 버전으로 저장하고, `T`의 입력 버전이 유효함을 위와 같이 증명해야 한다. 단순히 `computed_at DESC`의 최신 행을 고르면 과거에 알지 못한 개정이 섞일 수 있다. [AT daily_indicators migration:14-45][daily-schema] · [barlab hk 9045 metrics.py:48-68,108-124][di-metrics] · [barlab hk 9045 store.py:40-52][di-store] · [AT price_factors.py:80-108][price]
- **기각: 매 rebuild마다 75일 원본 재조회** — 코드와 실측이 보여 주는 반복 작업을 남긴다. **기각: `(symbol, session)` 최신값 덮어쓰기** — 과거 컷오프의 개정 전 값을 복원할 수 없다. [AT inputs.py:371-403,916][daily-pit]

## 3. 팔로워의 변경 판정

**선택.** 분봉 수신은 rebuild 명령이 아니라 영향 종목·요인의 재평가 신호다. 같은 시장·세션·정책·보드 membership에서 마지막 운영 회차와 비교하여 **실제로 적용되는 값**, 사용/미사용·결측/오래됨 사유, source/venue, 제외·보드 상태 또는 순위 입력이 바뀌면 rebuild한다. 종가가 같고 같은 source의 새 수신 시각만 바뀌거나 무효·0거래량 분봉이 도착해 적용 요인을 바꾸지 않으면 build하지 않는다. 최신 분봉의 수신·만료 시각은 감시 상태에 갱신하되 기존 불변 회차의 provenance와 `last_input_received_at`을 고치지 않는다. 그 회차는 원래 cutoff의 진실이며 다음 정기/실제 변경 회차에서 새 provenance가 보인다. 따라서 표시 신선도가 가장 최근 무의미 수신보다 오래 보일 수 있다.

- 분봉을 장 마감·첫 수신·10초 lag·15분 stale, 거래량, KRX/NTX/US venue 우선순위, 5분 bucket의 마감·grace 및 late receipt 규칙에 따라 평가한다. 값이 같더라도 사용 가능→stale, missing→used, source 변경, 세션/venue 변경이나 KR auction 개정은 rebuild 대상이다. `rsi_5m`의 결정 bucket이 증명되지 않으면 이전 bucket으로 대체하지 않는다. [AT provisional.py:128-140,298-376,583-663][minute-rules] · [AT kr_decision_close.py:95-123][kr-close]
- 값뿐 아니라 시간 경과에 따른 bucket 확정, stale·보유 만료, 세션 경계와 정책 변경을 타이머로 다시 판정한다. 분봉이 없어도 바뀌는 상태를 놓치지 않는다. 비분봉 이벤트·개정·뉴스·Toss 수신, 후보·보유 membership과 일봉 revision은 기존 감지 범위 이상으로 보수적으로 rebuild한다. 정기 build는 변경 여부와 무관하게 각각 새로운 회차와 `schedule` attempt를 남긴다. [AT changes.py:45-137,267-305][changes] · [AT candidate_scoring.py:24-44][schedule]
- 분봉 증분 상태에는 첫 수신/개정 버전, 세션 합계와 결측 구간, 최근 pair 봉, Wilder prefix, 최신 trade와 다음 만료 시각을 둔다. 늦은 분봉은 영향 종목 및 pair를 재계산한다. 재시작 시 마지막 **커밋된** run의 cutoff와 보존된 입력으로 상태를 재구성하고 30분 overlap 및 미해결 journal 트랜잭션을 확인한다. 감시 cursor를 먼저 전진시킨 뒤 build가 실패해 변경이 유실되는 경로는 금지한다. 입력 증명 또는 상태 복원이 불가능하면 건너뛰지 않고 AT 경로로 되돌린다. [AT changes.py:158-160,237-305][changes] · [AT early_rules.py:36-46,83-145][early-rules]
- **기각: 모든 분봉 receipt에서 rebuild** — 새 receipt 자체가 값 변경을 증명하지 않는다. **기각: 가격 값만 비교** — stale·결측·source·시간 경계의 변화를 놓친다. **기각: 정기 build도 생략** — 회차와 attempt 신선도 계약이 바뀐다. [AT changes.py:23-31,267-305][changes] · [AT attempts.py:106-142][attempts]

## 4. 병행 비교와 소비자 전환

**선택.** AT가 운영 회차를 계속 쓰는 동안 barlab은 `--compare`로만 계산한다. 이 명령은 cache를 포함한 DB 어느 표에도 쓰지 않으며 cache miss는 snapshot의 원본을 메모리에서 계산한다. 별도의 cache 채우기 작업이 쓰는 cache 표는 소비자의 회차 표가 아니다. shadow 결과를 `review.candidate_scoring_runs`에 넣지 않고 알림·레벨 플랜·E1·초안도 만들지 않는다. 비교기는 실제 AT build와 같은 market, cutoff, 정책 파일 해시, trigger, 후보·보유/비가격 입력과 봉 revision을 사용한다. AT의 `REPEATABLE READ` snapshot을 내보내고 barlab과 AT adapter의 read-only transaction이 **각각 원 거래 종료 전** 그 snapshot을 가져온 뒤 필요한 입력을 복사한다. 비공개 원본은 AT adapter의 제한된 메모리에만 보관하고, adapter는 이후 barlab의 순위를 받아 add-on 결과를 완성한 뒤 입력을 폐기한다. 비교는 격리된 메모리/접근 제한 결과물에서 수행하며 원 거래를 비교 완료까지 붙잡지 않는다. snapshot을 가져오지 못하거나 증명할 수 없는 입력이 있으면 `unpaired`로 세고 일치로 간주하지 않는다. [AT build.py:23-41][build] · [AT attempts.py:106-128][attempts]

**일치 기준.** 회차별 매칭 성공·누락/추가 건수와 필드별 차이 건수를 기록한다. market/venue/session/cutoff, 정책과 유효 가중치, 다섯 보드의 행 종류·종목·순서·동률 rank, 정확한 Fraction 점수, readiness·제외·결측/사용 사유, factor 값과 source/event/receipt, 검증·coverage·add-on·price basis 및 입력 수신 신선도가 모두 같아야 한다. HTTP v1의 저장 필드와 AT adapter가 완성한 payload도 비교한다. 양쪽이 독립 생성한 `run_id`, 저장 시각 및 그 ID의 대응 참조만 정규화하고 나머지는 무시하지 않는다. Decimal 값의 출력 문자열과 Fraction은 AT 출력과 정확히 일치해야 한다. 진단용 오차 통계는 남길 수 있지만 허용 오차로 순위 차이를 합격 처리하지 않는다. 분모에는 비어 있는 보드·실패·`unpaired`도 표시한다. [AT runs.py:65-77,128-163,740-772][payload] · [AT contract:2977-3007][http] · [AT attempts.py:164-203][status]

**병행 종료 조건.** 각 시장의 실제 paired 운영 회차를 전수 비교하여 필수 필드 차이 0, 누락 0, `unpaired` 0이어야 한다. 최소 KR·US 각 10개 정규 거래 세션, Upbit·Binance 각 7개 연속 UTC일을 관측한다. 개장/휴장, 정기/변경, 공백·늦은 수신·revision, KR auction→공식값, venue/세션 경계와 부족한 이력은 실제 또는 동일 snapshot 재생 fixture로 별도 증명한다. 정기 snapshot은 실제 시장별 모두 확인하고 Binance에 없는 change 경로를 성공 사례로 세지 않는다. 한 번이라도 차이·실패·복구 불가 입력이 있으면 원인을 고쳐 새 기간을 시작한다. 이 기간은 이 설계의 보수적 채택 기준이지 기존 정책값이 아니다.

**부하 확인.** cache warm 후 동일 후보·미변경 입력의 반복 build에서 75일 일봉 원본 조회는 0회여야 한다. 신규/변경 종목만 제한적으로 읽는 건 따로 센다. 전환 전후 같은 시장·세션·후보 규모에서 build 횟수, cache hit/miss, 읽은 일봉/분봉 행, 지연·메모리 및 해당 정규화 SQL의 calls/시간/블록을 비교한다. 병행 기간에는 각 AT 감지 시점의 분봉 변경도 함께 평가해 barlab이 생략할 build에서 적용 값·사용 상태·source가 실제로 동일한지 확인하고, 생략·필요·오판 건수를 따로 기록한다. 한 종목의 값 변경이 다른 종목의 백분위도 바꾸므로 필요한 경우 전체 보드를 다시 순위화한다. 공유 SQL의 호출자를 분리할 수 없다면 그 한계를 기록하며 전체 절감량을 주장하지 않는다. 비교 기간에는 두 계산이 동시에 돌아 부하가 늘 수 있다.

| 단계 | 운영 회차와 소비자 | 전환 조건 및 실패 시 |
|---|---|---|
| 0. 소비자 안전장치와 준비 | 아래 배치 고정·검증을 AT에 먼저 배포하고, 각 지원 시장에서 실제 커밋된 scoring run과 그 run으로 만든 plan batch를 확보한다. 기존 AT schedule/follower가 계속 운영 회차를 쓴다. | 안전장치가 모든 draft/E1 호출 경로에 적용되지 않았거나 증명된 batch가 없는 시장은 병행·writer 전환을 시작하지 않는다. 기존 producer와 회차를 유지한다. |
| 1. 병행 | AT만 운영 회차와 attempts·stream을 쓴다. barlab `--compare`는 같은 snapshot에서 계산만 한다. scoring 기반 plan/E1/draft는 0단계의 검증된 실제 회차만 참조한다. | 위 일치·기간·부하 증거가 부족하면 이 단계에 머문다. |
| 2. 시장별 writer 이전 | AT와 barlab이 공통 **시장별** DB advisory lock과 영속된 시장별 소유자 전환 상태를 확인하도록 AT부터 배포한다. 상태 전환도 같은 lock 아래에서 하므로 AT 재시작이나 다음 정기 호출이 전환된 시장을 직접 쓰지 않는다. lock을 가진 같은 DB 연결에서 작성·commit하며 연결 상실 시 즉시 중지한다. 기존 시장 writer를 drain하고 소유자를 barlab으로 전환한다. 기존 AT 정기 CLI는 Dagu 변경 없이 barlab에 build를 요청하고 실제 commit된 ID와 기존 응답을 받을 때까지 기다린다. barlab은 동일 표·payload로 run과 `stored` attempt를 commit한 뒤에만 stream을 발행한다. 실패는 기존과 같이 별도 `failed` attempt로 남긴다. | lock 획득 실패·중복 writer·비교 불일치·쓰기/commit 실패면 해당 시장의 새 발행을 멈추고 같은 lock 아래 소유자를 AT로 복원한다. 기존 회차는 삭제하지 않는다. |
| 3. plan → E1 → draft 확인 | commit된 실제 `run_id`로 plan을 만들고 시장별로 커밋된 `batch_id`도 받아 downstream에 고정한다. draft transaction과 E1 발행 경로에서 그 batch·plan·실제 scoring run의 연결을 검증한다. KR은 `kr`/`kr_nxt`, US와 Upbit은 각 시장 mapping을 따른다. | plan 미생성/실패 또는 검증 실패 시 해당 시장의 E1·draft 쓰기를 거부한다. 기존 plan·draft와 참조 run을 보존하고 원인을 복구하거나 AT로 돌아간다. Binance USD-M과 US day plan은 기존대로 미지원이다. |
| 4. 관측 후 은퇴 | 모든 시장에서 운영 run→plan→E1/draft 참조와 API·retro를 확인한 뒤 AT 내부 계산 경로 은퇴를 별도 작업으로 제안한다. 기존 정기 CLI의 barlab dispatch는 Dagu 변경 없이 유지한다. | rollback은 은퇴 전에는 barlab writer를 drain한 뒤 동일 lock으로 AT writer 재개. 은퇴 후 복구는 보존된 AT 버전으로 되돌린다. 6시간 이내 `latest` run이 없어 fallback되면 scoring 기반 downstream 발행을 거부하고 마지막으로 검증된 batch와 draft를 보존한다. |

현재의 별도 `at-level-plans` 실행은 scoring run 없이 batch를 저장할 수 있고, follower는 plan을 만든 뒤 `generate()`를 호출하지만 draft 생성기는 별도 transaction에서 가장 최신 batch를 다시 고른다. 그 사이 unscored batch가 새로 저장될 수 있다. 기존 `_batch_proof`는 `plan_absent` 철회만 제한하므로 unscored plan으로 새 draft를 만들거나 수정하는 것까지 막지 않는다. 또한 `latest` run은 6시간 조건에 실패하면 screener로 fallback할 수 있다. 따라서 plan 생성 직후 ID를 확인하는 것만으로는 보장되지 않는다. [AT at-level-plans.yaml:1-15][plan-schedule] · [AT follower.py:109-155][follower] · [AT level_plans/service.py:24-32,208-224][plan-current] · [AT order_draft_generator.py:424-435,487-493,541-577,622-638][draft-selection] · [AT level_plans/scoring.py:42-45,370-395][plan-resolve]

**배치 고정·검증.** 0단계에서 AT의 scoring 기반 plan 호출은 run이 없거나 fallback이면 `require_scoring_run=True`로 실패시켜 unscored batch를 만들지 않는다. plan commit이 성공한 시장만 `stored_batches[market]`과 `from_scoring_run.runs[market]`의 실제 `run_id`를 draft 생성기로 넘긴다. `latest`는 이 결과에서 구체적인 ID로 해석하며 명시 ID를 요청한 경우 결과가 그 ID와 같아야 한다. draft 생성기는 자기 시장 lock을 잡은 **같은 transaction**에서 그 `batch_id`를 직접 읽고, batch의 `params.scoring_run_id`와 각 plan 행의 `scoring_run_id`가 해당 ID와 같으며 `review.candidate_scoring_runs`에 해당 ID와 mapping된 시장의 커밋된 run이 실제 존재하는지 확인한 뒤에만 저장·철회한다. 검증한 batch는 불변이므로 다른 producer가 이후 새 batch를 저장해도 선택이 바뀌지 않는다. 같은 시장에서 이미 처리한 더 최신 batch보다 오래된 요청은 거부한다. [AT build_level_plans.py:232-242,296-316][plan-report] · [AT level-plan migration:87-107][plan-immutable]

독립 CLI 등 batch ID가 없는 다른 draft 호출은 자기 transaction에서 실제로 선택한 최신 batch에 같은 검증을 적용한다. 가장 최신 batch가 별도 schedule의 unscored batch이거나 run이 없고, 시장이 다르거나 plan·batch ID가 불일치하면 **모든 draft 생성·수정·철회**를 거부한다. 이전 draft를 변경하지 않고 실패를 기록한다. E1도 발행 transaction에서 선택한 plan과 batch의 scoring ID가 일치하고 mapping된 시장의 커밋된 run을 가리키는지 확인한다. 검증되지 않은 기존 plan/draft는 기록을 지우지 않되 scoring 기반 downstream 발행에 쓰지 않는다. 이 가드는 기존 `valid_until`, holdings 증명과 E1의 다른 거부 조건을 완화하지 않는다. 동일 cutoff 경합에도 실제 커밋된 run만 쓰며, stream 장애가 DB 회차를 무효화하지 않는 기존 동작은 유지한다. [AT level_plan_issuer.py:663-666][issuer] · [AT order_draft_generator.py:50-64,296-301,325-333][draft] · [AT build.py:89-112][build]

- **기각: 비교 회차를 운영 표에 섞기** — `latest`·보드·retro가 shadow를 실제 회차로 볼 수 있다. [AT runs.py:836-854][runs-read]
- **기각: 같은 cutoff만 맞춰 서로 다른 시각의 DB를 재조회** — 늦은 commit·개정·보유 변경으로 실제 입력이 같다는 보장이 없다. **기각: 계획·E1·초안을 먼저 전환** — 존재하지 않는 shadow ID를 참조할 수 있다.

## 5. AT 스키마와 권한

**선택.** AT의 별도 expand migration으로 위 불변 cache 및 invalidation journal, 필요한 유일키·PIT 인덱스와 mutation 방지 trigger를 만든다. 동일 fingerprint는 `ON CONFLICT DO NOTHING`; 보존된 데이터가 있는 downgrade는 거부한다. 기존 `at_barlab_reader`에는 현재 부여된 일봉·revision·분봉 evidence·공식값·universe·운영 run의 SELECT를 재사용하고, 실제 분봉 계산에 필요한 `public.kr_auction_minute_revisions` 등 누락된 **관계만** 명시적 SELECT로 추가한다. `security_invoker` view는 기저 관계의 권한까지 검증한다. 전용 scoring writer에는 cache SELECT/INSERT와 journal SELECT만, AT 일봉 작성 경로에는 journal 기록 trigger에 필요한 INSERT만 준다. journal이 identity sequence를 쓴다면 그 기록 경로에 해당 sequence의 USAGE/SELECT만 추가한다. cache/journal의 UPDATE/DELETE/TRUNCATE·schema 전체·미래 표 권한은 주지 않는다. [AT hk 8897 migration:24-71][reader-grant] · [AT hk 9005 migration:3-17,31-39][public-grant] · [AT early_store.py:20-35][early-store]

운영 writer 활성화 전 별도 AT migration이 scoring 전용 `at_barlab_scoring_writer` NOLOGIN 그룹에 `review` schema USAGE와 `review.candidate_scoring_runs`, `review.candidate_scoring_attempts`의 필요한 SELECT/INSERT만 부여한다. 기존 공유 `at_barlab_writer`에는 이 권한을 더하지 않는다. UUID는 애플리케이션이 생성하므로 이 두 표에 sequence 권한은 없다. 시장별 소유자 상태와 dispatch 요청 ID→커밋된 run ID 매핑은 별도 제한된 제어 표로 만든다. AT 제어 경로만 공통 lock 아래 소유자를 변경하고 barlab writer에는 상태 SELECT와 요청별 중복 방지에 필요한 최소 권한만 준다. 같은 요청의 재시도는 같은 ID로 결과를 조회하며, 응답 손실로 commit 여부가 불명이면 확인 전 재발행하거나 다른 writer로 넘기지 않는다. AT 기존 append-only trigger와 attempt의 FK·closed reason, 실패 기록이 본 빌드를 막지 않는 성질을 유지한다. shadow `--compare`에는 운영 INSERT 권한이 필요 없다. 전용 그룹은 기존 writer 절차처럼 관리자가 미리 만들고 scoring publisher login에만 연결한다. 마이그레이션은 역할을 생성하지 않으며 그룹이 없거나 권한 검증에 실패하면 운영 readiness도 실패한다. 계좌·watchlist·주문 원표 권한을 reader에 부여하지 않는다. [AT hk 8967 migration:1-17,28-40][writer-grant] · [AT hk 7457 migration:16-75][run-schema] · [AT hk 8012 contract:3290-3305][attempt-contract]

adapter의 비가격·계좌/plan 입력은 AT의 기존 권한으로 읽으며 barlab에 전달하는 필드와 접근 제어는 그 구현 PR에서 고정한다. 바뀐 grant는 표별로 positive/negative 권한 검사를 CI에서 수행하고, 사용자가 보던 v1 필드와 기록을 보존한다. 양쪽 서비스의 DB snapshot 공유·adapter 인증 및 계좌 자료 노출 경계가 증명되지 않으면 writer 전환은 금지한다.

- **기각: 기존 `at_app` 또는 전체 schema 권한을 barlab에 부여** — 필요한 관계보다 넓고 기존 보유·주문 경계를 깬다.
- **기각: 임시 비교 결과에 운영 run INSERT 권한 사용** — `latest`와 downstream에서 격리되지 않는다.

## 6. 티켓 분해와 선행 관계

**선택.** 아래 각 행은 별도 PR의 제안이며, 선행 PR이 merge된 뒤 다음 brief를 그 기준으로 쓴다. `A → B`는 A가 B를 막는다는 뜻이다. 다른 이전 작업을 포함한 후보 점수 최종 순서와 병행 비교는 운영 결정 `hk:doc/decision/2026-12-14/at-signals-screeners-to-barlab`을 따른다.

| ID | 저장소 · 한 PR의 결과 | grade · tier | 선행 차단 |
|---|---|---|---|
| P0 | AT: scoring 기반 plan 실패 시 fallback 거부, 커밋 batch ID 전달, 모든 draft 진입점과 E1의 실제 batch·run 연결 검증 | S · T2 | 없음; §4의 0단계 배포·검증을 병행 시작 전에 완료 |
| P1 | AT: cache/journal DDL, 개정 기록, 필요한 공개 봉 SELECT 및 권한 검사 | A+ · T2 | P0, hk 8969의 실데이터 비교, 앞선 이전 단계 완료 |
| P2 | AT: 공통 시장별 writer lock·소유자 상태와 정기 CLI dispatch, snapshot export/import 대응, 비공개 입력·add-on adapter와 기존 AT 회차 보존 | S · T2 | P1 |
| P3 | barlab: 동일 snapshot `--compare` plumbing, 비교 결과·차이/미매칭 집계; 운영 쓰기 없음 | A+ · T2 | P2 |
| P4 | barlab: P1 cache reader/Polars 확정 일봉 요인·KR 임시 close 합성 및 PIT 재생 | S · T2 | P1, P3 |
| P5 | barlab: 저장 분봉 요인·증분 상태·의미 있는 변경과 타이머 감지; 운영 발행은 꺼 둠 | S · T2 | P3, P4 |
| P6 | barlab: 기존 정책의 전체 횡단면 순위와 AT add-on adapter 결합, 전 보드 payload 비교 | S · T2 | P2, P3, P4, P5 |
| P7 | AT: 운영 run/attempt에 대한 표별 writer grant, 삽입 전용·권한 부정 검사 | A+ · T2 | P1, P6 |
| P8 | barlab: 단일 writer, attempt·commit 후 stream, 명시 run ID와 검증된 batch ID로 AT 소비자 연결 및 시장별 rollback 경로 | S · T2 | P0, P2, P6, P7 및 §4 병행 종료 조건 |
| P9 | AT: 전환 증거 확인 후 내부 계산 경로 은퇴, 기존 정기 CLI dispatch 유지 | A · T2 | P8의 모든 시장 운영 확인 |

P0–P3이 소비자 보호·저장·권한·같은 입력 비교를 먼저 세우고 P4–P6이 규칙을 옮긴다. P0의 CI는 plan commit 직후 다른 unscored batch가 저장되는 경합과 `latest`의 6시간 초과 fallback에서, 유효한 고정 batch만 참조되고 무효 입력은 draft 생성·수정·철회 및 E1 발행을 하지 않는지 확인한다. ID가 없는 독립 draft CLI와 시장별 부분 실패도 확인한다. 각 구현 PR은 해당 동작의 좁은 테스트를 실행하고, DB/권한 통합 검사는 CI에서 수행한다. 이 설계 PR은 구현·마이그레이션·Dagu를 변경하지 않는다.

- **기각: 하나의 대형 이전 PR** — 데이터 plumbing, 정책 동등성과 소비자 전환의 실패 위치를 구분하기 어렵다.
- **기각: 비교기보다 규칙·운영 writer를 먼저 배포** — 병행 비교의 독립된 기준이 없다.

[policy]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/config/candidate_scoring_v1.toml#L1-L74
[barlab-pipeline]: https://github.com/mgh3326/barlab/blob/b6946393c58633da18e7d0247082dfc8e2bf32da/src/barlab/signals/pipeline.py#L1-L19
[barlab-store]: https://github.com/mgh3326/barlab/blob/b6946393c58633da18e7d0247082dfc8e2bf32da/src/barlab/signals/store.py#L1-L13
[v5]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/docs/agent-contracts/market-data-and-screener-contracts.md#L2801-L2818
[inputs]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/inputs.py#L122-L950
[input-sql]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/inputs.py#L62-L351
[build]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/build.py#L23-L112
[early-store]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/early_store.py#L20-L166
[follower]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/scripts/candidate_scoring_follower.py#L46-L228
[price]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/price_factors.py#L11-L108
[ranking]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/ranking.py#L140-L219
[provisional]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/provisional.py#L1-L107
[early-rules]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/early_rules.py#L15-L157
[kr-overlay]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/inputs.py#L917-L947
[kr-close]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/kr_decision_close.py#L14-L123
[close-reader]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/kr_session_replay/reader.py#L244-L270
[kr-reference]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/provisional.py#L782-L809
[private-inputs]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/inputs.py#L54-L608
[non-price]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/non_price.py#L17-L83
[add-ons]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/add_ons.py#L67-L143
[addon-output]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/runs.py#L598-L650
[daily-pit]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/inputs.py#L371-L916
[observation]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/ranking.py#L28-L51
[daily-schema]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/alembic/versions/20261211_hk8738_daily_indicators.py#L14-L45
[di-metrics]: https://github.com/mgh3326/barlab/blob/b1fb87e6d5afdd3e8a7123efb2fc524418371437/src/barlab/daily_indicators/metrics.py#L48-L124
[di-store]: https://github.com/mgh3326/barlab/blob/b1fb87e6d5afdd3e8a7123efb2fc524418371437/src/barlab/daily_indicators/store.py#L40-L52
[minute-rules]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/provisional.py#L128-L663
[changes]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/changes.py#L23-L305
[schedule]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/scripts/candidate_scoring.py#L24-L44
[attempts]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/attempts.py#L106-L142
[payload]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/runs.py#L65-L772
[http]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/docs/agent-contracts/market-data-and-screener-contracts.md#L2977-L3007
[status]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/attempts.py#L164-L203
[plan-resolve]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/level_plans/scoring.py#L42-L395
[plan-schedule]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/deploy/dagu/at-level-plans/at-level-plans.yaml#L1-L15
[plan-current]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/level_plans/service.py#L24-L224
[draft-selection]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/order_draft_generator.py#L424-L638
[plan-report]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/scripts/build_level_plans.py#L232-L316
[plan-immutable]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/alembic/versions/20261130_hk7464_level_plans.py#L87-L107
[issuer]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/execution_intent_gateway/level_plan_issuer.py#L663-L666
[draft]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/order_draft_generator.py#L50-L333
[runs-read]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/app/services/candidate_scoring/runs.py#L836-L854
[reader-grant]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/alembic/versions/20261213_hk8897_barlab_reader.py#L1-L71
[public-grant]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/alembic/versions/20261214_hk9005_barlab_pub.py#L3-L39
[writer-grant]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/alembic/versions/20261214_hk8967_barlab_writer.py#L1-L40
[run-schema]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/alembic/versions/20261130_hk7457_candidate_scoring.py#L16-L75
[attempt-contract]: https://github.com/mgh3326/auto_trader/blob/afae3b15197f139341ccdd1390142252e4b7f268/docs/agent-contracts/market-data-and-screener-contracts.md#L3288-L3305
