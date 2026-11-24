# ddongle-shopping

중국 이커머스 플랫폼(1688, 타오바오, 티몰, 알리익스프레스, 핀둬둬)에서 한국 시장에 경쟁력 있는 상품을 **수동/자동으로 발굴·검증·현지화**하여 **네이버 스마트스토어, 쿠팡** 등 국내 오픈마켓에 등록하고, **주문 발생 시 중국 자동 구매·배대지/통관·국내 택배 송장 등록**까지 연계하는 통합 자동화 플랫폼입니다.

> 현재 상태: **핵심 파이프라인·검수 대시보드·주문 풀필먼트 연계·Docker 컨테이너 실행 환경 구현 완료** (기본값 `DDONGLE_DRY_RUN=true` 시뮬레이션 모드)

---

## 주요 기능

1. **듀얼 소싱 파이프라인 (수동 모드 + 자동 모드)**
   - **수동 모드**: 1688·타오바오·알리익스프레스 상품 URL 직접 입력 → 수집·검증·가공 즉시 실행
   - **자동 모드**: 국내 검색량 대비 경쟁강도(`DemandAnalyzer`)로 유망 키워드 선정 → 중국 플랫폼 후보 수집 → 중복/신뢰도 미달 필터링 후 일괄 큐 등록
2. **컴플라이언스 & 리스크 가드레일 (`services/compliance`)**
   - 상표권/캐릭터 지재권 블랙리스트(`BLOCK`), 세관 통관 금지 품목(`BLOCK`) 자동 차단
   - KC 인증 대상 탐지(해외구매대행 특례 가능 여부 vs 사입 차단 구분) 및 의학적·과대광고 금지어 자동 순화(`REVIEW`)
3. **원가·마진 시뮬레이터 (`services/pricing`)**
   - 실중량 vs 부피무게(`가로×세로×높이 / 6000`) 국제물류비, 구매대행 `$150` 면세 기준 vs 사입 관부가세, 네이버(`5.85%`)·쿠팡(`10.8%`) 수수료, CS 충당금(`4%`) 반영 권장 판매가 산출 및 옵션 가격 편차 경고
4. **AI 현지화 & 상세페이지 생성 (`services/localization`)**
   - 네이버 SEO(50자/중복어 제거)·쿠팡 속성 분리 상품명, 중국어 옵션(`均码`→`프리사이즈` 등) 정규화
   - Pillow 기반 `1000x1000` 썸네일 및 상세 이미지 텍스트 치환 에셋, 구매대행·KC 특례 고지가 포함된 한국형 상세페이지 HTML 생성
5. **Human-in-the-Loop 검수 & 마켓 등록 (`dashboard`, `services/marketplaces`)**
   - 대시보드에서 컴플라이언스·마진 JSON과 격리된(`iframe`) 상세페이지 미리보기를 확인 후 **`승인` / `반려` / `등록`** 처리 (`BLOCK` 또는 미승인 상품은 등록 차단)
   - 네이버 스마트스토어(OAuth 2.0) & 쿠팡 윙(HMAC-SHA256) 어댑터 제공
6. **주문 → 중국 자동발주 → 통관 → 국내택배 연계 (`services/sync`)**
   - 마켓 주문 수집 → 개인통관고유부호(`P\d{12}`) 검증 → 품절/역마진/결제한도(`DDONGLE_MAX_AUTO_PURCHASE_CNY`) 사전 방어 → 중국 배대지 창고 발송 자동 구매 → 배대지·세관 통관 → 국내 택배 송장번호 마켓 자동 반영

---

## 디렉토리 구조

