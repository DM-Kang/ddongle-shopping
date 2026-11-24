"""Automated compliance checks for Korean e-commerce import and listing rules."""

from __future__ import annotations

import re

from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    ComplianceIssue,
    ComplianceReport,
    ComplianceStatus,
    SourcingCandidate,
)

# High-risk brands and character IPs commonly found on Chinese wholesale sites.
_IP_BLACKLIST: tuple[str, ...] = (
    "nike", "나이키", "adidas", "아디다스", "dyson", "다이슨",
    "sanrio", "산리오", "hello kitty", "헬로키티", "kuromi", "쿠로미",
    "disney", "디즈니", "pokemon", "포켓몬", "nintendo", "닌텐도",
    "lego", "레고", "apple", "airpods", "에어팟", "chanel", "샤넬",
    "louis vuitton", "루이비통", "gucci", "구찌", "supreme", "슈프림",
)

# Prohibited customs items regardless of business model.
_CUSTOMS_PROHIBITED_TERMS: tuple[str, ...] = (
    "단품배터리", "리튬배터리단품", "모형총기", "비비탄총", "도검", "의약품",
    "수면제", "가연성에어로졸", "대마", "cbd", "电子烟", "管制刀具", "药品",
)

# Categories requiring KC certification (or strict buying-agency notice rules).
_KC_RULES: list[tuple[str, tuple[str, ...], bool]] = [
    # (rule_code, keywords, buying_agency_exempt_possible)
    ("KC_KIDS", ("유아", "아동", "어린이", "아기", "완구", "장난감", "儿童", "玩具", "婴儿"), False),
    ("KC_CHEMICAL", ("방향제", "디퓨저", "세정제", "탈취제", "香薰", "清洁剂"), False),
    ("KC_FOOD_CONTACT", ("식기", "텀블러", "조리도구", "도시락통", "보온병", "餐具", "保温杯"), False),
    ("KC_ELECTRICAL", ("220v", "어댑터", "플러그", "전기", "충전기", "가습기", "适配器", "插头", "充电"), True),
    ("KC_WIRELESS", ("블루투스", "와이파이", "wifi", "bluetooth", "무선", "无线", "蓝牙"), True),
]

# Medical or exaggerated efficacy phrases banned on Korean marketplaces.
_FORBIDDEN_REPLACEMENTS: dict[str, str] = {
    "치료": "케어",
    "완치": "관리",
    "살균 99.9%": "청결 관리",
    "살균 99%": "청결 관리",
    "항균 99.9%": "위생 관리",
    "아토피": "민감 피부",
    "다이어트": "바디 관리",
    "탈모 방지": "두피 케어",
    "FDA 승인": "해외 제조",
    "治疗": "케어",
    "杀菌99%": "청결 관리",
    "减肥": "라인 관리",
    "防脱发": "두피 케어",
}


