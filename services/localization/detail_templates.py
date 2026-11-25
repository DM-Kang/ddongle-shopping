"""Distinct editorial HTML/CSS detail-page templates inspired by Naver Store Best winners."""

from __future__ import annotations

import base64
from collections.abc import Callable
from html import escape
from typing import Any


def _wrap_doc(width: int, body_bg: str, text_color: str, extra_css: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <style>
    @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      width: {width}px;
      background: {body_bg};
      color: {text_color};
      font-family: 'Pretendard', 'Noto Sans CJK KR', 'Apple SD Gothic Neo', sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    .dp-slice {{
      width: {width}px;
      overflow: hidden;
    }}
    {extra_css}
  </style>
</head>
<body>
{body_html}
</body>
</html>"""


def _shared_notices_html(copy_data: dict[str, Any], dark: bool = False) -> str:
    specs = copy_data.get("specs") or {}
    notices = copy_data.get("notices") or {}
    dims = specs.get("dimensions") or {"width_cm": 36, "depth_cm": 22, "height_cm": 12}

    spec_rows = "".join(
        f"<tr><th>{escape(str(r.get('key', '')))}</th><td>{escape(str(r.get('val', '')))}</td></tr>"
        for r in (specs.get("spec_rows") or [])[:6]
    )
    opt_rows = "".join(
        f"<tr><td>{escape(str(o.get('name', '')))}</td><td>{escape(str(o.get('price', '')))}</td>"
        f"<td><span class='dp-status-chip'>{escape(str(o.get('status', '')))}</span></td></tr>"
        for o in (specs.get("option_rows") or [])[:6]
    )
    kc_block = (
        f"<div class='dp-kc-alert'><strong>[구매대행 특례 고지]</strong> {escape(str(notices.get('kc_notice')))}</div>"
        if notices.get("kc_notice")
        else ""
    )
    surcharges = "".join(
        f"<div class='dp-fee-line'><span>{escape(str(s.get('label', '')))}</span>"
        f"<strong class='dp-fee-warn'>{escape(str(s.get('fee', '')))}</strong></div>"
        for s in (notices.get("shipping_surcharges") or [])[:3]
    )
    cls_mod = "dark" if dark else "light"
    return f"""
    <div class="dp-notice-wrap {cls_mod}">
      <div class="dp-dim-pill">권장 규격: 약 {dims.get('width_cm', 36):.0f} × {dims.get('depth_cm', 22):.0f} × {dims.get('height_cm', 12):.0f} cm (±1~2cm 오차)</div>
      <table class="dp-shared-table {cls_mod}"><tbody>{spec_rows}</tbody></table>
      <table class="dp-shared-table {cls_mod}">
        <thead><tr><th>옵션 구성</th><th>판매가 안내</th><th>상태</th></tr></thead>
        <tbody>{opt_rows}</tbody>
      </table>
      <div class="dp-shared-policy {cls_mod}">
        <h4>해외구매대행 · 통관 및 배송/교환 안내</h4>
        {kc_block}
        <p>{escape(str(notices.get('agency_notice', '')))}</p>
        <p>{escape(str(notices.get('as_policy', '')))}</p>
        {surcharges}
      </div>
    </div>"""


_SHARED_NOTICE_CSS = """
    .dp-notice-wrap { padding: 48px; }
    .dp-notice-wrap.light { background: #FFFFFF; color: #111827; }
    .dp-notice-wrap.dark { background: #000000; color: #F8FAFC; }
    .dp-dim-pill {
      text-align: center;
      font-size: 14px;
      font-weight: 700;
      padding: 14px 18px;
      border-radius: 10px;
      margin-bottom: 24px;
      border: 1px solid #CBD5E1;
      background: #F8FAFC;
      color: #1E293B;
    }
    .dp-notice-wrap.dark .dp-dim-pill {
      background: #0A0F14;
      border-color: #2A3441;
      color: #7AD8FF;
    }
    .dp-shared-table { width: 100%; border-collapse: collapse; margin-bottom: 24px; font-size: 13.5px; }
    .dp-shared-table th, .dp-shared-table td { padding: 12px 14px; text-align: left; border-bottom: 1px solid #E2E8F0; }
    .dp-shared-table.light th { background: #F8FAFC; color: #475569; width: 34%; font-weight: 600; }
    .dp-shared-table.dark th, .dp-shared-table.dark td { border-color: #262E38; color: #E2E8F0; }
    .dp-shared-table.dark th { background: #0D131A; color: #94A3B8; width: 34%; font-weight: 600; }
    .dp-status-chip {
      display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 700;
      background: #E2E8F0; color: #0F172A;
    }
    .dp-notice-wrap.dark .dp-status-chip { background: #102A3A; color: #00B8FC; }
    .dp-shared-policy { border-radius: 14px; padding: 22px 24px; border: 1px solid #E2E8F0; background: #F8FAFC; }
    .dp-shared-policy.dark { background: #0A0F14; border-color: #262E38; }
    .dp-shared-policy h4 { font-size: 16px; font-weight: 800; margin-bottom: 10px; }
    .dp-shared-policy p { font-size: 13px; line-height: 1.65; opacity: 0.85; margin-bottom: 8px; }
    .dp-kc-alert {
      background: #FFF3F2; border: 1px solid #F7C7C3; color: #9B2226; padding: 10px 12px;
      border-radius: 8px; font-size: 12.5px; margin-bottom: 10px;
    }
    .dp-notice-wrap.dark .dp-kc-alert { background: #2B1215; border-color: #6B2127; color: #FCA5A5; }
    .dp-fee-line { display: flex; justify-content: space-between; padding: 8px 0; border-top: 1px dashed #CBD5E1; font-size: 13px; }
    .dp-notice-wrap.dark .dp-fee-line { border-color: #262E38; }
    .dp-fee-warn { color: #D94141; font-weight: 800; }
    .dp-notice-wrap.dark .dp-fee-warn { color: #FF6B6B; }
"""


def render_dark_tech_html(
    width: int,
    copy_data: dict[str, Any],
    pick_img: Callable[[int], str],
    theme: dict[str, str],
) -> str:
    """Logitech-style dark-mode telemetry, official silver seal, cyan slider & 1px tech grid."""
    extras = copy_data.get("format_extras") or {}
    tags = (copy_data.get("capsule_tags") or ["정밀 반응", "고속 응답", "견고한 바디", "프로 설계"])[:4]
    levels = (extras.get("telemetry_levels") or [])[:6]
    active_lvl = int(extras.get("active_telemetry_idx", 4))
    checkpoints = (copy_data.get("checkpoints") or [])[:4]
    comp = copy_data.get("comparison") or {}
    specs = copy_data.get("specs") or {}

    slider_rows = "".join(
        f"<div class='dt-lvl {'active' if idx == active_lvl else ''}'><span class='dt-lvl-bar'></span><span>{escape(str(lv))}</span></div>"
        for idx, lv in enumerate(levels)
    )
    cp_cards = "".join(
        f"""
        <div class="dt-cp-card">
          <div class="dt-cp-top">
            <span class="dt-cp-num">{escape(str(cp.get('no', f'0{idx+1}')))}</span>
            <h4>{escape(str(cp.get('title', '')))}</h4>
          </div>
          <img src="{pick_img(idx)}" alt="{escape(str(cp.get('title', '')))}" />
          <p>{escape(str(cp.get('desc', '')))}</p>
        </div>
        """
        for idx, cp in enumerate(checkpoints)
    )
    spec_grid = "".join(
        f"<div class='dt-spec-cell'><span>{escape(str(r.get('key', '')))}</span><strong>{escape(str(r.get('val', '')))}</strong></div>"
        for r in (specs.get("spec_rows") or [])[:4]
    )
    cmp_rows = "".join(
        f"<div class='dt-cmp-line'><span>{escape(str(r.get('label', '')))}</span>"
        f"<span class='old'>{escape(str(r.get('standard', '')))}</span>"
        f"<span class='new'>{escape(str(r.get('ours', '')))}</span></div>"
        for r in (comp.get("rows") or [])[:4]
    )

    css = _SHARED_NOTICE_CSS + f"""
    .dp-slice {{ background: #000000; color: #FFFFFF; }}
    .dt-seal {{
      background: linear-gradient(135deg, #E2E6EC 0%, #B8C0CC 100%);
      padding: 26px 48px; color: #0A0F14; text-align: center;
    }}
    .dt-seal-inset {{
      background: #0A0F14; color: #FFFFFF; border-radius: 10px; padding: 14px 20px; margin-top: 10px;
      display: flex; justify-content: space-between; align-items: center; font-size: 13px;
    }}
    .dt-guar-card {{
      background: #F5F7FA; color: #111827; padding: 22px 48px; display: flex; justify-content: space-between; align-items: center;
    }}
    .dt-guar-title {{
      font-size: 20px; font-weight: 800;
      background: linear-gradient(90deg, #03C75A, #007BFF);
      -webkit-background-clip: text; color: transparent;
    }}
    .dt-hero {{ padding: 54px 48px; text-align: center; background: radial-gradient(circle at 50% 35%, #111D2B 0%, #000000 72%); }}
    .dt-eyebrow {{ font-size: 12px; letter-spacing: 0.3em; color: #00B8FC; margin-bottom: 12px; font-weight: 700; }}
    .dt-hero h1 {{ font-size: 33px; font-weight: 800; line-height: 1.32; margin-bottom: 12px; }}
    .dt-hero p {{ font-size: 16px; color: #B0B8C0; margin-bottom: 28px; }}
    .dt-icon-pair {{ display: flex; justify-content: center; gap: 28px; margin-bottom: 28px; }}
    .dt-icon-badge {{
      border: 1px solid #2A3746; background: #0A0F14; border-radius: 12px; padding: 12px 22px;
      display: inline-flex; align-items: center; gap: 10px; font-size: 13px; font-weight: 700; color: #E2E8F0;
    }}
    .dt-hero-img {{ width: 100%; height: 470px; object-fit: cover; border-radius: 14px; border: 1px solid #1F2A37; }}

    .dt-tele-wrap {{ padding: 54px 48px; background: #05070A; border-top: 1px solid #161D26; }}
    .dt-tele-grid {{ display: grid; grid-template-columns: 1.25fr 0.75fr; gap: 24px; align-items: center; margin-top: 28px; }}
    .dt-tele-grid img {{ width: 100%; height: 340px; object-fit: cover; border-radius: 14px; border: 1px solid #1E293B; }}
    .dt-slider {{ display: grid; gap: 10px; }}
    .dt-lvl {{
      display: flex; align-items: center; gap: 12px; padding: 12px 14px; border-radius: 10px;
      border: 1px solid #1E293B; background: #0A0F14; color: #8B95A5; font-size: 13px; font-weight: 600;
    }}
    .dt-lvl-bar {{ width: 10px; height: 20px; border-radius: 4px; background: #283548; }}
    .dt-lvl.active {{ border-color: #00B8FC; background: #071E2C; color: #FFFFFF; box-shadow: 0 0 16px rgba(0,184,252,0.22); }}
    .dt-lvl.active .dt-lvl-bar {{ background: #00B8FC; }}
    .dt-pain-chips {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 24px; }}
    .dt-pain-chip {{ background: #10161F; border: 1px solid #263241; color: #CBD5E1; padding: 8px 14px; border-radius: 999px; font-size: 12.5px; }}

    .dt-cp-wrap {{ padding: 56px 48px; background: #000000; }}
    .dt-sec-title {{ text-align: center; margin-bottom: 30px; }}
    .dt-sec-title h3 {{ font-size: 27px; font-weight: 800; margin-top: 6px; }}
    .dt-cp-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
    .dt-cp-card {{ background: #0A0F14; border: 1px solid #222B36; border-radius: 14px; padding: 20px; }}
    .dt-cp-top {{ display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }}
    .dt-cp-num {{ background: #00B8FC; color: #00101A; font-weight: 800; font-size: 12px; padding: 4px 10px; border-radius: 6px; }}
    .dt-cp-card h4 {{ font-size: 17px; font-weight: 700; }}
    .dt-cp-card img {{ width: 100%; height: 210px; object-fit: cover; border-radius: 10px; margin-bottom: 12px; }}
    .dt-cp-card p {{ font-size: 13.5px; color: #B0B8C0; line-height: 1.6; }}

    .dt-table-wrap {{ padding: 52px 48px; background: #05070A; border-top: 1px solid #161D26; }}
    .dt-spec-grid {{ display: grid; grid-template-columns: 1fr 1fr; border: 1px solid #2F3946; margin-bottom: 32px; }}
    .dt-spec-cell {{ padding: 18px 20px; border: 1px solid #1E2630; background: #000000; }}
    .dt-spec-cell span {{ display: block; font-size: 12px; color: #00B8FC; margin-bottom: 6px; }}
    .dt-spec-cell strong {{ font-size: 15px; color: #FFFFFF; }}
    .dt-cmp-line {{
      display: grid; grid-template-columns: 1fr 1.2fr 1.2fr; gap: 10px; padding: 13px 16px;
      border-bottom: 1px solid #1E2630; font-size: 13.5px; align-items: center;
    }}
    .dt-cmp-line .old {{ color: #8B95A5; }}
    .dt-cmp-line .new {{ color: #00B8FC; font-weight: 700; }}
    """

    body = f"""
    <section class="dp-slice" data-slice="01_seal_hero">
      <div class="dt-seal">
        <div style="font-size:12px;letter-spacing:0.25em;font-weight:800;">OFFICIAL QUALITY CHECK · {escape(str(copy_data.get('brand_en') or theme['brand_en']))}</div>
        <div class="dt-seal-inset">
          <strong>사전 QC 검수 · 해외구매대행 안심 출고</strong>
          <span style="color:#00B8FC;font-weight:700;">VERIFIED SPEC</span>
        </div>
      </div>
      <div class="dt-guar-card">
        <div>
          <div class="dt-guar-title">출고 전 실물 검수 및 안전 통관</div>
          <div style="font-size:13px;color:#475569;margin-top:2px;">검증된 공급처 선별 및 국내 A/S 안내 기준 준수</div>
        </div>
        <span style="font-size:12px;font-weight:800;color:#0F172A;border:1px solid #CBD5E1;padding:6px 12px;border-radius:999px;">QC PASS</span>
      </div>
      <div class="dt-hero">
        <div class="dt-eyebrow">{escape(theme['series_en'])}</div>
        <h1>{escape(str(copy_data.get('headline', '')))}</h1>
        <p>{escape(str(copy_data.get('subheadline', '')))}</p>
        <div class="dt-icon-pair">
          <div class="dt-icon-badge">◆ {escape(str(tags[0]))}</div>
          <div class="dt-icon-badge">▣ {escape(str(tags[1]))}</div>
          <div class="dt-icon-badge">◈ {escape(str(tags[2]))}</div>
        </div>
        <img class="dt-hero-img" src="{pick_img(0)}" alt="{escape(str(copy_data.get('headline', '')))}" />
      </div>
    </section>

    <section class="dp-slice" data-slice="02_telemetry_slider">
      <div class="dt-tele-wrap">
        <div class="dt-sec-title">
          <div class="dt-eyebrow">PRECISION CONTROL</div>
          <h3>{escape(str(copy_data.get('solution_title', '')))}</h3>
        </div>
        <div class="dt-tele-grid">
          <img src="{pick_img(1)}" alt="하드웨어 디테일" />
          <div class="dt-slider">{slider_rows}</div>
        </div>
        <div class="dt-pain-chips">
          {''.join(f"<span class='dt-pain-chip'>✓ {escape(str(pt))}</span>" for pt in (copy_data.get('pain_points') or [])[:3])}
        </div>
      </div>
    </section>

    <section class="dp-slice" data-slice="03_checkpoints">
      <div class="dt-cp-wrap">
        <div class="dt-sec-title">
          <div class="dt-eyebrow">KEY ARCHITECTURE</div>
          <h3>성능과 완성도를 결정하는 4가지 포인트</h3>
        </div>
        <div class="dt-cp-grid">{cp_cards}</div>
      </div>
    </section>

    <section class="dp-slice" data-slice="04_tech_table">
      <div class="dt-table-wrap">
        <div class="dt-sec-title">
          <div class="dt-eyebrow">TECHNICAL SPECIFICATIONS</div>
          <h3>핵심 스펙 & 일반 제품 대비 비교</h3>
        </div>
        <div class="dt-spec-grid">{spec_grid}</div>
        <div style="border:1px solid #222B36;border-radius:12px;overflow:hidden;background:#0A0F14;">
          <div class="dt-cmp-line" style="background:#111923;font-weight:800;">
            <span>비교 항목</span><span>일반 저가형</span><span style="color:#00B8FC;">뚱글 셀렉트</span>
          </div>
          {cmp_rows}
        </div>
      </div>
    </section>

    <section class="dp-slice" data-slice="05_specs_notices">
      {_shared_notices_html(copy_data, dark=True)}
    </section>"""
    return _wrap_doc(width, "#000000", "#FFFFFF", css, body)


def render_clinical_lab_html(
    width: int,
    copy_data: dict[str, Any],
    pick_img: Callable[[int], str],
    theme: dict[str, str],
) -> str:
    """Aestura-style white & ice-blue clinical lab layout with Venn safety, bar chart & routine chevrons."""
    extras = copy_data.get("format_extras") or {}
    metric = extras.get("clinical_metric") or {}
    venn = (extras.get("venn_badges") or ["품질 검증", "소재 안심", "실사용 테스트"])[:3]
    steps = (extras.get("routine_steps") or ["STEP 01\n선별", "STEP 02\n검수", "STEP 03\n배송", "STEP 04\n사용"])[:4]
    checkpoints = (copy_data.get("checkpoints") or [])[:4]
    tags = (copy_data.get("capsule_tags") or [])[:4]

    benefits_html = "".join(
        f"""
        <div class="cl-step-row">
          <span class="cl-num-circle">{idx + 1}</span>
          <div>
            <h4>{escape(str(cp.get('title', '')))}</h4>
            <p>{escape(str(cp.get('desc', '')))}</p>
          </div>
        </div>
        """
        for idx, cp in enumerate(checkpoints[:3])
    )
    cp_cards = "".join(
        f"""
        <div class="cl-cp-card">
          <img src="{pick_img(idx)}" alt="{escape(str(cp.get('title', '')))}" />
          <div class="cl-cp-body">
            <span class="cl-point-tag">POINT {idx + 1}</span>
            <h4>{escape(str(cp.get('title', '')))}</h4>
            <p>{escape(str(cp.get('desc', '')))}</p>
          </div>
        </div>
        """
        for idx, cp in enumerate(checkpoints)
    )
    routine_html = "".join(
        f"<div class='cl-routine-step {'active' if idx == 1 else ''}'>{escape(str(st)).replace(chr(10), '<br>')}</div>"
        for idx, st in enumerate(steps)
    )

    css = _SHARED_NOTICE_CSS + """
    .dp-slice { background: #FFFFFF; color: #111111; }
    .cl-hero { background: linear-gradient(180deg, #EEF3FA 0%, #FFFFFF 100%); padding: 50px 48px 36px; text-align: center; }
    .cl-tag { display: inline-block; padding: 6px 16px; border-radius: 999px; background: #1B55B5; color: #FFFFFF; font-size: 12px; font-weight: 700; letter-spacing: 0.14em; margin-bottom: 14px; }
    .cl-hero h1 { font-size: 32px; font-weight: 800; line-height: 1.32; margin-bottom: 10px; }
    .cl-hero p { font-size: 16px; color: #546175; margin-bottom: 26px; }
    .cl-hero img { width: 100%; height: 430px; object-fit: cover; border-radius: 18px; border: 1px solid #D9E2F0; }
    .cl-benefits { padding: 16px 48px 44px; background: #FFFFFF; }
    .cl-step-row { display: flex; gap: 18px; align-items: flex-start; padding: 18px 0; border-bottom: 1px solid #DCDFE5; }
    .cl-num-circle { min-width: 32px; height: 32px; border-radius: 999px; background: #1B55B5; color: #FFFFFF; font-weight: 800; font-size: 15px; display: inline-flex; align-items: center; justify-content: center; }
    .cl-step-row h4 { font-size: 17px; font-weight: 800; margin-bottom: 4px; }
    .cl-step-row p { font-size: 14px; color: #546175; line-height: 1.55; }

    .cl-band-blue { background: #EEF3FA; padding: 52px 48px; }
    .cl-review-bubble { background: #FFFFFF; border: 1px solid #D5E0F2; border-radius: 20px; padding: 26px 30px; margin-bottom: 24px; }
    .cl-highlight { background: linear-gradient(180deg, transparent 58%, rgba(40, 95, 184, 0.22) 58%); font-weight: 800; }
    .cl-pill-row { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 16px; }
    .cl-pill { background: #FFFFFF; border: 1.5px solid #1B55B5; color: #1B55B5; padding: 8px 18px; border-radius: 999px; font-size: 13.5px; font-weight: 700; }

    .cl-chart-wrap { padding: 54px 48px; background: #FFFFFF; }
    .cl-chart-box { background: #F4F6F9; border: 1px solid #DCE3EE; border-radius: 18px; padding: 30px; margin-bottom: 34px; text-align: center; }
    .cl-bars { display: flex; justify-content: center; align-items: flex-end; gap: 60px; height: 210px; margin: 24px 0 12px; }
    .cl-bar-col { width: 140px; text-align: center; }
    .cl-bar-fill { width: 100%; border-radius: 12px 12px 0 0; display: flex; align-items: flex-start; justify-content: center; padding-top: 12px; font-weight: 800; font-size: 18px; }
    .cl-bar-before { height: 95px; background: #CBD5E1; color: #334155; }
    .cl-bar-after { height: 175px; background: #1B55B5; color: #FFFFFF; box-shadow: 0 10px 24px rgba(27,85,181,0.28); }
    .cl-cp-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
    .cl-cp-card { border: 1px solid #DCE3EE; border-radius: 16px; overflow: hidden; background: #FAFBFD; }
    .cl-cp-card img { width: 100%; height: 205px; object-fit: cover; display: block; }
    .cl-cp-body { padding: 18px 20px; }
    .cl-point-tag { font-size: 12px; font-weight: 800; color: #1B55B5; letter-spacing: 0.1em; }
    .cl-cp-body h4 { font-size: 16.5px; font-weight: 800; margin: 4px 0 6px; }
    .cl-cp-body p { font-size: 13.5px; color: #546175; line-height: 1.55; }

    .cl-safety-wrap { background: #E9EFF7; padding: 54px 48px; text-align: center; }
    .cl-venn-row { display: flex; justify-content: center; align-items: center; margin: 28px 0 36px; }
    .cl-venn-circle {
      width: 178px; height: 178px; border-radius: 999px; background: rgba(255, 255, 255, 0.85);
      border: 2px solid #285FB8; color: #123D85; font-weight: 800; font-size: 15px;
      display: flex; align-items: center; justify-content: center; margin: 0 -16px; padding: 16px;
    }
    .cl-routine-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
    .cl-routine-step {
      background: #FFFFFF; border: 1px solid #CBD8EC; border-radius: 12px; padding: 18px 12px;
      font-size: 13.5px; font-weight: 700; color: #334155; line-height: 1.5;
    }
    .cl-routine-step.active { border: 2px dashed #1B55B5; color: #1B55B5; background: #F5F9FF; }
    """

    before_v = int(metric.get("before_val", 48))
    after_v = int(metric.get("after_val", 94))
    body = f"""
    <section class="dp-slice" data-slice="01_lab_hero">
      <div class="cl-hero">
        <span class="cl-tag">{escape(str(copy_data.get('brand_en') or theme['brand_en']))} · {escape(theme['series_en'])}</span>
        <h1>{escape(str(copy_data.get('headline', '')))}</h1>
        <p>{escape(str(copy_data.get('subheadline', '')))}</p>
        <img src="{pick_img(0)}" alt="메인 클리니컬 컷" />
      </div>
      <div class="cl-benefits">{benefits_html}</div>
    </section>

    <section class="dp-slice" data-slice="02_review_science">
      <div class="cl-band-blue">
        <div class="cl-review-bubble">
          <div style="font-size:12px;color:#1B55B5;font-weight:800;margin-bottom:8px;">POINT 1 · REAL CHECK</div>
          <h3 style="font-size:23px;font-weight:800;margin-bottom:10px;"><span class="cl-highlight">{escape(str(copy_data.get('solution_title', '')))}</span></h3>
          <p style="font-size:14.5px;color:#475569;line-height:1.65;">{escape(str((copy_data.get('pain_points') or [''])[0]))}</p>
          <div class="cl-pill-row">
            {''.join(f"<span class='cl-pill'>{escape(str(t))}</span>" for t in tags)}
          </div>
        </div>
        <div style="background:#FFFFFF;border-radius:16px;padding:22px 26px;border:1px solid #D5E0F2;">
          <strong style="color:#1B55B5;font-size:14px;">구매 전 안내</strong>
          <p style="font-size:13.5px;color:#546175;margin-top:6px;line-height:1.6;">{escape(str((copy_data.get('color_notice') or {}).get('body', '')))}</p>
        </div>
      </div>
    </section>

    <section class="dp-slice" data-slice="03_data_chart">
      <div class="cl-chart-wrap">
        <div class="cl-chart-box">
          <div style="font-size:12px;color:#1B55B5;font-weight:800;letter-spacing:0.12em;">PERFORMANCE COMPARISON</div>
          <h3 style="font-size:23px;font-weight:800;margin-top:6px;">{escape(str(metric.get('label', '일반 제품 대비 체감 비교')))}</h3>
          <div class="cl-bars">
            <div class="cl-bar-col">
              <div class="cl-bar-fill cl-bar-before">{before_v}%</div>
              <div style="margin-top:8px;font-size:13px;color:#64748B;font-weight:700;">{escape(str(metric.get('before_label', '기존 일반형')))}</div>
            </div>
            <div class="cl-bar-col">
              <div class="cl-bar-fill cl-bar-after">{after_v}%</div>
              <div style="margin-top:8px;font-size:13px;color:#1B55B5;font-weight:800;">{escape(str(metric.get('after_label', '뚱글 셀렉트')))}</div>
            </div>
          </div>
          <div style="font-size:14px;font-weight:800;color:#1B55B5;">▲ {escape(str(metric.get('delta_text', '체감 품질 차이')))}</div>
        </div>
        <div class="cl-cp-grid">{cp_cards}</div>
      </div>
    </section>

    <section class="dp-slice" data-slice="04_safety_routine">
      <div class="cl-safety-wrap">
        <div style="font-size:12px;color:#1B55B5;font-weight:800;letter-spacing:0.15em;">SAFETY & ROUTINE</div>
        <h3 style="font-size:26px;font-weight:800;margin-top:6px;">안심 기준 및 사용 프로세스</h3>
        <div class="cl-venn-row">
          {''.join(f"<div class='cl-venn-circle'>{escape(str(v))}</div>" for v in venn)}
        </div>
        <div class="cl-routine-row">{routine_html}</div>
      </div>
    </section>

    <section class="dp-slice" data-slice="05_specs_notices">
      {_shared_notices_html(copy_data, dark=False)}
    </section>"""
    return _wrap_doc(width, "#FFFFFF", "#111111", css, body)


def render_story_trust_html(
    width: int,
    copy_data: dict[str, Any],
    pick_img: Callable[[int], str],
    theme: dict[str, str],
) -> str:
    """Jeju Akkome-style taped letter card, gold-laurel KPI banner, photo reviews & 3-layer packaging."""
    extras = copy_data.get("format_extras") or {}
    letter_lines = escape(str(extras.get("story_letter", ""))).replace("\n", "<br>")
    checkpoints = (copy_data.get("checkpoints") or [])[:4]
    pains = (copy_data.get("pain_points") or [])[:2]
    layers = (extras.get("packaging_layers") or ["1차 완충 포장", "2차 전용 박스", "3차 출고 전 검수"])[:3]

    reviews_html = "".join(
        f"""
        <div class="st-rev-card">
          <img src="{pick_img(idx + 1)}" alt="후기 사진" />
          <div class="st-rev-body">
            <span class="st-pink-badge">실사용 만족 포인트 👍</span>
            <p>“{escape(str(pt))}”</p>
            <small>— 검증된 선별 기준 기반 핵심 리뷰 포인트</small>
          </div>
        </div>
        """
        for idx, pt in enumerate(pains)
    )
    cp_story = "".join(
        f"""
        <div class="st-story-item">
          <div class="st-hl-head"><span class="st-yellow-hl">POINT {escape(str(cp.get('no', '')))} · {escape(str(cp.get('title', '')))}</span></div>
          <img src="{pick_img(idx)}" alt="{escape(str(cp.get('title', '')))}" />
          <p>{escape(str(cp.get('desc', '')))}</p>
        </div>
        """
        for idx, cp in enumerate(checkpoints)
    )
    pack_strip = "".join(
        f"""
        <div class="st-pack-card">
          <img src="{pick_img(idx)}" alt="{escape(str(layer))}" />
          <div>{escape(str(layer))}</div>
        </div>
        """
        for idx, layer in enumerate(layers)
    )

    css = _SHARED_NOTICE_CSS + """
    .dp-slice { background: #FFFFFF; color: #1E1A16; }
    .st-hero { padding: 44px 48px 48px; background: #FFFDF7; text-align: center; }
    .st-hero h1 { font-size: 31px; font-weight: 800; line-height: 1.35; margin: 10px 0 22px; }
    .st-hero-img { width: 100%; height: 420px; object-fit: cover; border-radius: 16px; margin-bottom: 28px; }
    .st-letter {
      position: relative; text-align: left; background: #FFF9E6;
      background-image: repeating-linear-gradient(transparent, transparent 31px, #EAE0C8 31px, #EAE0C8 32px);
      border: 1px solid #E5D7B8; border-radius: 12px; padding: 34px 36px; font-size: 16px; line-height: 32px;
      box-shadow: 0 10px 24px rgba(30,26,22,0.08);
    }
    .st-tape {
      position: absolute; top: -12px; left: 50%; transform: translateX(-50%) rotate(-2deg);
      width: 110px; height: 24px; background: rgba(245, 199, 54, 0.55); border-radius: 3px;
    }

    .st-laurel-wrap { background: #1E1A16; color: #FFFFFF; padding: 52px 48px; text-align: center; }
    .st-kpi-row { display: flex; justify-content: center; gap: 28px; margin-top: 22px; margin-bottom: 34px; }
    .st-kpi-box { border: 1.5px solid #F5C736; border-radius: 16px; padding: 20px 30px; min-width: 240px; background: rgba(245,199,54,0.08); }
    .st-kpi-box strong { display: block; font-size: 32px; color: #F5C736; margin-bottom: 4px; }
    .st-rev-card {
      display: grid; grid-template-columns: 160px 1fr; gap: 18px; align-items: center; text-align: left;
      background: #FFFFFF; color: #1E1A16; border-radius: 14px; padding: 16px; margin-bottom: 14px; border: 2px solid #F5C736;
    }
    .st-rev-card img { width: 160px; height: 130px; object-fit: cover; border-radius: 10px; }
    .st-pink-badge { display: inline-block; background: #FF3B6B; color: #FFFFFF; font-size: 12px; font-weight: 800; padding: 4px 10px; border-radius: 999px; margin-bottom: 8px; }
    .st-rev-body p { font-size: 15px; font-weight: 700; line-height: 1.5; margin-bottom: 4px; }
    .st-rev-body small { color: #665E52; font-size: 12px; }

    .st-story-wrap { padding: 52px 48px; background: #FFFFFF; }
    .st-story-item { margin-bottom: 32px; text-align: center; }
    .st-hl-head { font-size: 21px; font-weight: 800; margin-bottom: 14px; }
    .st-yellow-hl { background: linear-gradient(180deg, transparent 52%, #FFE042 52%); padding: 0 6px; }
    .st-story-item img { width: 100%; height: 300px; object-fit: cover; border-radius: 14px; margin-bottom: 10px; }
    .st-story-item p { font-size: 15px; color: #534B41; line-height: 1.65; }

    .st-pack-wrap { background: #F9F4E2; padding: 52px 48px; text-align: center; }
    .st-pack-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-top: 24px; }
    .st-pack-card { background: #FFFFFF; border-radius: 14px; overflow: hidden; border: 1px solid #E5D7B8; }
    .st-pack-card img { width: 100%; height: 170px; object-fit: cover; display: block; }
    .st-pack-card div { padding: 12px 10px; font-size: 14px; font-weight: 800; color: #1E1A16; }
    """

    body = f"""
    <section class="dp-slice" data-slice="01_letter_hero">
      <div class="st-hero">
        <span style="display:inline-block;background:#8CC63F;color:#FFFFFF;font-size:12px;font-weight:800;padding:5px 14px;border-radius:999px;">{escape(str(copy_data.get('brand_en') or theme['brand_en']))} · CURATED</span>
        <h1>{escape(str(copy_data.get('headline', '')))}</h1>
        <img class="st-hero-img" src="{pick_img(0)}" alt="메인 상품 이미지" />
        <div class="st-letter">
          <div class="st-tape"></div>
          {letter_lines}
        </div>
      </div>
    </section>

    <section class="dp-slice" data-slice="02_laurel_reviews">
      <div class="st-laurel-wrap">
        <div style="font-size:12px;letter-spacing:0.22em;color:#F5C736;font-weight:700;">VERIFIED QUALITY & TRUST</div>
        <h3 style="font-size:26px;font-weight:800;margin-top:8px;">까다롭게 선별한 공급처 신뢰 지표</h3>
        <div class="st-kpi-row">
          <div class="st-kpi-box"><strong>★ {escape(str(extras.get('seller_rating', '4.8 / 5.0')))}</strong><span>공급처 상품 만족도</span></div>
          <div class="st-kpi-box"><strong>{escape(str(extras.get('seller_ship_pct', '95%')))}</strong><span>48시간 내 출고 준수율</span></div>
        </div>
        {reviews_html}
      </div>
    </section>

    <section class="dp-slice" data-slice="03_story_checkpoints">
      <div class="st-story-wrap">
        <div style="text-align:center;margin-bottom:30px;">
          <span style="color:#8CC63F;font-weight:800;font-size:13px;">STORY & CHECKPOINTS</span>
          <h3 style="font-size:27px;font-weight:800;margin-top:4px;">직접 확인하고 고른 4가지 이유</h3>
        </div>
        {cp_story}
      </div>
    </section>

    <section class="dp-slice" data-slice="04_compare_package">
      <div class="st-pack-wrap">
        <div style="font-size:12px;letter-spacing:0.18em;color:#8C6800;font-weight:800;">SAFE DELIVERY GUARANTEE</div>
        <h3 style="font-size:26px;font-weight:800;margin-top:6px;">3단계 안심 포장 및 출고 검수</h3>
        <p style="font-size:14.5px;color:#665E52;margin-top:6px;">해외 배송 중 파손 걱정을 줄이기 위해 꼼꼼하게 검수해 발송합니다.</p>
        <div class="st-pack-grid">{pack_strip}</div>
      </div>
    </section>

    <section class="dp-slice" data-slice="05_specs_notices">
      {_shared_notices_html(copy_data, dark=False)}
    </section>"""
    return _wrap_doc(width, "#FFFFFF", "#1E1A16", css, body)


def render_lookbook_fit_html(
    width: int,
    copy_data: dict[str, Any],
    pick_img: Callable[[int], str],
    theme: dict[str, str],
) -> str:
    """SPAO-style gallery lookbook with pinpoint anatomy callouts, 3-col frosted grid & 4x4 attribute matrix."""
    extras = copy_data.get("format_extras") or {}
    pins = (extras.get("pin_callouts") or [])[:2]
    checkpoints = (copy_data.get("checkpoints") or [])[:4]
    specs = copy_data.get("specs") or {}
    opt_rows = (specs.get("option_rows") or [])[:4]
    matrix = (extras.get("attribute_matrix") or [])[:4]

    three_cols = "".join(
        f"""
        <div class="lb-3col-card">
          <div class="lb-3col-img">
            <img src="{pick_img(idx)}" alt="{escape(str(cp.get('title', '')))}" />
            <span class="lb-glass-pill">0{idx + 1}</span>
          </div>
          <h4>{escape(str(cp.get('title', '')))}</h4>
          <p>{escape(str(cp.get('desc', '')))}</p>
        </div>
        """
        for idx, cp in enumerate(checkpoints[:3])
    )
    colorway_cards = "".join(
        f"""
        <div class="lb-color-card">
          <img src="{pick_img(idx)}" alt="{escape(str(opt.get('name', '')))}" />
          <div class="lb-color-meta">
            <span>OPTION 0{idx + 1}</span>
            <strong>{escape(str(opt.get('name', '')))}</strong>
            <small>{escape(str(opt.get('price', '')))}</small>
          </div>
        </div>
        """
        for idx, opt in enumerate(opt_rows)
    )
    matrix_rows = "".join(
        f"""
        <tr>
          <th>{escape(str(row.get('name', '')))}</th>
          {''.join(f"<td class='{'active' if i == int(row.get('active', 1)) else ''}'>{escape(str(lvl))}</td>" for i, lvl in enumerate((row.get('levels') or [])[:4]))}
        </tr>
        """
        for row in matrix
    )

    pin1 = pins[0] if len(pins) > 0 else {"label": "DETAIL 01", "sub": "핵심 설계"}
    pin2 = pins[1] if len(pins) > 1 else {"label": "DETAIL 02", "sub": "견고한 마감"}

    css = _SHARED_NOTICE_CSS + """
    .dp-slice { background: #FFFFFF; color: #111111; }
    .lb-topbar {
      display: flex; justify-content: space-between; align-items: center;
      padding: 22px 48px; border-bottom: 2px solid #111111;
    }
    .lb-red-mark { background: #E60012; color: #FFFFFF; font-weight: 800; font-size: 13px; padding: 5px 12px; letter-spacing: 0.14em; }
    .lb-hero { padding: 40px 48px 48px; text-align: center; }
    .lb-hero h1 { font-size: 32px; font-weight: 800; line-height: 1.3; margin: 12px 0 10px; }
    .lb-hero p { font-size: 15px; color: #666666; margin-bottom: 28px; }
    .lb-anatomy-box { position: relative; border: 1px solid #E5E5E5; background: #F4F4F4; }
    .lb-anatomy-box img { width: 100%; height: 480px; object-fit: cover; display: block; }
    .lb-pin {
      position: absolute; display: flex; align-items: center; gap: 8px;
      background: rgba(255,255,255,0.94); border: 1px solid #111111; padding: 8px 14px; font-size: 12.5px; font-weight: 800;
    }
    .lb-dot { width: 11px; height: 11px; border-radius: 999px; background: #FF2A2A; box-shadow: 0 0 0 4px rgba(255,42,42,0.28); }

    .lb-3col-wrap { padding: 52px 48px; background: #F4F4F4; }
    .lb-3col-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-top: 28px; }
    .lb-3col-card { background: #FFFFFF; border: 1px solid #E2E2E2; padding-bottom: 18px; text-align: center; }
    .lb-3col-img { position: relative; height: 240px; overflow: hidden; margin-bottom: 14px; }
    .lb-3col-img img { width: 100%; height: 100%; object-fit: cover; }
    .lb-glass-pill {
      position: absolute; bottom: 10px; left: 10px; background: rgba(17,17,17,0.72); color: #FFFFFF;
      backdrop-filter: blur(6px); font-size: 12px; font-weight: 800; padding: 4px 10px; border-radius: 999px;
    }
    .lb-3col-card h4 { font-size: 15.5px; font-weight: 800; padding: 0 12px 6px; }
    .lb-3col-card p { font-size: 12.5px; color: #666666; padding: 0 14px; line-height: 1.55; }

    .lb-color-wrap { padding: 54px 48px; background: #FFFFFF; }
    .lb-color-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-top: 28px; }
    .lb-color-card { border: 1px solid #E5E5E5; background: #FAFAFA; }
    .lb-color-card img { width: 100%; height: 240px; object-fit: cover; display: block; }
    .lb-color-meta { padding: 14px 16px; }
    .lb-color-meta span { font-size: 11px; letter-spacing: 0.2em; color: #666666; display: block; }
    .lb-color-meta strong { font-size: 16px; font-weight: 800; display: block; margin: 4px 0 2px; }
    .lb-color-meta small { font-size: 13px; color: #111111; }

    .lb-matrix-wrap { padding: 52px 48px; background: #F4F4F4; }
    .lb-matrix-table { width: 100%; border-collapse: collapse; background: #FFFFFF; margin-top: 22px; font-size: 13.5px; border: 1px solid #111111; }
    .lb-matrix-table th, .lb-matrix-table td { border: 1px solid #D4D4D4; padding: 14px 10px; text-align: center; }
    .lb-matrix-table th { background: #111111; color: #FFFFFF; width: 22%; font-weight: 700; }
    .lb-matrix-table td { color: #888888; }
    .lb-matrix-table td.active { background: #E8E8E8; color: #111111; font-weight: 800; border: 2px solid #111111; }
    """

    body = f"""
    <section class="dp-slice" data-slice="01_anatomy_hero">
      <div class="lb-topbar">
        <span class="lb-red-mark">{escape(str(copy_data.get('brand_en') or theme['brand_en']))}</span>
        <span style="font-size:12px;letter-spacing:0.24em;font-weight:700;">{escape(theme['series_en'])}</span>
      </div>
      <div class="lb-hero">
        <div style="font-size:12px;letter-spacing:0.25em;color:#666666;">DETAIL ANATOMY</div>
        <h1>{escape(str(copy_data.get('headline', '')))}</h1>
        <p>{escape(str(copy_data.get('subheadline', '')))}</p>
        <div class="lb-anatomy-box">
          <img src="{pick_img(0)}" alt="제품 아나토미 컷" />
          <div class="lb-pin" style="top:24%;left:26px;"><span class="lb-dot"></span>{escape(str(pin1.get('label', '')))} · {escape(str(pin1.get('sub', '')))}</div>
          <div class="lb-pin" style="bottom:20%;right:26px;"><span class="lb-dot"></span>{escape(str(pin2.get('label', '')))} · {escape(str(pin2.get('sub', '')))}</div>
        </div>
      </div>
    </section>

    <section class="dp-slice" data-slice="02_three_col_grid">
      <div class="lb-3col-wrap">
        <div style="text-align:center;">
          <div style="font-size:12px;letter-spacing:0.24em;color:#666666;">CORE HIGHLIGHTS</div>
          <h3 style="font-size:26px;font-weight:800;margin-top:6px;">3가지 핵심 설계 포인트</h3>
        </div>
        <div class="lb-3col-grid">{three_cols}</div>
      </div>
    </section>

    <section class="dp-slice" data-slice="03_colorway_catalog">
      <div class="lb-color-wrap">
        <div style="text-align:center;">
          <div style="font-size:12px;letter-spacing:0.24em;color:#666666;">LINEUP & OPTIONS</div>
          <h3 style="font-size:26px;font-weight:800;margin-top:6px;">옵션 구성 및 컬러 카탈로그</h3>
        </div>
        <div class="lb-color-grid">{colorway_cards}</div>
      </div>
    </section>

    <section class="dp-slice" data-slice="04_size_fit_matrix">
      <div class="lb-matrix-wrap">
        <div style="text-align:center;">
          <div style="font-size:12px;letter-spacing:0.24em;color:#666666;">ATTRIBUTE MATRIX</div>
          <h3 style="font-size:26px;font-weight:800;margin-top:6px;">제품 체감 밸런스 체크표</h3>
        </div>
        <table class="lb-matrix-table"><tbody>{matrix_rows}</tbody></table>
      </div>
    </section>

    <section class="dp-slice" data-slice="05_specs_notices">
      {_shared_notices_html(copy_data, dark=False)}
    </section>"""
    return _wrap_doc(width, "#FFFFFF", "#111111", css, body)


def _svg_data_uri(bg: str, accent: str, fg: str, title: str, shape: str) -> str:
    if shape == "mouse":
        art = (
            f"<ellipse cx='430' cy='250' rx='105' ry='155' fill='{fg}' stroke='{accent}' stroke-width='6'/>"
            f"<line x1='430' y1='105' x2='430' y2='220' stroke='{accent}' stroke-width='5'/>"
            f"<rect x='416' y='138' width='28' height='54' rx='14' fill='{accent}'/>"
        )
    elif shape == "cream":
        art = (
            f"<rect x='330' y='135' width='200' height='245' rx='28' fill='#FFFFFF' stroke='{accent}' stroke-width='5'/>"
            f"<rect x='365' y='95' width='130' height='45' rx='10' fill='{accent}'/>"
            f"<circle cx='280' cy='325' r='34' fill='{accent}' opacity='0.28'/>"
            f"<circle cx='575' cy='305' r='44' fill='{accent}' opacity='0.22'/>"
        )
    elif shape == "citrus":
        art = (
            f"<circle cx='390' cy='250' r='82' fill='#FF9F1C' stroke='#E07A00' stroke-width='5'/>"
            f"<circle cx='490' cy='275' r='70' fill='#FFBF3C' stroke='#E07A00' stroke-width='5'/>"
            f"<ellipse cx='410' cy='158' rx='42' ry='16' fill='#6A994E' transform='rotate(-18 410 158)'/>"
        )
    elif shape == "jacket":
        art = (
            f"<path d='M330 140 L390 110 L470 110 L530 140 L585 245 L535 270 L505 205 L505 375 L355 375 L355 205 L325 270 L275 245 Z' "
            f"fill='{fg}' stroke='{accent}' stroke-width='5'/>"
            f"<line x1='430' y1='110' x2='430' y2='375' stroke='{accent}' stroke-width='4'/>"
        )
    else:
        art = (
            f"<rect x='250' y='210' width='360' height='36' rx='14' fill='{accent}'/>"
            f"<rect x='285' y='246' width='22' height='145' rx='8' fill='{fg}'/>"
            f"<rect x='553' y='246' width='22' height='145' rx='8' fill='{fg}'/>"
            f"<rect x='320' y='162' width='105' height='48' rx='12' fill='{fg}'/>"
        )

    svg = (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='860' height='480' viewBox='0 0 860 480'>"
        f"<rect width='860' height='480' fill='{bg}'/>"
        f"{art}"
        f"<text x='430' y='438' text-anchor='middle' font-family='sans-serif' font-size='20' font-weight='700' fill='{accent}'>{escape(title)}</text>"
        f"</svg>"
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def build_sample_preview_payload(
    theme_key: str,
    presets: dict[str, dict[str, str]],
    brand_name: str = "뚱글셀렉트",
    brand_en: str = "",
) -> tuple[dict[str, Any], list[str]]:
    """Return realistic sample copy_data and inline SVG URIs for instant format previewing."""
    key = theme_key if theme_key in presets else "warm_living"
    preset = presets[key]
    b_kr = brand_name.strip() or "뚱글셀렉트"
    b_en = brand_en.strip() or preset["brand_en"]

    samples: dict[str, dict[str, Any]] = {
        "dark_tech_spec": {
            "shape": "mouse",
            "headline": "초경량 프로 무선 게이밍 마우스 8000Hz",
            "subheadline": "전용 햅틱 스위치와 0.125ms 초저지연 무선 컨트롤",
            "tags": ["8000Hz 폴링", "49g 초경량", "옵티컬 스위치", "고속충전"],
            "pains": [
                "빠른 에임 전환 순간 마우스 무게 때문에 손목이 무거웠나요?",
                "격렬한 클릭에서도 끊김 없는 무선 응답 속도를 원하시나요?",
                "내 손에 딱 맞는 클릭 깊이와 반발감을 직접 맞추고 싶었나요?",
            ],
            "solution": "타협 없는 프로 스펙으로 완성한 무선 퍼포먼스",
            "options": [
                {"name": "매트 블랙 (8K 동글 포함)", "price": "129,000원", "status": "즉시주문"},
                {"name": "아틱 화이트 (8K 동글 포함)", "price": "129,000원", "status": "즉시주문"},
            ],
            "dims": {"width_cm": 12.5, "depth_cm": 6.3, "height_cm": 4.0},
        },
        "clinical_lab": {
            "shape": "cream",
            "headline": "고보습 세라마이드 배리어 집중 케어 크림 80ml",
            "subheadline": "피부 장벽 보습 밸런스를 채워주는 더마 포뮬러",
            "tags": ["고보습케어", "장벽진정", "저자극테스트", "촉촉마감"],
            "pains": [
                "세안 직후 금세 당기고 건조해지는 속보습이 고민이셨나요?",
                "끈적임 없이 피부에 촘촘히 스며드는 데일리 크림을 찾으셨나요?",
                "민감한 피부도 안심하고 쓸 수 있는 순한 전성분이 중요하신가요?",
            ],
            "solution": "깊은 보습감은 채우고 마무리는 가볍게 정리한 데일리 장벽 케어",
            "options": [
                {"name": "80ml 단품 기획", "price": "28,900원", "status": "즉시주문"},
                {"name": "80ml × 2개 더블 세트", "price": "49,800원", "status": "즉시주문"},
            ],
            "dims": {"width_cm": 6.0, "depth_cm": 4.5, "height_cm": 15.0},
        },
        "story_trust_card": {
            "shape": "citrus",
            "headline": "산지 직송 고당도 타이벡 감귤 프리미엄 선물세트 3kg",
            "subheadline": "당일 선별 · 3단계 안전 완충 포장으로 신선함 그대로",
            "tags": ["고당도선별", "당일수확", "3중안전포장", "선물추천"],
            "pains": [
                "인터넷으로 과일 시켰다가 물러지거나 당도가 떨어져 실망하셨나요?",
                "가족·지인에게 보내기 손색없는 깔끔한 선물 포장을 찾고 계신가요?",
                "껍질이 얇고 과즙이 꽉 찬 제철 식감을 그대로 받아보고 싶으신가요?",
            ],
            "solution": "선별 기준을 통과한 상품만 당일 포장해 보내드립니다",
            "options": [
                {"name": "가정용 실속 3kg (중소과)", "price": "24,900원", "status": "즉시주문"},
                {"name": "프리미엄 선물용 5kg", "price": "38,900원", "status": "즉시주문"},
            ],
            "dims": {"width_cm": 32.0, "depth_cm": 24.0, "height_cm": 16.0},
        },
        "lookbook_fit_matrix": {
            "shape": "jacket",
            "headline": "라이트웨이트 360° 방풍 후드 집업 재킷",
            "subheadline": "가볍게 걸쳐도 실루엣이 살아나는 데일리 아우터 핏",
            "tags": ["생활방풍", "경량보온", "양방향지퍼", "세미오버핏"],
            "pains": [
                "간절기 아침·저녁 일교차에 가볍게 걸칠 아우터가 필요하셨나요?",
                "움직임이 편하면서도 핏이 무너지지 않는 깔끔한 실루엣을 원하시나요?",
                "수납 포켓과 후드 스트링 디테일까지 실용적인 재킷을 찾으셨나요?",
            ],
            "solution": "가벼움과 실루엣 균형을 모두 잡은 데일리 아우터",
            "options": [
                {"name": "페일 블루 / L", "price": "53,900원", "status": "즉시주문"},
                {"name": "세이지 그린 / M", "price": "53,900원", "status": "즉시주문"},
                {"name": "차콜 블랙 / XL", "price": "53,900원", "status": "즉시주문"},
            ],
            "dims": {"width_cm": 60.0, "depth_cm": 48.0, "height_cm": 70.0},
        },
    }
    meta = samples.get(
        key,
        {
            "shape": "table",
            "headline": "타원형 세라믹 원목 스타일 확장형 다용도 수납 테이블",
            "subheadline": "매일 마주하는 공간의 품격을 한 단계 높여주는 디테일",
            "tags": ["길이조절", "무타공설치", "고하중지지", "위생적마감"],
            "pains": [
                "좁은 공간에도 깔끔하게 맞아떨어지는 실용적인 디자인을 찾으셨나요?",
                "무거운 물건을 올려도 흔들리지 않는 견고한 프레임이 중요하신가요?",
                "물이나 오염이 묻어도 물티슈 한 장으로 손쉽게 닦이길 원하시나요?",
                "복잡한 공구 없이 누구나 쉽게 설치해 바로 쓰고 싶으신가요?",
            ],
            "solution": "공간에 맞춰 자유롭게, 흔들림 없는 맞춤 리빙 솔루션",
            "options": [
                {"name": "월넛 내추럴 · 기본형", "price": "30,400원", "status": "즉시주문"},
                {"name": "아이보리 웜 · 확장형", "price": "34,900원", "status": "즉시주문"},
            ],
            "dims": {"width_cm": 95.0, "depth_cm": 50.0, "height_cm": 75.0},
        },
    )

    checkpoints = [
        {"no": "01", "title": f"{meta['tags'][0]} 특화 설계", "desc": "실사용 동선과 비율을 고려한 설계로 첫날부터 편안한 사용감을 제공합니다."},
        {"no": "02", "title": f"{meta['tags'][1]} 디테일 마감", "desc": "모서리와 접합부까지 정교하게 가공해 오래 사용해도 안정감이 유지됩니다."},
        {"no": "03", "title": f"{meta['tags'][2]} 검증된 품질", "desc": "출고 전 자체 검수 기준을 통과한 제품만 선별하여 안전하게 발송합니다."},
        {"no": "04", "title": f"{meta['tags'][3]} 간편한 관리", "desc": "복잡한 손질 없이 일상 속에서 쉽고 깔끔하게 유지·관리할 수 있습니다."},
    ]
    copy_data: dict[str, Any] = {
        "theme": key,
        "brand_en": b_en,
        "series_en": preset["series_en"],
        "hero_eyebrow": preset["recommended_for"] if "recommended_for" in preset else "CURATED COLLECTION",
        "headline": meta["headline"],
        "subheadline": meta["subheadline"],
        "capsule_tags": meta["tags"],
        "color_notice": {
            "title": "COLOR & DETAIL NOTICE",
            "heading": "구매 전 안내사항",
            "body": "촬영 환경의 조명과 모니터 설정에 따라 미세한 색감 차이가 있을 수 있습니다. 상세 하단 규격 수치를 확인해 주세요.",
        },
        "pain_points": meta["pains"],
        "solution_title": meta["solution"],
        "solution_subtitle": "불필요한 거품은 빼고, 매일 쓰기 좋은 본질에만 집중했습니다.",
        "checkpoints": checkpoints,
        "feature_callout": {
            "eyebrow": "DETAIL & MATERIAL",
            "title": "보이지 않는 디테일까지 꼼꼼하게 검수했습니다",
            "body": meta["subheadline"],
            "bullets": [f"{t} 중심 설계" for t in meta["tags"][:3]],
        },
        "comparison": {
            "eyebrow": "COMPARISON",
            "title": "비슷해 보여도 디테일의 차이는 분명합니다",
            "left_title": "일반 저가형 제품",
            "right_title": b_kr,
            "rows": [
                {"label": "마감 품질", "standard": "표면 거침 및 내구 편차", "ours": "꼼꼼한 라운드 마감 · 사전 검수"},
                {"label": "실사용성", "standard": "단조로운 범용 구성", "ours": f"{meta['tags'][0]} 맞춤 설계"},
                {"label": "포장 · 배송", "standard": "최소 완충 기본 발송", "ours": "안전 완충 및 빠른 CS 응대"},
            ],
        },
        "specs": {
            "eyebrow": "SPECIFICATION",
            "title": "제품 규격 및 옵션 안내",
            "dimensions": meta["dims"],
            "spec_rows": [
                {"key": "브랜드 / 셀렉트", "val": b_kr},
                {"key": "권장 규격", "val": f"약 {meta['dims']['width_cm']:.0f} × {meta['dims']['depth_cm']:.0f} × {meta['dims']['height_cm']:.0f} cm"},
                {"key": "유통 및 통관 형태", "val": "해외구매대행 (평균 영업일 7~12일)"},
            ],
            "option_rows": meta["options"],
        },
        "notices": {
            "care_items": [
                {"no": "01", "title": "부드러운 관리 권장", "desc": "강한 마찰이나 화학 세제 대신 부드러운 천으로 관리해 주세요."},
                {"no": "02", "title": "사전 검수 안내", "desc": "출고 전 외관 및 수량을 확인하여 안전하게 포장해 발송합니다."},
                {"no": "03", "title": "미세 오차 고지", "desc": "측정 위치에 따라 ±1~2cm의 미세 오차가 있을 수 있습니다."},
            ],
            "agency_notice": "본 상품은 해외구매대행 상품으로, 주문 시 수취인의 개인통관고유부호 입력이 필요합니다.",
            "kc_notice": "",
            "shipping_surcharges": [
                {"label": "제주 및 도서산간 지역", "fee": "+5,000원 ~ +15,000원"},
                {"label": "해외 발송 후 단순 변심 반품", "fee": "왕복 국제운송료 별도 청구"},
            ],
            "as_policy": "수령 직후 파손/오배송 확인 시 48시간 이내 접수해 주시면 신속히 처리해 드립니다.",
        },
        "format_extras": {
            "telemetry_levels": ["STEP 1 기본 반응", "STEP 2 균형 감도", "STEP 3 정밀 제어", "STEP 4 빠른 응답", "STEP 5 프로 튜닝", "STEP 6 최고 성능"],
            "active_telemetry_idx": 4,
            "clinical_metric": {
                "label": "사용 전·후 체감 만족도 비교",
                "before_label": "기존 일반형",
                "before_val": 48,
                "after_label": b_kr,
                "after_val": 94,
                "delta_text": "+46%p 차이 확인",
            },
            "venn_badges": ["소재·마감 검증", "실사용 내구성", "전용 QC 체크"],
            "routine_steps": ["STEP 01\n선별", "STEP 02\n검수", "STEP 03\n안전포장", "STEP 04\n배송완료"],
            "seller_rating": "4.9 / 5.0",
            "seller_ship_pct": "96%",
            "story_letter": f"고객님께,\n\n{b_kr}가 직접 고른 '{meta['headline']}' 상품입니다. 사진만 그럴싸한 제품이 아니라 매일 만족스럽게 쓰실 수 있는 제품만 선별했습니다.",
            "packaging_layers": ["1차 충격 완화 포장", "2차 파손 방지 박스", "3차 출고 전 검수"],
            "pin_callouts": [
                {"label": "DETAIL 01", "sub": meta["tags"][0]},
                {"label": "DETAIL 02", "sub": meta["tags"][1]},
            ],
            "attribute_matrix": [
                {"name": "내구성", "levels": ["가벼움", "보통", "견고함", "프리미엄"], "active": 2},
                {"name": "무게감", "levels": ["초경량", "가벼움", "적당함", "묵직함"], "active": 1},
                {"name": "마감도", "levels": ["기본", "양호", "우수", "정밀"], "active": 3},
                {"name": "활용도", "levels": ["단일용도", "실내용", "다목적", "올라운드"], "active": 3},
            ],
        },
    }

    uris = [
        _svg_data_uri(preset["bg_warm"], preset["accent"], preset["bg_dark"], f"{b_en} · SAMPLE 01", meta["shape"]),
        _svg_data_uri(preset["bg_soft"], preset["accent_deep"], preset["bg_dark"], f"{b_en} · SAMPLE 02", meta["shape"]),
        _svg_data_uri(preset["bg_warm"], preset["accent"], preset["accent_deep"], f"{b_en} · SAMPLE 03", meta["shape"]),
        _svg_data_uri(preset["bg_soft"], preset["accent"], preset["bg_dark"], f"{b_en} · SAMPLE 04", meta["shape"]),
    ]
    return copy_data, uris
