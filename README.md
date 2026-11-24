# ddongle-shopping

중국 이커머스 플랫폼(1688, 타오바오, 티몰, 알리익스프레스 등)에서 한국 시장에 경쟁력 있는 상품을 발굴·검증·현지화하여 **네이버 스마트스토어, 쿠팡** 등 국내 오픈마켓에 자동으로 등록하고 운영하기 위한 소싱/리셀링 자동화 시스템 설계 저장소입니다.

> 현재 단계: **시스템 아키텍처 설계 및 프로젝트 스켈레톤 구성 완료** (코드 구현 전)

## 핵심 목표
1. **데이터 기반 상품 발굴**: 국내 수요(검색량/경쟁강도)와 중국 도매 공급가(이미지 역검색/키워드 수집)를 연결해 마진이 남는 상품 선별
2. **컴플라이언스 자동 방어**: KC 인증 대상, 상표권/지재권 침해, 통관 금지 품목을 등록 전 자동 필터링하여 마켓 계정 정지 리스크 최소화
3. **고품질 현지화(Localization)**: LLM 기반 SEO 상품명 생성, 중국어 상세 이미지 OCR 번역 및 인페인팅, 한국형 상세페이지 자동 조립
4. **멀티 마켓 통합 등록**: 표준 상품 스키마(Canonical Product)를 정의하고 마켓별 어댑터(네이버, 쿠팡 등)로 일괄 등록
5. **Human-in-the-Loop 검수**: 완전 무인 등록의 법적/정책적 리스크를 막기 위해 `자동 수집·가공 → 대시보드 최종 승인 → 마켓 등록` 워크플로우 채택

## 디렉토리 구조

```text
ddongle-shopping/
├── Dockerfile                  # Python 3.12-slim 비루트(UID 10001) + 한글 폰트 기반 앱 이미지
├── compose.yaml                # ddongle-app + postgres(pgvector) + redis (+ worker 프로파일)
├── pyproject.toml              # 패키지 및 테스트 메타데이터
├── requirements.txt            # Python 런타임 의존성
├── setup.sh / run.sh           # 로컬 개발환경(.venv, .env, secrets/) 초기화 및 실행 스크립트
├── .env.example                # 환경변수 템플릿
├── docs/
│   ├── ARCHITECTURE.md         # 전체 시스템 아키텍처, 모듈 설계, 데이터 모델, 구현 로드맵
│   └── MARKET_COMPLIANCE.md    # KC인증, 지재권, 관세/통관 및 마켓별 등록 정책 체크리스트
├── services/
│   ├── api/                    # FastAPI 웹/API 엔트리포인트 및 /healthz (구현 예정)
│   ├── sourcing/               # 국내 트렌드 수집 & 중국 플랫폼(1688/타오바오 등) 크롤링/API
│   ├── compliance/             # 금지어, 상표권(KIPRIS), KC인증/위해상품 자동 필터링
│   ├── localization/           # LLM 번역·SEO, 이미지 OCR/인페인팅, 상세페이지 템플릿 생성
│   ├── pricing/                # 환율, 무게/부피 배송비, 관부가세, 마켓 수수료 기반 마진 계산
│   ├── marketplaces/           # 네이버 스마트스토어, 쿠팡 윙 등 마켓 API 연동 어댑터
│   └── sync/                   # 원본 품절/가격 변동 감지 및 주문/송장 자동화 (Phase 2)
├── shared/                     # 표준 상품 스키마(Canonical Model), 공통 설정 및 유틸리티
├── dashboard/                  # 소싱 후보 검수·승인 및 운영 모니터링 웹 UI
└── infra/                      # 추가 인프라/마이그레이션/배포 스크립트
```

## Docker 컨테이너 구성 (실행 준비)

1. 환경 변수 및 시크릿 디렉토리 준비:
   ```sh
   cp .env.example .env
   mkdir -p secrets
   ```
2. 컨테이너 빌드 및 실행 (호스트 포트 `8800` 사용, `SFC-Studio`의 `8765-8766`과 분리):
   ```sh
   docker compose up -d --build
   # 비동기 워커(Celery)까지 함께 실행할 경우:
   docker compose --profile worker up -d --build
   ```
   - 로컬 접속: `http://127.0.0.1:8800`
   - Tailscale Serve 연동: `tailscale serve --bg --https=8800 http://127.0.0.1:8800` (`https://<tailscale-host>:8800`)

## 문서 바로가기
- [시스템 아키텍처 설계서](docs/ARCHITECTURE.md)
- [컴플라이언스 및 마켓 정책 가이드](docs/MARKET_COMPLIANCE.md)
