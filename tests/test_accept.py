"""Accepting a low-confidence guess: engine, and the app's columns (offscreen, no network)."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mediarenamer.match import MatchResult, accept_match
from mediarenamer.parse import parse_file
from mediarenamer.plan import build_plan

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from mediarenamer.gui.app import MainWindow
    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False

CFG = {"recursive": True, "output_dir": "", "prefer_original_titles": False, "recent_paths": [],
       "tmdb_api_key": "", "tv_scheme": "plex", "movie_scheme": "simple", "rename_folders": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mr_accept_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "Drop"
        self.root.mkdir()

    def _file(self, name):
        p = self.root / name
        p.write_bytes(b"")
        return parse_file(p, self.tmp)

    def movie(self, name, conf=0.5, title="Cosmic Princess Kaguya!"):
        return MatchResult(file=self._file(name), kind="movie", confidence=conf, movie_title=title,
                           movie_year=2026, tmdb_id=1575337)

    def episode(self, n, conf=0.9):
        return MatchResult(file=self._file(f"Show.S01E0{n}.mkv"), kind="tv", confidence=conf, show="Show",
                           show_year=2020, season=1, episode=n, show_ids={"tvdb": 7})


class TestAccept(Base):
    def test_accept_names_the_file(self):
        r = self.movie("Chou Kaguya-hime.mp4")
        self.assertEqual((r.status, build_plan([r]), r.new_name), ("UNMATCHED", [], None))
        self.assertEqual(accept_match(r, [r]), [r])
        self.assertEqual(r.status, "REVIEW")
        self.assertEqual(len(build_plan([r], movie_scheme="simple")), 1)
        self.assertIn("Cosmic Princess Kaguya!", r.new_name)

    def test_subtitle_follows_but_other_files_do_not(self):
        r, sub, other = self.movie("A.mp4"), self.movie("A.chs.srt"), self.movie("B.mp4")
        self.assertEqual(accept_match(r, [r, sub, other]), [r, sub])
        self.assertEqual(other.status, "UNMATCHED")

    def test_nothing_to_accept(self):
        r = self.movie("A.mp4", title=None)
        self.assertEqual(accept_match(r, [r]), [])
        self.assertEqual(r.status, "UNMATCHED")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestAcceptInApp(Base):
    def setUp(self):
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        self.win = MainWindow(dict(CFG))
        self.win.confirm_apply = self.win.animate = False
        self.win.paths = [self.root]

    def panel(self, start):
        return next(p for p in self.win.visible_panels if p.section.title.startswith(start))

    def tick_guess(self):
        m = self.panel("Unmatched").model
        self.assertIn("tick to accept", m.data(m.index(0, 3)))
        self.assertTrue(m.flags(m.index(0, 0)) & Qt.ItemFlag.ItemIsUserCheckable)
        m.setData(m.index(0, 0), Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
        self.app.processEvents()

    def test_tick_moves_it_to_its_own_ticked_column(self):
        eps = [self.episode(1), self.episode(2)]
        build_plan(eps)
        self.win._match_done([*eps, self.movie("Chou Kaguya-hime.mp4")])
        show = self.panel("Show").model
        show.setData(show.index(1, 0), Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)
        self.tick_guess()
        self.assertEqual(self.panel("Cosmic").model.checked, [True])
        self.assertEqual(self.panel("Show").model.checked, [True, False], "other ticks are kept")
        self.win.apply_panel(self.panel("Cosmic"))
        self.assertTrue(list(self.root.glob("Cosmic*/Cosmic*.mp4")))

    def test_shared_folder_keeps_its_name(self):
        eps = [self.episode(1)]
        build_plan(eps)
        self.win._match_done([*eps, self.movie("Chou Kaguya-hime.mp4")])
        self.tick_guess()
        self.win.apply_panel(self.panel("Show"))
        self.assertTrue(self.root.is_dir(), list(self.tmp.iterdir()))

    def test_accept_after_the_folder_was_renamed(self):
        eps = [self.episode(1)]
        build_plan(eps)
        self.win._match_done([*eps, self.movie("Chou Kaguya-hime.mp4")])
        self.win.apply_panel(self.panel("Show"))
        self.assertFalse(self.root.exists())
        self.tick_guess()
        self.win.apply_panel(self.panel("Cosmic"))
        self.assertTrue(list(self.tmp.glob("Show*/Cosmic*/Cosmic*.mp4")), list(self.tmp.rglob("*")))


if __name__ == "__main__":
    unittest.main()
