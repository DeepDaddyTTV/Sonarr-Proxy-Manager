import time
import unittest
import urllib.parse
from unittest.mock import patch
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace as dataclass_replace
from types import SimpleNamespace

import nyaa_proxy_runtime_patch as proxy
import nyaa_season_proxy as base_proxy


FIXTURES = [
    (
        "[EMBER] The Duke of Death and His Maid (2021) (Season 1) [BDRip] [1080p Dual Audio HEVC 10 bits DD] (Shinigami Bocchan to Kuro Maid) (Batch)",
        1,
        "[EMBER] The Duke of Death and His Maid S01 [BDRip] [1080p Dual Audio HEVC 10 bits DD] (Shinigami Bocchan to Kuro Maid) (Batch) [Japanese English]",
        "pack",
    ),
    (
        "[EMBER] The Duke of Death and His Maid (2021) (Season 1) [1080p] [Dual Audio HEVC WEBRip] (Shinigami Bocchan to Kuro Maid) (Batch)",
        1,
        "[EMBER] The Duke of Death and His Maid S01 [1080p] [Dual Audio HEVC WEBRip] (Shinigami Bocchan to Kuro Maid) (Batch) [Japanese English]",
        "pack",
    ),
    (
        "[EMBER] The Duke of Death and His Maid (2023) (Season 2) [1080p] [Dual Audio HEVC WEBRip] (Shinigami Bocchan to Kuro Maid 2nd Season) (Batch)",
        2,
        "[EMBER] The Duke of Death and His Maid S02 [1080p] [Dual Audio HEVC WEBRip] (Shinigami Bocchan to Kuro Maid 2nd Season) (Batch) [Japanese English]",
        "pack",
    ),
    (
        "[EMBER] Shinigami Bocchan to Kuro Maid (2023) (Season 2) [1080p] [HEVC WEBRip] (The Duke of Death and His Maid Season 2) (Batch)",
        2,
        "[EMBER] Shinigami Bocchan to Kuro Maid S02 [1080p] [HEVC WEBRip] (The Duke of Death and His Maid Season 2) (Batch)",
        "pack",
    ),
    (
        "[EMBER] Shinigami Bocchan to Kuro Maid (2024) (Season 3) [1080p] [HEVC WEBRip] (The Duke of Death and His Maid Season 3) (Batch)",
        3,
        "[EMBER] Shinigami Bocchan to Kuro Maid S03 [1080p] [HEVC WEBRip] (The Duke of Death and His Maid Season 3) (Batch)",
        "pack",
    ),
    (
        "[Nobody] The Duke of Death and His Maid - Season 3 (Shinigami Bocchan to Kuro Maid) [DUAL AUDIO][CR WEB-DL][1080p]",
        3,
        "[Nobody] The Duke of Death and His Maid - S03 (Shinigami Bocchan to Kuro Maid) [DUAL AUDIO][CR WEB-DL][1080p] [Japanese English]",
        "pack",
    ),
    (
        "[DKB] Shinigami Bocchan to Kuro Maid - (Season 01) [1080p][HEVC x265 10bit][Multi-Subs][batch]",
        1,
        "[DKB] Shinigami Bocchan to Kuro Maid - S01 [1080p][HEVC x265 10bit][Multi-Subs][batch]",
        "pack",
    ),
    ("[SubsPlease] Shinigami Bocchan to Kuro Maid S01", 1, "[SubsPlease] Shinigami Bocchan to Kuro Maid S01", "pack"),
    (
        "[Erai-raws] Shinigami Bocchan to Kuro Maid 2nd Season - 01 ~ 12 [1080p][BATCH][Multiple Subtitle] [ENG][POR-BR][SPA-LA][SPA][ARA][FRE][GER][ITA][RUS]",
        2,
        "[Erai-raws] Shinigami Bocchan to Kuro Maid S02 [1080p][BATCH][Multiple Subtitle] [ENG][POR-BR][SPA-LA][SPA][ARA][FRE][GER][ITA][RUS]",
        "pack",
    ),
    (
        "[Erai-raws] Shinigami Bocchan to Kuro Maid 3rd Season - 01 [1080p][HEVC][Multiple Subtitle] [ENG][POR-BR][SPA-LA][SPA][ARA][FRE][GER][ITA][RUS]",
        3,
        "[Erai-raws] Shinigami Bocchan to Kuro Maid S03E01 [1080p][HEVC][Multiple Subtitle] [ENG][POR-BR][SPA-LA][SPA][ARA][FRE][GER][ITA][RUS]",
        "episode",
    ),
    (
        "[ASW] Shinigami Bocchan to Kuro Maid [1080p HEVC x265 10Bit][AAC] (Batch)",
        1,
        "[ASW] Shinigami Bocchan to Kuro Maid [1080p HEVC x265 10Bit][AAC] (Batch)",
        "unknown",
    ),
]


