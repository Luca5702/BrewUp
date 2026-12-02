#!/usr/bin/env python3
"""BrewUp 2D Image Asset Pipeline (`tools/img_pipe.py`).

Features:
  1. `cutout`: AI background removal (MIT-licensed `isnet-general-use` or `birefnet-general`,
     plus fast `chroma` solid-bg mode) + Edge Color Decontamination (removes white/grey
     alpha halos in Godot) + Auto-Trim + Aspect-Preserving Center Pad + Smooth Distance Outline.
  2. `card`: Standardizes Fate Card illustrations (aspect crop, resize, optional rounded mask).
  3. `sheet`: Extracts frames from a folder or video (.mp4/.gif/.webm), optionally removes
     backgrounds, stabilizes bounding boxes across frames, and packs a Godot-ready SpriteSheet
     PNG + `.sheet.json` metadata.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from manifest import check_commercial_safe, record_asset


def parse_hex_color(hex_str: str) -> tuple[int, int, int, int]:
    s = hex_str.strip().lstrip("#")
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
    if len(s) == 8:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    raise ValueError(f"Invalid hex color: {hex_str}")


def parse_size(size_str: str) -> tuple[int, int]:
    parts = size_str.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Size must be WxH (e.g. 256x256), got: {size_str}")
    return int(parts[0]), int(parts[1])


def estimate_corner_bg_color(rgb: np.ndarray) -> np.ndarray:
    """Samples the 4 image corners to estimate studio background color."""
    h, w, _ = rgb.shape
    patch = max(4, min(12, h // 20, w // 20))
    corners = np.concatenate(
        [
            rgb[:patch, :patch].reshape(-1, 3),
            rgb[:patch, w - patch :].reshape(-1, 3),
            rgb[h - patch :, :patch].reshape(-1, 3),
            rgb[h - patch :, w - patch :].reshape(-1, 3),
        ],
        axis=0,
    )
    return np.median(corners, axis=0).astype(np.float32)


def chroma_cutout(img: Image.Image, tolerance: float = 38.0) -> Image.Image:
    """Fast solid-background flood-fill cutout from image borders (zero ML weights)."""
    rgba = np.array(img.convert("RGBA"), dtype=np.float32)
    rgb = rgba[:, :, :3]
    bg = estimate_corner_bg_color(rgb)
    dist = np.linalg.norm(rgb - bg[None, None, :], axis=2)

    # Flood-fill background mask connected to image borders
    bg_candidates = dist < tolerance
    border_seed = np.zeros_like(bg_candidates, dtype=bool)
    border_seed[0, :] = bg_candidates[0, :]
    border_seed[-1, :] = bg_candidates[-1, :]
    border_seed[:, 0] = bg_candidates[:, 0]
    border_seed[:, -1] = bg_candidates[:, -1]

    labeled, _ = ndimage.label(bg_candidates)
    border_labels = np.unique(labeled[border_seed])
    border_labels = border_labels[border_labels != 0]
    exterior_bg = np.isin(labeled, border_labels)

    # Soft feather ramp near boundary
    ramp = np.clip((dist - tolerance * 0.65) / max(1.0, tolerance * 0.65), 0.0, 1.0)
    alpha = np.where(exterior_bg, 0.0, np.where(dist < tolerance * 1.3, ramp, 1.0))
    rgba[:, :, 3] = alpha * 255.0
    return Image.fromarray(rgba.astype(np.uint8), mode="RGBA")


def remove_background(
    img: Image.Image,
    model_name: str = "isnet-general-use",
    allow_noncommercial: bool = False,
) -> Image.Image:
    if model_name == "chroma":
        return chroma_cutout(img)

    check_commercial_safe(model_name, allow_noncommercial=allow_noncommercial)
    from rembg import new_session, remove

    session = new_session(model_name)
    out = remove(img.convert("RGBA"), session=session, post_process_mask=True)
    return out.convert("RGBA")


def decontaminate_edges(
    img_rgba: Image.Image,
    orig_rgb_img: Image.Image,
    alpha_erode_px: int = 1,
) -> Image.Image:
    """Removes white/colored background halo bleed from semi-transparent edge pixels."""
    rgba = np.array(img_rgba, dtype=np.float32)
    orig_rgb = np.array(orig_rgb_img.convert("RGB"), dtype=np.float32)
    bg = estimate_corner_bg_color(orig_rgb)

    alpha = rgba[:, :, 3] / 255.0
    if alpha_erode_px > 0:
        # Gently tighten soft low-alpha fringe while keeping anti-aliased silhouette
        eroded = ndimage.grey_erosion(alpha, size=(alpha_erode_px * 2 + 1, alpha_erode_px * 2 + 1))
        alpha = np.where(alpha < 0.85, 0.65 * eroded + 0.35 * alpha, alpha)
        alpha = np.where(alpha < 0.04, 0.0, alpha)

    edge_mask = (alpha > 0.02) & (alpha < 0.98)
    safe_a = np.maximum(alpha[:, :, None], 0.15)
    unmixed = (rgba[:, :, :3] - (1.0 - alpha[:, :, None]) * bg[None, None, :]) / safe_a
    rgba[:, :, :3] = np.where(edge_mask[:, :, None], np.clip(unmixed, 0.0, 255.0), rgba[:, :, :3])
    rgba[:, :, 3] = np.clip(alpha * 255.0, 0.0, 255.0)
    return Image.fromarray(rgba.astype(np.uint8), mode="RGBA")


def add_smooth_outline(
    img_rgba: Image.Image,
    outline_px: int,
    outline_color: tuple[int, int, int, int],
) -> Image.Image:
    """Adds a smooth Euclidean-distance stroke around the alpha silhouette."""
    if outline_px <= 0:
        return img_rgba

    arr = np.array(img_rgba, dtype=np.float32)
    fg_alpha = arr[:, :, 3] / 255.0
    inside = fg_alpha >= 0.35
    dist = ndimage.distance_transform_edt(~inside)

    # 1px anti-aliased outer ramp
    stroke_alpha = np.clip((outline_px + 0.5) - dist, 0.0, 1.0) * (outline_color[3] / 255.0)
    out = np.zeros_like(arr)
    stroke_rgb = np.array(outline_color[:3], dtype=np.float32)

    # Composite foreground over stroke
    out_a = fg_alpha + stroke_alpha * (1.0 - fg_alpha)
    safe_out_a = np.maximum(out_a[:, :, None], 1e-5)
    out[:, :, :3] = (
        arr[:, :, :3] * fg_alpha[:, :, None]
        + stroke_rgb[None, None, :] * stroke_alpha[:, :, None] * (1.0 - fg_alpha[:, :, None])
    ) / safe_out_a
    out[:, :, 3] = np.clip(out_a * 255.0, 0.0, 255.0)
    return Image.fromarray(out.astype(np.uint8), mode="RGBA")


def trim_and_pad(
    img_rgba: Image.Image,
    target_size: tuple[int, int],
    padding: int,
    bbox_override: tuple[int, int, int, int] | None = None,
) -> Image.Image:
    alpha = np.array(img_rgba)[:, :, 3]
    if bbox_override is not None:
        x0, y0, x1, y1 = bbox_override
    else:
        ys, xs = np.where(alpha > 8)
        if len(xs) == 0:
            return Image.new("RGBA", target_size, (0, 0, 0, 0))
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        y0, y1 = int(ys.min()), int(ys.max()) + 1

    cropped = img_rgba.crop((x0, y0, x1, y1))
    tw, th = target_size
    avail_w = max(1, tw - 2 * padding)
    avail_h = max(1, th - 2 * padding)
    scale = min(avail_w / cropped.width, avail_h / cropped.height)
    new_w = max(1, int(round(cropped.width * scale)))
    new_h = max(1, int(round(cropped.height * scale)))
    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", target_size, (0, 0, 0, 0))
    ox = (tw - new_w) // 2
    oy = (th - new_h) // 2
    canvas.paste(resized, (ox, oy), resized)
    return canvas


def process_single_cutout(
    in_path: Path,
    out_path: Path,
    *,
    model: str,
    size: tuple[int, int],
    padding: int,
    outline_px: int,
    outline_color: tuple[int, int, int, int],
    alpha_erode: int,
    skip_bg_removal: bool,
    allow_noncommercial: bool,
    ai_generated: bool,
    license_id: str,
) -> None:
    orig = Image.open(in_path)
    if skip_bg_removal:
        rgba = orig.convert("RGBA")
    else:
        cut = remove_background(orig, model_name=model, allow_noncommercial=allow_noncommercial)
        rgba = decontaminate_edges(cut, orig, alpha_erode_px=alpha_erode)

    # Trim & fit first (leaving space for outline), then apply crisp pixel-accurate outline
    effective_pad = padding + outline_px
    fitted = trim_and_pad(rgba, target_size=size, padding=effective_pad)
    final_img = add_smooth_outline(fitted, outline_px=outline_px, outline_color=outline_color)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(out_path, format="PNG", optimize=True)

    record_asset(
        out_path,
        category="2d_icon_or_decal",
        tool=f"tools/img_pipe.py:cutout({model if not skip_bg_removal else 'passthrough'})",
        source=in_path.name,
        license_id=license_id,
        ai_generated=ai_generated,
        params={
            "size": f"{size[0]}x{size[1]}",
            "padding": padding,
            "outline_px": outline_px,
            "alpha_erode": alpha_erode,
        },
    )
    print(f"[img_pipe] Saved cutout -> {out_path} ({size[0]}x{size[1]})")


def cmd_cutout(args: argparse.Namespace) -> None:
    in_path = Path(args.input)
    out_path = Path(args.output)
    size = parse_size(args.size)
    outline_color = parse_hex_color(args.outline_color)

    if in_path.is_dir():
        exts = {".png", ".jpg", ".jpeg", ".webp"}
        files = sorted(p for p in in_path.iterdir() if p.suffix.lower() in exts)
        if not files:
            raise SystemExit(f"No images found in {in_path}")
        out_path.mkdir(parents=True, exist_ok=True)
        for f in files:
            process_single_cutout(
                f,
                out_path / f"{f.stem}.png",
                model=args.model,
                size=size,
                padding=args.padding,
                outline_px=args.outline,
                outline_color=outline_color,
                alpha_erode=args.alpha_erode,
                skip_bg_removal=args.skip_rembg,
                allow_noncommercial=args.allow_noncommercial,
                ai_generated=not args.not_ai,
                license_id=args.license,
            )
    else:
        process_single_cutout(
            in_path,
            out_path,
            model=args.model,
            size=size,
            padding=args.padding,
            outline_px=args.outline,
            outline_color=outline_color,
            alpha_erode=args.alpha_erode,
            skip_bg_removal=args.skip_rembg,
            allow_noncommercial=args.allow_noncommercial,
            ai_generated=not args.not_ai,
            license_id=args.license,
        )


def cmd_card(args: argparse.Namespace) -> None:
    in_path = Path(args.input)
    out_path = Path(args.output)
    tw, th = parse_size(args.size)

    img = Image.open(in_path).convert("RGBA")
    target_ratio = tw / th
    src_ratio = img.width / img.height
    if src_ratio > target_ratio:
        new_w = int(round(img.height * target_ratio))
        x0 = (img.width - new_w) // 2
        img = img.crop((x0, 0, x0 + new_w, img.height))
    else:
        new_h = int(round(img.width / target_ratio))
        y0 = (img.height - new_h) // 2
        img = img.crop((0, y0, img.width, y0 + new_h))

    img = img.resize((tw, th), Image.Resampling.LANCZOS)

    if args.radius > 0:
        mask = Image.new("L", (tw, th), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle((0, 0, tw - 1, th - 1), radius=args.radius, fill=255)
        img.putalpha(mask)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)
    record_asset(
        out_path,
        category="fate_card_art",
        tool="tools/img_pipe.py:card",
        source=in_path.name,
        license_id=args.license,
        ai_generated=not args.not_ai,
        params={"size": f"{tw}x{th}", "radius": args.radius},
    )
    print(f"[img_pipe] Saved card art -> {out_path} ({tw}x{th})")


def cmd_sheet(args: argparse.Namespace) -> None:
    src = Path(args.input)
    out_png = Path(args.output)
    frame_w, frame_h = parse_size(args.frame_size)

    with tempfile.TemporaryDirectory() as tmpdir:
        if src.is_file():
            # Video / GIF extraction via ffmpeg
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(src),
                    "-vf",
                    f"fps={args.fps}",
                    str(Path(tmpdir) / "frame_%04d.png"),
                ],
                check=True,
            )
            frame_paths = sorted(Path(tmpdir).glob("frame_*.png"))
        else:
            exts = {".png", ".jpg", ".jpeg", ".webp"}
            frame_paths = sorted(p for p in src.iterdir() if p.suffix.lower() in exts)

        if not frame_paths:
            raise SystemExit(f"No frames found from {src}")

        processed_frames: list[Image.Image] = []
        bboxes: list[tuple[int, int, int, int]] = []
        for fp in frame_paths:
            orig = Image.open(fp)
            if args.cutout_model != "none":
                cut = remove_background(
                    orig,
                    model_name=args.cutout_model,
                    allow_noncommercial=args.allow_noncommercial,
                )
                rgba = decontaminate_edges(cut, orig, alpha_erode_px=1)
            else:
                rgba = orig.convert("RGBA")
            processed_frames.append(rgba)
            alpha = np.array(rgba)[:, :, 3]
            ys, xs = np.where(alpha > 8)
            if len(xs) > 0:
                bboxes.append((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))

        union_bbox = None
        if bboxes:
            union_bbox = (
                min(b[0] for b in bboxes),
                min(b[1] for b in bboxes),
                max(b[2] for b in bboxes),
                max(b[3] for b in bboxes),
            )

        n = len(processed_frames)
        cols = args.cols if args.cols > 0 else int(np.ceil(np.sqrt(n)))
        rows = int(np.ceil(n / cols))
        sheet = Image.new("RGBA", (cols * frame_w, rows * frame_h), (0, 0, 0, 0))

        for idx, fr in enumerate(processed_frames):
            cell = trim_and_pad(
                fr,
                target_size=(frame_w, frame_h),
                padding=args.padding,
                bbox_override=union_bbox,
            )
            c = idx % cols
            r = idx // cols
            sheet.paste(cell, (c * frame_w, r * frame_h), cell)

        out_png.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_png, format="PNG", optimize=True)
        meta = {
            "hframes": cols,
            "vframes": rows,
            "frame_count": n,
            "frame_width": frame_w,
            "frame_height": frame_h,
            "fps": args.fps,
        }
        meta_path = out_png.with_suffix(".sheet.json")
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

        record_asset(
            out_png,
            category="2d_spritesheet",
            tool=f"tools/img_pipe.py:sheet({args.cutout_model})",
            source=src.name,
            license_id=args.license,
            ai_generated=not args.not_ai,
            params=meta,
        )
        print(f"[img_pipe] Saved spritesheet -> {out_png} ({cols}x{rows}, {n} frames)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="BrewUp 2D image & spritesheet pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_cut = sub.add_parser("cutout", help="Remove background, strip white halo, trim & pad")
    p_cut.add_argument("input", help="Input image file or directory")
    p_cut.add_argument("output", help="Output PNG file or directory")
    p_cut.add_argument(
        "--model",
        default="isnet-general-use",
        help="Model: isnet-general-use (MIT), birefnet-general (MIT), or chroma",
    )
    p_cut.add_argument("--size", default="256x256", help="Target WxH (default: 256x256)")
    p_cut.add_argument("--padding", type=int, default=16, help="Transparent margin in px")
    p_cut.add_argument("--outline", type=int, default=4, help="Smooth outline thickness in px")
    p_cut.add_argument("--outline-color", default="#241812", help="Hex outline color")
    p_cut.add_argument("--alpha-erode", type=int, default=1, help="Fringe tightening px")
    p_cut.add_argument("--skip-rembg", action="store_true", help="Input already has alpha")
    p_cut.add_argument("--allow-noncommercial", action="store_true")
    p_cut.add_argument("--not-ai", action="store_true", help="Mark asset as non-AI in manifest")
    p_cut.add_argument("--license", default="Proprietary-AI-PreGenerated")
    p_cut.set_defaults(func=cmd_cutout)

    p_card = sub.add_parser("card", help="Crop and format Fate Card artwork")
    p_card.add_argument("input")
    p_card.add_argument("output")
    p_card.add_argument("--size", default="512x768")
    p_card.add_argument("--radius", type=int, default=28)
    p_card.add_argument("--not-ai", action="store_true")
    p_card.add_argument("--license", default="Proprietary-AI-PreGenerated")
    p_card.set_defaults(func=cmd_card)

    p_sheet = sub.add_parser("sheet", help="Build stabilized Godot SpriteSheet from frames/video")
    p_sheet.add_argument("input", help="Directory of frames or video/gif file")
    p_sheet.add_argument("output", help="Output PNG sprite sheet")
    p_sheet.add_argument("--frame-size", default="128x128")
    p_sheet.add_argument("--cols", type=int, default=0, help="Columns (0 = auto square)")
    p_sheet.add_argument("--fps", type=int, default=12)
    p_sheet.add_argument("--padding", type=int, default=8)
    p_sheet.add_argument("--cutout-model", default="chroma", help="none, chroma, isnet-general-use")
    p_sheet.add_argument("--allow-noncommercial", action="store_true")
    p_sheet.add_argument("--not-ai", action="store_true")
    p_sheet.add_argument("--license", default="Proprietary-AI-PreGenerated")
    p_sheet.set_defaults(func=cmd_sheet)

    return p


if __name__ == "__main__":
    parser = build_parser()
    ns = parser.parse_args()
    ns.func(ns)
