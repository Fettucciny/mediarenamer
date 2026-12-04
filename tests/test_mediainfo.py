"""Container header reader (mediainfo.py) and FileBot-style vf/vc (probe.py).

Fixtures in tests/fixtures/media are 1-2 frame clips made by
tools/make_media_fixtures.py with ffmpeg."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mediarenamer import mediainfo  # noqa: E402
from mediarenamer.probe import probe, video_format  # noqa: E402

MEDIA = Path(__file__).resolve().parent / "fixtures" / "media"

# file -> (container, codec, width, height, interlaced, encoder, vf, vc)
EXPECTED = {
    "x264_scope.mkv": ("matroska", "AVC", 1920, 800, False, "x264", "1080p", "x264"),
    "x265_720.mkv": ("matroska", "HEVC", 1280, 720, False, "x265", "720p", "x265"),
    "x264_interlaced.mkv": ("matroska", "AVC", 1920, 1080, True, "x264", "1080i", "x264"),
    "plain_avc_1080.mkv": ("matroska", "AVC", 1920, 1080, False, "", "1080p", "AVC"),
    "av1_2160.mkv": ("matroska", "AV1", 3840, 2160, False, "", "2160p", "AV1"),
    "vp9_1080.webm": ("matroska", "VP9", 1920, 1080, False, "", "1080p", "VP9"),
    "x265_moov_end.mp4": ("mp4", "HEVC", 3840, 1600, False, "x265", "2160p", "x265"),
    "x264_faststart.mp4": ("mp4", "AVC", 1280, 536, False, "x264", "720p", "x264"),
    "x264_576.mov": ("mp4", "AVC", 720, 576, False, "x264", "576p", "x264"),
    "xvid_480.avi": ("avi", "MPEG-4 Visual", 720, 480, False, "xvid", "480p", "XviD"),
    "divx_480.avi": ("avi", "MPEG-4 Visual", 640, 480, False, "divx", "480p", "DivX"),
    "rv20_360.rm": ("realmedia", "RV20", 640, 360, False, "", "360p", "RV20"),
    # transport streams: size comes from parsing the H.264 / H.265 SPS
    "ts_named_mp4_x265.mp4": ("mpegts", "HEVC", 1920, 800, False, "x265", "1080p", "x265"),
    "x264_720.m2ts": ("mpegts", "AVC", 1280, 720, False, "x264", "720p", "x264"),
    "x264_interlaced.ts": ("mpegts", "AVC", 1920, 1080, True, "x264", "1080i", "x264"),
}


class TestContainers(unittest.TestCase):
    def test_fixtures(self):
        for name, exp in EXPECTED.items():
            with self.subTest(name):
                info = mediainfo.read(MEDIA / name)
                self.assertIsNotNone(info)
                got = (info.container, info.codec, info.width, info.height,
                       info.interlaced, info.encoder)
                self.assertEqual(got, exp[:6])
                self.assertEqual(probe(MEDIA / name), exp[6:])

    def test_truncated_and_garbage_never_raise(self):
        tmp = Path(tempfile.mkdtemp(prefix="mr_mi_"))
        try:
            for name in EXPECTED:
                data = (MEDIA / name).read_bytes()
                for cut in (4, 40, 400, len(data) // 2):
                    p = tmp / f"cut{cut}_{name}"
                    p.write_bytes(data[:cut])
                    mediainfo.read(p)          # may be None, must not raise
                    probe(p)
            junk = tmp / "junk.mkv"
            junk.write_bytes(b"\x1a\x45\xdf\xa3" + b"\xff" * 64)
            self.assertIsNone(mediainfo.read(junk))
            self.assertIsNone(mediainfo.read(tmp / "missing.mkv"))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_name_tags_are_the_fallback(self):
        tmp = Path(tempfile.mkdtemp(prefix="mr_mi_"))
        try:
            p = tmp / "Heat.1995.1080p.BluRay.x265-GRP.mkv"
            p.write_bytes(b"")
            self.assertEqual(probe(p), ("1080p", "x265"))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_headers_beat_misleading_name(self):
        # the name claims 720p x264; the file is 1080p x264 scope
        tmp = Path(tempfile.mkdtemp(prefix="mr_mi_"))
        try:
            p = tmp / "Movie.2020.720p.HEVC.mkv"
            p.write_bytes((MEDIA / "x264_scope.mkv").read_bytes())
            self.assertEqual(probe(p), ("1080p", "x264"))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class TestVideoFormat(unittest.TestCase):
    def test_standard_sizes(self):
        cases = {(3840, 2160): "2160p", (3840, 1600): "2160p", (2560, 1440): "1440p",
                 (1920, 1080): "1080p", (1920, 800): "1080p", (1916, 1036): "1080p",
                 (1440, 1080): "1080p", (1280, 720): "720p", (1280, 536): "720p",
                 (720, 576): "576p", (960, 540): "540p", (720, 480): "480p",
                 (640, 480): "480p", (640, 360): "360p"}
        for (w, h), want in cases.items():
            with self.subTest(f"{w}x{h}"):
                self.assertEqual(video_format(w, h), want)

    def test_interlaced_and_unknown(self):
        self.assertEqual(video_format(1920, 1080, interlaced=True), "1080i")
        self.assertEqual(video_format(None, None), "")


if __name__ == "__main__":
    unittest.main(verbosity=1)