class ProxyFixtureTests(unittest.TestCase):
    def test_handoff_fixtures(self):
        for original, requested_season, expected, expected_kind in FIXTURES:
            with self.subTest(original=original):
                parsed = proxy.parse_release_title(original, requested_season)
                self.assertEqual(parsed.kind, expected_kind)
                self.assertEqual(proxy.rewrite_title(original, parsed), expected)

    def test_years_resolution_and_bit_depth_are_not_seasons(self):
        titles = [
            "[Group] Show (2021) [1080p HEVC 10 bits]",
            "[Group] Show 2023 1080p",
            "[Group] Show (2024) [2160p]",
        ]
        for title in titles:
            with self.subTest(title=title):
                parsed = proxy.parse_release_title(title, 1)
                self.assertIsNone(parsed.season)
                self.assertIsNone(parsed.episode_start)

    def test_episode_fallback_uses_requested_season(self):
        title = "[Anime Time] Welcome to Japan, Ms Elf! - 01 [1080p]"
        parsed = proxy.parse_release_title(title, 1)
        self.assertEqual(parsed.kind, "episode")
        self.assertEqual(proxy.rewrite_title(title, parsed), "[Anime Time] Welcome to Japan, Ms Elf! S01E01 [1080p]")

    def test_tv_episode_notations_are_not_season_packs(self):
        for title in ("Scissione 1x02 Half Loop ITA ENG 2160p", "Show Season 1 Episode 02 1080p", "Show E02 1080p"):
            with self.subTest(title=title):
                parsed = proxy.parse_release_title(title, 1)
                self.assertEqual((parsed.kind, parsed.season, parsed.episode_start), ("episode", 1, 2))
        parsed = proxy.parse_release_title("Show 1x02-1x04 1080p", 1)
        self.assertEqual((parsed.kind, parsed.episode_start, parsed.episode_end), ("range", 2, 4))

    def test_release_notations(self):
        cases = [
            # title, requested season, kind, season, first episode, rewritten title
            ("Show - S01 - 1080p (Batch)", 1, "pack", 1, None, "Show - S01 - 1080p (Batch)"),
            ("Show Season 2 - 2160p", 2, "pack", 2, None, "Show S02 - 2160p"),
            ("Show - 01v2 (1080p)", 1, "episode", 1, 1, "Show S01E01v2 (1080p)"),
            ("Show S01E01v2 1080p", 1, "episode", 1, 1, "Show S01E01v2 1080p"),
            ("Show - 01.mkv", 1, "episode", 1, 1, "Show S01E01.mkv"),
            ("One Piece - 1071 (1080p)", 1, "episode", 1, 1071, "One Piece S01E1071 (1080p)"),
            ("Show S01E1071", 1, "episode", 1, 1071, "Show S01E1071"),
            ("Show S01E01E02 1080p", 1, "range", 1, 1, "Show S01E01E02 1080p"),
            ("Show S01E05-07 1080p", 1, "range", 1, 5, "Show S01E05-07 1080p"),
            ("Show S01E05 - 100 Years 1080p", 1, "episode", 1, 5, "Show S01E05 - 100 Years 1080p"),
            ("Show S01 - 10bit", 1, "pack", 1, None, "Show S01 - 10bit"),
            ("Show - 12.5 [1080p]", 1, "episode", None, None, "Show - 12.5 [1080p]"),
        ]
        for title, requested, kind, season, episode, rewritten in cases:
            with self.subTest(title=title):
                parsed = proxy.parse_release_title(title, requested)
                self.assertEqual((parsed.kind, parsed.season, parsed.episode_start), (kind, season, episode))
                self.assertEqual(proxy.rewrite_title(title, parsed), rewritten)

    def test_unstated_season_is_only_assumed_to_be_the_first(self):
        for requested in (0, 2):
            title = "[Group] Show - 01 (1080p)"
            parsed = proxy.parse_release_title(title, requested)
            self.assertIsNone(parsed.season)
            self.assertEqual(proxy.rewrite_title(title, parsed), title)
        parsed = proxy.parse_release_title("[Group] Show Final Arc - 01", 2, infer_season=True)
        self.assertEqual((parsed.season, parsed.episode_start), (2, 1))

    def test_multi_season_packs_cover_every_named_season(self):
        for title in ("Show S01-S03 1080p", "Show S01+S02+S03 (Batch)", "Show Seasons 1-3", "Show Season 1 & Season 3"):
            with self.subTest(title=title):
                parsed = proxy.parse_release_title(title, 2)
                self.assertEqual(parsed.kind, "pack")
                self.assertEqual([parsed.covers_season(season) for season in (0, 1, 2, 3, 4)], [False, True, True, True, False])
                self.assertEqual(proxy.rewrite_title(title, parsed), title)

    def test_seasons_listed_with_plus_signs_are_a_multi_season_pack(self):
        for title in ("[Group] Show (S01+2+3) [BDRip]", "Show S01+02+03 + OVA", "Show S01-02+03 [Dual Audio]"):
            with self.subTest(title=title):
                parsed = proxy.parse_release_title(title, 2)
                self.assertEqual((parsed.kind, parsed.season, parsed.season_end), ("pack", 1, 3))
                self.assertEqual(proxy.rewrite_title(title, parsed, dual_audio=False), title)
        for title in ("Show S01+2 OVAs", "Show S01 + OVA", "Show S02+01"):
            with self.subTest(title=title):
                self.assertIsNone(proxy.parse_release_title(title, 1).season_end)

    def test_title_keys_match_the_spelling_sonarr_sends(self):
        for title, sent in (
            ("As a Reincarnated Aristocrat, I'll Use My Appraisal Skill to Rise in the World", "As a Reincarnated Aristocrat Ill Use My Appraisal Skill to Rise in the World"),
            ("The Duke of Death and His Maid", "Duke of Death and His Maid"),
            ("Frieren: Beyond Journey\u2019s End", "Frieren Beyond Journeys End"),
            ("Spice & Wolf", "Spice and Wolf"), ("Pok\u00e9mon", "Pokemon"), ("Dr. Stone", "Dr Stone"),
        ):
            with self.subTest(title=title):
                self.assertEqual(proxy.title_key(title), proxy.title_key(sent))

    def test_anime_queries_leave_out_words_with_varying_spelling(self):
        self.assertEqual(proxy.broad_terms("As a Reincarnated Aristocrat, I'll Use My Appraisal Skill to Rise in the World"),
                         ["As a Reincarnated Aristocrat Use My Appraisal Skill"])
        self.assertEqual(proxy.broad_terms("Hell's Paradise"), ["Hells Paradise", "Hell's Paradise"])
        self.assertEqual(proxy.broad_terms("ガンダム"), ["ガンダム"])

    def test_season_query_variants_include_unpadded_and_ordinal_forms(self):
        variants = proxy.search_variants("The Duke of Death and His Maid", 2, None)
        self.assertIn("The Duke of Death and His Maid Season 2", variants)
        self.assertIn("The Duke of Death and His Maid 2nd Season", variants)
        self.assertLessEqual(len(variants), 12)

    def test_dual_audio_titles_declare_japanese_and_english(self):
        title = "[EMBER] Show S01 [1080p Dual Audio HEVC] (Batch)"
        self.assertEqual(
            proxy.add_dual_audio_language_tokens(title),
            "[EMBER] Show S01 [1080p Dual Audio HEVC] (Batch) [Japanese English]",
        )
        self.assertEqual(
            proxy.add_dual_audio_language_tokens("Show S01 [Japanese English] [Dual Audio]"),
            "Show S01 [Japanese English] [Dual Audio]",
        )

    def test_dual_audio_feed_items_get_both_torznab_languages(self):
        feed = (
            b'<rss xmlns:torznab="http://torznab.com/schemas/2015/feed">'
            b'<channel><item><title>Show S01 [Dual Audio]</title>'
            b'<torznab:attr name="category" value="5070" /></item>'
            b'<item><title>Show S01 [English Dub]</title></item></channel></rss>'
        )
        root = ET.fromstring(proxy.add_torznab_language_attributes(feed))
        items = root.findall("./channel/item")
        attrs = items[0].findall("{http://torznab.com/schemas/2015/feed}attr")
        self.assertEqual(
            {(attr.get("name"), attr.get("value")) for attr in attrs},
            {("category", "5070"), ("language", "Japanese"), ("language", "English")},
        )
        self.assertEqual(items[1].findall("{http://torznab.com/schemas/2015/feed}attr"), [])

    def test_capabilities_advertise_regular_tv_and_anime_categories(self):
        root = ET.fromstring(base_proxy.caps_xml())
        categories = {
            category.get("id")
            for category in root.findall("./categories/category")
        }
        categories.update(
            subcat.get("id")
            for subcat in root.findall("./categories/category/subcat")
        )
        self.assertTrue({"5000", "5070"}.issubset(categories))

    def test_episode_ranges_are_not_misclassified_as_single_episodes(self):
        title = "[Judas] My Show S01E01-E12 [1080p]"
        parsed = proxy.parse_release_title(title, 1)
        self.assertEqual(parsed.kind, "pack")
        self.assertEqual(parsed.episode_start, 1)
        self.assertEqual(parsed.episode_end, 12)
        self.assertEqual(proxy.rewrite_title(title, parsed), "[Judas] My Show S01 [1080p]")

    def test_torznab_upstream_items_preserve_download_metadata(self):
        source = {
            "id": "prowlarr-3", "name": "Example Tracker", "url": "http://tracker.example/api",
            "api_key": "secret", "categories": ["5000", "5070"], "type": "torznab",
        }
        payload = b'''<rss xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel>
          <item><title>[Judas] Show S01E02 [Dual Audio]</title><guid>https://tracker.example/view/123</guid>
          <link>https://tracker.example/download/123.torrent</link><pubDate>Mon, 01 Jun 2026 12:00:00 +0000</pubDate>
          <enclosure url="https://tracker.example/download/123.torrent" length="1536" />
          <torznab:attr name="category" value="5070" /><torznab:attr name="seeders" value="12" />
          <torznab:attr name="peers" value="17" /><torznab:attr name="grabs" value="40" />
          <torznab:attr name="infohash" value="0123456789abcdef" /></item>
        </channel></rss>'''

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return payload

        with patch.object(base_proxy, "configured_indexers", return_value=[source]), patch.object(base_proxy.urllib.request, "urlopen", return_value=Response()) as open_url:
            found = base_proxy.fetch_torznab("Show S01E02", "prowlarr-3", "1", "2")

        self.assertEqual(len(found), 1)
        release = found[0]
        self.assertEqual(release.indexer_id, "prowlarr-3")
        self.assertEqual(release.indexer_name, "Example Tracker")
        self.assertEqual(release.download_url, "https://tracker.example/download/123.torrent")
        self.assertEqual((release.seeders, release.leechers, release.downloads), (12, 5, 40))
        self.assertEqual(release.size_bytes, 1536)
        self.assertEqual(release.guid, "prowlarr-3:https://tracker.example/view/123")
        feed = ET.fromstring(base_proxy.feed_xml(found, "http://proxy.example/api"))
        feed_item = feed.find("./channel/item")
        self.assertEqual(
            feed_item.find("{http://torznab.com/schemas/2015/feed}attr").get("value"),
            "5070",
        )
        request_url = open_url.call_args.args[0].full_url
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(request_url).query)
        self.assertEqual(params["apikey"], ["secret"])
        self.assertEqual(params["cat"], ["5000,5070"])
        self.assertEqual(params["season"], ["1"])
        self.assertEqual(params["ep"], ["2"])
        self.assertNotIn("secret", repr(release))


