"""Structured Korean conversion-funnel copywriting architect for visual detail pages."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    ComplianceReport,
    LocalizedOption,
    SourcingCandidate,
)

THEME_PRESETS: dict[str, dict[str, str]] = {
    "warm_living": {
        "label": "웜 리빙 에디토리얼 (바라하우스 스타일)",
        "brand_en": "DDONGLE ATELIER",
        "series_en": "CURATED LIVING",
        "bg_primary": "#FFFFFF",
        "bg_warm": "#F5F3EE",
        "bg_soft": "#EFECE7",
        "bg_dark": "#332F2C",
        "accent": "#8C735B",
        "accent_soft": "#C7B8A8",
        "accent_deep": "#5C4938",
        "promo": "#FF4D29",
        "warning": "#D94141",
        "text_main": "#222222",
        "text_muted": "#6B645C",
    },
    "clean_tech": {
        "label": "클린 테크 / 미니멀 모던",
        "brand_en": "DDONGLE STUDIO",
        "series_en": "SMART ESSENTIALS",
        "bg_primary": "#FFFFFF",
        "bg_warm": "#F4F6F9",
        "bg_soft": "#EAEEF4",
        "bg_dark": "#18212F",
        "accent": "#2B59C3",
        "accent_soft": "#B7C7E8",
        "accent_deep": "#1D3E8A",
        "promo": "#FF4D29",
        "warning": "#D94141",
        "text_main": "#111827",
        "text_muted": "#5A6577",
    },
    "outdoor_camping": {
        "label": "아웃도어 / 캠핑 유틸리티",
        "brand_en": "DDONGLE FIELD",
        "series_en": "OUTDOOR GEAR",
        "bg_primary": "#FFFFFF",
        "bg_warm": "#F3F2EC",
        "bg_soft": "#E7E4D8",
        "bg_dark": "#232B24",
        "accent": "#5A6B4C",
        "accent_soft": "#BFC7B2",
        "accent_deep": "#39462F",
        "promo": "#E05A2B",
        "warning": "#D94141",
        "text_main": "#1F241F",
        "text_muted": "#5F665B",
    },
}


def detect_theme(category_hint: str, title: str) -> str:
    """Select an editorial visual theme based on product category and title."""
    combined = f"{category_hint} {title}".lower()
    if any(k in combined for k in ("캠핑", "랜턴", "아웃도어", "outdoor", "camping", "텐트")):
        return "outdoor_camping"
    if any(k in combined for k in ("전자", "디지털", "usb", "led", "충전", "가전", "모니터", "데스크")):
        return "clean_tech"
    return "warm_living"


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


class DetailCopyArchitect:
    """Produces structured 8-stage Korean conversion-funnel copy for product detail pages."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def build_copy(
        self,
        candidate: SourcingCandidate,
        naver_title: str,
        selling_points: list[str],
        options: list[LocalizedOption],
        business_model: BusinessModel,
        compliance: ComplianceReport,
        theme: str | None = None,
        use_llm: bool = True,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build structured conversion copy JSON, optionally refined by configured LLM."""
        selected_theme = theme if theme in THEME_PRESETS else detect_theme(candidate.category_hint, naver_title)
        copy_data = self._build_deterministic_copy(
            candidate=candidate,
            naver_title=naver_title,
            selling_points=selling_points,
            options=options,
            business_model=business_model,
            compliance=compliance,
            theme=selected_theme,
        )

        if use_llm:
            llm_patch = self._try_llm_refinement(
                candidate=candidate,
                naver_title=naver_title,
                selling_points=selling_points,
                base_copy=copy_data,
            )
            if llm_patch:
                copy_data = self._deep_merge(copy_data, llm_patch)

        if overrides:
            copy_data = self._deep_merge(copy_data, overrides)

        copy_data["theme"] = selected_theme
        return copy_data

    def _deep_merge(self, base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        merged = dict(base)
        for key, value in patch.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = self._deep_merge(merged[key], value)
            elif value is not None:
                merged[key] = value
        return merged

    def _build_deterministic_copy(
        self,
        candidate: SourcingCandidate,
        naver_title: str,
        selling_points: list[str],
        options: list[LocalizedOption],
        business_model: BusinessModel,
        compliance: ComplianceReport,
        theme: str,
    ) -> dict[str, Any]:
        preset = THEME_PRESETS[theme]
        w_cm, d_cm, h_cm = candidate.dimensions_cm
        combined = f"{naver_title} {candidate.category_hint}".lower()

        if any(k in combined for k in ("주방", "수납", "선반", "정리")):
            pain_points = [
                "좁은 조리대 위, 자주 쓰는 양념통과 식기들이 매번 어지럽게 쌓여 있나요?",
                "벽에 못을 박거나 타일에 구멍을 내기 부담스러워 선반 설치를 미루고 계셨나요?",
                "조금만 무거운 냄비나 가전을 올리면 선반이 흔들리거나 휘어질까 걱정되셨나요?",
                "물기가 많은 공간이라 쉽게 녹슬지 않고 닦기 편한 소재를 찾고 계셨나요?",
            ]
            solution_title = "공간에 맞춰 자유롭게, 흔들림 없는 맞춤 수납 솔루션"
            capsule_tags = ["길이조절", "무타공설치", "고하중지지", "위생적마감"]
            checkpoints = [
                {"no": "01", "title": "공간 맞춤형 자유 조절 설계", "desc": "주방 싱크대 폭과 동선에 맞춰 간편하게 확장·배치할 수 있어 죽은 공간을 살려줍니다."},
                {"no": "02", "title": "흔들림 없는 고강도 하중 설계", "desc": "견고한 프레임과 미끄럼 방지 패드로 무거운 주방용품도 안정적으로 지지합니다."},
                {"no": "03", "title": "물과 오염에 강한 프리미엄 코팅", "desc": "생활 스크래치와 습기에 강한 표면 마감으로 물티슈 한 장이면 깔끔하게 관리됩니다."},
                {"no": "04", "title": "누구나 3분 간편 무타공 설치", "desc": "복잡한 공구나 타일 손상 없이 받아보신 그대로 손쉽게 조립해 바로 사용할 수 있습니다."},
            ]
            compare_rows = [
                {"label": "내구성 & 지지력", "standard": "얇은 프레임으로 처짐 발생", "ours": "보강 설계로 흔들림 최소화"},
                {"label": "표면 마감", "standard": "습기에 약하고 변색 우려", "ours": "생활 방수·오염 방지 코팅"},
                {"label": "설치 편의성", "standard": "벽면 타공 또는 복잡한 공구", "ours": "타공 없는 간편 조립 구조"},
                {"label": "공간 활용도", "standard": "고정 사이즈로 애매한 배치", "ours": "실사용 환경에 맞춘 최적 비율"},
            ]
        elif any(k in combined for k in ("캠핑", "랜턴", "조명", "아웃도어")):
            pain_points = [
                "감성 캠핑 분위기를 살려주면서도 실제로 밤에 충분히 밝은 랜턴을 찾고 계신가요?",
                "갑작스러운 이슬이나 가벼운 비에도 고장 걱정 없이 쓸 수 있어야 하지 않을까요?",
                "일회용 건전지 교체 없이 USB로 간편하게 충전해 오래 쓰고 싶으신가요?",
                "무겁고 부피만 큰 조명 대신 가볍게 들고 다닐 휴대용 랜턴이 필요하신가요?",
            ]
            solution_title = "어두운 밤을 따스하게 채우는 실전형 아웃도어 라이트"
            capsule_tags = ["감성무드", "USB충전", "생활방수", "초경량휴대"]
            checkpoints = [
                {"no": "01", "title": "눈부심 적은 은은한 웜 라이트", "desc": "텐트 내부와 테이블 위를 감성적으로 채워주며 야간 시야 확보에도 충분합니다."},
                {"no": "02", "title": "캠핑 환경에 맞춘 실용 내구성", "desc": "야외 이동과 보관 중 충격에 강한 튼튼한 하우징으로 안심하고 휴대합니다."},
                {"no": "03", "title": "간편한 USB 충전 & 긴 사용시간", "desc": "보조배터리와 호환되는 충전 방식으로 박지에서도 끊김 없이 사용할 수 있습니다."},
                {"no": "04", "title": "걸고 세우는 2-WAY 멀티 거치", "desc": "랜턴 스탠드에 걸거나 테이블에 바로 올려 상황에 맞게 자유롭게 연출합니다."},
            ]
            compare_rows = [
                {"label": "빛 색감", "standard": "차갑고 눈부신 직광", "ours": "공간을 살리는 웜톤 확산광"},
                {"label": "전원 방식", "standard": "번거로운 건전지 수시 교체", "ours": "범용 USB 간편 충전 지원"},
                {"label": "휴대 무게", "standard": "무겁고 부피가 큰 본체", "ours": f"{candidate.actual_weight_kg:.2f}kg 컴팩트 경량 설계"},
                {"label": "활용성", "standard": "야외 전용 단일 거치", "ours": "실내 무드등 겸용 2-WAY"},
            ]
        else:
            pain_points = [
                "겉보기엔 예쁘지만 막상 받아보면 마감이 아쉽고 금방 망가지는 제품에 실망하셨나요?",
                "우리 집 인테리어와 자연스럽게 어우러지는 군더더기 없는 디자인을 찾고 계신가요?",
                "매일 손이 닿는 제품인 만큼 위생적이고 관리가 편한 소재인지 중요하게 보시나요?",
                "가격 대비 소재와 디테일까지 확실하게 검수된 합리적인 선택을 원하시나요?",
            ]
            solution_title = "일상의 불편을 덜어주는 디테일 중심 셀렉트"
            capsule_tags = ["정교한마감", "감성디자인", "손쉬운관리", "검증된품질"]
            checkpoints = [
                {"no": "01", "title": "공간에 자연스럽게 스며드는 무드", "desc": "튀지 않는 균형 잡힌 컬러와 비례감으로 어떤 공간에도 조화롭게 어울립니다."},
                {"no": "02", "title": "실사용에서 체감되는 탄탄한 마감", "desc": "모서리와 접합부까지 세심하게 가공해 매일 사용해도 안정감이 느껴집니다."},
                {"no": "03", "title": "바쁜 일상 속 10초 클린 케어", "desc": "복잡한 관리 없이 가볍게 닦아내는 것만으로 처음의 깔끔함을 오래 유지합니다."},
                {"no": "04", "title": "출고 전 자체 기준 검수 완료", "desc": f"평점 {candidate.seller.rating:.1f} · {candidate.seller.grade}등급 공급처 선별 및 국내 기준 검수를 거쳐 발송합니다."},
            ]
            compare_rows = [
                {"label": "소재 & 마감", "standard": "거친 절단면과 흔들림", "ours": "부드러운 라운드 마감과 안정감"},
                {"label": "디자인 밸런스", "standard": "투박하고 이질적인 색감", "ours": "한국 주거 공간 맞춤 톤앤매너"},
                {"label": "내구 신뢰도", "standard": "단기 사용 후 변형 우려", "ours": "엄선된 생산 라인업 꼼꼼한 검수"},
                {"label": "사후 안내", "standard": "불명확한 외국어 설명서", "ours": "한국어 상세 가이드 및 CS 대응"},
            ]

        option_rows = [
            {
                "name": o.korean_name,
                "price": f"{o.price_krw:,}원" if o.price_krw else "기본가",
                "status": "즉시주문" if o.in_stock else "일시품절",
            }
            for o in options[:6]
        ] or [{"name": "기본 단품 구성", "price": "상단 옵션 참조", "status": "즉시주문"}]

        agency_notice = (
            "본 상품은 해외구매대행 상품으로, 관세청 통관 규정에 따라 주문 시 수취인 성함과 일치하는 개인통관고유부호 입력이 필수입니다."
            if business_model == BusinessModel.BUYING_AGENCY
            else "정식 수입 통관 절차를 거쳐 국내 기준 검수 후 발송되는 상품입니다."
        )
        kc_notice = (
            "「전기용품 및 생활용품 안전관리법」에 따른 구매대행 특례 안내 대상 품목으로, 개인 자가사용 목적 주문에 한해 구매대행이 진행됩니다."
            if (compliance.kc_required and compliance.buying_agency_exempt_possible)
            else ""
        )

        spec_rows = [
            {"key": "상품명", "val": naver_title},
            {"key": "권장 규격 (가로×세로×높이)", "val": f"약 {w_cm:.0f} × {d_cm:.0f} × {h_cm:.0f} cm"},
            {"key": "제품 중량", "val": f"약 {candidate.actual_weight_kg:.2f} kg (포장 제외 기준)"},
            {"key": "공급처 신뢰 등급", "val": f"{candidate.seller.grade}등급 ({candidate.seller.score:.1f}점 / 출고준수율 {int(candidate.seller.ship_48h_rate * 100)}%)"},
            {"key": "배송 및 통관 형태", "val": "해외구매대행 (평균 영업일 7~12일)" if business_model == BusinessModel.BUYING_AGENCY else "국내 발송 (영업일 2~3일)"},
        ]
        if selling_points:
            spec_rows.append({"key": "주요 체크포인트", "val": selling_points[0][:68]})

        return {
            "theme": theme,
            "brand_en": preset["brand_en"],
            "series_en": preset["series_en"],
            "hero_eyebrow": "DAILY LIVING COLLECTION",
            "headline": naver_title,
            "subheadline": "매일 마주하는 공간의 품격을 한 단계 높여주는 디테일",
            "capsule_tags": capsule_tags,
            "color_notice": {
                "title": "COLOR & DETAIL NOTICE",
                "heading": "구매 전 색감 및 사이즈 안내",
                "body": "촬영 환경의 조명 밝기와 모니터·모바일 디스플레이 설정에 따라 실제 색감과 미세한 차이가 있을 수 있습니다. 상세 하단 규격 수치를 꼭 먼저 확인해 주세요.",
            },
            "pain_points": pain_points,
            "solution_title": solution_title,
            "solution_subtitle": "그래서 불필요한 거품은 빼고, 매일 쓰기 좋은 본질에만 집중했습니다.",
            "checkpoints": checkpoints,
            "feature_callout": {
                "eyebrow": "DETAIL & MATERIAL",
                "title": "보이지 않는 부분까지 완성한 꼼꼼한 마감",
                "body": selling_points[0] if selling_points else "튼튼한 구조와 세련된 비율로 오래도록 만족스러운 사용감을 선사합니다.",
                "bullets": selling_points[:3],
            },
            "comparison": {
                "eyebrow": "WHY DDONGLE SELECT",
                "title": "비슷해 보여도 디테일의 차이는 분명합니다",
                "left_title": "일반 저가형 제품",
                "right_title": "뚱글 셀렉트",
                "rows": compare_rows,
            },
            "specs": {
                "eyebrow": "SIZE & SPECIFICATION",
                "title": "제품 규격 및 옵션 안내",
                "dimensions": {"width_cm": w_cm, "depth_cm": d_cm, "height_cm": h_cm},
                "spec_rows": spec_rows,
                "option_rows": option_rows,
            },
            "notices": {
                "care_items": [
                    {"no": "01", "title": "부드러운 마른 천 관리", "desc": "강한 연마제나 철수세미 대신 부드러운 천으로 가볍게 닦아 관리해 주세요."},
                    {"no": "02", "title": "수평 및 체결 상태 확인", "desc": "사용 전 조립 부위와 수평을 한 번 더 확인하시면 더욱 안정적으로 사용할 수 있습니다."},
                    {"no": "03", "title": "제조 공정상 미세 오차", "desc": "측정 위치에 따라 ±1~2cm의 미세 사이즈 오차가 발생할 수 있습니다."},
                ],
                "agency_notice": agency_notice,
                "kc_notice": kc_notice,
                "shipping_surcharges": [
                    {"label": "제주 및 도서산간 지역", "fee": "+5,000원 ~ +15,000원 (부피별 상이)"},
                    {"label": "해외 발송 후 단순 변심 취소/반품", "fee": "왕복 국제운송료 및 통관수수료 별도 청구"},
                ],
                "as_policy": "상품 수령 직후 파손이나 오배송이 확인된 경우, 48시간 이내 송장 및 박스 사진을 함께 접수해 주시면 신속하게 교환·환불 처리를 도와드립니다.",
            },
        }

    def _try_llm_refinement(
        self,
        candidate: SourcingCandidate,
        naver_title: str,
        selling_points: list[str],
        base_copy: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Optionally ask OpenAI, Gemini, or local Ollama to craft sharper Korean conversion copy."""
        prompt_payload = {
            "naver_title": naver_title,
            "raw_description": candidate.raw_description,
            "category_hint": candidate.category_hint,
            "selling_points": selling_points,
        }
        system_msg = (
            "당신은 한국 네이버 스마트스토어 고전환 상세페이지 카피라이터입니다. "
            "허위/과대 효능 표현(치료, 완치, 100% 살균 등)을 절대 쓰지 말고, "
            "JSON 형식으로만 응답하세요. 키: headline, subheadline, capsule_tags(4개), "
            "pain_points(4개 짧은 공감 질문), solution_title, checkpoints(4개 {no,title,desc})."
        )
        user_msg = json.dumps(prompt_payload, ensure_ascii=False)

        if self.settings.openai_api_key:
            try:
                resp = httpx.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                    json={
                        "model": "gpt-4o-mini",
                        "temperature": 0.4,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_msg},
                            {"role": "user", "content": user_msg},
                        ],
                    },
                    timeout=12.0,
                )
                if resp.is_success:
                    content = resp.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(_strip_json_fences(content))
                    if isinstance(parsed, dict):
                        return parsed
            except Exception:
                return None

        if self.settings.gemini_api_key:
            try:
                resp = httpx.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={self.settings.gemini_api_key}",
                    json={
                        "contents": [{"parts": [{"text": f"{system_msg}\n\n{user_msg}"}]}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                    timeout=12.0,
                )
                if resp.is_success:
                    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = json.loads(_strip_json_fences(text))
                    if isinstance(parsed, dict):
                        return parsed
            except Exception:
                return None

        return None
