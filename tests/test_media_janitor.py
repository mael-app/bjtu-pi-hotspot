"""Tests of roles/media/files/media-janitor: python3 -m unittest discover tests

The services are fake, the files are real (hardlinks in a temporary directory).
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).parent.parent / "roles/media/files/media-janitor"
loader = importlib.machinery.SourceFileLoader("media_janitor", str(SCRIPT))
mj = importlib.util.module_from_spec(importlib.util.spec_from_loader("media_janitor", loader))
loader.exec_module(mj)

GB = mj.GB
PAST, FUTURE = "2020-01-01T00:00:00Z", "2999-01-01T00:00:00Z"


def release(title, size=10, seeders=50, season=2, series="Show", **more):
    return {"guid": title, "indexerId": 1, "title": title, "size": size * GB, "seeders": seeders,
            "fullSeason": True, "seasonNumber": season, "seriesTitle": series, "mappedSeriesId": None,
            "rejections": ["Unknown Series"],
            "quality": {"quality": {"name": "WEBDL-1080p", "resolution": 1080}}, **more}


class Fake:
    """A series "Show" (Sonarr id 7) and movies, as the four services see them."""

    def __init__(self, root):
        self.root = root
        self.calls, self.series, self.eps, self.movies, self.known = [], [], [], [], []
        self.seasons, self.sessions, self.queue, self.releases = [], [], [], []
        self.qbt, self.files, self.space = [], {}, 100 * GB
        self.down = None

    def user_id(self):
        return "u"

    def items(self, _user, kind):
        return {"Series": self.series, "Season": self.seasons, "Episode": self.eps, "Movie": self.movies}[kind]

    def torrents(self):
        if self.down == "qbittorrent":
            raise OSError("qBittorrent: down")
        return self.qbt

    def torrent_files(self, torrent):
        return [{"name": n} for n in self.files[torrent["hash"]]]

    def remove_torrent(self, torrent):
        self.calls.append(("remove_torrent", torrent["name"]))
        for name in self.files[torrent["hash"]]:
            (self.root / "data/torrents" / name).unlink()

    def free(self):
        return self.space

    def call(self, service, path, method="GET", body=None, **query):
        if method != "GET":
            self.calls.append((service, method, path, body))
            return None
        if path == "Sessions":
            return self.sessions
        if (service, path) == ("sonarr", "series"):
            return [self.show()]
        if path == "series/7":
            return self.show()
        if (service, path) == ("radarr", "movie"):
            return [{"id": 3, "path": "/data/library/movies/Film (2020)"}]
        if path == "episode":
            return [e for e in self.known if query.get("seasonNumber") in (None, e["seasonNumber"])]
        if path == "queue/details":
            return self.queue
        if path == "release":
            self.calls.append(("search", query["seasonNumber"]))
            return self.releases
        raise AssertionError(path)

    def show(self):
        return {"id": 7, "tvdbId": 99, "title": "Show", "year": 2011, "path": "/data/library/tv/Show",
                "alternateTitles": [], "seasons": [{"seasonNumber": 1, "monitored": True}]}

    # Building blocks
    def season(self, number, count, watched, torrent=None):
        """Episodes on the key, linked to a torrent (one per season by default)."""
        torrent = torrent or f"Show.S{number:02}"
        if not self.series:
            self.series.append({"Id": "s", "Name": "Show", "Path": "/media/tv/Show", "UserData": {"IsFavorite": False}})
        for n in range(1, count + 1):
            name = f"Show.S{number:02}E{n:02}.mkv"
            self.link(f"tv/Show/Season {number}/{name}", torrent, name)
            self.eps.append({"Id": name, "SeriesId": "s", "SeasonId": f"s{number}", "ParentIndexNumber": number,
                             "IndexNumber": n, "Path": f"/media/tv/Show/Season {number}/{name}",
                             "UserData": {"Played": n <= watched}})
        self.plan(number, count, has=True)

    def plan(self, number, count, has=False, air=PAST):
        self.known += [{"id": number * 100 + n, "seasonNumber": number, "episodeNumber": n, "airDateUtc": air,
                        "monitored": False, "hasFile": has} for n in range(1, count + 1)]

    def film(self, watched=True):
        self.link("movies/Film (2020)/Film.mkv", "Film", "Film.mkv")
        (self.root / "data/library/movies/Film (2020)/Film.fr.srt").write_text("x")
        self.movies.append({"Id": "f", "Name": "Film", "Path": "/media/movies/Film (2020)/Film.mkv",
                            "UserData": {"Played": watched, "IsFavorite": False}})

    def link(self, library, torrent, name):
        source = self.root / "data/torrents" / torrent / name
        target = self.root / "data/library" / library
        for path in (source, target):
            path.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(name)
        os.link(source, target)
        if torrent not in self.files:
            self.files[torrent] = []
            self.qbt.append({"hash": torrent, "name": torrent, "progress": 1, "amount_left": 0,
                             "save_path": "/data/torrents"})
        self.files[torrent].append(f"{torrent}/{name}")


class Run(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for folder in ("tv", "movies"):
            (self.root / "data/library" / folder).mkdir(parents=True)
        self.fake, self.state = Fake(self.root), {}

    def janitor(self, live=True):
        out = io.StringIO()
        self.fake.calls.clear()
        with contextlib.redirect_stdout(out):
            mj.Janitor(self.fake, self.state, live, 5 * GB, 2).run()
        return out.getvalue()

    def videos(self, where="library"):
        return sorted(p.name for p in (self.root / "data" / where).rglob("*.mkv"))

    def test_watched_season_goes_with_its_torrent(self):
        self.fake.season(1, 3, watched=3)
        self.fake.season(2, 3, watched=0)
        self.janitor()
        left = [f"Show.S02E0{n}.mkv" for n in (1, 2, 3)]
        self.assertEqual(self.videos(), left)
        self.assertEqual(self.videos("torrents"), left)
        self.assertFalse((self.root / "data/library/tv/Show/Season 1").exists())
        # Unmonitored first, then the torrent, then the files and the rescan.
        self.assertEqual([c[2] if c[0] == "sonarr" else c[0] for c in self.fake.calls],
                         ["series/7", "episode/monitor", "remove_torrent", "command"])
        self.assertFalse(self.fake.calls[0][3]["seasons"][0]["monitored"])
        self.assertEqual(self.fake.calls[1][3]["episodeIds"], [101, 102, 103])

    def test_unfinished_season_stays(self):
        self.fake.season(1, 3, watched=2)
        self.janitor()
        self.assertEqual(len(self.videos()), 3)

    def test_dry_run_changes_nothing(self):
        self.fake.season(1, 3, watched=3)
        self.fake.plan(2, 3)
        self.fake.film()
        self.fake.releases = [release("Show.S02.MULTI.VFF.1080p")]
        text = self.janitor(live=False)
        self.assertEqual(len(self.videos()), 4)
        self.assertEqual(len(self.videos("torrents")), 4)
        self.assertEqual(self.fake.calls, [("search", 2)])
        for part in ("delete Show season 1", "delete Film", "download Show season 2"):
            self.assertIn(f"DRY RUN, would: {part}", text)

    def test_watched_movie_goes(self):
        self.fake.film()
        self.janitor()
        self.assertEqual(self.videos() + self.videos("torrents"), [])
        self.assertFalse((self.root / "data/library/movies/Film (2020)").exists())
        self.assertTrue((self.root / "data/library/movies").exists())
        self.assertIn(("radarr", "DELETE", "movie/3", None), self.fake.calls)

    def test_unwatched_favourite_or_playing_movie_stays(self):
        self.fake.film(watched=False)
        self.janitor()
        self.fake.movies[0]["UserData"] = {"Played": True, "IsFavorite": True}
        self.assertIn("favourite", self.janitor())
        self.fake.movies[0]["UserData"]["IsFavorite"] = False
        self.fake.sessions = [{"NowPlayingItem": {"Id": "f"}}]
        self.assertIn("playing", self.janitor())
        self.assertEqual(self.videos(), ["Film.mkv"])

    def test_favourite_or_playing_season_stays(self):
        self.fake.season(1, 2, watched=2)
        self.fake.sessions = [{"NowPlayingItem": {"Id": "other", "SeasonId": "s1"}}]
        self.janitor()
        self.fake.sessions = [{}]
        self.fake.seasons = [{"Id": "s1", "UserData": {"IsFavorite": True}}]
        self.janitor()
        self.fake.seasons = []
        self.fake.series[0]["UserData"]["IsFavorite"] = True
        self.janitor()
        self.assertEqual(len(self.videos()), 2)

    def test_pack_of_two_seasons_goes_when_both_are_watched(self):
        self.fake.season(1, 2, watched=2, torrent="Show.S01-S02")
        self.fake.season(2, 2, watched=1, torrent="Show.S01-S02")
        self.assertIn("holds other videos", self.janitor())
        self.assertEqual(len(self.videos()), 4)
        self.fake.eps[-1]["UserData"]["Played"] = True
        self.janitor()
        self.assertEqual(self.videos() + self.videos("torrents"), [])
        self.assertEqual(sum(c[0] == "remove_torrent" for c in self.fake.calls), 1)

    def test_doubts_keep_the_files(self):
        self.fake.season(1, 2, watched=2)
        extra = self.root / "data/library/tv/Show/Season 1/Show.S01E03.mkv"
        extra.write_text("not scanned yet")
        self.assertIn("Jellyfin does not know", self.janitor())
        extra.unlink()
        torrents, self.fake.qbt = self.fake.qbt, []  # qBittorrent still loading
        self.assertIn("does not know", self.janitor())
        self.fake.qbt = torrents
        self.fake.qbt[0]["progress"] = 0.9
        self.assertIn("still downloading", self.janitor())
        self.assertEqual(len(self.videos()), 2)

    def test_service_down_changes_nothing(self):
        self.fake.season(1, 2, watched=2)
        self.fake.down = "qbittorrent"
        with self.assertRaises(OSError):
            self.janitor()
        self.assertEqual((len(self.videos()), self.fake.calls), (2, []))

    def test_next_season_two_episodes_before_the_end(self):
        self.fake.season(1, 6, watched=3)
        self.fake.plan(2, 6)
        self.fake.releases = [release("Show.S02.MULTI.VFF.1080p")]
        self.janitor()
        self.assertEqual(self.fake.calls, [])
        self.fake.eps[3]["UserData"]["Played"] = True
        self.janitor()
        self.assertEqual(self.fake.calls, [("search", 2), ("sonarr", "POST", "release", {
            "guid": "Show.S02.MULTI.VFF.1080p", "indexerId": 1, "seriesId": 7})])
        self.janitor()  # asked once only
        self.assertEqual(self.fake.calls, [])

    def test_next_season_not_asked_when_here_airing_or_downloading(self):
        self.fake.season(1, 3, watched=1)
        self.fake.plan(2, 3, air=FUTURE)
        self.janitor()
        self.fake.known = [e for e in self.fake.known if e["seasonNumber"] == 1]
        self.fake.plan(2, 3, has=True)
        self.janitor()
        self.fake.known = [{**e, "hasFile": e["seasonNumber"] == 1} for e in self.fake.known]
        self.fake.queue = [{"seasonNumber": 2}]
        self.janitor()
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.state["wanted"], {})

    def test_waits_for_room_even_after_the_season_is_gone(self):
        self.fake.season(1, 3, watched=1)
        self.fake.plan(2, 3)
        self.fake.releases = [release("Show.S02.MULTI.VFF.1080p", size=10)]
        self.fake.space = 14 * GB  # 10 + 5 kept free do not fit
        self.assertIn("No room", self.janitor())
        self.assertEqual(self.janitor(), "")  # same note: not logged again
        self.assertEqual(self.fake.calls, [])  # and no new search
        for e in self.fake.eps:
            e["UserData"]["Played"] = True
        self.janitor()  # season 1 deleted, still no room
        self.fake.eps, self.fake.series = [], []
        self.fake.space = 16 * GB
        self.janitor()
        self.assertEqual([c[:3] for c in self.fake.calls], [("search", 2), ("sonarr", "POST", "release")])

    def test_deleted_season_is_not_downloaded_again(self):
        self.fake.season(1, 2, watched=2)
        self.fake.season(2, 2, watched=2)
        self.fake.seasons = [{"Id": "s1", "UserData": {"IsFavorite": True}}]
        self.janitor()
        self.fake.eps = self.fake.eps[:2]
        self.fake.known = [{**e, "hasFile": e["seasonNumber"] == 1} for e in self.fake.known]
        self.fake.releases = [release("Show.S02.MULTI.VFF.1080p")]
        self.janitor()
        self.assertEqual(self.fake.calls, [])

    def test_refused_download_is_tried_again_later(self):
        self.fake.season(1, 3, watched=1)
        self.fake.plan(2, 3)
        self.fake.releases = [release("Show.S02.MULTI.VFF.1080p")]
        answer = self.fake.call

        def refuse(service, path, method="GET", body=None, **query):
            if method == "POST":
                raise OSError("sonarr: HTTP 409")
            return answer(service, path, method, body, **query)
        self.fake.call = refuse
        with self.assertRaises(OSError):
            self.janitor()
        self.janitor()
        self.assertEqual(self.fake.calls, [])  # not hammered
        self.state["wanted"]["99:2"]["after"] = 0
        self.fake.call = answer
        self.janitor()
        self.assertEqual(self.fake.calls[-1][1:3], ("POST", "release"))

    def test_room_counts_what_is_still_downloading(self):
        self.fake.season(1, 3, watched=1)
        self.fake.plan(2, 3)
        self.fake.releases = [release("Show.S02.MULTI.VFF.1080p", size=10)]
        self.fake.space = 20 * GB
        self.fake.qbt.append({"hash": "x", "name": "x", "progress": 0.5, "amount_left": 8 * GB,
                              "save_path": "/data/torrents"})
        self.assertIn("No room", self.janitor())


class Season(unittest.TestCase):
    def state(self, numbers, last=10, **known):
        episodes = [{"IndexNumber": n, "UserData": {"Played": True}} for n in numbers]
        return mj.season_state(episodes, [
            {"episodeNumber": n, "airDateUtc": PAST, "monitored": False, "hasFile": n in numbers, **known}
            for n in range(1, last + 1)], "2026-12-25T00:00:00Z")

    def test_whole(self):
        self.assertEqual(self.state(range(1, 11)), (0, None))

    def test_first_episodes_missing(self):
        self.assertEqual(self.state(range(5, 11)), (0, None))
        self.assertIn("still wants", self.state(range(5, 11), monitored=True)[1])

    def test_one_more_than_sonarr_knows(self):  # a pilot cut in two
        self.assertEqual(self.state(range(1, 12)), (0, None))

    def test_not_whole(self):
        self.assertIn("last episode", self.state(range(1, 9))[1])
        self.assertIn("airing", self.state(range(1, 11), airDateUtc=FUTURE)[1])
        self.assertIn("airing", self.state(range(1, 11), airDateUtc=None)[1])
        self.assertIn("unknown", self.state(range(1, 11), last=0)[1])
        self.assertIn("no number", self.state([1, None])[1])


class Pick(unittest.TestCase):
    def pick(self, *releases, room=100, titles=("Suits, avocats sur mesure", "Suits")):
        best, need = mj.pick_release(releases, 7, titles, 2011, 3, room * GB)
        return best and best["title"], need and need / GB

    def one(self, title, series="Suits Avocats Sur Mesure", **more):
        return release(title, season=more.pop("season", 3), series=series, **more)

    def test_most_seeded_and_av1_last(self):
        self.assertEqual(self.pick(
            self.one("A.S03.MULTI.VFF.1080p.AV1", seeders=90),
            self.one("B.S03.MULTi.VFF.1080p.H265", seeders=86),
            self.one("C.S03.MULTI.VFF.1080p.x264", seeders=57)), ("B.S03.MULTi.VFF.1080p.H265", None))

    def test_only_what_fits(self):
        big, small = self.one("A.S03.MULTI.VFF.1080p", size=30), self.one("B.S03.MULTI.VFF.1080p", size=14, seeders=5)
        self.assertEqual(self.pick(big, small, room=20), ("B.S03.MULTI.VFF.1080p", None))
        self.assertEqual(self.pick(big, small, room=10), (None, 14))

    def test_wrong_series_or_season(self):
        name = "X.S03.MULTI.VFF.1080p"
        for bad in (self.one(name, series="Suits LA"), self.one(name, series=""), self.one(name, season=4),
                    self.one(name, fullSeason=False), self.one("X.S01-S03.MULTI.VFF.1080p")):
            self.assertEqual(self.pick(bad), (None, None))
        for good in (self.one(name, series="Suits 2011"), self.one(name, series="?", mappedSeriesId=7)):
            self.assertEqual(self.pick(good), (name, None))

    def test_wrong_version(self):
        remux = {"quality": {"name": "Bluray-1080p Remux", "resolution": 1080}}
        low = {"quality": {"name": "WEBDL-720p", "resolution": 720}}
        for bad in (self.one("X.S03.VOSTFR.1080p"), self.one("X.S03.MULTI.VFQ.1080p"), self.one("X.S03.VFF.1080p"),
                    self.one("X.S03.MULTI.VFF.1080p", quality=remux), self.one("X.S03.MULTI.VFF.720p", quality=low),
                    self.one("X.S03.MULTI.VFF.1080p", seeders=1),
                    self.one("X.S03.MULTI.VFF.1080p", rejections=["Release is blocklisted"])):
            self.assertEqual(self.pick(bad), (None, None))


if __name__ == "__main__":
    unittest.main()
