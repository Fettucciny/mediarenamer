"""Video format ({vf}) and codec ({vc}) the way FileBot reports them.

Order of evidence: the file's own container headers (mediainfo.py, pure
Python), then the file name's tags, then nothing. Never raises.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import mediainfo

# (width, height) of each standard; a video takes the first standard it reaches
# in either dimension, or that it exceeds the next-smaller one in both, so a
# cropped 1920x800 scope movie or a 1916x1036 encode is still 1080p.
_STANDARDS = [(7680, 4320), (3840, 2160), (2560, 1440), (1920, 1080), (1280, 720),
              (1024, 576), (960, 540), (854, 480), (640, 360), (426, 240)]


def video_format(width: int | None, height: int | None, interlaced: bool = False) -> str:
    """'1080p', '2160p', '576i', ... or '' when the size is unknown."""
    w, h = width or 0, height or 0
    if not h and not w:
        return ""
    lines = 0
    for i, (sw, sh) in enumerate(_STANDARDS):
        nw, nh = _STANDARDS[i + 1] if i + 1 < len(_STANDARDS) else (0, 0)
        if w >= sw or h >= sh or (w > nw and h > nh):
            lines = sh
            break
    if not lines:
        lines = h or 240
    return f"{lines}{'i' if interlaced else 'p'}"


def video_codec(codec: str, encoder: str) -> str:
    """FileBot {vc}: the encoder for x264/x265/XviD/DivX, else the format."""
    if codec == "AVC":
        return "x264" if encoder == "x264" else "AVC"
    if codec == "HEVC":
        return "x265" if encoder == "x265" else "HEVC"
    if codec == "MPEG-4 Visual":
        return "XviD" if encoder == "xvid" else "DivX"
    return codec


_NAME_VF = re.compile(r"(?i)(?<!\d)(480|576|720|1080|1440|2160|4320)([pi])(?!\w)|(?<!\w)(4k|uhd)(?!\w)")
_NAME_VC = re.compile(r"(?i)(?<![a-z0-9])(x\.?264|x\.?265|h\.?264|h\.?265|hevc|avc|av1|xvid|divx|vp9)(?![a-z0-9])")


def probe(path: Path) -> tuple[str, str]:
    """Return (vf, vc), either may be ''."""
    vf = vc = ""
    try:
        info = mediainfo.read(path) if path.is_file() else None
    except Exception:
        info = None
    if info is not None:
        vf = video_format(info.width, info.height, info.interlaced)
        vc = video_codec(info.codec, info.encoder) if info.codec else ""
    name = path.name
    if not vf:
        m = _NAME_VF.search(name)
        if m:
            vf = "2160p" if m.group(3) else f"{m.group(1)}{m.group(2).lower()}"
    if not vc:
        m = _NAME_VC.search(name)
        if m:
            t = m.group(1).lower().replace(".", "")
            vc = {"h264": "x264", "h265": "x265", "hevc": "HEVC", "avc": "AVC", "av1": "AV1",
                  "xvid": "XviD", "divx": "DivX", "vp9": "VP9"}.get(t, t)
    return vf, vc
