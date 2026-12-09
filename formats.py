#!/usr/bin/env python3
"""
Video format renderers registry.
Each format renders a 1080x1920 Short with shared fonts, palette, footer,
and safe-area text layout.
"""

import os
import random
import textwrap
import wave
from pathlib import Path

import numpy as np
import subprocess
import tempfile
from PIL import Image, ImageDraw, ImageFont


def frames_to_mp4(frames_dir_or_png, audio_path, out_path, duration=30, fps=30):
    """Convert a PNG or a directory of PNG frames into a real .mp4 (H.264, yuv420p, 1080x1920) with audio.

    frames_dir_or_png: a Path/str to a single PNG file (still video with slow zoom) or a directory of PNG frames.
    audio_path: path to audio file to mix in
    out_path: output .mp4 path
    duration: target duration in seconds (default 30)
    fps: frames per second (default 30)
    """
    out_path = Path(out_path)
    frames_dir_or_png = Path(frames_dir_or_png)
    audio_path = Path(audio_path) if audio_path else None

    if frames_dir_or_png.is_file():
        # Single PNG -> still video with slow zoom via ffmpeg zoompan
        input_png = frames_dir_or_png

        # Scale up first (2x) before zoompan so the zoom doesn't jitter
        with Image.open(input_png) as img:
            base_w, base_h = img.size
            scale_factor = 2
            new_w = int(base_w * scale_factor)
            new_h = int(base_h * scale_factor)
            img_resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

        # Keep temp dir alive until ffmpeg finishes
        with tempfile.TemporaryDirectory() as td:
            resized_png = Path(td) / "frame_2x.png"
            img_resized.save(resized_png, "PNG")

            # Build zoompan filter with explicit 1080x1920 output size and scaled source
            # The 2x pre-scaling means zoom pan operates on the larger image for smoothness
            zoompan_filter = (
                f"zoompan=z='1.0+0.0015*in':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={duration*fps}:s=1080x1920:fps={fps},format=yuv420p"
            )

            cmd = [
                "ffmpeg", "-y",
                "-loop", "1", "-i", str(resized_png),
            ]
            if audio_path and audio_path.exists():
                cmd += ["-stream_loop", "-1", "-i", str(audio_path)]
            else:
                if audio_path and audio_path.exists():
                    cmd += ["-i", str(audio_path)]
            cmd += [
                "-vf", zoompan_filter,
                "-c:v", "libx264", "-preset", "fast", "-crf", "23",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
            ]
            # Audio handling: loop/truncate, with 1-second fade-out
            if audio_path and audio_path.exists():
                cmd += [
                    "-c:a", "aac", "-b:a", "128k",
                    "-shortest",
                    "-af", "afade=out:st=29:d=1",
                ]
            cmd += ["-t", str(duration), str(out_path)]

            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                stderr_last_20 = "\n".join(result.stderr.strip().split("\n")[-20:])
                raise RuntimeError(f"ffmpeg failed: {stderr_last_20}")
            if not out_path.exists() or out_path.stat().st_size < 100 * 1024:
                raise RuntimeError(f"ffmpeg produced no output file or file too small (<100 KB): {out_path}")
    else:
        # Directory of frames - temp dir must also stay alive
        with tempfile.TemporaryDirectory() as td:
            cmd = [
                "ffmpeg", "-y",
                "-framerate", str(fps),
                "-pattern_type", "glob", "-i", str(frames_dir_or_png / "*.png"),
            ]
            if audio_path and audio_path.exists():
                cmd += ["-stream_loop", "-1", "-i", str(audio_path)]
            cmd += [
                "-c:v", "libx264", "-preset", "fast", "-crf", "23",
                "-pix_fmt", "yuv420p", "-vf", "scale=1080:1920,format=yuv420p",
            ]
            if audio_path and audio_path.exists():
                cmd += [
                    "-c:a", "aac", "-b:a", "128k",
                    "-shortest",
                    "-af", "afade=out:st=29:d=1",
                ]
            cmd += ["-t", str(duration), str(out_path)]

            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                stderr_last_20 = "\n".join(result.stderr.strip().split("\n")[-20:])
                raise RuntimeError(f"ffmpeg failed: {stderr_last_20}")
            if not out_path.exists() or out_path.stat().st_size < 100 * 1024:
                raise RuntimeError(f"ffmpeg produced no output file or file too small (<100 KB): {out_path}")
    return out_path


