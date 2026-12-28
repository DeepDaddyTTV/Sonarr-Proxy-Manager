import copy
import http.client
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import usenet_feeds
from nyaa_proxy_runtime_patch import install
from proxy_integrations import IntegrationStore, field_value

NZB = f"{{{usenet_feeds.NEWZNAB_NS}}}attr"
FEED = {"id": "usenet", "name": "Sonarr Proxy Usenet", "protocol": "usenet", "mode": "both", "enabled": True,
        "sourceIds": ["alt", "geek"], "tvCategories": [5040], "skipAnimeSeasons": True, "dropOtherSeasons": True}
SHOW = {"title": "Night Shift", "tvdbId": 100, "tags": [], "seriesType": "standard",
        "alternateTitles": [{"title": "Night Shift Returns", "sceneSeasonNumber": 2}]}
ANIME = {"title": "My Anime", "tvdbId": 200, "tags": [7], "seriesType": "standard"}


def item(title, number):
    return (f'<item><title>{title}</title><guid isPermaLink="true">https://indexer/{number}</guid>'
            f'<link>http://prowlarr/1/download?apikey=k&amp;link={number}</link><prowlarrindexer id="1">Alt</prowlarrindexer>'
            f'<enclosure url="http://prowlarr/1/download?apikey=k&amp;link={number}" length="123" type="application/x-nzb"/>'
            '<newznab:attr name="category" value="5040"/><newznab:attr name="grabs" value="9"/>'
            '<newznab:attr name="usenetdate" value="Sat, 26 Dec 2026 10:00:00 GMT"/></item>')


class UsenetHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calls = []
        cls.titles_by_source = {}
        cls.failing = set()

        class Upstream(BaseHTTPRequestHandler):
            def do_GET(self):
                parts = urllib.parse.urlsplit(self.path)
                source = parts.path.split("/")[1]
                query = dict(urllib.parse.parse_qsl(parts.query))
                cls.calls.append((source, query))
                if source in cls.failing:
                    self.send_error(500)
                    return
                start = int(query["offset"])
                titles = cls.titles_by_source.get(source, [])[start:start + int(query["limit"])]
                body = ('<rss xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel>'
                        + "".join(item(title, f"{source}-{start + index}") for index, title in enumerate(titles))
                        + "</channel></rss>").encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        cls.upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.upstream.server_port}"
        spec = importlib.util.spec_from_file_location("isolated_usenet_proxy", Path(__file__).with_name("nyaa_season_proxy.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        cls.sources = [
            {"id": "alt", "name": "Alt", "type": "newznab", "url": f"{base}/alt/api", "api_key": "upstream-key", "tvSearchParams": ["q", "season", "ep", "tvdbId"]},
            {"id": "geek", "name": "Geek", "type": "newznab", "url": f"{base}/geek/api", "api_key": "upstream-key", "tvSearchParams": ["q", "season", "ep"]},
        ]
        module.configured_indexers = lambda: cls.sources
        module.fetch_sonarr_series = lambda tvdb_id="", fresh=False: cls.library()
        cls.library = staticmethod(lambda: [SHOW, ANIME])
        cls.feed = copy.deepcopy(FEED)
        cls.rules = {"customRules": []}
        install(module, feeds_provider=lambda: [cls.feed], feed_rules_provider=lambda _id: cls.rules, feed_key_provider=lambda: "key")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for server in (cls.server, cls.upstream):
            server.shutdown()
            server.server_close()
        sys.modules.pop("isolated_usenet_proxy", None)

    def setUp(self):
        usenet_feeds.clear_cache()
        self.calls.clear()
        self.failing.clear()
        self.titles_by_source.clear()
        type(self).feed = {**copy.deepcopy(FEED), "animeTagId": 7}
        type(self).rules = {"customRules": []}

    def request(self, query):
        client = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        client.request("GET", f"/feeds/usenet/api?apikey=key&{query}")
        response = client.getresponse()
        result = response.status, response.read()
        client.close()
        return result

    def items(self, query):
        status, body = self.request(query)
        self.assertEqual(status, 200)
        return ET.fromstring(body).findall("./channel/item")

    def titles(self, query):
        return [value.findtext("title") for value in self.items(query)]

    def test_anime_season_searches_never_reach_the_indexers(self):
        self.titles_by_source["alt"] = ["My.Anime.S01.1080p"]
        self.assertEqual(self.titles("t=tvsearch&tvdbid=200&season=1&cat=5000,5070"), [])
        self.assertEqual(self.titles("t=tvsearch&q=My+Anime&season=1&cat=5000,5070"), [])
        self.assertEqual(self.calls, [])

    def test_anime_episodes_and_tv_searches_pass_through(self):
        self.titles_by_source["alt"] = ["My.Anime.S01E02.1080p"]
        self.assertEqual(self.titles("t=tvsearch&tvdbid=200&season=1&ep=2"), ["My.Anime.S01E02.1080p"])
        self.titles_by_source["alt"] = ["Night.Shift.S02.1080p", "Night.Shift.S02E03.1080p"]
        self.assertEqual(len(self.titles("t=tvsearch&tvdbid=100&season=2")), 2)

    def test_skipping_can_be_turned_off(self):
        self.feed["skipAnimeSeasons"] = False
        self.titles_by_source["alt"] = ["My.Anime.S01.1080p"]
        self.assertEqual(self.titles("t=tvsearch&tvdbid=200&season=1"), ["My.Anime.S01.1080p"])

    def test_series_type_marks_anime_only_without_a_tag(self):
        self.assertFalse(usenet_feeds.is_anime([{"seriesType": "anime", "tags": []}], 7))
        self.assertTrue(usenet_feeds.is_anime([{"seriesType": "anime"}], None))
        self.assertFalse(usenet_feeds.is_anime([], None))

    def test_other_seasons_are_removed_but_unclear_titles_stay(self):
        titles = ["Night.Shift.S01.1080p", "Night.Shift.S02.1080p", "Night.Shift.S03E01.720p", "Night.Shift.S02E04.720p",
                  "Night.Shift.S01-S03.Complete", "Night.Shift.Complete.1080p", "Night.Shift.2024.05.06.720p", "Night.Shift.Returns.S01.1080p"]
        self.titles_by_source["alt"] = titles
        kept = [titles[index] for index in (1, 3, 4, 5, 6, 7)]
        self.assertEqual(self.titles("t=tvsearch&tvdbid=100&season=2"), kept)
        self.feed["dropOtherSeasons"] = False
        self.assertEqual(self.titles("t=tvsearch&tvdbid=100&season=2"), titles)

    def test_items_keep_their_download_link_and_attributes(self):
        self.titles_by_source["alt"] = ["Night.Shift.S02E04.720p"]
        [found] = self.items("t=tvsearch&tvdbid=100&season=2&ep=4")
        self.assertEqual(found.find("enclosure").get("type"), "application/x-nzb")
        self.assertEqual(found.find("enclosure").get("url"), "http://prowlarr/1/download?apikey=k&link=alt-0")
        self.assertEqual({value.get("name"): value.get("value") for value in found.findall(NZB)},
                         {"category": "5040", "grabs": "9", "usenetdate": "Sat, 26 Dec 2026 10:00:00 GMT"})
        self.assertEqual(found.findtext("guid"), "https://indexer/alt-0")

    def test_each_source_gets_a_request_it_supports(self):
        self.titles("t=tvsearch&tvdbid=100&season=2&ep=4&cat=5000,5070")
        calls = dict(self.calls)
        self.assertEqual((calls["alt"]["tvdbid"], calls["alt"]["season"], calls["alt"]["ep"], calls["alt"]["cat"]), ("100", "2", "4", "5000,5070"))
        self.assertNotIn("q", calls["alt"])
        self.assertEqual(calls["geek"]["q"], "Night Shift")
        self.assertNotIn("tvdbid", calls["geek"])
        text_only = dict(usenet_feeds.source_parameters({"tvSearchParams": []}, {"t": "tvsearch", "tvdbid": "100", "season": "2", "ep": "4"}, "Night Shift"))
        self.assertEqual((text_only["t"], text_only["q"]), ("search", "Night Shift S02E04"))

    def test_only_one_show_id_is_sent(self):
        source = {"tvSearchParams": ["q", "season", "ep", "tvdbId", "imdbId"]}
        both = dict(usenet_feeds.source_parameters(source, {"t": "tvsearch", "tvdbid": "100", "imdbid": "tt1", "season": "2"}, "Night Shift"))
        self.assertEqual(both.get("tvdbid"), "100")
        self.assertNotIn("imdbid", both)
        imdb_only = dict(usenet_feeds.source_parameters(source, {"t": "tvsearch", "imdbid": "tt1", "season": "2"}, "Night Shift"))
        self.assertEqual(imdb_only.get("imdbid"), "tt1")

    def test_paging_covers_every_result_once(self):
        self.titles_by_source["alt"] = [f"Night.Shift.S02E{number:03d}" for number in range(250)]
        self.titles_by_source["geek"] = ["Night.Shift.S02.720p"]
        found = [title for offset in (0, 100, 200) for title in self.titles(f"t=tvsearch&tvdbid=100&season=2&offset={offset}&limit=100")]
        self.assertEqual(len(found), 251)
        self.assertEqual(len(set(found)), 251)
        self.assertEqual([query["offset"] for source, query in self.calls if source == "alt"], ["0", "100", "200"])

    def test_newest_releases_ask_for_one_page(self):
        self.titles_by_source["alt"] = [f"Show.S01E{number:03d}" for number in range(250)]
        self.assertEqual(len(self.titles("t=tvsearch&cat=5000&offset=0&limit=100")), 100)
        self.assertEqual(len([call for call in self.calls if call[0] == "alt"]), 1)

    def test_one_failed_source_is_tolerated_and_two_are_reported(self):
        self.titles_by_source["alt"] = ["Night.Shift.S02E04.720p"]
        self.failing.add("geek")
        self.assertEqual(len(self.titles("t=tvsearch&tvdbid=100&season=2&ep=4")), 1)
        usenet_feeds.clear_cache()
        self.failing.add("alt")
        self.assertEqual(self.request("t=tvsearch&tvdbid=100&season=2&ep=4")[0], 503)

    def test_search_continues_when_sonarr_is_unavailable(self):
        def unavailable():
            raise OSError("down")
        self.titles_by_source["alt"] = ["My.Anime.S01.1080p"]
        with patch.object(type(self), "library", staticmethod(unavailable)):
            self.assertEqual(self.titles("t=tvsearch&tvdbid=200&season=1"), ["My.Anime.S01.1080p"])

    def test_custom_rules_apply_without_changing_cached_results(self):
        self.titles_by_source["alt"] = ["Night.Shift.S02E04.CAM", "Night.Shift.S02E04.720p", "Night.Shift.S02E04.1080p"]
        type(self).rules = {"customRules": [{"match": "CAM", "action": "exclude"}, {"match": "1080p", "action": "prefer"},
                                            {"match": "720p", "action": "annotate", "value": "Small"}]}
        query = "t=tvsearch&tvdbid=100&season=2&ep=4"
        self.assertEqual(self.titles(query), ["Night.Shift.S02E04.1080p", "Night.Shift.S02E04.720p [Small]"])
        type(self).rules = {"customRules": []}
        self.assertEqual(self.titles(query), self.titles_by_source["alt"])

    def test_capabilities_and_bad_categories(self):
        root = ET.fromstring(self.request("t=caps")[1])
        self.assertEqual(root.find("server").get("title"), "Sonarr Proxy Usenet")
        self.assertIn("5070", {value.get("id") for value in root.iter("subcat")})
        self.assertEqual(self.request("t=tvsearch&cat=abc")[0], 400)


class UsenetConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {key: "" for key in (
            "PROWLARR_URL", "PROWLARR_API_KEY", "SONARR_URL", "SONARR_API_KEY", "PROXY_PUBLIC_URL", "PROXY_API_KEY", "PROXY_FEEDS_JSON", "SONARR_ANIME_TAG", "SONARR_TV_TAG")})
        self.env.start()
        self.store = IntegrationStore(Path(self.folder.name) / "integrations.json", lambda: [{"id": "nyaa", "name": "Nyaa", "type": "nyaa"}])
        self.store.save_settings({"connections": {
            "prowlarr": {"url": "http://prowlarr:9696", "apiKey": "private-one"},
            "sonarr": {"url": "http://sonarr:8989", "apiKey": "private-two"},
            "proxy": {"url": "http://proxy:8787", "apiKey": "private-three"}}})
        with patch("proxy_integrations.api_request", return_value=[
                {"id": 1, "name": "LimeTorrents", "protocol": "torrent"}, {"id": 5, "name": "altHUB", "protocol": "usenet"}]):
            self.public = self.store.discover()

    def tearDown(self):
        self.env.stop()
        self.folder.cleanup()

    def feed(self, **changes):
        return {"id": "usenet", "name": "Sonarr Proxy Usenet", "protocol": "usenet", "sourceIds": ["prowlarr-5"], **changes}

    def test_discovery_labels_usenet_sources(self):
        self.assertEqual({value["id"]: value["protocol"] for value in self.public}, {"nyaa": "torrent", "prowlarr-1": "torrent", "prowlarr-5": "usenet"})
        self.assertEqual(self.store.sources()[2]["type"], "newznab")
        self.assertNotIn("private-", json.dumps(self.public))

    def test_a_feed_holds_one_kind_of_source_and_keeps_its_type(self):
        [saved] = self.store.save_feeds([self.feed()])
        self.assertEqual((saved["mode"], saved["skipAnimeSeasons"], saved["dropOtherSeasons"]), ("both", True, True))
        for invalid in (self.feed(sourceIds=["prowlarr-5", "prowlarr-1"]), self.feed(skipAnimeSeasons="yes"), self.feed(protocol="other"),
                        {"id": "usenet", "name": "Changed", "mode": "tv", "sourceIds": ["prowlarr-1"]},
                        {"id": "lime", "name": "Lime", "mode": "tv", "sourceIds": ["prowlarr-5"]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.save_feeds([invalid])

    def test_sync_creates_an_untagged_newznab_entry(self):
        self.store.save_feeds([self.feed()])
        names = ("baseUrl", "apiPath", "apiKey", "categories", "animeCategories", "animeStandardFormatSearch", "additionalParameters")
        schemas = [{"implementation": name, "fields": [{"name": field, "value": ""} for field in names]} for name in ("Torznab", "Newznab")]
        entries = []

        def fake_api(_base, _key, path, method="GET", payload=None):
            if path.endswith("/schema"):
                return schemas
            if method == "GET":
                return copy.deepcopy(entries)
            entries[:] = [{**copy.deepcopy(payload), "id": 11}]
            return entries[0]

        with patch("proxy_integrations.api_request", side_effect=fake_api), patch.object(self.store, "routing_tags", return_value={"animeTagId": 7, "tvTagId": 8}):
            self.assertEqual(self.store.sync_sonarr()["entries"][0]["action"], "created")
            self.assertEqual((entries[0]["implementation"], entries[0]["tags"], entries[0]["enableRss"]), ("Newznab", [], False))
            self.assertEqual(field_value(entries[0], "categories"), [5000, 5070])
            self.assertEqual(self.store.sync_sonarr()["entries"][0]["action"], "updated")
            self.store.save_feeds([])
            self.assertEqual(self.store.sync_sonarr()["entries"][0]["action"], "disabled")
        self.assertFalse(entries[0]["enableInteractiveSearch"])


if __name__ == "__main__":
    unittest.main()