class ComplianceEngine:
    """Evaluates sourcing candidates for IP, KC, customs, and forbidden-word risks."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _combined_text(self, candidate: SourcingCandidate) -> str:
        parts = [
            candidate.raw_title,
            candidate.raw_description,
            candidate.category_hint,
            " ".join(candidate.ocr_texts),
            " ".join(opt.raw_name for opt in candidate.options),
        ]
        return " ".join(part for part in parts if part).strip()

    def _check_ip_trademark(self, text: str) -> list[ComplianceIssue]:
        lowered = text.lower()
        issues: list[ComplianceIssue] = []
        for term in _IP_BLACKLIST:
            if term in lowered:
                issues.append(
                    ComplianceIssue(
                        category="IP_TRADEMARK",
                        severity=ComplianceStatus.BLOCK,
                        code="IP_BLACKLIST_MATCH",
                        matched_term=term,
                        message=f"상표권/캐릭터 지재권 침해 의심 키워드('{term}')가 검출되었습니다.",
                        suggestion="정품 유통 증빙이 없으면 등록을 차단하세요.",
                    )
                )
        return issues

    def _check_kc_and_customs(
        self,
        text: str,
        business_model: BusinessModel,
    ) -> tuple[list[ComplianceIssue], bool, bool]:
        lowered = text.lower()
        issues: list[ComplianceIssue] = []
        kc_required = False
        exempt_possible = False

        for term in _CUSTOMS_PROHIBITED_TERMS:
            if term in lowered:
                issues.append(
                    ComplianceIssue(
                        category="CUSTOMS",
                        severity=ComplianceStatus.BLOCK,
                        code="CUSTOMS_PROHIBITED",
                        matched_term=term,
                        message=f"통관 금지/제한 의심 품목('{term}')이 포함되어 있습니다.",
                        suggestion="세관 통관 불가 위험으로 소싱에서 제외하세요.",
                    )
                )

        for code, keywords, allow_agency_exempt in _KC_RULES:
            matched = next((kw for kw in keywords if kw in lowered), None)
            if not matched:
                continue
            kc_required = True
            if business_model == BusinessModel.BUYING_AGENCY and allow_agency_exempt:
                exempt_possible = True
                issues.append(
                    ComplianceIssue(
                        category="KC_CERT",
                        severity=ComplianceStatus.REVIEW,
                        code=code,
                        matched_term=matched,
                        message=f"KC 인증 대상('{matched}')이나 구매대행 특례 적용 가능 여부를 검수해야 합니다.",
                        suggestion="상세페이지에 구매대행 KC 면제 고지 문구를 필수 삽입하세요.",
                    )
                )
            else:
                severity = (
                    ComplianceStatus.BLOCK
                    if business_model == BusinessModel.BULK_IMPORT and code in {"KC_KIDS", "KC_CHEMICAL"}
                    else ComplianceStatus.REVIEW
                )
                issues.append(
                    ComplianceIssue(
                        category="KC_CERT",
                        severity=severity,
                        code=code,
                        matched_term=matched,
                        message=f"법적 안전인증/식약처 검사 대상('{matched}')입니다. 무인증 판매 시 제재 대상입니다.",
                        suggestion="KC 인증번호 확보 또는 사입 제외가 필요합니다.",
                    )
                )

        return issues, kc_required, exempt_possible

    def _check_and_purify_forbidden_words(self, text: str) -> tuple[list[ComplianceIssue], str]:
        purified = text
        issues: list[ComplianceIssue] = []
        for bad_term, safe_term in _FORBIDDEN_REPLACEMENTS.items():
            if re.search(re.escape(bad_term), purified, flags=re.IGNORECASE):
                purified = re.sub(re.escape(bad_term), safe_term, purified, flags=re.IGNORECASE)
                issues.append(
                    ComplianceIssue(
                        category="FORBIDDEN_WORD",
                        severity=ComplianceStatus.REVIEW,
                        code="FORBIDDEN_EFFICACY_CLAIM",
                        matched_term=bad_term,
                        message=f"과대광고/의학적 효능 금지어('{bad_term}') 검출 — '{safe_term}'(으)로 순화 권고.",
                        suggestion=f"'{safe_term}'(으)로 치환 후 최종 확인하세요.",
                    )
                )
        return issues, purified

    def evaluate(
        self,
        candidate: SourcingCandidate,
        business_model: BusinessModel = BusinessModel.BUYING_AGENCY,
    ) -> ComplianceReport:
        """Run all compliance guardrails and compute aggregate PASS/REVIEW/BLOCK status."""
        combined = self._combined_text(candidate)
        ip_issues = self._check_ip_trademark(combined)
        kc_issues, kc_required, exempt_possible = self._check_kc_and_customs(combined, business_model)
        word_issues, purified_title = self._check_and_purify_forbidden_words(candidate.raw_title)

        all_issues = [*ip_issues, *kc_issues, *word_issues]
        if any(i.severity == ComplianceStatus.BLOCK for i in all_issues):
            status = ComplianceStatus.BLOCK
        elif any(i.severity == ComplianceStatus.REVIEW for i in all_issues):
            status = ComplianceStatus.REVIEW
        else:
            status = ComplianceStatus.PASS

        return ComplianceReport(
            status=status,
            kc_required=kc_required,
            buying_agency_exempt_possible=exempt_possible,
            purified_text=purified_title,
            issues=all_issues,
        )
