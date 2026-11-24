"""Source image preparation: download/studio synthesis, Chinese OCR patch cleanup, and MP4->GIF."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from services.localization.copy_architect import THEME_PRESETS

_FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/ddongle/Pretendard-Bold.otf",
    "/usr/share/fonts/truetype/ddongle/Pretendard-Regular.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
)


def load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load an available CJK font or fall back to Pillow default."""
    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


class VisualPrepService:
    """Prepares clean, studio-toned visual assets and GIF demos from sourcing candidates."""

    @staticmethod
    def clean_ocr_watermark(
        img: Image.Image,
        ocr_boxes: list[tuple[int, int, int, int]] | None = None,
    ) -> Image.Image:
        """Inpaint Chinese text/watermark regions by edge-sampled blurred patch replacement."""
        cleaned = img.convert("RGB")
        w, h = cleaned.size
        boxes = ocr_boxes or [
            # Top-right promo badge strip and bottom Chinese spec banner strip when source badges exist.
            (int(w * 0.68), int(h * 0.03), int(w * 0.97), int(h * 0.14)),
            (int(w * 0.04), int(h * 0.87), int(w * 0.96), int(h * 0.97)),
        ]
        blurred = cleaned.filter(ImageFilter.GaussianBlur(radius=14))
        for x1, y1, x2, y2 in boxes:
            bx1 = max(0, min(w - 1, x1))
            by1 = max(0, min(h - 1, y1))
            bx2 = max(bx1 + 1, min(w, x2))
            by2 = max(by1 + 1, min(h, y2))
            patch = blurred.crop((bx1, by1, bx2, by2))
            cleaned.paste(patch, (bx1, by1))
        return cleaned

    @staticmethod
    def _synthesize_studio_photo(
        out_path: Path,
        title: str,
        subtitle: str,
        variant_idx: int,
        theme: str,
    ) -> None:
        """Render a clean minimalist Korean studio product photo placeholder when no URL photo downloads."""
        preset = THEME_PRESETS.get(theme, THEME_PRESETS["warm_living"])
        bg = _hex_to_rgb(preset["bg_warm"])
        soft = _hex_to_rgb(preset["bg_soft"])
        accent = _hex_to_rgb(preset["accent"])
        deep = _hex_to_rgb(preset["accent_deep"])
        dark = _hex_to_rgb(preset["bg_dark"])

        width, height = 860, 620
        canvas = Image.new("RGB", (width, height), color=bg)
        draw = ImageDraw.Draw(canvas)

        # Studio surface floor & soft architectural arch backdrop
        draw.rectangle([(0, int(height * 0.66)), (width, height)], fill=soft)
        draw.rounded_rectangle([(130, 56), (width - 130, int(height * 0.84))], radius=180, fill=(255, 255, 255))

        # Minimalist geometric product silhouette tailored by variant index
        if variant_idx == 0:
            # Hero table / rack silhouette
            draw.rounded_rectangle([(220, 225), (640, 265)], radius=18, fill=accent)
            draw.rounded_rectangle([(255, 265), (279, 445)], radius=8, fill=deep)
            draw.rounded_rectangle([(581, 265), (605, 445)], radius=8, fill=deep)
            draw.rounded_rectangle([(310, 175), (415, 225)], radius=12, fill=dark)
            draw.ellipse([(455, 190), (545, 225)], fill=soft, outline=accent, width=3)
        elif variant_idx == 1:
            # Close-up corner / surface craftsmanship detail
            draw.rounded_rectangle([(175, 130), (685, 455)], radius=32, fill=soft, outline=accent, width=4)
            draw.ellipse([(320, 180), (540, 400)], fill=(255, 255, 255), outline=deep, width=6)
            draw.rounded_rectangle([(365, 245), (495, 335)], radius=16, fill=accent)
        else:
            # Dimension / dual-angle comparison object
            draw.rounded_rectangle([(195, 200), (410, 415)], radius=24, fill=accent)
            draw.rounded_rectangle([(450, 165), (665, 415)], radius=24, fill=deep)

        tag_font = load_font(18)
        sub_font = load_font(20)
        badge = f"{preset['series_en']} · SCENE 0{variant_idx + 1}"
        draw.text((290, 498), badge, fill=deep, font=tag_font)
        safe_title = "".join(ch for ch in title if ord(ch) < 0x4E00 or ord(ch) > 0x9FFF).strip()
        draw.text((250, 532), (safe_title or "데일리 리빙 셀렉트")[:28], fill=dark, font=sub_font)
        canvas.save(out_path, format="JPEG", quality=92)

    @staticmethod
    def _to_rgb_clean(img: Image.Image) -> Image.Image:
        """Convert any mode (including RGBA transparent PNG) onto a clean white RGB canvas."""
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[-1])
            return bg
        return img.convert("RGB")

    @classmethod
    def save_uploaded_images(
        cls,
        assets_dir: Path,
        uploaded_items: list[dict[str, str]],
    ) -> list[Path]:
        """Decode base64 user-uploaded images into normalized 860px-wide JPEG files."""
        assets_dir.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []
        for idx, item in enumerate(uploaded_items):
            raw_b64 = str(item.get("data_base64") or "").strip()
            if not raw_b64:
                continue
            if raw_b64.startswith("data:") and "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            try:
                raw_bytes = base64.b64decode(raw_b64, validate=False)
                opened = Image.open(BytesIO(raw_bytes))
                opened.load()
            except Exception as exc:
                fname = item.get("filename") or f"image_{idx + 1}"
                raise ValueError(f"업로드한 이미지({fname})를 읽을 수 없습니다.") from exc

            rgb = cls._to_rgb_clean(opened)
            w, h = rgb.size
            if w > 0 and w != 860:
                new_h = max(240, int(round(h * (860 / float(w)))))
                rgb = rgb.resize((860, new_h), Image.Resampling.LANCZOS)
            out_path = assets_dir / f"uploaded_visual_{idx + 1}.jpg"
            rgb.save(out_path, format="JPEG", quality=92)
            saved.append(out_path)
        return saved

    def prepare_product_images(
        self,
        assets_dir: Path,
        image_urls: list[str],
        title: str,
        subtitle: str,
        theme: str = "warm_living",
        count: int = 4,
        allow_network: bool = True,
        clean_ocr: bool = False,
        require_real_images: bool = False,
    ) -> list[Path]:
        """Fetch/normalize source images to clean JPEGs, cycling real photos or synthesizing fallback."""
        prepared: list[Path] = []
        target_count = max(1, count)
        urls = [u.strip() for u in image_urls if u and u.strip()]
        loaded_real: list[Image.Image] = []

        for src in urls:
            loaded_img: Image.Image | None = None
            local_path = Path(src)
            if local_path.exists() and local_path.is_file():
                try:
                    loaded_img = self._to_rgb_clean(Image.open(local_path))
                except OSError:
                    loaded_img = None
            elif src.startswith("data:image/") and "," in src:
                try:
                    raw_bytes = base64.b64decode(src.split(",", 1)[1], validate=False)
                    loaded_img = self._to_rgb_clean(Image.open(BytesIO(raw_bytes)))
                except Exception:
                    loaded_img = None
            elif allow_network and (src.startswith("http://") or src.startswith("https://")):
                if "cbu01.alicdn.com/img/ibank/" not in src:
                    try:
                        resp = httpx.get(
                            src,
                            timeout=8.0,
                            follow_redirects=True,
                            headers={"User-Agent": "Mozilla/5.0"},
                        )
                        if resp.is_success and len(resp.content) > 512:
                            loaded_img = self._to_rgb_clean(Image.open(BytesIO(resp.content)))
                    except Exception:
                        loaded_img = None

            if loaded_img is not None:
                if clean_ocr:
                    loaded_img = self.clean_ocr_watermark(loaded_img)
                w, h = loaded_img.size
                if w > 0 and w != 860:
                    new_h = max(320, int(round(h * (860 / float(w)))))
                    loaded_img = loaded_img.resize((860, new_h), Image.Resampling.LANCZOS)
                loaded_real.append(loaded_img)

        if require_real_images and not loaded_real:
            raise ValueError("입력한 이미지 파일 또는 URL에서 유효한 이미지를 불러오지 못했습니다.")

        for idx in range(target_count):
            out_path = assets_dir / f"studio_visual_{idx + 1}.jpg"
            if loaded_real:
                loaded_real[idx % len(loaded_real)].save(out_path, format="JPEG", quality=92)
            else:
                self._synthesize_studio_photo(
                    out_path=out_path,
                    title=title,
                    subtitle=subtitle,
                    variant_idx=idx,
                    theme=theme,
                )
            prepared.append(out_path)

        return prepared

    @staticmethod
    def convert_video_to_gif(
        video_path_or_url: str,
        output_gif_path: Path,
        max_duration_sec: float = 4.0,
        width: int = 848,
    ) -> Path | None:
        """Convert a supplier demo MP4 into an 848px optimized GIF using ffmpeg when available."""
        if not video_path_or_url:
            return None
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None
        cmd = [
            ffmpeg,
            "-y",
            "-t",
            str(max_duration_sec),
            "-i",
            video_path_or_url,
            "-vf",
            f"fps=10,scale={width}:-1:flags=lanczos",
            str(output_gif_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, check=False, timeout=25)
            if proc.returncode == 0 and output_gif_path.exists() and output_gif_path.stat().st_size > 0:
                return output_gif_path
        except Exception:
            return None
        return None
