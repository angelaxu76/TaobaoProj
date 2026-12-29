# -*- coding: utf-8 -*-
"""
图片 → 主图视频（画幅 16:9 / 1:1 / 3:4，见 VideoStyle.aspect）。

每张图停留同样时长并缓慢推近/拉远，图与图之间交叉淡化；
字幕按顺序分配到各段图片：短标题 → 卖点1 → 卖点2 → 推荐理由（图片少时从后往前省略）。
编码：H.264 / yuv420p / AAC（静音或背景音乐），+faststart，淘宝可直接上传。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont


# 单个 ffmpeg 的编码线程数。不限制时 x264 按 CPU 核数开线程，16 核下一个进程就占 800MB 以上内存
FFMPEG_THREADS = 4

# 淘宝主图视频投稿要求：画幅 16:9 / 1:1 / 3:4，时长 5 秒 ~ 1 分钟，大小 ≤ 1.5G（15 秒 1080p 约 10MB，不会超）
ASPECTS = {"16:9": (16, 9), "1:1": (1, 1), "3:4": (3, 4)}
MIN_DURATION, MAX_DURATION = 5.0, 60.0


@dataclass
class VideoStyle:
    aspect: str | None = None        # "16:9" / "1:1" / "3:4"；None = 用品牌配置 VIDEO_ASPECT（没配则 1:1）
    base: int = 1080                 # 短边像素：1:1 → 1080x1080，16:9 → 1920x1080，3:4 → 1080x1440
    fps: int = 30
    duration: float = 15.0           # 总时长（秒）
    max_images: int = 6
    zoom: float = 0.08               # 每段推近/拉远幅度
    fade: float = 0.5                # 图片交叉淡化时长（秒）
    font_path: str = r"C:\Windows\Fonts\msyhbd.ttc"
    font_size: int = 58
    title_font_size: int = 68
    text_color: tuple = (255, 255, 255)
    box_color: tuple = (20, 20, 20, 170)   # 字幕底框 RGBA
    text_bottom: int = 110           # 字幕底框离画面底部的距离（像素）
    crf: int = 20
    music: str | None = None         # 背景音乐文件（mp3/m4a）；None = 静音音轨
    music_start: float = 0.0         # 从音乐第几秒开始
    music_volume: float = 0.8

    def __post_init__(self):
        if self.aspect is not None and self.aspect not in ASPECTS:
            raise ValueError(f"画幅只能是 {' / '.join(ASPECTS)}，收到：{self.aspect}")
        if not MIN_DURATION <= self.duration <= MAX_DURATION:
            raise ValueError(f"时长需在 {MIN_DURATION:g}~{MAX_DURATION:g} 秒之间（淘宝要求），收到：{self.duration}")

    @property
    def frame_size(self) -> tuple[int, int]:
        """(宽, 高)，均为偶数（yuv420p 要求）。"""
        aw, ah = ASPECTS[self.aspect or "1:1"]
        w, h = (self.base * aw // ah, self.base) if aw >= ah else (self.base, self.base * ah // aw)
        return w // 2 * 2, h // 2 * 2

    @property
    def scale(self) -> float:
        """字号、边距按短边相对 1080 等比缩放。"""
        return self.base / 1080


MUSIC_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg"}


def list_music(spec: str | Path | None) -> list[Path]:
    """spec 是文件 → [文件]；是文件夹 → 里面全部音乐文件（按文件名排序）；None → []。"""
    if not spec:
        return []
    p = Path(spec)
    if p.is_dir():
        files = sorted(f for f in p.iterdir() if f.suffix.lower() in MUSIC_EXTS)
        if not files:
            raise FileNotFoundError(f"音乐文件夹里没有音乐文件：{p}")
        return files
    if not p.is_file():
        raise FileNotFoundError(f"找不到背景音乐：{p}")
    return [p]


def media_duration(path: Path) -> float:
    """用 ffmpeg 读时长（秒）；读不到返回 0。"""
    out = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="ignore").stderr
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def _load_fit(path: Path, out_w: int, out_h: int) -> np.ndarray:
    """读图并完整放进 out_w x out_h 比例的画布（多出的部分用图片四角的平均色补边），返回 RGB uint8。"""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    arr = np.asarray(im)
    corners = np.concatenate([arr[:5, :5], arr[:5, -5:], arr[-5:, :5], arr[-5:, -5:]]).reshape(-1, 3)
    bg = tuple(int(x) for x in corners.mean(axis=0))
    if w * out_h >= h * out_w:          # 图比画布"宽"：宽对齐，上下补边
        cw, ch = w, max(h, round(w * out_h / out_w))
    else:                               # 图比画布"高"：高对齐，左右补边
        cw, ch = max(w, round(h * out_w / out_h)), h
    canvas = Image.new("RGB", (cw, ch), bg)
    canvas.paste(im, ((cw - w) // 2, (ch - h) // 2))
    return np.asarray(canvas.resize((out_w, out_h), Image.LANCZOS))


def _caption(text: str, style: VideoStyle, title: bool) -> tuple[np.ndarray, np.ndarray] | None:
    """字幕层：返回 (RGB, alpha 0~1)，尺寸同画面。"""
    if not text:
        return None
    w, h = style.frame_size
    k = style.scale
    font = ImageFont.truetype(style.font_path, round((style.title_font_size if title else style.font_size) * k))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
    tw, th = x1 - x0, y1 - y0
    pad_x, pad_y = round(44 * k), round(26 * k)
    bw, bh = tw + pad_x * 2, th + pad_y * 2
    bx, by = (w - bw) // 2, h - round(style.text_bottom * k) - bh
    draw.rounded_rectangle((bx, by, bx + bw, by + bh), radius=bh // 2, fill=style.box_color)
    draw.text((bx + pad_x - x0, by + pad_y - y0), text, font=font, fill=style.text_color)
    arr = np.asarray(layer).astype(np.float32)
    return arr[..., :3], arr[..., 3:] / 255.0


def _zoom(img: np.ndarray, scale: float) -> np.ndarray:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 0, scale)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def assign_captions(texts: list[str], n_images: int) -> list[str]:
    """把字幕按顺序平均分到 n 张图上（字幕比图多时保留靠前的）。"""
    texts = [t for t in texts if t][:n_images]
    if not texts:
        return [""] * n_images
    return [texts[i * len(texts) // n_images] for i in range(n_images)]


def render_video(images: list[Path], texts: list[str], out_path: Path, style: VideoStyle | None = None) -> Path:
    """texts: [短标题, 卖点1, 卖点2, 推荐理由]，第一个按标题字号显示。
    先在本机临时目录渲染，成功后再复制到 out_path（通常是共享盘），共享盘上不会留下半成品。"""
    out_path = Path(out_path)
    with tempfile.TemporaryDirectory(prefix="video_", ignore_cleanup_errors=True) as tmp_dir:
        local = Path(tmp_dir) / "video.mp4"
        _render_to(images, texts, local, style or VideoStyle())
        out_path.parent.mkdir(parents=True, exist_ok=True)
        part = out_path.with_suffix(".part.mp4")       # 复制完再改名，中断时不会被当成已完成的视频
        shutil.copyfile(local, part)
        part.replace(out_path)
    return out_path


def _render_to(images: list[Path], texts: list[str], out_file: Path, style: VideoStyle) -> None:
    images = images[:style.max_images]
    if not images:
        raise ValueError("没有图片")
    (w, h), fps = style.frame_size, style.fps
    frames_total = int(round(style.duration * fps))
    n = len(images)
    seg = frames_total / n
    fade_f = max(1, int(style.fade * fps))

    pics = [_load_fit(p, w, h).astype(np.float32) for p in images]
    caps_text = assign_captions(texts, n)
    caps = {t: _caption(t, style, title=(t == texts[0])) for t in set(caps_text) if t}

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    audio = (["-ss", f"{style.music_start:.2f}", "-stream_loop", "-1", "-i", str(style.music)] if style.music
             else ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"])
    afilter = (["-af", f"volume={style.music_volume},afade=t=in:st=0:d=0.5,"
                       f"afade=t=out:st={max(0, style.duration - 1.5)}:d=1.5"] if style.music else [])
    cmd = [ffmpeg, "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
           *audio, "-map", "0:v", "-map", "1:a", *afilter,
           "-c:v", "libx264", "-threads", str(FFMPEG_THREADS), "-preset", "medium", "-crf", str(style.crf), "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k", "-t", f"{style.duration:.2f}", "-movflags", "+faststart", str(out_file)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in range(frames_total):
            i = min(int(f / seg), n - 1)
            local = (f - i * seg) / seg                      # 本段进度 0~1
            zin = i % 2 == 0                                 # 单数段推近，双数段拉远
            frame = _zoom(pics[i], 1 + style.zoom * (local if zin else 1 - local))
            into_next = (i + 1) * seg - f                    # 距下一段还有几帧
            if i < n - 1 and into_next <= fade_f:            # 交叉淡化到下一张
                a = 1 - into_next / fade_f
                nxt = _zoom(pics[i + 1], 1 + (0 if (i + 1) % 2 == 0 else style.zoom))
                frame = frame * (1 - a) + nxt * a
            cap = caps.get(caps_text[i])
            if cap:
                rgb, alpha = cap
                # 字幕随段落淡入淡出；相邻两段文字相同时保持不闪
                t_in = 1.0 if i > 0 and caps_text[i - 1] == caps_text[i] else min(1.0, (f - i * seg) / (fps * 0.3))
                t_out = 1.0 if i < n - 1 and caps_text[i + 1] == caps_text[i] else min(1.0, into_next / (fps * 0.3))
                k = alpha * max(0.0, min(t_in, t_out))
                frame = frame * (1 - k) + rgb * k
            proc.stdin.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "ignore")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg 失败：{err.strip()[-300:]}")
    except OSError as e:                 # 写管道失败 = ffmpeg 中途退出，报它自己的错误信息而不是 Invalid argument
        proc.kill()
        err = proc.stderr.read().decode("utf-8", "ignore").strip()
        raise RuntimeError(f"ffmpeg 中途退出：{err[-300:] or e}") from e
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()                      # 等它真正退出，释放输出文件
        proc.stderr.close()
