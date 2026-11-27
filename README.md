# ddongle-shopping

중국 이커머스 플랫폼(1688, 타오바오, 티몰, 알리익스프레스, 핀둬둬)에서 한국 시장에 경쟁력 있는 상품을 **수동/자동으로 발굴·검증·현지화**하여 **네이버 스마트스토어, 쿠팡** 등 국내 오픈마켓에 등록하고, **주문 발생 시 중국 자동 구매·배대지/통관·국내 택배 송장 등록**까지 연계하는 통합 자동화 플랫폼입니다.

> 현재 상태: **핵심 파이프라인·경쟁사 최저가 비교·860px 에디토리얼 상세페이지 스튜디오·플랫폼 실연동·주문 풀필먼트·Docker 실행 환경 구현 완료** (`unit/integration 25 tests passing`, Dry-Run / Live 모드 UI 전환 지원)

---

## 주요 기능

1. **듀얼 소싱 파이프라인 (`services/sourcing`)**
   - **수동 모드**: 1688·타오바오·알리익스프레스 상품 URL 입력 → 수집·검증·마진 계산·현지화 즉시 실행
   - **자동 모드**: 국내 검색량 대비 경쟁강도(`DemandAnalyzer`)로 유망 키워드 선정 → **1688 Cross-Border Open API**(`ali1688_api.py`, Ocean Protocol HMAC-SHA1 서명) 또는 샘플 카탈로그 후보 수집 → 최소 판매가(`min_price_krw`), 최소 판매자 점수(`min_seller_score`), 중복 허용(`allow_duplicates`) 조건 반영 후 큐 등록
   - 샘플 카탈로그 후보에는 UI상 **`샘플(가상)`** 배지와 실제 중국 플랫폼 검색 링크(`source_search_url`)를 구분 표시해 실데이터와 혼동하지 않도록 방어

2. **컴플라이언스 & 리스크 가드레일 (`services/compliance`)**
   - 상표권/캐릭터 지재권 블랙리스트(`BLOCK`), 세관 통관 금지 품목(`BLOCK`) 자동 차단
   - KC 인증 대상 탐지(해외구매대행 특례 가능 여부 vs 사입 차단 구분) 및 의학적·과대광고 금지어 자동 순화(`REVIEW`)

3. **원가·마진 시뮬레이터 & 경쟁 최저가·판매 가능성 판정 (`services/pricing`)**
   - `calculator.py`: 실중량 vs 부피무게(`가로×세로×높이 / 6000`) 국제물류비, 구매대행 `$150` 면세 vs 사입 관부가세, 네이버(`5.85%`)·쿠팡(`10.8%`) 수수료, CS 충당금(`4%`) 반영 권장 판매가 및 옵션 가격 편차 경고
   - `benchmark.py`: **쿠팡 파트너스 공식 상품 검색 API**(`HMAC-SHA256`) 자동 최저가 조회 및 운영자 직접 확인/수동 최저가 적용을 통해 최저가 맞대응 시 순이익과 판매 가능 여부(**`판매 추천` / `가격 주의` / `판매 비추천` / `최저가 확인 필요`**)를 자동 판정

4. **860px 한국형 에디토리얼 상세페이지 스튜디오 (`services/localization`)**
   - 네이버 SEO(50자/중복어 제거)·쿠팡 속성 분리 상품명, 중국어 옵션(`均码`→`프리사이즈` 등) 정규화
   - **Playwright Chromium** 기반 `860px` 상세페이지 5장 JPG 섹션 슬라이스 + `1000x1000` 대표 썸네일 생성 (`detail_renderer.py`, `detail_templates.py`, `copy_architect.py`)
   - **7종 상세페이지 포맷** 지원: `warm_living`(바라하우스 스타일), `dark_tech_spec`(로지텍 스타일), `clinical_lab`(에스트라 스타일), `story_trust_card`(제주아꼼이네 스타일), `lookbook_fit_matrix`(스파오 스타일), `clean_tech`, `outdoor_camping`
   - 원본 중국어 워터마크/텍스트 자동 블러(`visual_prep.py`), 실사 상품 사진 파일 업로드·URL 교체 적용(`/api/products/{id}/images`), 포맷 변경·헤드카피 오버라이드 즉시 재생성

