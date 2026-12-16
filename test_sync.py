import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sync as s

t = dict(
    title="Song",
    artist="Singer",
    album="Album",
    seconds=200,
    position=3,
    apple="A",
    favorite=True,
)
m = dict(id=8, title="Song", artists=["Singer"], album="Album", seconds=201)
out = [dict(source=t, status="matched", match=m)]


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        def mock(name, **kw):
            obj = patch.object(s, name, **kw)
            self.addCleanup(obj.stop)
            return obj.start()

        mock("STATE", new=Path(tmp.name))
        self.order = mock("favorite_order", return_value=[(10, 100)])
        if self._testMethodName in {
            "test_write",
            "test_fail_closed",
            "test_seeded_alternate",
            "test_duplicate_inside_batch",
        }:
            self.search = mock("search", return_value=[m])

    def test_order(self):
        first = [(1, 100), (2, 90)]
        s.verify_order(first, [(4, 300), (3, 200)] + first, [3, 4])
        for changed in [
            first[::-1],
            [(1, 101), (2, 90)],
            first[1:],
            [(4, 300)] + first,
        ]:
            self.assertRaises(ValueError, s.verify_order, first, changed, [])

    def test_duplicate_inside_batch(self):
        other = dict(out[0], match=dict(m, id=9, seconds=204))
        with patch.object(s.time, "sleep"):
            self.assertRaisesRegex(
                ValueError, "duplicate editions", s.preflight, out + [other], [8, 9], []
            )

    def test_seeded_alternate(self):
        self.search.return_value = [dict(m, id=99, seconds=197)]
        with patch.object(s.time, "sleep"):
            self.assertRaisesRegex(
                ValueError, "already liked edition", s.preflight, out, [8], [(99, 1)]
            )
        self.search.return_value = [dict(m, id=99, title="Song (Live)")]
        with patch.object(s.time, "sleep"):
            self.assertRaisesRegex(
                ValueError, "inconclusive", s.preflight, out, [8], [(99, 1)]
            )

    def test_preserve_oldest(self):
        self.order.return_value = [(8, 999), (10, 100)]
        r = dict(out[0], status="existing", candidates=[dict(m, id=10, seconds=197)])
        with patch.object(s, "account", return_value=10), patch.object(
            s, "liked", return_value={8, 10}
        ):
            s.reconcile([r], 10, s.STATE / "test.json")
        self.assertEqual(r["match"]["id"], 10)
        self.assertEqual(r["liked_editions"], [10, 8])

    def test_range(self):
        self.assertEqual(s.valid([t]), [t])
        for a in [
            [],
            [t, t],
            [dict(t, favorite=False)],
            [t, dict(t, apple="B", position=5)],
        ]:
            self.assertRaises(ValueError, s.valid, a)

    def test_match(self):
        self.assertEqual(s.choose(t, [m]), m)
        for change in [
            dict(seconds=205),
            dict(artists=["Other"]),
            dict(title="Song Live"),
            dict(album="Live 2020"),
        ]:
            self.assertIsNone(s.choose(t, [dict(m, **change)]))
        self.assertIsNone(s.choose(t, [m, dict(m, id=9)]))

    def test_resume(self):
        with tempfile.TemporaryDirectory() as d, patch.object(
            s, "search", side_effect=[[m], ValueError("405"), [m]]
        ) as search, patch.object(s.time, "sleep"):
            a = [t, dict(t, apple="B", position=4)]
            path = Path(d) / "progress.json"
            self.assertRaises(ValueError, s.build, a, path, {}, 2)
            self.assertEqual(s.build(a, path, {}, 1)["matched"], 2)
            self.assertEqual(search.call_count, 3)

    def test_schema(self):
        for response in [
            {"code": 301},
            {"code": 200, "data": {}},
            {"code": 200, "ids": [99]},
        ]:
            with patch.object(s, "api", return_value=response):
                self.assertRaises(ValueError, s.liked, [8])

    def test_write(self):
        self.order.side_effect = [[], [], [(8, 1)], [(8, 1)], [(8, 1)], [(8, 1)]]
        with patch.object(s, "account", return_value=10), patch.object(
            s, "details", return_value={8: m}
        ), patch.object(s, "liked", side_effect=[set(), set(), {8}, {8}]), patch.object(
            s, "api", return_value={"code": 200}
        ) as api, patch.object(
            s.time, "sleep"
        ):
            self.assertRaises(ValueError, s.sync, out, 12, True)
            self.assertEqual(s.sync(out, 10, True)["added"], [8])
            self.assertEqual(s.sync(out, 10, True)["added"], [])
            api.assert_called_once()
            self.assertEqual(api.call_args.args[1]["like"], "true")

    def test_fail_closed(self):
        with patch.object(s, "account", return_value=10), patch.object(
            s, "details", return_value={8: m}
        ), patch.object(s, "liked", return_value=set()), patch.object(
            s, "api", return_value={"code": 200}
        ) as api, patch.object(
            s.time, "sleep"
        ):
            s.sync(out, 10)
            api.assert_not_called()
            self.assertRaises(ValueError, s.sync, out, 10, True)
            api.assert_called_once()

    def test_already_liked_edition(self):
        alternate = dict(m, id=10, album="Single")
        data = [dict(out[0], candidates=[alternate, m])]
        with tempfile.TemporaryDirectory() as d, patch.object(
            s, "account", return_value=10
        ), patch.object(s, "liked", return_value={10}), patch.object(s, "api") as api:
            s.reconcile(data, 10, Path(d) / "plan")
            self.assertEqual(data[0]["status"], "existing")
            self.assertEqual(s.sync(data, 10, True)["added"], [])
            api.assert_not_called()

    def test_rate_limit(self):
        with patch.object(s, "api", return_value={"code": 405}) as api:
            self.assertRaisesRegex(ValueError, "405", s.search, "track")
            api.assert_called_once()

    def test_cloudsearch(self):
        song = dict(
            id=8,
            name="Song",
            ar=[dict(name="Singer")],
            al=dict(name="Album"),
            dt=201000,
        )
        with patch.object(
            s, "api", return_value={"code": 200, "result": {"songs": [song]}}
        ):
            self.assertEqual(s.search("Song"), [m])

    def test_removed_existing(self):
        with patch.object(s, "account", return_value=10), patch.object(
            s, "liked", return_value=set()
        ), patch.object(s, "api") as api:
            self.assertRaises(
                ValueError, s.sync, [dict(out[0], status="existing")], 10, True
            )
            api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