class RuntimeCollectionTests(unittest.TestCase):
    @staticmethod
    def make_module(releases, rules):
        @dataclass(frozen=True)
        class FakeRelease:
            title: str
            normalized_title: str
            guid: str
            seeders: int
            download_url: str = "https://nyaa.example/download.torrent"
            indexer_id: str = "nyaa"
            indexer_name: str = "Nyaa"

            @property
            def magnet_url(self):
                return "magnet:?xt=urn:btih:fake"

            @property
            def preferred_download_url(self):
                return self.magnet_url or self.download_url

        class FakeHandler:
            def do_GET(self):
                pass

        def to_feed(items, _url):
            root = ET.Element("rss")
            channel = ET.SubElement(root, "channel")
            for release in items:
                item = ET.SubElement(channel, "item")
                ET.SubElement(item, "title").text = release.normalized_title
            return ET.tostring(root)

        return SimpleNamespace(
            REQUEST_TIMEOUT_SECONDS=20,
            Release=FakeRelease,
            Handler=FakeHandler,
            feed_xml=to_feed,
            query_bases=lambda _params, _season, _series=None: ["My Show"],
            fetch_nyaa=lambda _query: releases,
            fetch_torznab=lambda *_args: [],
            configured_indexers=lambda: [{"id": "nyaa", "name": "Nyaa"}],
            first=lambda _params, _key, default="": default,
            parse_season=lambda value: int(value) if value and str(value).isdigit() else None,
            fetch_sonarr_series=lambda _tvdb_id="", **_options: [],
            caps_xml=lambda: b"",
        )

    @staticmethod
    def release(title, seeders):
        return RuntimeCollectionTests.make_module([], SimpleNamespace).Release(
            title=title,
            normalized_title=title,
            guid=title,
            seeders=seeders,
        )

    def test_a_different_show_with_the_same_title_words_is_rejected(self):
        wrong = [
            "[EMBER] The World's Finest Assassin Gets Reincarnated in Another World as an Aristocrat S01E01 [1080p]",
            "[SubsPlease] Sekai Saikou no Ansatsusha, Isekai Kizoku ni Tensei suru - 01 (1080p).mkv",
        ]
        right = [
            "[EMBER] As a Reincarnated Aristocrat, I'll Use My Appraisal Skill to Rise in the World S01E01 [1080p]",
            "[SubsPlease] Tensei Kizoku, Kantei Skill de Nariagaru - 01 (1080p).mkv",
        ]
        rules = {"defaults": {}, "customRules": []}
        module = self.make_module([self.release(title, 1) for title in wrong + right], rules)
        proxy.install(module, lambda: rules)
        found = module._proxy_collect(["As a Reincarnated Aristocrat", "Tensei Kizoku"], "1", "1", None)
        self.assertEqual({item.title for item in found}, set(right))

    def test_title_words_may_be_split_by_numbering_and_small_words(self):
        for release, title in (
            ("Attack on Titan S04 The Final Season - 05 [1080p]", "Attack on Titan: The Final Season"),
            ("Spice and Wolf (2024) - Merchant Meets the Wise Wolf - 01", "Spice & Wolf: Merchant Meets the Wise Wolf"),
            ("[Group] Mob Psycho 100 II - 01", "Mob Psycho 100"),
            ("Bleach.S17E01.Thousand-Year.Blood.War.1080p", "Bleach: Thousand-Year Blood War"),
            ("[Group] Re Zero kara Hajimeru (Re:ZERO -Starting Life in Another World-) - 01", "Re:ZERO -Starting Life in Another World-"),
            ("Marvels.Agents.of.S.H.I.E.L.D.S01E01", "Marvel's Agents of S.H.I.E.L.D."),
        ):
            with self.subTest(release=release):
                self.assertTrue(proxy.contains_title(release, title))
        self.assertFalse(proxy.contains_title("Titan Attack - 01", "Attack on Titan"))

    def test_full_nyaa_page_is_narrowed_with_combined_searches(self):
        page = [self.release(f"[Group {number}] My Show S02E09", number) for number in range(75)]
        pack, single = self.release("[Judas] My Show S01", 1), self.release("[Judas] My Show S01E02", 1)
        season_terms = ["My Show (S01|S1) -S01E*", "My Show (Batch|Complete|S01E01)", "My Show ((Season 1)|(1st Season)) -S01E*"]
        episode_term = "My Show (S01E02|1x02|E02|02)"
        rules = {"defaults": {}, "customRules": []}
        for episode, narrow_page, wanted, expected in (
            (None, [pack], pack, season_terms),
            (None, page + [pack], pack, season_terms + ["My Show Season 1", "My Show Season 01", "My Show S01", "My Show S1"]),
            ("2", [single], single, [episode_term]),
            ("2", page + [single], single, [episode_term, "My Show S01E02", "My Show 02", "My Show E02"]),
        ):
            with self.subTest(episode=episode, results=len(narrow_page)):
                module = self.make_module([], rules)
                searched = []

                def fetch(query):
                    searched.append(query)
                    return page if query == "My Show" else narrow_page

                module.fetch_nyaa = fetch
                proxy.install(module, lambda: rules)
                found = module._proxy_collect(["My Show"], "1", episode, None)
                self.assertEqual([item.title for item in found], [wanted.title])
                self.assertCountEqual(searched, ["My Show", *expected])

    def test_episode_and_season_scans_stay_separate(self):
        releases = [
            self.release("[Judas] My Show S01", 100),
            self.release("[Judas] My Show S01E02", 80),
            self.release("[Judas] My Show S01E01-E12 [Batch]", 70),
            self.release("[Judas] My Show S02E02", 60),
        ]
        rules = {"defaults": {"query-expansion": {"enabled": False}}, "customRules": []}
        module = self.make_module(releases, rules)
        proxy.install(module, lambda: rules)

        episode_results = module._proxy_collect(["My Show"], "1", "2", None)
        self.assertEqual([item.title for item in episode_results], ["[Judas] My Show S01E02"])

        season_results = module._proxy_collect(["My Show"], "1", None, None)
        self.assertEqual(
            {item.title for item in season_results},
            {"[Judas] My Show S01", "[Judas] My Show S01E01-E12 [Batch]"},
        )
        self.assertTrue(all("S01E" not in item.normalized_title for item in season_results))

    def test_second_season_search_never_renames_first_season_episodes(self):
        rules = {"defaults": {}, "customRules": []}
        module = self.make_module([self.release("[Group] My Show - 01", 9), self.release("[Group] My Show Final Arc - 01", 5)], rules)
        proxy.install(module, lambda: rules)
        self.assertEqual(module._proxy_collect(["My Show"], "2", "1", None), [])
        found = module._proxy_collect(["My Show Final Arc"], "2", "1", None, {"my show final arc"})
        self.assertEqual([release.normalized_title for release in found], ["[Group] My Show Final Arc S02E01"])

    def test_searches_run_in_parallel_and_stop_at_the_time_limit(self):
        def slow(_query):
            time.sleep(0.3)
            return [self.release("[Group] My Show S01E01", 9)]
        rules = {"defaults": {}, "customRules": []}
        module = self.make_module([], rules)
        module.fetch_nyaa = slow
        module.fetch_torznab = lambda *_args: time.sleep(2) or []
        module.configured_indexers = lambda: [{"id": "nyaa", "name": "Nyaa"}, {"id": "slow", "name": "Slow"}]
        with patch.dict("os.environ", {"SEARCH_TIMEOUT_SECONDS": "1"}):
            proxy.install(module, lambda: rules)
        started = time.monotonic()
        found = module._proxy_collect(["My Show", "Another Name"], "1", "1", None)
        self.assertLess(time.monotonic() - started, 1.8)
        self.assertEqual(len(found), 1)

    def test_custom_exclude_and_annotation_rules_apply_to_feed_titles(self):
        releases = [
            self.release("[Judas] My Show S01E02", 30),
            self.release("[Noisy] My Show S01E02", 90),
        ]
        rules = {
            "defaults": {"query-expansion": {"enabled": False}},
            "customRules": [
                {"enabled": True, "scope": "all", "match": "[Noisy]", "action": "exclude"},
                {"enabled": True, "scope": "episodes", "match": "[Judas]", "action": "annotate", "value": "Preferred"},
            ],
        }
        module = self.make_module(releases, rules)
        proxy.install(module, lambda: rules)
        found = module._proxy_collect(["My Show"], "1", "2", None)
        self.assertEqual(len(found), 1)
        self.assertIn("[Preferred]", found[0].normalized_title)

    def test_custom_rule_only_applies_to_its_selected_indexer(self):
        releases = [
            self.release("[Judas] My Show S01E02", 30),
            self.release("[Judas] My Show S01E02", 90),
        ]
        releases[1] = dataclass_replace(releases[1], indexer_id="alt", indexer_name="Alt")
        rules = {
            "defaults": {"query-expansion": {"enabled": False}},
            "customRules": [{
                "enabled": True, "scope": "all", "indexer": "alt", "match": "Judas", "action": "exclude",
            }],
        }
        module = self.make_module([releases[0]], rules)
        module.fetch_torznab = lambda *_args: [releases[1]]
        module.configured_indexers = lambda: [{"id": "nyaa", "name": "Nyaa"}, {"id": "alt", "name": "Alt"}]
        proxy.install(module, lambda: rules)
        found = module._proxy_collect(["My Show"], "1", "2", None)
        self.assertEqual([item.indexer_id for item in found], ["nyaa"])


if __name__ == "__main__":
    unittest.main()
