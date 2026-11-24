"""Base marketplace adapter interface, category matcher, and product notice builder."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from shared.schemas import (
    BusinessModel,
    CanonicalProduct,
    ComplianceStatus,
    MarketplacePublishResult,
    MarketplaceType,
    ReviewStatus,
)

# Representative leaf category catalogs (extendable via marketplace API sync).
_CATEGORY_CATALOG: dict[MarketplaceType, list[dict[str, Any]]] = {
    MarketplaceType.NAVER: [
        {
            "category_id": "50004623",
            "path": "생활/건강 > 주방용품 > 주방수납용품 > 선반/정리대",
            "keywords": ("주방", "수납", "선반", "정리대", "싱크대", "무타공", "정리"),
        },
        {
            "category_id": "50004411",
            "path": "생활/건강 > 문구/사무용품 > 데스크용품 > 데스크정리함",
            "keywords": ("데스크", "책상", "사무실", "서류", "수납함", "오거나이저", "우드"),
        },
        {
            "category_id": "50003782",
            "path": "스포츠/레저 > 캠핑 > 캠핑용품 > 랜턴",
            "keywords": ("캠핑", "랜턴", "텐트조명", "아웃도어", "led", "조명"),
        },
        {
            "category_id": "50004111",
            "path": "생활/건강 > 생활용품 > 수납/정리용품 > 기타수납용품",
            "keywords": ("수납", "정리", "생활", "용품"),
        },
    ],
    MarketplaceType.COUPANG: [
        {
            "category_id": "81234",
            "path": "주방용품 > 주방수납/정리 > 주방선반/정리대",
            "keywords": ("주방", "수납", "선반", "정리대", "싱크대", "무타공"),
        },
        {
            "category_id": "74109",
            "path": "문구/오피스 > 사무용품 > 데스크정리함/트레이",
            "keywords": ("데스크", "책상", "사무실", "서류", "수납함", "오거나이저", "우드"),
        },
        {
            "category_id": "69312",
            "path": "스포츠/레저 > 캠핑 > 캠핑랜턴/조명",
            "keywords": ("캠핑", "랜턴", "텐트조명", "아웃도어", "led", "조명"),
        },
        {
            "category_id": "70001",
            "path": "생활용품 > 수납/정리 > 다용도정리함",
            "keywords": ("수납", "정리", "생활", "용품"),
        },
    ],
}


class CategoryMatcher:
    """Matches product titles/hints to Naver and Coupang leaf category IDs."""

    @staticmethod
    def match(marketplace: MarketplaceType, text: str) -> dict[str, Any]:
        """Score leaf categories by keyword overlap and return the best match."""
        lowered = text.lower()
        catalog = _CATEGORY_CATALOG[marketplace]
        best = catalog[-1]
        best_score = -1

        for entry in catalog:
            score = sum(2 if kw in lowered else 0 for kw in entry["keywords"])
            if score > best_score:
                best_score = score
                best = entry

        return {
            "category_id": best["category_id"],
            "path": best["path"],
            "confidence": round(min(0.55 + best_score * 0.08, 0.98), 2),
        }


class ProductNoticeBuilder:
    """Builds mandatory Korean e-commerce product notice fields (상품정보제공고시)."""

    @staticmethod
    def build(product: CanonicalProduct) -> dict[str, str]:
        """Construct standard notice fields required by Naver and Coupang."""
        origin = "중국 (OEM)"
        import_note = (
            "해외구매대행 상품 (수입신고 필증 대상 확인)"
            if product.business_model == BusinessModel.BUYING_AGENCY
            else "정식 수입 통관 완료"
        )
        kc_note = (
            "상세페이지 내 구매대행 특례 고지 참조"
            if product.compliance.kc_required and product.compliance.buying_agency_exempt_possible
            else ("KC 인증 확인 필요" if product.compliance.kc_required else "해당 없음")
        )
        return {
            "품명 및 모델명": product.localization.naver_title,
            "제조국(원산지)": origin,
            "제조자/수입자": product.candidate.seller.seller_name,
            "KC 인증 필 유무": kc_note,
            "통관/유통 구분": import_note,
            "A/S 책임자와 전화번호": "뚱글쇼핑 고객센터 (상세페이지 참고)",
        }


class BaseMarketplaceAdapter(ABC):
    """Abstract base class for Korean marketplace integrations."""

    marketplace: MarketplaceType

    def validate_publishable(self, product: CanonicalProduct) -> None:
        """Enforce Human-in-the-Loop approval and compliance guardrails before publishing."""
        if product.compliance.status == ComplianceStatus.BLOCK:
            raise ValueError("컴플라이언스 차단(BLOCK) 상품은 마켓에 등록할 수 없습니다.")
        if product.review_status != ReviewStatus.APPROVED:
            raise ValueError("검수 승인(APPROVED)된 상품만 마켓에 등록할 수 있습니다.")

    @abstractmethod
    def build_payload(self, product: CanonicalProduct) -> dict[str, Any]:
        """Transform a CanonicalProduct into the target marketplace API payload."""

    @abstractmethod
    def publish(self, product: CanonicalProduct) -> MarketplacePublishResult:
        """Publish or update a product on the target marketplace."""
