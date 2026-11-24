"""Tests for compliance guardrails, SEO localization, and image/detail page generation."""

from pathlib import Path
import tempfile
import unittest

from PIL import Image

from services.compliance.guardrails import ComplianceEngine
from services.localization.copy_architect import DetailCopyArchitect
from services.localization.image_pipeline import ImageLocalizationPipeline
from services.localization.text import TextLocalizer
from services.localization.visual_prep import VisualPrepService
from services.sourcing.connectors import ChinaSourcingService
from shared.config import Settings
from shared.schemas import BusinessModel, ComplianceStatus


class ComplianceAndLocalizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sourcing = ChinaSourcingService()
        self.compliance = ComplianceEngine()
        self.text_localizer = TextLocalizer()

    def test_ip_trademark_blocks_listing(self) -> None:
        candidate = self.sourcing.fetch_by_url(
            "https://item.taobao.com/item.htm?id=99999999",
            overrides={"raw_title": "Nike style running shoes replica"},
        )
        report = self.compliance.evaluate(candidate, BusinessModel.BUYING_AGENCY)
        self.assertEqual(report.status, ComplianceStatus.BLOCK)
        self.assertTrue(any(i.category == "IP_TRADEMARK" for i in report.issues))

    def test_kc_electrical_exempt_possible_for_buying_agency_only(self) -> None:
        candidate = self.sourcing.fetch_by_url(
            "https://www.aliexpress.com/item/1005006821449201.html"
        )
        agency_report = self.compliance.evaluate(candidate, BusinessModel.BUYING_AGENCY)
        self.assertTrue(agency_report.kc_required)
        self.assertTrue(agency_report.buying_agency_exempt_possible)
        self.assertEqual(agency_report.status, ComplianceStatus.REVIEW)

        kids_candidate = self.sourcing.fetch_by_url(
            "https://detail.1688.com/offer/741239851201.html",
            overrides={"raw_title": "어린이 완구 장난감 세트"},
        )
        bulk_kids = self.compliance.evaluate(kids_candidate, BusinessModel.BULK_IMPORT)
        self.assertEqual(bulk_kids.status, ComplianceStatus.BLOCK)

    def test_forbidden_efficacy_words_are_purified(self) -> None:
        candidate = self.sourcing.fetch_by_url(
            "https://detail.1688.com/offer/741239851201.html",
            overrides={"raw_title": "아토피 치료 살균 99% 주방 수납선반"},
        )
        report = self.compliance.evaluate(candidate, BusinessModel.BUYING_AGENCY)
        self.assertEqual(report.status, ComplianceStatus.REVIEW)
        self.assertNotIn("치료", report.purified_text)
        self.assertNotIn("아토피", report.purified_text)

    def test_seo_title_and_image_pipeline_assets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(ddongle_home=Path(tmpdir))
            candidate = self.sourcing.fetch_by_url(
                "https://detail.1688.com/offer/741239851201.html"
            )
            report = self.compliance.evaluate(candidate)
            naver_t, coupang_t, points, options = self.text_localizer.localize(candidate)
            self.assertLessEqual(len(naver_t), 50)
            self.assertTrue(len(coupang_t) > 0)
            self.assertTrue(any(o.korean_name for o in options))

            pipeline = ImageLocalizationPipeline(settings=settings)
            content = pipeline.build_localized_content(
                product_id="prd_test123",
                candidate=candidate,
                naver_title=naver_t,
                coupang_title=coupang_t,
                selling_points=points,
                options=options,
                business_model=BusinessModel.BUYING_AGENCY,
                compliance=report,
            )
            self.assertTrue(Path(content.thumbnail_path).exists())
            self.assertTrue(Path(content.image_translations[0].output_image_path).exists())
            self.assertEqual(len(content.detail_section_images), 5)
            for section_path in content.detail_section_images:
                p = Path(section_path)
                self.assertTrue(p.exists())
                with Image.open(p) as im:
                    self.assertEqual(im.size[0], 860)
            self.assertIn("해외구매대행", content.detail_page_html)
            self.assertIn("<img", content.detail_page_html)
            self.assertIn("/api/products/prd_test123/assets/", content.detail_preview_html)

    def test_copy_architect_and_visual_ocr_cleanup(self) -> None:
        candidate = self.sourcing.fetch_by_url(
            "https://www.aliexpress.com/item/1005006821449201.html"
        )
        report = self.compliance.evaluate(candidate, BusinessModel.BUYING_AGENCY)
        naver_t, _, points, options = self.text_localizer.localize(candidate)
        copy_data = DetailCopyArchitect().build_copy(
            candidate=candidate,
            naver_title=naver_t,
            selling_points=points,
            options=options,
            business_model=BusinessModel.BUYING_AGENCY,
            compliance=report,
            use_llm=False,
        )
        self.assertEqual(copy_data["theme"], "outdoor_camping")
        self.assertEqual(len(copy_data["pain_points"]), 4)
        self.assertEqual(len(copy_data["checkpoints"]), 4)
        self.assertTrue(copy_data["notices"]["kc_notice"])

        sample = Image.new("RGB", (600, 600), color=(240, 236, 230))
        cleaned = VisualPrepService.clean_ocr_watermark(sample)
        self.assertEqual(cleaned.size, (600, 600))


if __name__ == "__main__":
    unittest.main()
