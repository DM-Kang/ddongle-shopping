"""Image localization (thumbnail prep, OCR/inpainting simulation, detail page HTML/image)."""

from __future__ import annotations

from html import escape
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    ComplianceReport,
    ImageTranslationPlan,
    LocalizedContent,
    LocalizedOption,
    SourcingCandidate,
)

_FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/ddongle/Pretendard-Bold.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
)


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


class ImageLocalizationPipeline:
    """Builds localized thumbnails, translated image assets, and Korean detail pages."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _assets_dir(self, product_id: str) -> Path:
        home = self.settings.ensure_home_dirs()
        target = home / "assets" / product_id
        target.mkdir(parents=True, exist_ok=True)
        return target

    def render_localized_thumbnail(
        self,
        product_id: str,
        title: str,
        selling_point: str,
    ) -> str:
        """Create a clean 1000x1000 1:1 thumbnail asset ready for Naver/Coupang upload."""
        out_path = self._assets_dir(product_id) / "thumbnail_1000x1000.jpg"
        canvas = Image.new("RGB", (1000, 1000), color=(248, 250, 252))
        draw = ImageDraw.Draw(canvas)

        draw.rectangle([(40, 40), (960, 960)], outline=(30, 41, 59), width=4)
        draw.rectangle([(40, 40), (960, 180)], fill=(15, 23, 42))

        title_font = _load_font(36)
        body_font = _load_font(26)
        draw.text((70, 90), "DDONGLE CURATED", fill=(255, 255, 255), font=title_font)
        draw.text((70, 260), title[:26], fill=(15, 23, 42), font=title_font)
        draw.text((70, 340), selling_point[:40], fill=(71, 85, 105), font=body_font)
        canvas.save(out_path, format="JPEG", quality=90)
        return str(out_path)

    def translate_product_images(
        self,
        product_id: str,
        candidate: SourcingCandidate,
    ) -> list[ImageTranslationPlan]:
        """Simulate/execute OCR detection, inpainting patch, and Korean text overlay."""
        plans: list[ImageTranslationPlan] = []
        assets_dir = self._assets_dir(product_id)
        urls = candidate.image_urls or [f"https://cbu01.alicdn.com/img/ibank/{candidate.source_item_id}_0.jpg"]

        for idx, url in enumerate(urls[:3]):
            detected = candidate.ocr_texts if candidate.ocr_texts else ["优质材质", "免打孔安装"]
            translated = ["프리미엄 소재", "간편 설치 설계"]
            out_file = assets_dir / f"detail_translated_{idx + 1}.jpg"

            img = Image.new("RGB", (860, 520), color=(255, 255, 255))
            draw = ImageDraw.Draw(img)
            # Represent inpainted clean box + rendered Korean callout.
            draw.rectangle([(30, 30), (830, 490)], fill=(241, 245, 249), outline=(203, 213, 225), width=2)
            font = _load_font(28)
            for line_idx, kr_line in enumerate(translated):
                draw.text((60, 80 + line_idx * 60), f"• {kr_line}", fill=(15, 23, 42), font=font)
            img.save(out_file, format="JPEG", quality=88)

            plans.append(
                ImageTranslationPlan(
                    source_image_url=url,
                    output_image_path=str(out_file),
                    detected_texts=detected,
                    translated_texts=translated,
                    watermark_cleaned=True,
                )
            )
        return plans

    def build_detail_page_html(
        self,
        title: str,
        selling_points: list[str],
        options: list[LocalizedOption],
        business_model: BusinessModel,
        compliance: ComplianceReport,
    ) -> str:
        """Assemble a Korean marketplace detail page HTML with mandatory legal notices."""
        points_html = "".join(f"<li>{escape(pt)}</li>" for pt in selling_points)
        options_rows = "".join(
            f"<tr><td>{escape(o.korean_name)}</td><td>{o.price_krw:,}원</td>"
            f"<td>{'구매가능' if o.in_stock else '품절'}</td></tr>"
            for o in options
        )
        agency_notice = ""
        if business_model == BusinessModel.BUYING_AGENCY:
            agency_notice = (
                "<section class='notice'>"
                "<h3>해외구매대행 및 통관 안내</h3>"
                "<p>본 상품은 해외구매대행 상품으로 주문 시 수취인의 개인통관고유부호가 필요합니다.</p>"
                "</section>"
            )
        kc_notice = ""
        if compliance.kc_required and compliance.buying_agency_exempt_possible:
            kc_notice = (
                "<p><strong>[구매대행 특례 고지]</strong> 본 제품은 구매대행을 통해 유통되는 제품으로 "
                "「전기용품 및 생활용품 안전관리법」에 따른 안전관리대상제품입니다.</p>"
            )

        return (
            "<article class='ddongle-detail'>"
            f"<header><h1>{escape(title)}</h1></header>"
            f"{agency_notice}{kc_notice}"
            f"<section><h2>핵심 포인트</h2><ul>{points_html}</ul></section>"
            "<section><h2>옵션 안내</h2>"
            "<table><thead><tr><th>옵션명</th><th>판매가</th><th>재고상태</th></tr></thead>"
            f"<tbody>{options_rows}</tbody></table></section>"
            "<section class='policy'><h3>교환 / 반품 안내</h3>"
            "<p>해외 배송 특성상 단순 변심 반품 시 왕복 국제배송비가 발생할 수 있습니다.</p></section>"
            "</article>"
        )

    def build_localized_content(
        self,
        product_id: str,
        candidate: SourcingCandidate,
        naver_title: str,
        coupang_title: str,
        selling_points: list[str],
        options: list[LocalizedOption],
        business_model: BusinessModel,
        compliance: ComplianceReport,
    ) -> LocalizedContent:
        """Execute full image + detail page assembly and return LocalizedContent."""
        thumb_path = self.render_localized_thumbnail(
            product_id=product_id,
            title=naver_title,
            selling_point=selling_points[0] if selling_points else "",
        )
        translations = self.translate_product_images(product_id=product_id, candidate=candidate)
        detail_html = self.build_detail_page_html(
            title=naver_title,
            selling_points=selling_points,
            options=options,
            business_model=business_model,
            compliance=compliance,
        )
        return LocalizedContent(
            naver_title=naver_title,
            coupang_title=coupang_title,
            summary_selling_points=selling_points,
            normalized_options=options,
            thumbnail_path=thumb_path,
            image_translations=translations,
            detail_page_html=detail_html,
            detail_page_image_path=translations[0].output_image_path if translations else "",
        )