5. **3단 통합 검수·연동·설정 대시보드 (`dashboard/index.html`, `services/connections`, `services/marketplaces`)**
   - **운영 파이프라인**: 5초 간격 상태·스크롤 보존 자동 갱신, 오클릭 방지 2열 액션 스택(`상세`/`승인` · `네이버 비공개`/`전체 등록` · `반려`/`삭제`), 마크다운 스타일 컴플라이언스·마진·시장가 리포트, `iframe` 상세페이지 미리보기
   - **스토어/플랫폼 연동 관리**: 네이버 커머스 API(OAuth2/bcrypt + 실사진 멀티 업로드·기존 상품 `PUT` 업데이트·비공개 전시중지 테스트 등록), 쿠팡 윙(HMAC-SHA256 출고지/반품지 동기화), 1688/타오바오/알리익스프레스 인증키 암호화 DB 저장(`ConnectionManager`) 및 서버 공인 IP 조회
   - **상세페이지 · 운영 설정**: 7종 상세페이지 포맷 실시간 예제 미리보기 갤러리, 기본 포맷·브랜드명·기본 마진율·발송 정책·쿠팡 파트너스 API 키 설정 영구 저장

6. **주문 → 중국 자동발주 → 통관 → 국내택배 연계 (`services/sync`)**
   - 마켓 주문 수집 → 개인통관고유부호(`P\d{12}`) 검증 → 품절/역마진/결제한도(`DDONGLE_MAX_AUTO_PURCHASE_CNY`) 사전 방어
   - 배대지 웹훅(`POST /api/webhooks/forwarder`), 국내 택배 집하 스캔 연동 후 마켓 송장 전송 정책(`AFTER_COURIER_PICKUP` 가송장 방지) 지원

---

## 디렉토리 구조

```text
ddongle-shopping/
├── Dockerfile                  # Python 3.12-slim 비루트(UID 10001) + Chromium/한글 폰트 앱 이미지
├── compose.yaml                # ddongle-app(8800) + postgres(pgvector) + redis (+ worker 프로파일)
├── pyproject.toml              # 패키지 및 unittest 메타데이터
├── requirements.txt            # Python 런타임 의존성
├── setup.sh / run.sh           # 로컬 개발환경(.venv, .env, secrets/) 초기화 및 실행 스크립트
├── .env.example                # 환경변수 템플릿 (API 키 및 Dry-Run / 배대지 설정)
├── dashboard/
│   └── index.html              # 운영 파이프라인 · 플랫폼 연동 관리 · 상세페이지/운영 설정 통합 UI
├── services/
│   ├── api/                    # FastAPI 웹/API 서버(main.py) 및 파이프라인 오케스트레이터(pipeline.py)
│   ├── sourcing/               # 국내 수요 분석(demand.py), 플랫폼 커넥터(connectors.py), 1688 Open API(ali1688_api.py)
│   ├── compliance/             # 지재권, KC 인증, 통관 금지, 과대광고 금지어 가드레일(guardrails.py)
│   ├── pricing/                # 원가·마진 계산기(calculator.py) 및 쿠팡 파트너스 최저가·판매판단(benchmark.py)
│   ├── localization/           # SEO/옵션(text.py), 카피(copy_architect.py), 이미지 정제(visual_prep.py), 860px 렌더러(detail_templates.py, detail_renderer.py, image_pipeline.py)
│   ├── marketplaces/           # 공통 베이스(base.py), 네이버 스마트스토어(naver.py), 쿠팡 윙(coupang.py)
│   ├── connections/            # API 키 암호화 저장, OAuth/라이브 인증 테스트, 전역 Dry-Run/Live 스위치(manager.py)
│   └── sync/                   # 원본 변동/통관부호 검증(monitor.py), 주문 풀필먼트(fulfillment.py), Celery 워커(worker.py)
├── shared/                     # 공통 설정(config.py), 표준 스키마(schemas.py), SQLite 저장소(storage.py)
├── tests/                      # 단위·통합 테스트 (unittest, 25 test cases)
├── docs/
│   ├── ARCHITECTURE.md         # 전체 시스템 아키텍처, 모듈 설계, 데이터 모델, 컨테이너 구조
│   └── MARKET_COMPLIANCE.md    # KC인증, 지재권, 관세/통관 및 마켓별 등록 정책 체크리스트
└── infra/                      # 추가 인프라/배포 설정 예약 디렉토리
```

---

## 실행 방법

### 1. Docker 컨테이너 실행 (권장)
1. 환경 변수 및 시크릿 디렉토리 준비:
   ```sh
   cp .env.example .env
   mkdir -p secrets
   ```
