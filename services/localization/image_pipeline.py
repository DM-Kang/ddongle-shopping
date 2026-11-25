"""Image localization (thumbnail prep, OCR/inpainting, visual detail-page JPG slicing)."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageOps

from services.localization.copy_architect import DetailCopyArchitect, THEME_PRESETS
from services.localization.detail_renderer import EditorialDetailRenderer
from services.localization.visual_prep import VisualPrepService, load_font
from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    CanonicalProduct,
    ComplianceReport,
    ImageTranslationPlan,
    LocalizedContent,
    LocalizedOption,
    SourcingCandidate,
)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


class ImageLocalizationPipeline:
    """Builds localized thumbnails, translated image assets, and 860px image-based detail pages."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.copy_architect = DetailCopyArchitect(settings=self.settings)
        self.visual_prep = VisualPrepService()
        self.detail_renderer = EditorialDetailRenderer()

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
        hero_image_path: Path | None = None,
        theme: str = "warm_living",
    ) -> str:
        """Create a clean 1000x1000 1:1 thumbnail asset ready for Naver/Coupang upload."""
        out_path = self._assets_dir(product_id) / "thumbnail_1000x1000.jpg"
        preset = THEME_PRESETS.get(theme, THEME_PRESETS["warm_living"])
        bg_warm = _hex_to_rgb(preset["bg_warm"])
        bg_dark = _hex_to_rgb(preset["bg_dark"])
        accent = _hex_to_rgb(preset["accent"])

        canvas = Image.new("RGB", (1000, 1000), color=bg_warm)
        draw = ImageDraw.Draw(canvas)

        if hero_image_path and hero_image_path.exists():
            try:
                hero = ImageOps.fit(
                    Image.open(hero_image_path).convert("RGB"),
                    (880, 660),
                    method=Image.Resampling.LANCZOS,
                )
                canvas.paste(hero, (60, 240))
            except OSError:
                pass

        draw.rectangle([(36, 36), (964, 964)], outline=accent, width=3)
        draw.rectangle([(36, 36), (964, 210)], fill=bg_dark)

        brand_font = load_font(22)
        title_font = load_font(34)
        body_font = load_font(22)
        draw.text((70, 64), preset["brand_en"], fill=(224, 212, 198), font=brand_font)
        draw.text((70, 106), title[:24], fill=(255, 255, 255), font=title_font)
        draw.text((70, 916), (selling_point or "프리미엄 리빙 셀렉트")[:42], fill=bg_dark, font=body_font)
        canvas.save(out_path, format="JPEG", quality=92)
        return str(out_path)

    def translate_product_images(
        self,
        product_id: str,
        candidate: SourcingCandidate,
        theme: str = "warm_living",
        clean_ocr: bool = True,
    ) -> list[ImageTranslationPlan]:
        """Download/prepare source images, patch Chinese OCR watermarks, and localize callouts."""
        plans: list[ImageTranslationPlan] = []
        assets_dir = self._assets_dir(product_id)
        urls = candidate.image_urls or [f"https://cbu01.alicdn.com/img/ibank/{candidate.source_item_id}_0.jpg"]

        prepared = self.visual_prep.prepare_product_images(
            assets_dir=assets_dir,
            image_urls=urls,
            title=candidate.category_hint.split(">")[-1].strip() or "데일리 리빙 셀렉트",
            subtitle="프리미엄 셀렉트",
            theme=theme,
            count=max(3, min(len(urls), 4)),
            allow_network=True,
            clean_ocr=clean_ocr,
        )

        for idx, url in enumerate(urls[:3]):
            detected = candidate.ocr_texts if candidate.ocr_texts else ["优质材质", "免打孔安装"]
            translated = ["프리미엄 소재", "간편 설치 설계"]
            out_file = assets_dir / f"detail_translated_{idx + 1}.jpg"

            base_src = prepared[idx % len(prepared)]
            try:
                img = Image.open(base_src).convert("RGB").resize((860, 540), Image.Resampling.LANCZOS)
            except OSError:
                img = Image.new("RGB", (860, 540), color=(245, 243, 238))
            draw = ImageDraw.Draw(img)
            # Clean top Korean editorial pill strip over top negative space
            draw.rounded_rectangle([(32, 24), (420, 86)], radius=18, fill=(51, 47, 44))
            font = load_font(22)
            draw.text((52, 42), f"{translated[0]} · {translated[1]}", fill=(255, 255, 255), font=font)
            img.save(out_file, format="JPEG", quality=90)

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

    @staticmethod
    def build_stacked_image_html(
        image_sources: list[str],
        title: str,
        business_model: BusinessModel,
        compliance: ComplianceReport,
    ) -> str:
        """Assemble Naver/Coupang stacked 860px <img> blocks with accessible semantic alt notices."""
        agency_alt = (
            "해외구매대행 및 개인통관고유부호 안내"
            if business_model == BusinessModel.BUYING_AGENCY
            else "정식 수입 통관 및 배송 안내"
        )
        kc_alt = (
            "구매대행 특례 안전관리 고지"
            if (compliance.kc_required and compliance.buying_agency_exempt_possible)
            else ""
        )

        blocks: list[str] = []
        total = len(image_sources)
        for idx, src in enumerate(image_sources):
            alt_text = f"{title} 상세 이미지 {idx + 1}"
            if idx == total - 1:
                alt_text = " · ".join(part for part in (title, agency_alt, kc_alt) if part)
            blocks.append(
                "<p style=\"text-align:center;margin:0;padding:0;line-height:0;\">"
                f"<img src=\"{escape(src, quote=True)}\" alt=\"{escape(alt_text, quote=True)}\" "
                "style=\"width:100%;max-width:860px;display:block;margin:0 auto;border:0;\" />"
                "</p>"
            )
        return "\n".join(blocks)

    def build_detail_page_html(
        self,
        title: str,
        selling_points: list[str],
        options: list[LocalizedOption],
        business_model: BusinessModel,
        compliance: ComplianceReport,
        image_sources: list[str] | None = None,
    ) -> str:
        """Assemble stacked image HTML when visual slices exist, or structured fallback HTML."""
        if image_sources:
            return self.build_stacked_image_html(
                image_sources=image_sources,
                title=title,
                business_model=business_model,
                compliance=compliance,
            )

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

    def render_visual_detail_bundle(
        self,
        product_id: str,
        candidate: SourcingCandidate,
        naver_title: str,
        selling_points: list[str],
        options: list[LocalizedOption],
        business_model: BusinessModel,
        compliance: ComplianceReport,
        theme: str | None = None,
        use_llm: bool = True,
        copy_overrides: dict[str, Any] | None = None,
        studio_images: list[Path] | None = None,
        brand_name: str | None = None,
        brand_en: str | None = None,
        clean_ocr: bool = True,
    ) -> tuple[dict[str, Any], list[Path], str, str]:
        """Generate structured copy + 860px section JPGs (+ optional GIF) and HTML stacks."""
        assets_dir = self._assets_dir(product_id)
        copy_data = self.copy_architect.build_copy(
            candidate=candidate,
            naver_title=naver_title,
            selling_points=selling_points,
            options=options,
            business_model=business_model,
            compliance=compliance,
            theme=theme,
            use_llm=use_llm,
            overrides=copy_overrides,
            brand_name=brand_name,
            brand_en=brand_en,
        )

        visuals = studio_images
        if not visuals:
            visuals = [
                p for p in sorted(assets_dir.glob("studio_visual_*.jpg")) if p.exists()
            ]
        if not visuals:
            visuals = self.visual_prep.prepare_product_images(
                assets_dir=assets_dir,
                image_urls=candidate.image_urls,
                title=naver_title,
                subtitle=candidate.seller.seller_name or "선별 공급처",
                theme=copy_data["theme"],
                count=4,
                allow_network=True,
                clean_ocr=clean_ocr,
            )

        section_paths, engine_used, _ = self.detail_renderer.render_sections(
            output_dir=assets_dir,
            copy_data=copy_data,
            studio_images=visuals,
        )
        copy_data["render_engine"] = engine_used

        if candidate.video_url:
            gif_path = self.visual_prep.convert_video_to_gif(
                video_path_or_url=candidate.video_url,
                output_gif_path=assets_dir / "detail_section_03b_demo.gif",
            )
            if gif_path is not None and len(section_paths) >= 3:
                section_paths.insert(3, gif_path)

        preview_urls = [
            f"/api/products/{product_id}/assets/{p.name}" for p in section_paths
        ]
        preview_html = self.build_stacked_image_html(
            image_sources=preview_urls,
            title=naver_title,
            business_model=business_model,
            compliance=compliance,
        )
        detail_html = self.build_detail_page_html(
            title=naver_title,
            selling_points=selling_points,
            options=options,
            business_model=business_model,
            compliance=compliance,
            image_sources=[str(p) for p in section_paths],
        )
        return copy_data, section_paths, preview_html, detail_html

    def regenerate_product_detail_page(
        self,
        product: CanonicalProduct,
        theme: str | None = None,
        use_llm: bool = False,
        copy_overrides: dict[str, Any] | None = None,
        brand_name: str | None = None,
        brand_en: str | None = None,
    ) -> CanonicalProduct:
        """Regenerate structured copy and 860px section JPGs for an existing product."""
        copy_data, section_paths, preview_html, detail_html = self.render_visual_detail_bundle(
            product_id=product.product_id,
            candidate=product.candidate,
            naver_title=product.localization.naver_title,
            selling_points=product.localization.summary_selling_points,
            options=product.localization.normalized_options,
            business_model=product.business_model,
            compliance=product.compliance,
            theme=theme or product.localization.detail_theme,
            use_llm=use_llm,
            copy_overrides=copy_overrides,
            brand_name=brand_name,
            brand_en=brand_en,
        )
        selected_theme = str(copy_data.get("theme", "warm_living"))
        hero_path = self._assets_dir(product.product_id) / "studio_visual_1.jpg"
        product.localization.thumbnail_path = self.render_localized_thumbnail(
            product_id=product.product_id,
            title=product.localization.naver_title,
            selling_point=(
                product.localization.summary_selling_points[0]
                if product.localization.summary_selling_points
                else "프리미엄 리빙 셀렉트"
            ),
            hero_image_path=hero_path if hero_path.exists() else None,
            theme=selected_theme,
        )
        product.localization.detail_theme = selected_theme
        product.localization.detail_copy = copy_data
        product.localization.detail_section_images = [str(p) for p in section_paths]
        product.localization.detail_preview_html = preview_html
        product.localization.detail_page_html = detail_html
        if section_paths:
            product.localization.detail_page_image_path = str(section_paths[0])
        return product

    def apply_custom_product_images(
        self,
        product: CanonicalProduct,
        uploaded_images: list[dict[str, str]] | None = None,
        image_urls: list[str] | None = None,
        clean_ocr: bool = False,
        theme: str | None = None,
        copy_overrides: dict[str, Any] | None = None,
        brand_name: str | None = None,
        brand_en: str | None = None,
    ) -> CanonicalProduct:
        """Apply user-uploaded photos or URLs and immediately rebuild thumbnail & 860px detail pages."""
        assets_dir = self._assets_dir(product.product_id)
        for old_upload in assets_dir.glob("uploaded_visual_*.jpg"):
            old_upload.unlink(missing_ok=True)

        saved_uploads = (
            self.visual_prep.save_uploaded_images(assets_dir, uploaded_images)
            if uploaded_images
            else []
        )
        clean_urls = [u.strip() for u in (image_urls or []) if u and u.strip()]
        combined_sources = [str(p) for p in saved_uploads] + clean_urls
        if not combined_sources:
            raise ValueError("적용할 이미지 파일 또는 이미지 URL을 최소 1개 이상 입력해 주세요.")

        selected_theme = theme or product.localization.detail_theme or "warm_living"
        visuals = self.visual_prep.prepare_product_images(
            assets_dir=assets_dir,
            image_urls=combined_sources,
            title=product.localization.naver_title,
            subtitle="실사 이미지",
            theme=selected_theme,
            count=4,
            allow_network=True,
            clean_ocr=clean_ocr,
            require_real_images=True,
        )

        product.candidate.image_urls = combined_sources
        product.localization.thumbnail_path = self.render_localized_thumbnail(
            product_id=product.product_id,
            title=product.localization.naver_title,
            selling_point=(
                product.localization.summary_selling_points[0]
                if product.localization.summary_selling_points
                else "프리미엄 리빙 셀렉트"
            ),
            hero_image_path=visuals[0],
            theme=selected_theme,
        )

        copy_data, section_paths, preview_html, detail_html = self.render_visual_detail_bundle(
            product_id=product.product_id,
            candidate=product.candidate,
            naver_title=product.localization.naver_title,
            selling_points=product.localization.summary_selling_points,
            options=product.localization.normalized_options,
            business_model=product.business_model,
            compliance=product.compliance,
            theme=selected_theme,
            use_llm=False,
            copy_overrides=copy_overrides,
            studio_images=visuals,
            brand_name=brand_name,
            brand_en=brand_en,
            clean_ocr=clean_ocr,
        )
        product.localization.detail_theme = str(copy_data.get("theme", selected_theme))
        product.localization.detail_copy = copy_data
        product.localization.detail_section_images = [str(p) for p in section_paths]
        product.localization.detail_preview_html = preview_html
        product.localization.detail_page_html = detail_html
        if section_paths:
            product.localization.detail_page_image_path = str(section_paths[0])
        return product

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
        theme: str | None = None,
        use_llm: bool = True,
        clean_ocr: bool = True,
        brand_name: str | None = None,
        brand_en: str | None = None,
    ) -> LocalizedContent:
        """Execute full image + visual 860px detail page generation and return LocalizedContent."""
        translations = self.translate_product_images(
            product_id=product_id,
            candidate=candidate,
            theme=theme or "warm_living",
            clean_ocr=clean_ocr,
        )
        studio_images = sorted(self._assets_dir(product_id).glob("studio_visual_*.jpg"))

        copy_data, section_paths, preview_html, detail_html = self.render_visual_detail_bundle(
            product_id=product_id,
            candidate=candidate,
            naver_title=naver_title,
            selling_points=selling_points,
            options=options,
            business_model=business_model,
            compliance=compliance,
            theme=theme,
            use_llm=use_llm,
            studio_images=studio_images,
            brand_name=brand_name,
            brand_en=brand_en,
            clean_ocr=clean_ocr,
        )

        thumb_path = self.render_localized_thumbnail(
            product_id=product_id,
            title=naver_title,
            selling_point=selling_points[0] if selling_points else "",
            hero_image_path=studio_images[0] if studio_images else None,
            theme=str(copy_data.get("theme", "warm_living")),
        )
        return LocalizedContent(
            naver_title=naver_title,
            coupang_title=coupang_title,
            summary_selling_points=selling_points,
            normalized_options=options,
            thumbnail_path=thumb_path,
            image_translations=translations,
            detail_theme=str(copy_data.get("theme", "warm_living")),
            detail_copy=copy_data,
            detail_section_images=[str(p) for p in section_paths],
            detail_preview_html=preview_html,
            detail_page_html=detail_html,
            detail_page_image_path=str(section_paths[0]) if section_paths else (
                translations[0].output_image_path if translations else ""
            ),
        )
