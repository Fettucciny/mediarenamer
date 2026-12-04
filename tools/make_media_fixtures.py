"""Generate the tiny video files in tests/fixtures/media with ffmpeg.

Each file is one or two frames of a test pattern, a few KB, covering one
container / codec / encoder combination that mediainfo.py must recognize.
Re-run only when adding cases: python tools/make_media_fixtures.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "media"

# name, size, video args, extra muxer args
CASES = [
    ("x264_scope.mkv", "1920x800", ["-c:v", "libx264", "-preset", "ultrafast"], []),
    ("x265_720.mkv", "1280x720", ["-c:v", "libx265", "-preset", "ultrafast",
                                  "-x265-params", "log-level=error"], []),
    ("x264_interlaced.mkv", "1920x1080", ["-c:v", "libx264", "-preset", "ultrafast",
                                          "-flags", "+ilme+ildct", "-field_order", "tt"], []),
    ("av1_2160.mkv", "3840x2160", ["-c:v", "libsvtav1", "-preset", "12"], []),
    ("vp9_1080.webm", "1920x1080", ["-c:v", "libvpx-vp9", "-deadline", "realtime"], []),
    ("x265_moov_end.mp4", "3840x1600", ["-c:v", "libx265", "-preset", "ultrafast", "-tag:v", "hvc1",
                                        "-x265-params", "log-level=error"], []),
    ("x264_faststart.mp4", "1280x536", ["-c:v", "libx264", "-preset", "ultrafast"],
     ["-movflags", "+faststart"]),
    ("x264_576.mov", "720x576", ["-c:v", "libx264", "-preset", "ultrafast"], []),
    ("xvid_480.avi", "720x480", ["-c:v", "libxvid"], []),
    ("divx_480.avi", "640x480", ["-c:v", "mpeg4", "-vtag", "DIVX"], []),
    ("rv20_360.rm", "640x360", ["-c:v", "rv20"], []),
    ("plain_avc_1080.mkv", "1920x1080", ["-c:v", "libx264", "-preset", "ultrafast",
                                         "-bsf:v", "filter_units=remove_types=6"], []),
    # MPEG-TS with a misleading .mp4 name, as some web sources ship them
    ("ts_named_mp4_x265.mp4", "1920x800", ["-c:v", "libx265", "-preset", "ultrafast",
                                           "-x265-params", "log-level=error"], ["-f", "mpegts"]),
    ("x264_720.m2ts", "1280x720", ["-c:v", "libx264", "-preset", "ultrafast"],
     ["-f", "mpegts", "-mpegts_m2ts_mode", "1"]),
    ("x264_interlaced.ts", "1920x1080", ["-c:v", "libx264", "-preset", "ultrafast",
                                         "-flags", "+ilme+ildct", "-field_order", "tt"],
     ["-f", "mpegts"]),
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size, vargs, mux in CASES:
        dst = OUT / name
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=2:duration=1",
               "-pix_fmt", "yuv420p", *vargs, "-b:v", "20k", "-an", *mux, str(dst)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        status = f"{dst.stat().st_size / 1024:.0f} KB" if r.returncode == 0 else r.stderr.strip()[:200]
        print(f"{name:24} {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
