"""Fansub names that keep the title and/or episode number in brackets."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mediarenamer.match import classify_group  # noqa: E402
from mediarenamer.parse import parse_file  # noqa: E402

ROOT = Path("C:/t")


def p(name: str):
    return parse_file(ROOT / name, ROOT)


class TestBrackets(unittest.TestCase):
    def check(self, name, title, episode, season=None, group=None):
        f = p(name)
        self.assertEqual(f.title, title, name)
        self.assertEqual([(h.season, h.episode) for h in f.episode_hints][:1],
                         [] if episode is None else [(season, episode)], name)
        self.assertEqual(f.release_group, group, name)
        return f

    def test_everything_in_brackets(self):
        f = self.check("[UHA-WINGS][Seitokai ni mo Ana wa Aru][01][1080p HEVC][CHS].mp4",
                       "Seitokai ni mo Ana wa Aru", 1, group="UHA-WINGS")
        self.assertEqual(classify_group([f], "auto"), "anime")
        self.check("[Grp][Some_Show][12 END][BDRip].mkv", "Some Show", 12, group="Grp")
        self.check("[Grp][Some Show][07v2][GB].mkv", "Some Show", 7, group="Grp")
        self.check("[Grp][Some Show S2][第03话][1080p].mkv", "Some Show", 3, season=2, group="Grp")
        self.check("【Grp】【4月新番】【某动画】【05】【1080P】.mp4", "某动画", 5, group="Grp")

    def test_subtitle_language_suffix(self):
        self.check("[Grp][Some Show][02][1080p].chs.ass", "Some Show", 2, group="Grp")

    def test_no_group(self):
        self.check("[Some Show][03][1080p].mkv", "Some Show", 3)

    def test_only_the_episode_in_brackets(self):
        self.check("[Grp] Some Show [04][1080p].mkv", "Some Show", 4, group="Grp")
        self.check("[Grp] Show 86 [04][1080p].mkv", "Show 86", 4, group="Grp")

    def test_movie_in_brackets(self):
        f = self.check("[Grp][Some Film][Movie][BDRip][1080p].mkv", "Some Film", None, group="Grp")
        self.assertEqual(classify_group([f], "auto"), "movie")

    def test_other_names_unchanged(self):
        self.check("[SubsPlease] Frieren - 05 (1080p) [ABCD1234].mkv", "Frieren", 5, group="SubsPlease")
        self.check("[Grp] Show S01E02 [03].mkv", "Show", 2, season=1, group="Grp")
        self.check("[Grp] Some Film [720].mkv", "Some Film", None, group="Grp")


if __name__ == "__main__":
    unittest.main()