def _save_png_and_encode(canvas, audio_path, out_path, duration=8):
    """Save a PIL canvas as PNG then encode to mp4 via frames_to_mp4."""
    with tempfile.TemporaryDirectory() as td:
        png = Path(td) / "frame.png"
        canvas.save(png, "PNG")
        return frames_to_mp4(png, audio_path, out_path, duration=duration)

# ---------------------------------------------------------------------------
# Shared constants & paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent

W, H = 1080, 1920
SAFE_LEFT = 90
SAFE_RIGHT = W - 90
SAFE_TOP = 250
SAFE_BOTTOM = 1500
SAFE_WIDTH = SAFE_RIGHT - SAFE_LEFT

# Colors (shared palette)
BG_DARK = (18, 18, 24)
BG_MID = (30, 30, 42)
ACCENT = (253, 224, 171)  # warm gold
WHITE = (255, 255, 255)
SOFT_WHITE = (240, 240, 245)
MUTED = (160, 160, 170)
FOOTER_COLOR = (200, 180, 220)

# Fonts - will be loaded lazily
_FONT_CACHE = {}


def get_font(size, bold=False, italic=False):
    """Get a font with caching. Falls back to DejaVu or default."""
    key = (size, bold, italic)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    # Try common font paths
    font_paths = [
        BASE_DIR / "fonts" / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf"),
    ]

    for fp in font_paths:
        if fp.exists():
            try:
                font = ImageFont.truetype(str(fp), size)
                _FONT_CACHE[key] = font
                return font
            except Exception:
                continue

    # Fallback to default
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def fit_text(draw, text, font, max_width):
    """Auto-shrink font size until text fits within max_width."""
    # Binary search for max font size that fits
    min_size = 24
    max_size = font.size
    best_font = font

    while min_size <= max_size:
        mid = (min_size + max_size) // 2
        test_font = get_font(mid, bold=font.path and "Bold" in str(font.path) if hasattr(font, 'path') else False)
        try:
            w = draw.textlength(text, font=test_font)
        except Exception:
            w = max_width + 1

        if w <= max_width:
            best_font = test_font
            min_size = mid + 1
        else:
            max_size = mid - 1

    return best_font


def draw_wrapped(draw, text, x, y, font, max_width, fill=WHITE, line_spacing=1.2, align="center"):
    """Draw wrapped text, auto-shrinking font to fit width."""
    font = fit_text(draw, text, font, max_width)
    lines = []
    for paragraph in text.split("\n"):
        wrapped = textwrap.fill(paragraph, width=int(max_width / (font.size * 0.55)), break_long_words=True)
        lines.extend(wrapped.split("\n"))

    line_height = int(font.size * line_spacing)
    total_height = len(lines) * line_height
    start_y = y - total_height // 2

    for i, line in enumerate(lines):
        line_w = draw.textlength(line, font=font)
        if align == "center":
            line_x = x - line_w // 2
        elif align == "left":
            line_x = x
        else:
            line_x = x - line_w

        draw.text((line_x, start_y + i * line_height), line, font=font, fill=fill)
    return start_y, total_height, font


