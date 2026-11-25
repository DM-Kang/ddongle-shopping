"""Editorial HTML/CSS template + Headless Chromium (Playwright) 860px JPG section slicer."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from services.localization.copy_architect import THEME_PRESETS
from services.localization.detail_templates import (
    build_sample_preview_payload,
    render_clinical_lab_html,
    render_dark_tech_html,
    render_lookbook_fit_html,
    render_story_trust_html,
)
from services.localization.visual_prep import load_font


def _image_to_data_uri(path: Path) -> str:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    raw = path.read_bytes()
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


class EditorialDetailRenderer:
    """Renders Korean visual detail-page JPG slices (860px wide) from structured copy & photos."""

    VIEWPORT_WIDTH = 860

    def build_editorial_html(
        self,
        copy_data: dict[str, Any],
        studio_images: list[Path] | None = None,
        image_uris: list[str] | None = None,
    ) -> str:
        """Build a 860px editorial HTML document organized into discrete screenshot sections."""
        theme_key = str(copy_data.get("theme") or "warm_living")
        theme = THEME_PRESETS.get(theme_key, THEME_PRESETS["warm_living"])

        img_uris = list(image_uris or [])
        if not img_uris:
            img_uris = [_image_to_data_uri(p) for p in (studio_images or []) if p.exists()]
        if not img_uris:
            # Guard in case caller passed empty paths; keep clean SVG placeholder.
            svg = (
                "<svg xmlns='http://www.w3.org/2000/svg' width='860' height='540'>"
                f"<rect width='860' height='540' fill='{theme['bg_soft']}'/></svg>"
            )
            img_uris = [f"data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}"]

        def pick_img(idx: int) -> str:
            return img_uris[idx % len(img_uris)]

        if theme_key == "dark_tech_spec":
            return render_dark_tech_html(self.VIEWPORT_WIDTH, copy_data, pick_img, theme)
        if theme_key == "clinical_lab":
            return render_clinical_lab_html(self.VIEWPORT_WIDTH, copy_data, pick_img, theme)
        if theme_key == "story_trust_card":
            return render_story_trust_html(self.VIEWPORT_WIDTH, copy_data, pick_img, theme)
        if theme_key == "lookbook_fit_matrix":
            return render_lookbook_fit_html(self.VIEWPORT_WIDTH, copy_data, pick_img, theme)

        tags_html = "".join(
            f"<span class='dp-pill'>{escape(str(t))}</span>"
            for t in (copy_data.get("capsule_tags") or [])[:4]
        )

        bubbles = []
        for idx, pt in enumerate((copy_data.get("pain_points") or [])[:4]):
            side = "left" if idx % 2 == 0 else "right"
            bubbles.append(
                f"<div class='dp-bubble-row {side}'><div class='dp-bubble'>{escape(str(pt))}</div></div>"
            )
        bubbles_html = "".join(bubbles)

        cp_cards = []
        for idx, cp in enumerate((copy_data.get("checkpoints") or [])[:4]):
            cp_no = escape(str(cp.get("no") or f"0{idx + 1}"))
            cp_title = escape(str(cp.get("title") or ""))
            cp_desc = escape(str(cp.get("desc") or ""))
            cp_cards.append(
                f"""
                <div class="dp-cp-card">
                  <div class="dp-cp-img-wrap">
                    <img src="{pick_img(idx)}" alt="{cp_title}" />
                    <span class="dp-cp-badge">{cp_no}</span>
                  </div>
                  <div class="dp-cp-body">
                    <h4>{cp_title}</h4>
                    <p>{cp_desc}</p>
                  </div>
                </div>
                """
            )
        checkpoints_html = "".join(cp_cards)

        feat = copy_data.get("feature_callout") or {}
        feat_bullets = "".join(
            f"<li>{escape(str(b))}</li>" for b in (feat.get("bullets") or [])[:3]
        )

        comp = copy_data.get("comparison") or {}
        comp_rows_html = "".join(
            f"""
            <div class="dp-cmp-row">
              <div class="dp-cmp-cell dp-cmp-left"><small>{escape(str(r.get('label', '')))}</small><div>{escape(str(r.get('standard', '')))}</div></div>
              <div class="dp-cmp-cell dp-cmp-right"><small>{escape(str(r.get('label', '')))}</small><div>{escape(str(r.get('ours', '')))}</div></div>
            </div>
            """
            for r in (comp.get("rows") or [])[:4]
        )

        specs = copy_data.get("specs") or {}
        dims = specs.get("dimensions") or {"width_cm": 36, "depth_cm": 22, "height_cm": 12}
        spec_rows_html = "".join(
            f"<tr><th>{escape(str(r.get('key', '')))}</th><td>{escape(str(r.get('val', '')))}</td></tr>"
            for r in (specs.get("spec_rows") or [])[:6]
        )
        opt_rows_html = "".join(
            f"<tr><td>{escape(str(o.get('name', '')))}</td><td>{escape(str(o.get('price', '')))}</td>"
            f"<td><span class='dp-opt-tag'>{escape(str(o.get('status', '')))}</span></td></tr>"
            for o in (specs.get("option_rows") or [])[:6]
        )

        notices = copy_data.get("notices") or {}
        care_cards_html = "".join(
            f"""
            <div class="dp-care-card">
              <span class="dp-care-no">{escape(str(c.get('no', '')))}</span>
              <div>
                <h5>{escape(str(c.get('title', '')))}</h5>
                <p>{escape(str(c.get('desc', '')))}</p>
              </div>
            </div>
            """
            for c in (notices.get("care_items") or [])[:3]
        )
        kc_block = (
            f"<div class='dp-notice-alert'><strong>[구매대행 특례 고지]</strong> {escape(str(notices.get('kc_notice')))}</div>"
            if notices.get("kc_notice")
            else ""
        )
        surcharge_rows_html = "".join(
            f"<div class='dp-fee-row'><span>{escape(str(s.get('label', '')))}</span>"
            f"<strong class='dp-fee-red'>{escape(str(s.get('fee', '')))}</strong></div>"
            for s in (notices.get("shipping_surcharges") or [])[:3]
        )

        color_notice = copy_data.get("color_notice") or {}

        return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <style>
    @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      width: {self.VIEWPORT_WIDTH}px;
      background: {theme['bg_primary']};
      color: {theme['text_main']};
      font-family: 'Pretendard', 'Noto Sans CJK KR', 'Apple SD Gothic Neo', sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    .dp-slice {{
      width: {self.VIEWPORT_WIDTH}px;
      background: {theme['bg_primary']};
      overflow: hidden;
    }}
    .dp-topbar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 28px 48px 20px;
      border-bottom: 1px solid #E5DFD7;
      background: {theme['bg_warm']};
    }}
    .dp-en-track {{
      font-size: 13px;
      font-weight: 500;
      letter-spacing: 0.28em;
      text-transform: uppercase;
      color: {theme['accent']};
    }}
    .dp-hero-wrap {{
      background: {theme['bg_warm']};
      padding: 44px 48px 52px;
      text-align: center;
    }}
    .dp-hero-eyebrow {{
      font-size: 12px;
      letter-spacing: 0.34em;
      color: {theme['accent']};
      margin-bottom: 14px;
    }}
    .dp-hero-title {{
      font-size: 34px;
      font-weight: 800;
      line-height: 1.32;
      color: {theme['text_main']};
      margin-bottom: 12px;
      word-break: keep-all;
    }}
    .dp-hero-sub {{
      font-size: 17px;
      color: {theme['text_muted']};
      margin-bottom: 28px;
      word-break: keep-all;
    }}
    .dp-hero-img {{
      width: 100%;
      height: 520px;
      object-fit: cover;
      border-radius: 18px;
      display: block;
      box-shadow: 0 18px 36px rgba(34, 34, 34, 0.08);
    }}
    .dp-color-notice {{
      margin: 28px 48px 40px;
      padding: 24px 28px;
      background: {theme['bg_soft']};
      border-radius: 14px;
      border: 1px solid #E2DBD1;
      text-align: left;
    }}
    .dp-color-notice small {{
      display: block;
      font-size: 11px;
      letter-spacing: 0.24em;
      color: {theme['accent']};
      margin-bottom: 6px;
    }}
    .dp-color-notice h4 {{
      font-size: 17px;
      font-weight: 700;
      margin-bottom: 6px;
    }}
    .dp-color-notice p {{
      font-size: 14px;
      line-height: 1.65;
      color: {theme['text_muted']};
    }}

    /* Section 2: Pain Points & Solution */
    .dp-dark-pain {{
      background: {theme['bg_dark']};
      color: #FFFFFF;
      padding: 64px 56px 56px;
    }}
    .dp-dark-head {{
      text-align: center;
      margin-bottom: 36px;
    }}
    .dp-dark-head span {{
      display: inline-block;
      font-size: 12px;
      letter-spacing: 0.28em;
      color: {theme['accent_soft']};
      margin-bottom: 10px;
    }}
    .dp-dark-head h3 {{
      font-size: 27px;
      font-weight: 700;
      line-height: 1.4;
    }}
    .dp-bubble-row {{
      display: flex;
      margin-bottom: 16px;
    }}
    .dp-bubble-row.left {{ justify-content: flex-start; }}
    .dp-bubble-row.right {{ justify-content: flex-end; }}
    .dp-bubble {{
      max-width: 78%;
      background: #FFFFFF;
      color: {theme['text_main']};
      padding: 18px 24px;
      border-radius: 22px;
      font-size: 16px;
      font-weight: 600;
      line-height: 1.5;
      box-shadow: 0 8px 20px rgba(0, 0, 0, 0.18);
    }}
    .dp-dots {{
      text-align: center;
      color: {theme['accent_soft']};
      font-size: 18px;
      letter-spacing: 8px;
      margin: 26px 0;
    }}
    .dp-solution-card {{
      background: {theme['bg_warm']};
      color: {theme['text_main']};
      border-radius: 24px;
      padding: 36px 32px;
      text-align: center;
    }}
    .dp-solution-card h3 {{
      font-size: 26px;
      font-weight: 800;
      line-height: 1.38;
      margin-bottom: 10px;
      word-break: keep-all;
    }}
    .dp-solution-card p {{
      font-size: 15px;
      color: {theme['text_muted']};
      margin-bottom: 24px;
    }}
    .dp-pill-row {{
      display: flex;
      justify-content: center;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .dp-pill {{
      border: 1.5px solid {theme['accent']};
      color: {theme['accent_deep']};
      background: #FFFFFF;
      padding: 9px 20px;
      border-radius: 999px;
      font-size: 14px;
      font-weight: 700;
    }}

    /* Section 3: 2x2 CHECKPOINT Grid */
    .dp-section-pad {{
      padding: 60px 48px;
    }}
    .dp-sec-header {{
      text-align: center;
      margin-bottom: 36px;
    }}
    .dp-sec-header .dp-en-track {{
      display: block;
      margin-bottom: 10px;
      font-size: 13px;
    }}
    .dp-sec-header h3 {{
      font-size: 28px;
      font-weight: 800;
      line-height: 1.35;
      word-break: keep-all;
    }}
    .dp-cp-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 20px;
    }}
    .dp-cp-card {{
      background: {theme['bg_soft']};
      border-radius: 18px;
      overflow: hidden;
      border: 1px solid #E4DDD4;
    }}
    .dp-cp-img-wrap {{
      position: relative;
      height: 230px;
      overflow: hidden;
    }}
    .dp-cp-img-wrap img {{
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }}
    .dp-cp-badge {{
      position: absolute;
      top: 14px;
      left: 14px;
      background: #FFFFFF;
      color: {theme['accent_deep']};
      font-weight: 800;
      font-size: 13px;
      padding: 5px 13px;
      border-radius: 999px;
      box-shadow: 0 4px 10px rgba(0, 0, 0, 0.12);
    }}
    .dp-cp-body {{
      padding: 20px 22px 24px;
    }}
    .dp-cp-body h4 {{
      font-size: 18px;
      font-weight: 800;
      margin-bottom: 8px;
    }}
    .dp-cp-body p {{
      font-size: 14px;
      line-height: 1.62;
      color: {theme['text_muted']};
      word-break: keep-all;
    }}

    /* Section 4: Feature Macro Callout & Comparison */
    .dp-feature-box {{
      background: {theme['bg_warm']};
      padding: 56px 48px;
    }}
    .dp-callout-stage {{
      position: relative;
      border-radius: 20px;
      overflow: hidden;
      margin-bottom: 36px;
      border: 1px solid #E3DCD2;
    }}
    .dp-callout-stage img.dp-main {{
      width: 100%;
      height: 390px;
      object-fit: cover;
      display: block;
    }}
    .dp-zoom-ring {{
      position: absolute;
      right: 34px;
      bottom: 28px;
      width: 146px;
      height: 146px;
      border-radius: 999px;
      border: 4px solid #FFFFFF;
      box-shadow: 0 12px 28px rgba(0, 0, 0, 0.25);
      overflow: hidden;
      background: #FFFFFF;
    }}
    .dp-zoom-ring img {{
      width: 100%;
      height: 100%;
      object-fit: cover;
      transform: scale(1.35);
    }}
    .dp-feat-copy {{
      background: #FFFFFF;
      border-radius: 16px;
      padding: 26px 28px;
      border-left: 5px solid {theme['accent']};
      margin-bottom: 44px;
    }}
    .dp-feat-copy h4 {{
      font-size: 21px;
      font-weight: 800;
      margin-bottom: 8px;
    }}
    .dp-feat-copy p {{
      font-size: 15px;
      color: {theme['text_muted']};
      line-height: 1.65;
      margin-bottom: 10px;
    }}
    .dp-feat-copy ul {{
      padding-left: 18px;
      font-size: 14px;
      color: {theme['text_main']};
      line-height: 1.7;
    }}
    .dp-cmp-head {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 14px;
      margin-bottom: 12px;
    }}
    .dp-cmp-pill-l {{
      background: #E5E5E5;
      color: #555555;
      text-align: center;
      padding: 12px;
      border-radius: 12px;
      font-weight: 700;
      font-size: 15px;
    }}
    .dp-cmp-pill-r {{
      background: {theme['accent_deep']};
      color: #FFFFFF;
      text-align: center;
      padding: 12px;
      border-radius: 12px;
      font-weight: 800;
      font-size: 15px;
    }}
    .dp-cmp-row {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 14px;
      margin-bottom: 10px;
    }}
    .dp-cmp-cell {{
      padding: 16px 20px;
      border-radius: 12px;
      font-size: 14px;
      line-height: 1.5;
    }}
    .dp-cmp-cell small {{
      display: block;
      font-size: 11px;
      opacity: 0.72;
      margin-bottom: 4px;
    }}
    .dp-cmp-left {{ background: #F5F5F5; color: #555555; }}
    .dp-cmp-right {{ background: #FFFFFF; border: 1.5px solid {theme['accent_soft']}; color: {theme['text_main']}; font-weight: 700; }}

    /* Section 5: Dimensions, Specs, Care & Buying-Agency Notices */
    .dp-spec-wrap {{
      padding: 56px 48px 60px;
      background: #FFFFFF;
    }}
    .dp-dim-blueprint {{
      background: {theme['bg_warm']};
      border: 1px solid #E3DCD2;
      border-radius: 16px;
      padding: 28px;
      margin-bottom: 28px;
      text-align: center;
    }}
    .dp-dim-box {{
      width: 420px;
      height: 140px;
      margin: 0 auto 16px;
      border: 2px solid {theme['text_main']};
      border-radius: 10px;
      display: flex;
      align-items: center;
      justify-content: center;
      position: relative;
      background: #FFFFFF;
      font-weight: 700;
      font-size: 15px;
      color: {theme['accent_deep']};
    }}
    .dp-table {{
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 28px;
      font-size: 14px;
    }}
    .dp-table th, .dp-table td {{
      padding: 13px 14px;
      border-bottom: 1px solid #E5E1DA;
      text-align: left;
    }}
    .dp-table th {{
      width: 34%;
      color: {theme['text_muted']};
      font-weight: 600;
      background: #FAF9F6;
    }}
    .dp-opt-tag {{
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      background: {theme['bg_soft']};
      color: {theme['accent_deep']};
      font-size: 12px;
      font-weight: 700;
    }}
    .dp-care-card {{
      display: flex;
      gap: 16px;
      align-items: flex-start;
      padding: 16px 20px;
      border-radius: 14px;
      background: {theme['bg_warm']};
      margin-bottom: 10px;
    }}
    .dp-care-no {{
      min-width: 34px;
      height: 34px;
      border-radius: 999px;
      background: {theme['accent']};
      color: #FFFFFF;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 13px;
    }}
    .dp-care-card h5 {{ font-size: 15px; font-weight: 700; margin-bottom: 4px; }}
    .dp-care-card p {{ font-size: 13px; color: {theme['text_muted']}; line-height: 1.55; }}
    .dp-notice-box {{
      margin-top: 24px;
      padding: 22px 24px;
      border-radius: 16px;
      border: 1px solid #E5DFD7;
      background: #FAF8F5;
    }}
    .dp-notice-box h4 {{
      font-size: 16px;
      font-weight: 800;
      margin-bottom: 10px;
      color: {theme['text_main']};
    }}
    .dp-notice-box p {{
      font-size: 13.5px;
      line-height: 1.65;
      color: {theme['text_muted']};
      margin-bottom: 10px;
    }}
    .dp-notice-alert {{
      background: #FFF3F2;
      border: 1px solid #F7C7C3;
      color: #8F2520;
      padding: 12px 14px;
      border-radius: 10px;
      font-size: 13px;
      line-height: 1.55;
      margin-bottom: 12px;
    }}
    .dp-fee-row {{
      display: flex;
      justify-content: space-between;
      padding: 10px 0;
      border-top: 1px dashed #DFD7CD;
      font-size: 13.5px;
    }}
    .dp-fee-red {{
      color: {theme['warning']};
      font-weight: 800;
    }}
  </style>
</head>
<body>
  <section class="dp-slice" data-slice="01_hero">
    <div class="dp-topbar">
      <span class="dp-en-track">{escape(str(copy_data.get('brand_en', theme['brand_en'])))}</span>
      <span class="dp-en-track">{escape(str(copy_data.get('series_en', theme['series_en'])))}</span>
    </div>
    <div class="dp-hero-wrap">
      <div class="dp-hero-eyebrow">{escape(str(copy_data.get('hero_eyebrow', 'DAILY COLLECTION')))}</div>
      <h1 class="dp-hero-title">{escape(str(copy_data.get('headline', '')))}</h1>
      <p class="dp-hero-sub">{escape(str(copy_data.get('subheadline', '')))}</p>
      <img class="dp-hero-img" src="{pick_img(0)}" alt="{escape(str(copy_data.get('headline', '')))}" />
    </div>
    <div class="dp-color-notice">
      <small>{escape(str(color_notice.get('title', 'COLOR & DETAIL NOTICE')))}</small>
      <h4>{escape(str(color_notice.get('heading', '구매 전 안내사항')))}</h4>
      <p>{escape(str(color_notice.get('body', '')))}</p>
    </div>
  </section>

  <section class="dp-slice" data-slice="02_pain_solution">
    <div class="dp-dark-pain">
      <div class="dp-dark-head">
        <span>WHY YOU NEED THIS</span>
        <h3>혹시 이런 불편함, 겪고 계신가요?</h3>
      </div>
      {bubbles_html}
      <div class="dp-dots">• • •</div>
      <div class="dp-solution-card">
        <h3>{escape(str(copy_data.get('solution_title', '')))}</h3>
        <p>{escape(str(copy_data.get('solution_subtitle', '')))}</p>
        <div class="dp-pill-row">{tags_html}</div>
      </div>
    </div>
  </section>

  <section class="dp-slice" data-slice="03_checkpoints">
    <div class="dp-section-pad">
      <div class="dp-sec-header">
        <span class="dp-en-track">CHECKPOINT</span>
        <h3>직접 비교해보면 더 확실한 4가지 핵심 포인트</h3>
      </div>
      <div class="dp-cp-grid">{checkpoints_html}</div>
    </div>
  </section>

  <section class="dp-slice" data-slice="04_feature_compare">
    <div class="dp-feature-box">
      <div class="dp-sec-header">
        <span class="dp-en-track">{escape(str(feat.get('eyebrow', 'DETAIL & MATERIAL')))}</span>
        <h3>{escape(str(feat.get('title', '')))}</h3>
      </div>
      <div class="dp-callout-stage">
        <img class="dp-main" src="{pick_img(1)}" alt="디테일 확대 이미지" />
        <div class="dp-zoom-ring"><img src="{pick_img(1)}" alt="세부 확대" /></div>
      </div>
      <div class="dp-feat-copy">
        <h4>핵심 설계 포인트</h4>
        <p>{escape(str(feat.get('body', '')))}</p>
        <ul>{feat_bullets}</ul>
      </div>
      <div class="dp-sec-header" style="margin-bottom:24px;">
        <span class="dp-en-track">{escape(str(comp.get('eyebrow', 'COMPARISON')))}</span>
        <h3>{escape(str(comp.get('title', '')))}</h3>
      </div>
      <div class="dp-cmp-head">
        <div class="dp-cmp-pill-l">{escape(str(comp.get('left_title', '일반 제품')))}</div>
        <div class="dp-cmp-pill-r">{escape(str(comp.get('right_title', '뚱글 셀렉트')))}</div>
      </div>
      {comp_rows_html}
    </div>
  </section>

  <section class="dp-slice" data-slice="05_specs_notices">
    <div class="dp-spec-wrap">
      <div class="dp-sec-header">
        <span class="dp-en-track">{escape(str(specs.get('eyebrow', 'SPECIFICATION')))}</span>
        <h3>{escape(str(specs.get('title', '제품 규격 및 옵션 안내')))}</h3>
      </div>
      <div class="dp-dim-blueprint">
        <div class="dp-dim-box">
          가로 {dims.get('width_cm', 36):.0f}cm × 깊이 {dims.get('depth_cm', 22):.0f}cm × 높이 {dims.get('height_cm', 12):.0f}cm
        </div>
        <div style="font-size:13px;color:{theme['text_muted']};">측정 방식에 따라 ±1~2cm 오차가 발생할 수 있습니다.</div>
      </div>
      <table class="dp-table">
        <tbody>{spec_rows_html}</tbody>
      </table>
      <table class="dp-table">
        <thead><tr><th>옵션 구성</th><th>판매가 안내</th><th>상태</th></tr></thead>
        <tbody>{opt_rows_html}</tbody>
      </table>
      {care_cards_html}
      <div class="dp-notice-box">
        <h4>해외구매대행 · 통관 및 배송/교환 안내</h4>
        {kc_block}
        <p>{escape(str(notices.get('agency_notice', '')))}</p>
        <p>{escape(str(notices.get('as_policy', '')))}</p>
        {surcharge_rows_html}
      </div>
    </div>
  </section>
</body>
</html>"""

    def render_sections(
        self,
        output_dir: Path,
        copy_data: dict[str, Any],
        studio_images: list[Path],
    ) -> tuple[list[Path], str, str]:
        """Render 860px-wide section JPEGs via Playwright Chromium (with Pillow fallback).

        Returns (section_paths, engine_used, editorial_html).
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        for old_slice in output_dir.glob("detail_section_*.jpg"):
            old_slice.unlink(missing_ok=True)
        html_doc = self.build_editorial_html(copy_data=copy_data, studio_images=studio_images)
        (output_dir / "detail_editorial.html").write_text(html_doc, encoding="utf-8")

        try:
            rendered = self._render_with_playwright(output_dir=output_dir, html_doc=html_doc)
            if rendered:
                return rendered, "playwright_chromium", html_doc
        except Exception:
            pass

        fallback = self._render_with_pillow_fallback(
            output_dir=output_dir,
            copy_data=copy_data,
            studio_images=studio_images,
        )
        return fallback, "pillow_fallback", html_doc

    def render_sample_preview_html(
        self,
        theme_key: str,
        brand_name: str = "뚱글셀렉트",
        brand_en: str = "",
    ) -> str:
        """Render instant sample 860px HTML preview for any format without creating a product."""
        copy_data, sample_uris = build_sample_preview_payload(
            theme_key=theme_key,
            presets=THEME_PRESETS,
            brand_name=brand_name,
            brand_en=brand_en,
        )
        return self.build_editorial_html(copy_data=copy_data, image_uris=sample_uris)

    def _render_with_playwright(self, output_dir: Path, html_doc: str) -> list[Path]:
        """Screenshot each .dp-slice section inside a dedicated worker thread."""
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

        def _worker() -> list[Path]:
            paths: list[Path] = []
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-gpu",
                    ],
                )
                try:
                    page = browser.new_page(
                        viewport={"width": self.VIEWPORT_WIDTH, "height": 1200},
                        device_scale_factor=1,
                    )
                    page.set_content(html_doc, wait_until="load", timeout=15000)
                    page.evaluate("() => document.fonts && document.fonts.ready")
                    slices = page.locator("section.dp-slice")
                    count = slices.count()
                    for idx in range(count):
                        el = slices.nth(idx)
                        slug = el.get_attribute("data-slice") or f"{idx + 1:02d}_section"
                        out_file = output_dir / f"detail_section_{slug}.jpg"
                        el.screenshot(path=str(out_file), type="jpeg", quality=92)
                        paths.append(out_file)
                finally:
                    browser.close()
            return paths

        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(_worker).result(timeout=45)

    def _render_with_pillow_fallback(
        self,
        output_dir: Path,
        copy_data: dict[str, Any],
        studio_images: list[Path],
    ) -> list[Path]:
        """Render compact 860px JPEG slices via Pillow when Chromium is unavailable."""
        theme_key = str(copy_data.get("theme") or "warm_living")
        theme = THEME_PRESETS.get(theme_key, THEME_PRESETS["warm_living"])
        bg_warm = _hex_to_rgb(theme["bg_warm"])
        bg_dark = _hex_to_rgb(theme["bg_dark"])
        bg_soft = _hex_to_rgb(theme["bg_soft"])
        accent = _hex_to_rgb(theme["accent"])
        dark_txt = _hex_to_rgb(theme["text_main"])
        muted_txt = _hex_to_rgb(theme["text_muted"])

        f_title = load_font(28)
        f_sub = load_font(19)
        f_body = load_font(16)

        sections_spec = [
            ("01_hero", bg_warm, dark_txt, str(copy_data.get("headline", "")), str(copy_data.get("subheadline", ""))),
            ("02_pain_solution", bg_dark, (255, 255, 255), str(copy_data.get("solution_title", "")), " / ".join((copy_data.get("capsule_tags") or [])[:4])),
            ("03_checkpoints", bg_soft, dark_txt, "CHECKPOINT 01~04", " | ".join(c.get("title", "") for c in (copy_data.get("checkpoints") or [])[:2])),
            ("04_feature_compare", bg_warm, dark_txt, str((copy_data.get("comparison") or {}).get("title", "")), "뚱글 셀렉트 vs 일반 제품 비교"),
            ("05_specs_notices", (255, 255, 255), dark_txt, "규격 · 옵션 및 해외구매대행 안내", str((copy_data.get("notices") or {}).get("agency_notice", ""))[:58]),
        ]

        out_paths: list[Path] = []
        for idx, (slug, bg, fg, heading, sub) in enumerate(sections_spec):
            out_file = output_dir / f"detail_section_{slug}.jpg"
            canvas = Image.new("RGB", (self.VIEWPORT_WIDTH, 540), color=bg)
            draw = ImageDraw.Draw(canvas)
            draw.rectangle([(36, 36), (self.VIEWPORT_WIDTH - 36, 504)], outline=accent, width=2)
            draw.text((64, 64), f"DDONGLE VISUAL DETAIL · {slug.upper()}", fill=accent, font=f_body)
            draw.text((64, 112), heading[:34], fill=fg, font=f_title)
            draw.text((64, 162), sub[:54], fill=muted_txt if bg != bg_dark else (225, 220, 215), font=f_sub)

            if studio_images:
                img_path = studio_images[idx % len(studio_images)]
                if img_path.exists():
                    try:
                        thumb = Image.open(img_path).convert("RGB").resize((732, 260), Image.Resampling.LANCZOS)
                        canvas.paste(thumb, (64, 216))
                    except OSError:
                        pass
            canvas.save(out_file, format="JPEG", quality=90)
            out_paths.append(out_file)
        return out_paths
