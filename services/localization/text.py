"""Chinese-to-Korean product title SEO optimization and option normalization."""

from __future__ import annotations

import re

from shared.config import Settings, get_settings
from shared.schemas import LocalizedOption, SourcingCandidate

_CN_TO_KR_TOKENS: dict[str, str] = {
    "厨房": "주방",
    "多功能": "다용도",
    "伸缩": "길이조절",
    "收纳架": "수납선반",
    "收纳盒": "수납함",
    "整理架": "정리대",
    "置物架": "정리선반",
    "免打孔": "무타공",
    "台面": "싱크대",
    "桌面": "데스크",
    "木质": "우드",
    "办公室": "사무실",
    "文件": "서류",
    "户外": "아웃도어",
    "露营": "캠핑",
    "复古": "레트로",
    "LED灯": "LED 랜턴",
    "便携": "휴대용",
    "帐篷灯": "텐트조명",
    "升级款": "고급형",
    "基础款": "기본형",
    "标准款": "표준형",
    "均码": "프리사이즈",
    "大号": "대형",
    "中号": "중형",
    "小号": "소형",
    "双层": "2단",
    "黑色": "블랙",
    "白色": "화이트",
    "灰色": "그레이",
    "粉色": "핑크",
    "原木色": "원목",
    "胡桃色": "월넛",
    "卡其色": "카키",
    "套餐一": "세트A",
    "套餐二": "세트B",
}


class TextLocalizer:
    """Translates and formats Chinese titles/SKUs into Naver & Coupang SEO standards."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def _translate_tokens(raw_text: str) -> str:
        translated = raw_text
        for cn, kr in sorted(_CN_TO_KR_TOKENS.items(), key=lambda kv: len(kv[0]), reverse=True):
            translated = translated.replace(cn, f" {kr} ")
        # Remove remaining CJK characters if dictionary left fragments, keeping Hangul/ASCII/digits.
        cleaned = re.sub(r"[\u4e00-\u9fff]+", " ", translated)
        cleaned = re.sub(r"[^\w\s가-힣-]", " ", cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()

    @staticmethod
    def format_naver_title(raw_korean: str) -> str:
        """Apply Naver SmartStore SEO rules: deduplicate tokens and cap at 50 chars."""
        seen: set[str] = set()
        tokens: list[str] = []
        for word in raw_korean.split():
            norm = word.lower()
            if norm not in seen:
                seen.add(norm)
                tokens.append(word)
        result = ""
        for token in tokens:
            candidate = f"{result} {token}".strip()
            if len(candidate) > 50:
                break
            result = candidate
        return result or raw_korean[:50]

    @staticmethod
    def format_coupang_title(raw_korean: str, category_hint: str = "") -> str:
        """Format Coupang title cleanly without keyword stuffing or banned symbols."""
        clean = re.sub(r"[★☆!【】\[\]()]+", " ", raw_korean)
        clean = re.sub(r"\s+", " ", clean).strip()
        leaf = category_hint.split(">")[-1].strip() if category_hint else ""
        if leaf and leaf not in clean:
            clean = f"{clean} {leaf}".strip()
        return clean[:80]

    def normalize_options(
        self,
        candidate: SourcingCandidate,
        option_prices_krw: dict[str, int] | None = None,
    ) -> list[LocalizedOption]:
        """Map raw Chinese SKU options to standardized Korean options."""
        price_map = option_prices_krw or {}
        normalized: list[LocalizedOption] = []
        for opt in candidate.options:
            kr_name = self._translate_tokens(opt.raw_name) or opt.raw_name
            normalized.append(
                LocalizedOption(
                    sku_id=opt.sku_id,
                    raw_name=opt.raw_name,
                    korean_name=kr_name[:25],
                    price_cny=opt.price_cny,
                    price_krw=price_map.get(opt.sku_id, 0),
                    stock=opt.stock,
                    in_stock=opt.stock > 0,
                )
            )
        return normalized

    def localize(
        self,
        candidate: SourcingCandidate,
        purified_title: str | None = None,
        option_prices_krw: dict[str, int] | None = None,
    ) -> tuple[str, str, list[str], list[LocalizedOption]]:
        """Generate Naver SEO title, Coupang title, selling points, and normalized options."""
        base_text = purified_title or candidate.raw_title
        korean_base = self._translate_tokens(base_text)
        if not korean_base:
            korean_base = candidate.category_hint.split(">")[-1].strip() or "생활 수납 용품"

        naver_title = self.format_naver_title(korean_base)
        coupang_title = self.format_coupang_title(korean_base, candidate.category_hint)
        selling_points = [
            f"핵심 스펙: {self._translate_tokens(candidate.raw_description) or '견고한 마감과 실용적 디자인'}",
            f"검증된 공급처 등급: {candidate.seller.grade} ({candidate.seller.score}점)",
            "출고 전 검수 및 한국어 상세 안내 제공",
        ]
        options = self.normalize_options(candidate, option_prices_krw=option_prices_krw)
        return naver_title, coupang_title, selling_points, options