```text
ddongle-shopping/
├── Dockerfile                  # Python 3.12-slim 비루트(UID 10001) + 한글 폰트 기반 앱 이미지
├── compose.yaml                # ddongle-app(8800) + postgres(pgvector) + redis (+ worker 프로파일)
├── pyproject.toml              # 패키지 및 unittest 메타데이터
├── requirements.txt            # Python 런타임 의존성
├── setup.sh / run.sh           # 로컬 개발환경(.venv, .env, secrets/) 초기화 및 실행 스크립트
├── .env.example                # 환경변수 템플릿 (API 키 및 Dry-Run / 배대지 설정)
├── dashboard/
│   └── index.html              # 소싱(수동/자동)·검수 큐·상세 미리보기·주문/배송 통합 대시보드
├── services/
│   ├── api/                    # FastAPI 웹/API 서버(main.py) 및 파이프라인 오케스트레이터(pipeline.py)
│   ├── sourcing/               # 국내 수요·경쟁강도 분석(demand.py) 및 중국 플랫폼 커넥터(connectors.py)
│   ├── compliance/             # 지재권, KC 인증, 통관 금지, 과대광고 금지어 가드레일(guardrails.py)
│   ├── pricing/                # 환율·물류비·관부가세·수수료 기반 마진 계산기(calculator.py)
│   ├── localization/           # SEO·옵션 정규화(text.py) 및 이미지·상세페이지 생성(image_pipeline.py)
│   ├── marketplaces/           # 공통 베이스(base.py), 네이버 스마트스토어(naver.py), 쿠팡 윙(coupang.py)
│   └── sync/                   # 원본 변동/통관부호 검증(monitor.py), 주문 풀필먼트(fulfillment.py), Celery 워커(worker.py)
├── shared/                     # 공통 설정(config.py), 표준 스키마(schemas.py), SQLite 저장소(storage.py)
├── tests/                      # 단위·통합 테스트 (unittest)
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
2. 컨테이너 빌드 및 실행 (`SFC-Studio`의 `8765-8766`과 겹치지 않도록 호스트 포트 `8800` 사용):
   ```sh
   docker compose up -d --build
   # 비동기 Celery 워커까지 함께 실행할 경우:
   docker compose --profile worker up -d --build
   ```
3. 접속 주소:
   - 로컬 대시보드: `http://127.0.0.1:8800`
   - Swagger API 문서: `http://127.0.0.1:8800/docs`
   - Tailscale Serve 연동: `tailscale serve --bg --https=8800 http://127.0.0.1:8800` (`https://<tailscale-host>:8800`)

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
| 상태 / UI | `GET /healthz`, `GET /` | 헬스체크(DB 연결 포함) 및 검수 대시보드 |
| 소싱 파이프라인 | `POST /api/pipeline/process` | 수동 URL 소싱·검증·마진·현지화 실행 |
| 자동 소싱 | `POST /api/pipeline/auto-source` | 키워드/트렌드 기반 자동 소싱 및 중복 제거 큐 등록 |
| 검수 / 등록 | `POST /api/products/{id}/review`, `POST /api/products/{id}/publish` | 승인/반려 및 네이버·쿠팡 일괄 등록 |
| 주문 / 풀필먼트 | `GET /api/orders`, `POST /api/orders/collect`, `POST /api/orders/{id}/fulfill`, `PATCH /api/orders/{id}/pccc` | 마켓 주문 수집, 중국 자동 발주, 배대지·통관, 국내 택배 송장 연계 |
| 동기화 / 인증 | `POST /api/sync/check`, `POST /api/sync/pccc/validate`, `GET /auth/naver/start` | 원본 품절·가격급등 체크, 유니패스 통관부호 검증, 네이버 OAuth 연동 |

---

## 실전 운영 전환 (Dry-Run → Live)

기본값은 외부 API 키 없이 전체 워크플로우를 안전하게 검증할 수 있는 `DDONGLE_DRY_RUN=true` 상태입니다. 실제 마켓 등록과 자동 발주를 활성화하려면 `.env`에 아래 항목을 입력한 뒤 `DDONGLE_DRY_RUN=false`로 변경하고 컨테이너를 재시작하세요.
- **중국 소싱**: `ALI_1688_APP_KEY`, `ALI_1688_APP_SECRET`, `TAOBAO_API_KEY`
- **AI/번역**: `OPENAI_API_KEY` 또는 `GEMINI_API_KEY`
- **국내 마켓**: `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`, `COUPANG_ACCESS_KEY`, `COUPANG_SECRET_KEY`, `COUPANG_VENDOR_ID`
- **통관·배대지·결제 가드**: `CUSTOMS_UNIPASS_API_KEY`, `FORWARDER_API_URL`, `FORWARDER_API_KEY`, `FORWARDER_WAREHOUSE_ADDRESS`, `DDONGLE_MAX_AUTO_PURCHASE_CNY`

## 문서 바로가기
- [시스템 아키텍처 설계서](docs/ARCHITECTURE.md)
- [컴플라이언스 및 마켓 정책 가이드](docs/MARKET_COMPLIANCE.md)