2. 컨테이너 빌드 및 실행 (호스트 포트 `8800` 사용):
   ```sh
   docker compose up -d --build
   # 비동기 Celery 워커까지 함께 실행할 경우:
   docker compose --profile worker up -d --build
   ```
3. 접속 주소:
   - 로컬 대시보드: `http://127.0.0.1:8800`
   - Swagger API 문서: `http://127.0.0.1:8800/docs`
   - Tailscale Serve 연동: `tailscale serve --bg --https=8800 http://127.0.0.1:8800`

### 2. 로컬 개발환경 실행 및 테스트
```sh
./setup.sh
.venv/bin/python -m unittest discover -s tests -v
./run.sh   # 로컬 루프백 실행: http://127.0.0.1:8000
```

---

## 주요 API 엔드포인트

| 구분 | 메서드 & 경로 | 설명 |
| :--- | :--- | :--- |
| 상태 / UI | `GET /healthz`, `GET /` | 헬스체크(DB 연결·모드 포함) 및 검수 대시보드 |
| 소싱 파이프라인 | `POST /api/pipeline/process`, `POST /api/pipeline/auto-source` | 수동 URL / 키워드·트렌드 기반 자동 소싱 실행 |
| 상품 관리 / 검수 | `GET /api/products`, `POST /api/products/{id}/review`, `DELETE /api/products/{id}` | 큐 조회, 승인/반려, 상품 삭제 |
| 최저가 / 판매판단 | `POST /api/products/{id}/benchmark`, `POST /api/products/benchmark-all` | 쿠팡 파트너스 API 조회 · 수동 최저가 반영 · 일괄 판정 |
| 상세페이지 스튜디오 | `POST /api/products/{id}/detail-page/regenerate`, `POST /api/products/{id}/images` | 860px JPG 슬라이스 재생성, 실사 업로드·URL 적용 |
| 설정 / 포맷 갤러리 | `GET / POST /api/settings/studio`, `GET /api/detail-formats`, `GET /api/detail-formats/{theme}/preview` | 운영/브랜드/파트너스 API 설정 및 7종 포맷 예제 미리보기 |
| 마켓 등록 | `POST /api/products/{id}/publish` | 네이버·쿠팡 신규 등록 및 기존 상품 `PUT` 업데이트 (`hidden_test` 지원) |
| 플랫폼 연동 / 모드 | `GET /api/connections`, `POST /api/connections/{platform}/credentials`, `POST /api/connections/{platform}/test`, `POST /api/settings/mode` | 암호화 키 저장, 라이브 인증/출고지 동기화, Dry-Run/Live 전환 |
| 주문 / 풀필먼트 | `GET /api/orders`, `POST /api/orders/collect`, `POST /api/orders/{id}/fulfill`, `PATCH /api/orders/{id}/pccc`, `POST /api/webhooks/forwarder` | 주문 수집, 중국 자동 발주, 배대지 웹훅, 통관·국내 택배 송장 연계 |

---

## 실전 운영 전환 (Dry-Run → Live)

기본값은 외부 API 키 없이 전체 워크플로우를 안전하게 검증할 수 있는 `DDONGLE_DRY_RUN=true` 상태입니다.  
실전 전환 시 `.env`를 수정하거나, 대시보드 상단 **`스토어/플랫폼 연동 관리`** 및 **`상세페이지 · 운영 설정`** 탭에서 직접 키를 입력·암호화 저장한 뒤 Live 모드로 전환할 수 있습니다.

- **중국 소싱**: `ALI_1688_APP_KEY`, `ALI_1688_APP_SECRET`, `TAOBAO_API_KEY`
- **AI/번역**: `OPENAI_API_KEY` 또는 `GEMINI_API_KEY`
- **국내 마켓 등록**: `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`, `COUPANG_ACCESS_KEY`, `COUPANG_SECRET_KEY`, `COUPANG_VENDOR_ID`
- **시장 최저가 조회**: `COUPANG_PARTNERS_ACCESS_KEY`, `COUPANG_PARTNERS_SECRET_KEY`
- **통관·배대지·결제 가드**: `CUSTOMS_UNIPASS_API_KEY`, `FORWARDER_API_URL`, `FORWARDER_API_KEY`, `FORWARDER_WAREHOUSE_ADDRESS`, `DDONGLE_MAX_AUTO_PURCHASE_CNY`

## 문서 바로가기
- [시스템 아키텍처 설계서](docs/ARCHITECTURE.md)
- [컴플라이언스 및 마켓 정책 가이드](docs/MARKET_COMPLIANCE.md)