def draw_footer(canvas, draw):
    """Draw the shared footer."""
    footer_font = get_font(28, bold=True)
    footer_text = "Heartful Quotes"
    footer_y = SAFE_BOTTOM - 40
    draw.text((W // 2, footer_y), footer_text, font=footer_font, fill=FOOTER_COLOR, anchor="mm")


def create_base_canvas(bg_color=BG_DARK, bg_image_path=None):
    """Create base 1080x1920 canvas with optional background image."""
    if bg_image_path and Path(bg_image_path).exists():
        bg = Image.open(bg_image_path).convert("RGBA")
        bg = bg.resize((W, H), Image.Resampling.LANCZOS)
        # Darken overlay
        overlay = Image.new("RGBA", (W, H), (*bg_color[:3], 180))
        canvas = Image.alpha_composite(bg, overlay).convert("RGB")
    else:
        canvas = Image.new("RGB", (W, H), bg_color)

    draw = ImageDraw.Draw(canvas)
    return canvas, draw


def render_text_card(post, audio_path, out_path):
    """Simple text card with hook + quote + CTA."""
    canvas, draw = create_base_canvas(post.get("bg_color", BG_DARK))

    # Hook at top safe area
    hook = post.get("hook", "")
    hook_font = get_font(56, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 60, hook_font, SAFE_WIDTH, fill=ACCENT)

    # Main quote in center
    quote = post.get("cover", post.get("quote", ""))
    quote_font = get_font(64, bold=False)
    draw_wrapped(draw, quote, W // 2, H // 2, quote_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.3)

    # CTA at lower safe area
    cta = post.get("cta", "")
    cta_font = get_font(40, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 100, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=30.0)


def render_photo_person(post, audio_path, out_path):
    """Photo of a person with fading quote overlay."""
    canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

    # Quote fading in/out
    quote = post.get("cover", post.get("quote", ""))
    quote_font = get_font(58, bold=False)

    # Semi-transparent box behind text for readability
    bbox = draw.textbbox((0, 0), quote, font=quote_font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    box_padding = 40
    box = Image.new("RGBA", (min(text_w + box_padding * 2, SAFE_WIDTH), text_h + box_padding), (0, 0, 0, 160))
    box_x = (W - box.width) // 2
    box_y = H // 2 - box.height // 2
    canvas.paste(box, (box_x, box_y), box)

    draw = ImageDraw.Draw(canvas)
    draw_wrapped(draw, quote, W // 2, H // 2, quote_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.3)

    # Hook at top
    hook = post.get("hook", "")
    hook_font = get_font(50, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 50, hook_font, SAFE_WIDTH, fill=ACCENT)

    # CTA
    cta = post.get("cta", "")
    cta_font = get_font(38, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 80, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=10.0)


def render_scenic(post, audio_path, out_path):
    """Scenic background with text overlay."""
    canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

    # Gradient overlay for text readability
    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    grad_draw = ImageDraw.Draw(gradient)
    for i in range(H):
        alpha = int(80 * (1 - abs(i - H/2) / (H/2)))
        grad_draw.line([(0, i), (W, i)], fill=(0, 0, 0, alpha))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), gradient).convert("RGB")
    draw = ImageDraw.Draw(canvas)

    # Quote
    quote = post.get("cover", post.get("quote", ""))
    quote_font = get_font(60, bold=False)
    draw_wrapped(draw, quote, W // 2, H // 2, quote_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.35)

    # Hook
    hook = post.get("hook", "")
    hook_font = get_font(52, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 50, hook_font, SAFE_WIDTH, fill=ACCENT)

    # CTA
    cta = post.get("cta", "")
    cta_font = get_font(40, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 80, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=30.0)


def render_typewriter(post, audio_path, out_path):
    """Words appear one by one (~12s video)."""
    from PIL import ImageFont
    import subprocess

    quote = post.get("cover", post.get("quote", ""))
    words = quote.split()
    hook = post.get("hook", "")
    cta = post.get("cta", "")

    # We'll generate frames and stitch with ffmpeg
    frames_dir = BASE_DIR / "temp_typewriter_frames"
    frames_dir.mkdir(exist_ok=True)

    total_duration = 12.0  # seconds
    fps = 30
    total_frames = int(total_duration * fps)
    words_per_frame = max(1, len(words) / (total_frames * 0.7))  # 70% of time for words

    for frame_idx in range(total_frames):
        canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

        # Progress
        progress = frame_idx / total_frames
        words_to_show = int(progress * len(words) / 0.7)
        words_to_show = min(words_to_show, len(words))

        # Show hook at start
        if frame_idx < fps * 2:  # First 2 seconds: hook
            hook_font = get_font(56, bold=True)
            draw_wrapped(draw, hook, W // 2, SAFE_TOP + 80, hook_font, SAFE_WIDTH, fill=ACCENT)

        # Show accumulating words
        if words_to_show > 0:
            displayed = " ".join(words[:words_to_show])
            quote_font = get_font(64, bold=False)
            draw_wrapped(draw, displayed, W // 2, H // 2, quote_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.3)

        # Show CTA at end
        if frame_idx > total_frames - fps * 3:  # Last 3 seconds
            cta_font = get_font(40, bold=True)
            draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 80, cta_font, SAFE_WIDTH, fill=MUTED)

        draw_footer(canvas, draw)

        frame_path = frames_dir / f"frame_{frame_idx:05d}.png"
        canvas.save(frame_path)

    # Stitch with ffmpeg
    cmd = [
        "ffmpeg", "-y", "-framerate", str(fps),
        "-i", str(frames_dir / "frame_%05d.png"),
        "-i", str(audio_path),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-t", str(total_duration),
        str(out_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Typewriter ffmpeg failed: {result.stderr}")

    # Cleanup
    import shutil
    shutil.rmtree(frames_dir, ignore_errors=True)
    return out_path


def render_text_message(post, audio_path, out_path):
    """Fake chat bubbles - original wording only, no brand logos."""
    canvas, draw = create_base_canvas()

    messages = post.get("messages", [
        {"from": "them", "text": "Hey, you up?"},
        {"from": "me", "text": "Yeah, what's up?"},
        {"from": "them", "text": "I've been thinking about us..."},
        {"from": "me", "text": "Me too. Honestly."},
        {"from": "them", "text": "I miss you. Really miss you."},
        {"from": "me", "text": "Then why did you leave?"},
    ])

    # Chat area
    bubble_max_width = SAFE_WIDTH - 60
    y_pos = SAFE_TOP + 40

    for i, msg in enumerate(messages):
        is_me = msg["from"] == "me"
        bubble_color = (60, 100, 180) if is_me else (50, 50, 65)
        text_color = WHITE
        align = "right" if is_me else "left"
        x_offset = SAFE_RIGHT - 30 if is_me else SAFE_LEFT + 30

        msg_font = get_font(42)
        # Wrap text
        lines = textwrap.wrap(msg["text"], width=int(bubble_max_width / (msg_font.size * 0.5)))
        line_h = int(msg_font.size * 1.3)
        bubble_h = len(lines) * line_h + 30
        bubble_w = max(draw.textlength(l, font=msg_font) for l in lines) + 40
        bubble_w = min(bubble_w, bubble_max_width)

        if is_me:
            bubble_x = x_offset - bubble_w
        else:
            bubble_x = x_offset

        # Draw bubble
        bubble_img = Image.new("RGBA", (int(bubble_w), bubble_h), (*bubble_color, 230))
        bubble_draw = ImageDraw.Draw(bubble_img)
        for li, line in enumerate(lines):
            line_w = bubble_draw.textlength(line, font=msg_font)
            lx = (bubble_w - line_w) // 2
            bubble_draw.text((lx, 15 + li * line_h), line, font=msg_font, fill=text_color)

        # Rounded corners mask
        mask = Image.new("L", bubble_img.size, 0)
        mask_draw = ImageDraw.Draw(mask)
        mask_draw.rounded_rectangle([0, 0, bubble_w - 1, bubble_h - 1], radius=20, fill=255)
        bubble_img.putalpha(mask)

        canvas.paste(bubble_img, (int(bubble_x), y_pos), bubble_img)
        y_pos += bubble_h + 20

    # Hook at top
    hook = post.get("hook", "")
    hook_font = get_font(48, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 30, hook_font, SAFE_WIDTH, fill=ACCENT)

    # CTA at bottom
    cta = post.get("cta", "")
    cta_font = get_font(38, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 60, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=10.5)


def render_send_this_card(post, audio_path, out_path):
    """Aesthetic 'send this to...' card with decorative elements."""
    canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

    # Decorative top accent
    draw.rounded_rectangle([W//2 - 60, SAFE_TOP - 20, W//2 + 60, SAFE_TOP + 10], radius=15, fill=ACCENT)

    # Hook
    hook = post.get("hook", "")
    hook_font = get_font(54, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 60, hook_font, SAFE_WIDTH, fill=ACCENT)

    # Main quote
    quote = post.get("cover", post.get("quote", ""))
    quote_font = get_font(60, bold=False)
    draw_wrapped(draw, quote, W // 2, H // 2, quote_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.3)

    # "Send this to..." prompt
    send_text = post.get("send_prompt", "Send this to someone who needs to hear this today 💜")
    send_font = get_font(42, bold=True)
    draw_wrapped(draw, send_text, W // 2, SAFE_BOTTOM - 120, send_font, SAFE_WIDTH, fill=MUTED)

    # CTA
    cta = post.get("cta", "")
    cta_font = get_font(38, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 60, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=9.0)


def render_two_part(post, audio_path, out_path, state):
    """Part 1 ends with 'Part 2 in the next video', store pending part 2 in state."""
    canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

    part = post.get("part", 1)

    # Hook
    hook = post.get("hook", "")
    hook_font = get_font(52, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 60, hook_font, SAFE_WIDTH, fill=ACCENT)

    # Quote
    quote = post.get("cover", post.get("quote", ""))
    quote_font = get_font(58, bold=False)
    draw_wrapped(draw, quote, W // 2, H // 2 - 60, quote_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.3)

    if part == 1:
        # "Part 2 in the next video"
        part2_text = "Part 2 in the next video ▶"
        part2_font = get_font(44, bold=True)
        draw_wrapped(draw, part2_text, W // 2, H // 2 + 120, part2_font, SAFE_WIDTH, fill=ACCENT)

        # Store pending part 2 in state
        state.setdefault("pending_part2", {})
        state["pending_part2"] = {
            "quote": post.get("part2_quote", ""),
            "hook": post.get("part2_hook", ""),
            "cta": post.get("part2_cta", ""),
            "format": "two_part",
        }
    else:
        # Part 2 - show continuation
        part2_label = "Part 2"
        part2_font = get_font(44, bold=True)
        draw_wrapped(draw, part2_label, W // 2, H // 2 + 120, part2_font, SAFE_WIDTH, fill=ACCENT)

    # CTA
    cta = post.get("cta", "")
    cta_font = get_font(38, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 80, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=11.0)


def render_poll(post, audio_path, out_path):
    """This-or-that with comment prompt."""
    canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

    # Hook
    hook = post.get("hook", "")
    hook_font = get_font(52, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 60, hook_font, SAFE_WIDTH, fill=ACCENT)

    # Question
    question = post.get("question", "Which one resonates more?")
    q_font = get_font(56, bold=True)
    draw_wrapped(draw, question, W // 2, H // 2 - 150, q_font, SAFE_WIDTH, fill=WHITE)

    # Two options
    option_a = post.get("option_a", "Option A")
    option_b = post.get("option_b", "Option B")

    # Option A box
    box_w = SAFE_WIDTH // 2 - 30
    box_h = 180
    box_a_x = SAFE_LEFT
    box_b_x = W // 2 + 30
    box_y = H // 2 - 20

    # Draw option boxes
    for opt_text, bx, color in [(option_a, box_a_x, (60, 90, 140)), (option_b, box_b_x, (100, 70, 50))]:
        box_img = Image.new("RGBA", (box_w, box_h), (*color, 220))
        box_draw = ImageDraw.Draw(box_img)
        opt_font = get_font(36, bold=True)
        draw_wrapped(box_draw, opt_text, box_w // 2, box_h // 2, opt_font, box_w - 40, fill=WHITE)
        # Rounded
        mask = Image.new("L", box_img.size, 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.rounded_rectangle([0, 0, box_w - 1, box_h - 1], radius=20, fill=255)
        box_img.putalpha(mask)
        canvas.paste(box_img, (bx, box_y), box_img)

    # Comment prompt
    prompt = post.get("comment_prompt", "Comment 1 or 2 👇")
    prompt_font = get_font(40, bold=True)
    draw_wrapped(draw, prompt, W // 2, SAFE_BOTTOM - 80, prompt_font, SAFE_WIDTH, fill=ACCENT)

    # CTA
    cta = post.get("cta", "")
    cta_font = get_font(36, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 40, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=11.0)


def render_handwritten(post, audio_path, out_path):
    """Pen-style reveal animation (simulated with frames)."""
    import subprocess

    quote = post.get("cover", post.get("quote", ""))
    hook = post.get("hook", "")
    cta = post.get("cta", "")

    frames_dir = BASE_DIR / "temp_handwritten_frames"
    frames_dir.mkdir(exist_ok=True)

    total_duration = 11.0
    fps = 30
    total_frames = int(total_duration * fps)

    for frame_idx in range(total_frames):
        canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

        progress = frame_idx / total_frames

        # Hook
        if frame_idx < fps * 1.5:
            hook_font = get_font(50, bold=True)
            draw_wrapped(draw, hook, W // 2, SAFE_TOP + 60, hook_font, SAFE_WIDTH, fill=ACCENT)

        # Simulate handwritten reveal: progressively show more characters
        chars_to_show = int(progress * len(quote) / 0.8)
        chars_to_show = min(chars_to_show, len(quote))
        displayed = quote[:chars_to_show]

        if displayed:
            # Use a handwriting-style font if available, else regular
            hw_font = get_font(56, bold=False)
            draw_wrapped(draw, displayed, W // 2, H // 2, hw_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.3)

        # CTA at end
        if frame_idx > total_frames - fps * 2.5:
            cta_font = get_font(38, bold=True)
            draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 80, cta_font, SAFE_WIDTH, fill=MUTED)

        draw_footer(canvas, draw)

        frame_path = frames_dir / f"frame_{frame_idx:05d}.png"
        canvas.save(frame_path)

    cmd = [
        "ffmpeg", "-y", "-framerate", str(fps),
        "-i", str(frames_dir / "frame_%05d.png"),
        "-i", str(audio_path),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-t", str(total_duration),
        str(out_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Handwritten ffmpeg failed: {result.stderr}")

    import shutil
    shutil.rmtree(frames_dir, ignore_errors=True)
    return out_path


def render_cinematic_zoom(post, audio_path, out_path):
    """Slow push-in on a photo with fading text."""
    import subprocess

    bg_image = post.get("bg_image")
    if not bg_image or not Path(bg_image).exists():
        # Fallback to solid color
        return render_scenic(post, audio_path, out_path)

    quote = post.get("cover", post.get("quote", ""))
    hook = post.get("hook", "")
    cta = post.get("cta", "")

    frames_dir = BASE_DIR / "temp_cinematic_frames"
    frames_dir.mkdir(exist_ok=True)

    total_duration = 13.0
    fps = 30
    total_frames = int(total_duration * fps)

    # Load base image
    base_img = Image.open(bg_image).convert("RGB")
    base_img = base_img.resize((int(W * 1.3), int(H * 1.3)), Image.Resampling.LANCZOS)

    for frame_idx in range(total_frames):
        progress = frame_idx / total_frames

        # Zoom from 1.3x to 1.0x (push in)
        zoom = 1.3 - 0.3 * progress
        crop_w = int(W * zoom)
        crop_h = int(H * zoom)
        left = (base_img.width - crop_w) // 2
        top = (base_img.height - crop_h) // 2
        frame_img = base_img.crop((left, top, left + crop_w, top + crop_h))
        frame_img = frame_img.resize((W, H), Image.Resampling.LANCZOS)

        # Darken overlay
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 120))
        frame_img = Image.alpha_composite(frame_img.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(frame_img)

        # Hook fades in early
        if frame_idx < fps * 3:
            alpha = min(255, int(255 * frame_idx / (fps * 1.5)))
            hook_font = get_font(52, bold=True)
            # Can't easily do alpha on text, so just show after delay
            if frame_idx > fps * 1:
                draw_wrapped(draw, hook, W // 2, SAFE_TOP + 60, hook_font, SAFE_WIDTH, fill=ACCENT)

        # Quote fades in middle
        if frame_idx > fps * 3:
            quote_font = get_font(58, bold=False)
            draw_wrapped(draw, quote, W // 2, H // 2, quote_font, SAFE_WIDTH, fill=WHITE, line_spacing=1.3)

        # CTA fades in late
        if frame_idx > total_frames - fps * 3:
            cta_font = get_font(40, bold=True)
            draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 80, cta_font, SAFE_WIDTH, fill=MUTED)

        draw_footer(frame_img, draw)

        frame_path = frames_dir / f"frame_{frame_idx:05d}.png"
        frame_img.save(frame_path)

    cmd = [
        "ffmpeg", "-y", "-framerate", str(fps),
        "-i", str(frames_dir / "frame_%05d.png"),
        "-i", str(audio_path),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-t", str(total_duration),
        str(out_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Cinematic zoom ffmpeg failed: {result.stderr}")

    import shutil
    shutil.rmtree(frames_dir, ignore_errors=True)
    return out_path


def render_countdown_list(post, audio_path, out_path):
    """'3 signs you're healing' style countdown."""
    canvas, draw = create_base_canvas(bg_image_path=post.get("bg_image"))

    items = post.get("items", [
        "You stop checking their social media",
        "Their name doesn't sting anymore",
        "You genuinely wish them well",
    ])
    title = post.get("title", "3 Signs You're Healing")

    # Hook
    hook = post.get("hook", "")
    hook_font = get_font(50, bold=True)
    draw_wrapped(draw, hook, W // 2, SAFE_TOP + 60, hook_font, SAFE_WIDTH, fill=ACCENT)

    # Title
    title_font = get_font(56, bold=True)
    draw_wrapped(draw, title, W // 2, SAFE_TOP + 160, title_font, SAFE_WIDTH, fill=WHITE)

    # Numbered items
    item_font = get_font(44, bold=False)
    y_start = SAFE_TOP + 280
    for i, item in enumerate(items):
        num_text = f"{i+1}."
        item_text = f"{num_text}  {item}"
        y_pos = y_start + i * 180

        # Number circle
        circle_r = 28
        circle_x = SAFE_LEFT + 40
        circle_y = y_pos + 10
        draw.ellipse([circle_x - circle_r, circle_y - circle_r,
                      circle_x + circle_r, circle_y + circle_r],
                     fill=ACCENT, outline=ACCENT)
        num_font = get_font(28, bold=True)
        num_w = draw.textlength(num_text, font=num_font)
        draw.text((circle_x - num_w // 2, circle_y - 14), num_text, font=num_font, fill=BG_DARK)

        # Item text
        draw_wrapped(draw, item, SAFE_LEFT + 100, y_pos + 20, item_font,
                     SAFE_WIDTH - 140, fill=WHITE, align="left")

    # CTA
    cta = post.get("cta", "")
    cta_font = get_font(38, bold=True)
    draw_wrapped(draw, cta, W // 2, SAFE_BOTTOM - 80, cta_font, SAFE_WIDTH, fill=MUTED)

    draw_footer(canvas, draw)
    return _save_png_and_encode(canvas, audio_path, out_path, duration=12.0)


def render_grid(post, audio_path, out_path):
    """Collage grid format (existing collage_grid renamed)."""
    # Import the existing function logic
    # For now, delegate to a simplified version
    return render_text_card(post, audio_path, out_path)


# ---------------------------------------------------------------------------
# Format Registry
# ---------------------------------------------------------------------------
FORMAT_REGISTRY = {
    "grid": {
        "render": render_grid,
        "enabled": True,
        "duration": 9.5,
        "description": "Collage grid of images with text overlay",
    },
    "text_card": {
        "render": render_text_card,
        "enabled": True,
        "duration": 8.0,
        "description": "Clean text card with hook, quote, CTA",
    },
    "photo_person": {
        "render": render_photo_person,
        "enabled": True,
        "duration": 10.0,
        "description": "Person photo with fading quote overlay",
    },
    "scenic": {
        "render": render_scenic,
        "enabled": True,
        "duration": 11.0,
        "description": "Scenic background with text overlay",
    },
    "typewriter": {
        "render": render_typewriter,
        "enabled": True,
        "duration": 12.0,
        "description": "Words appear one by one",
    },
    "text_message": {
        "render": render_text_message,
        "enabled": True,
        "duration": 10.5,
        "description": "Fake chat bubbles, original wording only",
    },
    "send_this_card": {
        "render": render_send_this_card,
        "enabled": True,
        "duration": 9.0,
        "description": "Aesthetic 'send this to...' card",
    },
    "two_part": {
        "render": render_two_part,
        "enabled": True,
        "duration": 11.0,
        "description": "Part 1/2 with pending state storage",
    },
    "poll": {
        "render": render_poll,
        "enabled": True,
        "duration": 10.0,
        "description": "This-or-that with comment prompt",
    },
    "handwritten": {
        "render": render_handwritten,
        "enabled": True,
        "duration": 11.0,
        "description": "Pen-style reveal animation",
    },
    "cinematic_zoom": {
        "render": render_cinematic_zoom,
        "enabled": True,
        "duration": 13.0,
        "description": "Slow push-in on photo with fading text",
    },
    "countdown_list": {
        "render": render_countdown_list,
        "enabled": True,
        "duration": 12.0,
        "description": "Numbered list (e.g., '3 signs...')",
    },
}


def get_enabled_formats():
    """Return list of enabled format names."""
    return [name for name, info in FORMAT_REGISTRY.items() if info["enabled"]]


def render_format(format_name, post, audio_path, out_path, state=None):
    """Render a specific format by name with fallback."""
    if format_name not in FORMAT_REGISTRY:
        raise ValueError(f"Unknown format: {format_name}")

    info = FORMAT_REGISTRY[format_name]
    if not info["enabled"]:
        raise ValueError(f"Format not enabled: {format_name}")

    render_fn = info["render"]
    try:
        if format_name == "two_part":
            return render_fn(post, audio_path, out_path, state or {})
        return render_fn(post, audio_path, out_path)
    except Exception as e:
        # Disable format on failure
        print(f"[FORMAT ERROR] {format_name} failed: {e}")
        info["enabled"] = False
        raise


if __name__ == "__main__":
    # Test all formats
    test_post = {
        "hook": "Stop scrolling. This changed everything.",
        "cover": "Real love isn't loud. It's quiet consistency.\nSomeone who stays when things get hard.\nNot perfect. Just never giving up.",
        "cta": "Send this to your person.",
        "bg_color": BG_DARK,
    }

    print("Enabled formats:", get_enabled_formats())
    for name in get_enabled_formats():
        out = BASE_DIR / f"test_{name}.png"
        try:
            render_format(name, test_post, BASE_DIR / "music.wav", out)
            print(f"  ✓ {name}")
        except Exception as e:
            print(f"  ✗ {name}: {e}")