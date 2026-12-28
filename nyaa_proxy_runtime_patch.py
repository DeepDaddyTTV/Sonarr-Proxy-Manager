"""Runtime patch for the read-only Nyaa Season Proxy bind mount."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from contextvars import ContextVar
import hmac
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import usenet_feeds


YEAR_TOKEN = re.compile(r"(?<!\d)[(\[]\s*(?:19|20)\d{2}\s*[)\]]")
NOT_ALNUM = r"(?![A-Za-z0-9])"
# A bare number is not an episode when it is a year, a bit depth, or a decimal.
EPISODE_NUMBER = r"(?!(?:19|20)\d{2}(?!\d))\d{1,4}(?:v\d+)?(?![A-Za-z0-9]|\.\d|[ ._-]*bits?\b)"
SEASON_TOKEN = re.compile(
    r"(?ix)"
    r"(?<![A-Za-z0-9])S(?P<s_num>\d{1,2})(?:[ ._-]*EP?(?P<s_ep>\d{1,4})(?:v\d+)?(?=E\d|[^A-Za-z0-9]|$)|" + NOT_ALNUM + r")"
    r"|(?<![A-Za-z0-9])(?P<x_num>\d{1,2})x(?P<x_ep>\d{1,3})(?:v\d+)?" + NOT_ALNUM +
    r"|(?P<ordinal>\d{1,2})(?:st|nd|rd|th)[ ._]+Season\b"
    r"|(?<![A-Za-z0-9])(?P<season_word>Seasons?)(?:[ ._-]*)(?P<w_num>\d{1,2})" + NOT_ALNUM
)
SEASON_RANGE_END = re.compile(
    r"(?ix)\s*(?:[-~+&,]|\bto\b|\band\b)\s*(?:S|Seasons?[ ._-]*)(?P<end>\d{1,2})" + NOT_ALNUM
)
PLURAL_SEASON_RANGE_END = re.compile(r"(?ix)\s*(?:[-~+&,]|\bto\b|\band\b)\s*(?P<end>\d{1,2})" + NOT_ALNUM)
# "S01+2+3" and "S01-02+03" list seasons, but "S01+2 OVAs" does not.
SEASON_LIST = re.compile(
    r"(?ix)(?:[-~]\d{1,2})?(?:\+S?\d{1,2})+" + NOT_ALNUM + r"(?!(?:\s|[._-])*(?:OVAs?|OADs?|ONAs?|Movies?|Films?|Specials?|SPs?|Extras?)\b)"
)
EPISODE_AFTER_SEASON = re.compile(
    r"(?ix)(?:\s*[-:]\s*(?!(?:1080|1440|2160)(?!\d))|[ ._-]+(?:Episode|Ep|E)[ ._-]*)(?P<start>" + EPISODE_NUMBER + r")"
    r"(?:\s*(?P<separator>[-~])\s*(?P<end>" + EPISODE_NUMBER + r"))?"
)
RANGE_END_AFTER_EPISODE = re.compile(
    r"(?ix)(?P<separator>\s*[-~]\s*|(?=E\d))(?:\d{1,2}x|S\d{1,2}(?=E))?(?P<e>E)?(?P<end>" + EPISODE_NUMBER.replace("(?![A-Za-z0-9]", "(?!(?!E\\d)[A-Za-z0-9]", 1) + r")"
)
FALLBACK_EPISODE = re.compile(
    r"(?ix)(?:^|[\s_])-[\s_]*(?P<start>" + EPISODE_NUMBER + r")"
    r"(?:\s*(?P<separator>[-~])\s*(?P<end>" + EPISODE_NUMBER + r"))?(?=$|[\s_\[(]|\.(?:mkv|mp4|avi)\b)"
)
RECAP_EPISODE = re.compile(r"(?ix)(?:[\s_]-[\s_]*|E)\d{1,4}\.5(?=$|[\s_\[(v])")
BATCH_MARKER = re.compile(r"(?ix)\b(?:batch|complete|collection)\b")
EXPLICIT_EPISODE = re.compile(r"(?ix)(?<![A-Za-z0-9])(?:Episode|Ep|E)[ ._-]*(?P<start>" + EPISODE_NUMBER + r")")
DUAL_AUDIO_MARKER = re.compile(r"(?ix)\bdual[\s._-]*audio\b")
TORZNAB_NS = "http://torznab.com/schemas/2015/feed"
ATOM_NS = "http://www.w3.org/2005/Atom"


@dataclass(frozen=True)
class ParsedRelease:
    season: Optional[int]
    episode_start: Optional[int]
    episode_end: Optional[int]
    kind: str
    marker_start: Optional[int] = None
    marker_end: Optional[int] = None
    episode_start_pos: Optional[int] = None
    episode_end_pos: Optional[int] = None
    cleaned_title: str = ""
    season_end: Optional[int] = None

    def covers_season(self, season: Optional[int]) -> bool:
        if self.season is None or season is None:
            return self.season == season
        return self.season <= season <= (self.season_end or self.season)


APOSTROPHES = re.compile("['`\u00b4\u2018\u2019]")
ACCENTS = re.compile("[\u0300-\u036f]")
# Sonarr removes apostrophes from queries, so these spellings can stand for either form.
CONTRACTIONS = frozenset("ill im ive id dont doesnt didnt cant couldnt wont wouldnt isnt arent wasnt youre youll theyre thats lets".split())
STOP_WORDS = frozenset("a an and as at for from in of on the to with".split())
MAX_SEARCH_WORDS = 8
NUMBERING_WORD = re.compile(r"\d+(?:st|nd|rd|th)?|s\d+(?:e\d+)*|ep?\d+|\d+x\d+|seasons?|episode|ep|part")


def _strip_accents(text: str) -> str:
    return unicodedata.normalize("NFC", ACCENTS.sub("", unicodedata.normalize("NFKD", text)))


def title_key(text: str) -> str:
    """Compare a library title with the simplified spelling Sonarr puts in queries."""
    text = re.sub(r"(?i)^the\s+", "", str(text or "").strip()).replace("&", " and ")
    text = APOSTROPHES.sub("", text).replace(".", "")
    return " ".join(re.findall(r"[^\W_]+", _strip_accents(text).casefold()))


def release_words(text: str) -> List[str]:
    text = APOSTROPHES.sub("", text).replace("&", " and ")
    text = re.sub(r"(?<![^\W_])(?:[^\W\d_]\.){2,}", lambda match: match.group(0).replace(".", "") + " ", text)
    return re.findall(r"[a-z0-9]+", _strip_accents(text).casefold())


def contains_title(release_title: str, title: str) -> bool:
    """Look for the first meaningful title words next to each other and in order.

    Different shows can share the same words, so finding them anywhere is not enough.
    Small words may differ, and a season, episode, or year may sit between title words.
    """
    def meaningful(words: Iterable[str]) -> List[str]:
        return [word for word in words if word not in STOP_WORDS and len(word) > 1]

    anchors = meaningful(re.findall(r"[a-z0-9]+", title_key(title)))[:3]
    if not anchors:
        return True
    words = meaningful(release_words(release_title))
    for start, word in enumerate(words):
        if word != anchors[0]:
            continue
        remaining = anchors[1:]
        for following in words[start + 1:]:
            if remaining and following == remaining[0]:
                remaining = remaining[1:]
            elif not remaining or not NUMBERING_WORD.fullmatch(following):
                break
        if not remaining:
            return True
    return False


def plain_query(text: str) -> str:
    """Spell a title the way scene releases do, without punctuation."""
    text = APOSTROPHES.sub("", text).replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", _strip_accents(text)))


def structured_terms(query: str) -> List[str]:
    """Return spellings for trackers that receive season and episode separately."""
    terms = [plain_query(query)]
    if APOSTROPHES.search(query):
        terms.append(query)
    return [term for term in dict.fromkeys(terms) if term]


def broad_terms(query: str) -> List[str]:
    """Leave out words whose spelling varies, because anime trackers require every word."""
    kept = []
    varies = False
    for word in query.split():
        decomposed = unicodedata.normalize("NFKD", word)
        if APOSTROPHES.search(word) or ACCENTS.search(decomposed) or word.casefold().strip(".,!?") in CONTRACTIONS:
            varies = True
        elif word.casefold() not in {"&", "and"}:
            kept.extend(re.findall(r"[^\W_]+", word))
    if kept and kept[0].casefold() == "the" and len(kept) > 2:
        kept = kept[1:]
    if varies and sum(word.casefold() not in STOP_WORDS for word in kept) < 2:
        return structured_terms(query)
    return [" ".join(kept[:MAX_SEARCH_WORDS])] if kept else structured_terms(query)


class UpstreamUnavailable(RuntimeError):
    """Every upstream request for a search failed."""


def strip_year_tokens(title: str) -> str:
    return YEAR_TOKEN.sub("", title)


def _season_from_match(match: re.Match[str]) -> int:
    if match.group("s_num"):
        return int(match.group("s_num"))
    if match.group("x_num"):
        return int(match.group("x_num"))
    if match.group("ordinal"):
        return int(match.group("ordinal"))
    return int(match.group("w_num"))


def parse_release_title(
    title: str,
    requested_season: Optional[int] = None,
    strip_year: bool = True,
    infer_season: Optional[bool] = None,
) -> ParsedRelease:
    """Classify a title without treating years, resolution, or bit depth as episodes.

    A title that names no season is only assumed to be season 1, unless the
    caller knows that the title itself belongs to the requested season.
    """
    if infer_season is None:
        infer_season = requested_season == 1
    cleaned = strip_year_tokens(title) if strip_year else title
    date = re.search(r"(?<!\d)((?:19|20)\d{2})[._-](\d{2})[._-](\d{2})(?!\d)", cleaned)
    if date:
        return ParsedRelease(int(date.group(1)), None, None, "episode", cleaned_title=cleaned)
    marker = SEASON_TOKEN.search(cleaned)
    season: Optional[int] = None
    season_end: Optional[int] = None
    episode_start: Optional[int] = None
    episode_end: Optional[int] = None
    marker_start: Optional[int] = None
    marker_end: Optional[int] = None
    episode_start_pos: Optional[int] = None
    episode_end_pos: Optional[int] = None

    if marker:
        season = _season_from_match(marker)
        marker_start = marker.start()
        marker_end = marker.end()
        episode_group = "s_ep" if marker.group("s_ep") else "x_ep"
        if marker.group(episode_group):
            episode_start = int(marker.group(episode_group))
            episode_start_pos = marker.start(episode_group)
            episode_end_pos = marker.end(episode_group)
            after_episode = RANGE_END_AFTER_EPISODE.match(cleaned, marker.end())
            while after_episode:
                end = _episode_number(after_episode.group("end"))
                # "S01E05 - 100 Years" is an episode title, not a range.
                spaced = " " in after_episode.group("separator") and "~" not in after_episode.group("separator")
                if end <= episode_start or (spaced and not after_episode.group("e") and not BATCH_MARKER.search(cleaned)):
                    break
                episode_end = end
                episode_end_pos = after_episode.end("end")
                after_episode = RANGE_END_AFTER_EPISODE.match(cleaned, episode_end_pos)
        else:
            following = SEASON_RANGE_END.match(cleaned, marker.end())
            if not following and (marker.group("season_word") or "").casefold() == "seasons":
                following = PLURAL_SEASON_RANGE_END.match(cleaned, marker.end())
            while following and int(following.group("end")) > (season_end or season):
                season_end = int(following.group("end"))
                following = SEASON_RANGE_END.match(cleaned, following.end())
            listed = SEASON_LIST.match(cleaned, marker.end())
            if listed:
                numbers = [season] + [int(value) for value in re.findall(r"\d+", listed.group(0))]
                if all(first < second for first, second in zip(numbers, numbers[1:])):
                    season_end = numbers[-1]
            after = None if season_end else EPISODE_AFTER_SEASON.match(cleaned, marker.end())
            if after:
                episode_start = _episode_number(after.group("start"))
                episode_start_pos = after.start("start")
                episode_end_pos = after.end("start")
                if after.group("end"):
                    episode_end = _episode_number(after.group("end"))
                    episode_end_pos = after.end("end")
    else:
        fallback = FALLBACK_EPISODE.search(cleaned) or EXPLICIT_EPISODE.search(cleaned)
        if fallback:
            episode_start = _episode_number(fallback.group("start"))
            episode_start_pos = fallback.start("start")
            episode_end_pos = fallback.end("start")
            if fallback.groupdict().get("end"):
                episode_end = _episode_number(fallback.group("end"))
                episode_end_pos = fallback.end("end")
            if requested_season is not None and infer_season:
                season = requested_season

    if episode_start is None and season_end is None and RECAP_EPISODE.search(cleaned):
        return ParsedRelease(season, None, None, "episode", cleaned_title=cleaned)

    if season is None:
        if requested_season is not None and episode_start is not None:
            long_range = episode_end is not None and (episode_end - episode_start + 1 >= 10 or BATCH_MARKER.search(cleaned))
            kind = "unknown" if long_range else "episode" if episode_end is None else "range"
            return ParsedRelease(None, episode_start, episode_end, kind, cleaned_title=cleaned)
        return ParsedRelease(None, episode_start, episode_end, "unknown", cleaned_title=cleaned)

    if episode_start is None:
        kind = "pack"
    elif episode_end is not None and (episode_end - episode_start + 1 >= 10 or BATCH_MARKER.search(cleaned)):
        kind = "pack"
    elif episode_end is not None:
        kind = "range"
    else:
        kind = "episode"

    return ParsedRelease(
        season=season,
        episode_start=episode_start,
        episode_end=episode_end,
        kind=kind,
        marker_start=marker_start,
        marker_end=marker_end,
        episode_start_pos=episode_start_pos,
        episode_end_pos=episode_end_pos,
        cleaned_title=cleaned,
        season_end=season_end,
    )


def _episode_number(value: str) -> int:
    return int(re.match(r"\d+", value).group(0))


def _version_suffix(parsed: ParsedRelease, replaced: str) -> str:
    """Keep "v2" so that Sonarr still recognizes a corrected release."""
    match = re.search(r"(?i)\dv\d+$", replaced) if parsed.kind == "episode" else None
    return match.group(0)[1:] if match else ""


def _trim_marker_wrappers(text: str, start: int, end: int) -> Tuple[int, int]:
    if start > 0 and text[start - 1] in "([{" and end < len(text) and text[end] in ")]}":
        return start - 1, end + 1
    return start, end


def add_dual_audio_language_tokens(title: str) -> str:
    """Make Sonarr's title parser see both audio languages for dual-audio releases."""
    if not DUAL_AUDIO_MARKER.search(title):
        return title

    languages: List[str] = []
    if not re.search(r"(?i)\bjapanese\b", title):
        languages.append("Japanese")
    if not re.search(r"(?i)\benglish\b", title):
        languages.append("English")
    if not languages:
        return title
    return f"{title.rstrip()} [{' '.join(languages)}]"


def rewrite_title(
    title: str,
    parsed: ParsedRelease,
    normalize: bool = True,
    dual_audio: bool = True,
) -> str:
    """Rewrite a classified release to a Sonarr-safe Sxx or SxxExx title."""
    if not normalize:
        return add_dual_audio_language_tokens(title) if dual_audio else title
    if parsed.kind == "unknown" or parsed.season is None:
        return add_dual_audio_language_tokens(title) if dual_audio else title

    if parsed.season_end is not None:
        return add_dual_audio_language_tokens(title) if dual_audio else title

    text = parsed.cleaned_title
    if parsed.kind == "pack":
        replacement = f"S{parsed.season:02d}"
    elif parsed.kind == "episode" and parsed.episode_start is not None:
        replacement = f"S{parsed.season:02d}E{parsed.episode_start:02d}"
    else:
        return title

    if parsed.marker_start is not None and parsed.marker_end is not None:
        start, end = _trim_marker_wrappers(text, parsed.marker_start, parsed.marker_end)
        if parsed.episode_end_pos is not None and parsed.marker_end <= parsed.episode_end_pos:
            end = parsed.episode_end_pos
        elif parsed.episode_start_pos is not None and parsed.marker_end <= parsed.episode_start_pos:
            end = parsed.episode_start_pos
        text = text[:start] + replacement + _version_suffix(parsed, text[start:end]) + text[end:]
    elif parsed.episode_start_pos is not None:
        prefix = re.sub(r"\s*-\s*$", " ", text[:parsed.episode_start_pos])
        end = parsed.episode_end_pos or parsed.episode_start_pos
        text = prefix + replacement + _version_suffix(parsed, text[parsed.episode_start_pos:end]) + text[end:]

    normalized = re.sub(r"\s{2,}", " ", text).strip()
    return add_dual_audio_language_tokens(normalized) if dual_audio else normalized


def add_torznab_language_attributes(feed_xml: bytes, enabled: bool = True) -> bytes:
    """Annotate dual-audio items for Torznab clients that consume language attrs."""
    ET.register_namespace("atom", ATOM_NS)
    ET.register_namespace("torznab", TORZNAB_NS)
    root = ET.fromstring(feed_xml)
    for item in root.findall("./channel/item"):
        title = item.findtext("title") or ""
        if not enabled or not DUAL_AUDIO_MARKER.search(title):
            continue
        existing = {
            (attribute.get("name"), attribute.get("value"))
            for attribute in item.findall(f"{{{TORZNAB_NS}}}attr")
        }
        # Sonarr maps Torznab language attributes by language *name*
        # (IsoLanguages.FindByName), so numeric ids would be ignored.
        for language_name in ("Japanese", "English"):
            if ("language", language_name) not in existing:
                ET.SubElement(
                    item,
                    f"{{{TORZNAB_NS}}}attr",
                    {"name": "language", "value": language_name},
                )
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def search_variants(
    query: str,
    season: Optional[int],
    episode: Optional[int],
    series_year: Optional[int] = None,
) -> List[str]:
    """Build bounded, exact Nyaa query variants."""
    values: List[str] = []

    def add(value: str) -> None:
        value = re.sub(r"\s{2,}", " ", value).strip(" -_.")
        if value and value not in values:
            values.append(value)

    bases = [query]
    if series_year is not None:
        bases.insert(0, f"{query} {series_year}")

    if season is not None and episode is None:
        ordinal = ""
        if season >= 2:
            suffix = "th" if season % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(season % 10, "th")
            ordinal = f"{season}{suffix} Season"
        tokens = [f"Season {season}", f"Season {season:02d}", f"S{season:02d}", f"S{season}", ordinal, ""]
        for token in tokens:
            for base in bases:
                add(f"{base} {token}" if token else base)
    elif episode is not None:
        for base in bases:
            base = re.sub(r"(?ix)\b(?:S[ ._-]*0?\d{1,2}|Season[ ._-]*0?\d{1,2})\b", "", base)
            base = re.sub(r"\s{2,}", " ", base).strip(" -_.")
            number = 1 if season is None else season
            values_for_base = [f"{base} S{number:02d}E{episode:02d}", f"{base} {episode:02d}", f"{base} E{episode:02d}"]
            if number > 1:
                values_for_base.insert(1, f"{base} S{number} {episode:02d}")
            for value in values_for_base:
                add(value)
    else:
        add(query)
    return values[:12]


def nyaa_narrow_terms(query: str, season: Optional[int], episode: Optional[int]) -> List[str]:
    """Ask Nyaa for several ways of writing a season or episode in one search."""
    if episode is not None:
        number = 1 if season is None else season
        return [f"{query} (S{number:02d}E{episode:02d}|{number}x{episode:02d}|E{episode:02d}|{episode:02d})"]
    if season is None:
        return []
    suffix = "th" if season % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(season % 10, "th")
    token = f"S{season:02d}"
    # Nyaa also finds S01E05 when asked for S01, so single episodes would fill the page.
    return [
        f"{query} ({token}|S{season}) -{token}E*",
        f"{query} (Batch|Complete|{token}E01)",
        f"{query} ((Season {season})|({season}{suffix} Season)) -{token}E*",
    ]


def apply_custom_rules(
    rules: Iterable[dict], title: str, output_title: str, indexer_id: str, *,
    is_episode_search: bool, is_season_search: bool,
) -> Tuple[bool, bool, str]:
    """Return whether a release is excluded, whether it is preferred, and its new title."""
    preferred = False
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        if rule.get("indexer", "all") not in ("all", indexer_id):
            continue
        scope = rule.get("scope", "all")
        if scope == "episodes" and not is_episode_search:
            continue
        if scope == "seasons" and not is_season_search:
            continue
        match = str(rule.get("match", ""))
        if not match or match.casefold() not in title.casefold():
            continue
        action = rule.get("action")
        if action == "exclude":
            return True, preferred, output_title
        if action == "prefer":
            preferred = True
        elif action == "rewrite":
            output_title = re.sub(
                re.escape(match),
                lambda _match: str(rule.get("value", "")),
                output_title,
                count=1,
                flags=re.IGNORECASE,
            )
        elif action == "annotate":
            annotation = str(rule.get("value", "")).strip()
            if annotation:
                output_title = f"{output_title.rstrip()} [{annotation}]"
    return False, preferred, output_title


def install(module: object, rules_provider: Optional[Callable[[], dict]] = None, *,
            feeds_provider=None, feed_rules_provider=None, legacy_sources_provider=None,
            feed_key_provider=None) -> None:
    """Install request-aware behavior over the original proxy module."""
    from dataclasses import replace

    module.REQUEST_TIMEOUT_SECONDS = min(module.REQUEST_TIMEOUT_SECONDS, 10)
    original_feed_xml = module.feed_xml
    original_query_bases = module.query_bases
    original_fetch_nyaa = module.fetch_nyaa
    original_fetch_torznab = getattr(module, "fetch_torznab", lambda *_args: [])
    indexers_provider = getattr(module, "configured_indexers", lambda: [{"id": "nyaa", "name": "Nyaa", "type": "nyaa"}])
    original_first = module.first
    original_parse_season = module.parse_season
    original_fetch_sonarr_series = getattr(module, "fetch_sonarr_series", lambda _tvdb_id="", **_options: [])
    original_magnet_url = module.Release.magnet_url
    original_preferred_download_url = module.Release.preferred_download_url
    active_feed = ContextVar("proxy_active_feed", default=None)
    active_rules = ContextVar("proxy_active_rules", default=None)
    source_slots: Dict[str, threading.BoundedSemaphore] = {}
    source_slots_lock = threading.Lock()
    search_timeout = max(1, int(os.environ.get("SEARCH_TIMEOUT_SECONDS", "45")))
    request_parameters = ContextVar("proxy_request_parameters", default=None)

    def current_rules() -> dict:
        snapshot = active_rules.get()
        return snapshot if snapshot is not None else load_rules()

    def load_rules() -> dict:
        feed = active_feed.get()
        if feed is not None and feed_rules_provider is not None:
            return feed_rules_provider(feed["id"])
        try:
            return rules_provider() if rules_provider else {}
        except Exception:
            return {}

    def default_enabled(rule_id: str) -> bool:
        return current_rules().get("defaults", {}).get(rule_id, {}).get("enabled", True)

    def fetch_all(requests: List[tuple], deadline: float) -> List[tuple]:
        """Run (source, term, season, episode) requests in parallel, in a stable order."""
        params = request_parameters.get()

        def fetch(source, term, season, episode):
            with source_slots_lock:
                slot = source_slots.setdefault(source["id"], threading.BoundedSemaphore(2))
            if not slot.acquire(timeout=max(0, deadline - time.monotonic())):
                raise TimeoutError
            try:
                if time.monotonic() >= deadline:
                    raise TimeoutError
                if is_nyaa(source):
                    return original_fetch_nyaa(term)
                args = (term, source["id"], season, episode)
                return original_fetch_torznab(*args, params=params) if params is not None else original_fetch_torznab(*args)
            finally:
                slot.release()

        outcomes = []
        if not requests:
            return outcomes
        pool = ThreadPoolExecutor(max_workers=min(12, len(requests)), thread_name_prefix="search")
        try:
            futures = [pool.submit(fetch, *request) for request in requests]
            for request, future in zip(requests, futures):
                try:
                    outcomes.append((request, future.result(timeout=max(0, deadline - time.monotonic()))))
                except Exception as error:
                    detail = f" {error.code}" if hasattr(error, "code") else ""
                    print(f"fetch failed for indexer={request[0]['id']!r}: {type(error).__name__}{detail}")
                    outcomes.append((request, None))
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return outcomes

    def is_nyaa(source: dict) -> bool:
        return source.get("type", "nyaa" if source["id"] == "nyaa" else "torznab") == "nyaa"

    def is_full(source: dict, found: List[object]) -> bool:
        # Nyaa's RSS holds 75 items. Other trackers vary, so assume a small page.
        return len(found) >= (75 if is_nyaa(source) else 25)

    def collect(
        queries: Iterable[str],
        season: Optional[str],
        episode: Optional[str],
        series_year: Optional[int],
        season_titles: Iterable[str] = (),
        latest: bool = False,
    ) -> List[object]:
        requested_season = original_parse_season(season)
        requested_episode = int(episode) if episode and episode.isdigit() else None
        config = current_rules()
        custom_rules = config.get("customRules", [])
        is_episode_search = requested_episode is not None
        is_season_search = requested_season is not None and requested_episode is None
        results: Dict[str, object] = {}
        preferred_releases: set[str] = set()
        feed = active_feed.get()
        sources = indexers_provider() if feed else (legacy_sources_provider or indexers_provider)()
        if feed:
            sources = [source for source in sources if source["id"] in feed["sourceIds"]]
        params = request_parameters.get()
        absolute_search = bool(params and params.get("_absolute"))
        daily_date = params.get("_date") if params else None
        if daily_date:
            is_episode_search, is_season_search = True, False
            requested_season = None
        expand = default_enabled("query-expansion")
        anime_request = bool(feed and params and "5070" in params.get("cat", []))
        season_titles = set(season_titles)
        strip_year = default_enabled("year-hygiene")
        check_series = default_enabled("series-anchor")
        first_requests: List[tuple] = []
        titles: Dict[tuple, str] = {}
        broad_requests = set()

        def plan(target: List[tuple], source: dict, term: str, query: str, *, structured: bool) -> None:
            request = (source, term, season if structured else None, episode if structured else None)
            key = (source["id"], *request[1:])
            if key not in titles:
                titles[key] = query
                target.append(request)

        sources = [source for source in sources
                   if not (is_nyaa(source) and params and "5070" not in params.get("cat", []))]
        # Trackers list their newest releases for an empty search, which is quicker
        # than looking for "batch" and "complete". Nyaa's newest page has few packs.
        for source in sources if latest else ():
            if not is_nyaa(source):
                plan(first_requests, source, "", "", structured=False)
        for query in queries:
            for source in sources:
                if latest and not is_nyaa(source):
                    continue
                broad = is_nyaa(source) or not feed or (anime_request and expand)
                if not is_nyaa(source) and not (anime_request and expand):
                    for term in structured_terms(query):
                        plan(first_requests, source, term, query, structured=True)
                if broad and (expand or is_nyaa(source)):
                    for term in broad_terms(query):
                        plan(first_requests, source, term, query, structured=False)
                        broad_requests.add((source["id"], term, None, None))

        deadline = time.monotonic() + search_timeout
        outcomes = fetch_all(first_requests, deadline)
        # The title alone already covers every longer query. Narrow it only when
        # the tracker's page was full, or when a tracker may need structured input.
        follow_up: List[tuple] = []
        combined: List[tuple] = []
        combined_titles: Dict[str, str] = {}
        for (source, term, *_rest), found in outcomes:
            if not expand or found is None or (source["id"], term, None, None) not in broad_requests or _rest != [None, None]:
                continue
            query = titles[(source["id"], term, None, None)]
            if is_nyaa(source) and is_full(source, found):
                narrow_terms = nyaa_narrow_terms(term, requested_season, requested_episode)
                for narrowed in narrow_terms:
                    plan(combined, source, narrowed, query, structured=False)
                    combined_titles[narrowed] = term
                if narrow_terms:
                    continue
            if is_full(source, found):
                for variant in search_variants(term, requested_season, requested_episode, series_year):
                    plan(follow_up, source, variant, query, structured=False)
            if anime_request and not is_nyaa(source) and (not found or is_full(source, found)):
                for variant in structured_terms(query):
                    plan(follow_up, source, variant, query, structured=True)
        narrowed_outcomes = fetch_all(combined, deadline)
        outcomes += narrowed_outcomes
        # Search each spelling separately only when a combined search overflows.
        for (source, narrowed, *_rest), found in narrowed_outcomes:
            if found is None or is_full(source, found):
                term = combined_titles[narrowed]
                for variant in search_variants(term, requested_season, requested_episode, series_year):
                    plan(follow_up, source, variant, titles[(source["id"], narrowed, None, None)], structured=False)
        outcomes += fetch_all(follow_up, deadline)
        if outcomes and all(found is None for _request, found in outcomes):
            raise UpstreamUnavailable

        for (source, *rest), source_releases in outcomes:
            query = titles[(source["id"], *rest)]
            query_key = title_key(query)
            for release in source_releases or ():
                try:
                    if getattr(release, "indexer_id", source["id"]) != source["id"]:
                        release = replace(release, indexer_id=source["id"], indexer_name=source["name"])
                    if check_series and not contains_title(release.normalized_title, query):
                        continue
                    if feed:
                        categories = set(str(value) for value in getattr(release, "categories", ()) or (getattr(release, "category_id", ""),))
                        allowed = set(params.get("cat", [])) if params else set()
                        if allowed == {"5070"} and categories.intersection(str(value) for value in range(5001, 6000)) and "5070" not in categories:
                            continue
                        if "5070" not in allowed and "5070" in categories:
                            continue
                    parsed = parse_release_title(
                        release.title,
                        1 if absolute_search else requested_season,
                        strip_year=strip_year,
                        infer_season=absolute_search or requested_season == 1 or (
                            query_key in season_titles and set(re.findall(r"[a-z0-9]+", query_key)) <= set(release_words(release.title))
                        ),
                    )
                    if daily_date and default_enabled("episode-isolation"):
                        if not re.search(r"(?<!\d)" + re.escape(daily_date).replace(r"\-", "[._-]") + r"(?!\d)", release.title):
                            continue
                    elif is_episode_search and default_enabled("episode-isolation"):
                        if parsed.kind != "episode" or parsed.episode_start != requested_episode or parsed.season != requested_season:
                            if not (absolute_search and parsed.kind == "episode" and parsed.marker_start is None and parsed.episode_start == requested_episode):
                                continue
                    elif is_season_search and default_enabled("season-isolation"):
                        if parsed.kind in ("episode", "range"):
                            continue
                        if parsed.season is not None and not parsed.covers_season(requested_season):
                            continue
                    elif not is_episode_search and not is_season_search and rest[0] and parsed.kind not in ("pack", "unknown"):
                        continue

                    normalized_title = rewrite_title(
                        release.title,
                        parsed,
                        normalize=default_enabled("season-classification") and not absolute_search and not daily_date,
                        dual_audio=default_enabled("dual-audio"),
                    )
                    excluded, matched_preferences, normalized_title = apply_custom_rules(
                        custom_rules, release.title, normalized_title, release.indexer_id,
                        is_episode_search=is_episode_search, is_season_search=is_season_search,
                    )
                    if excluded:
                        continue
                    results.setdefault(
                        release.guid,
                        replace(release, normalized_title=normalized_title),
                    )
                    if matched_preferences:
                        preferred_releases.add(release.guid)
                except (AttributeError, TypeError, ValueError) as error:
                    print(f"skipped a malformed release from indexer={source['id']!r}: {type(error).__name__}")
        return sorted(
            results.values(),
            key=lambda release: (release.guid in preferred_releases, release.seeders),
            reverse=True,
        )

    def patched_feed_xml(releases: Iterable[object], self_url: str) -> bytes:
        return add_torznab_language_attributes(
            original_feed_xml(releases, self_url),
            enabled=default_enabled("dual-audio"),
        )

    module.Release.magnet_url = property(
        lambda self: "" if default_enabled("direct-torrent") else original_magnet_url.fget(self)
    )
    module.Release.preferred_download_url = property(
        lambda self: (self.download_url or "")
        if default_enabled("direct-torrent")
        else original_preferred_download_url.fget(self)
    )
    module.feed_xml = patched_feed_xml

    def handle_search(self: object, parsed_url, params) -> None:
        action = original_first(params, "t", "search").lower()
        if action not in {"caps", "search", "tvsearch"}:
            self.send_error(400, "Unsupported Torznab action")
            return
        feed = active_feed.get()
        if action == "caps":
            payload = module.caps_xml()
            if feed:
                root = ET.fromstring(payload)
                root.find("server").set("title", feed["name"])
                allowed = set(str(value) for value in feed["tvCategories"] if feed["mode"] != "anime")
                if feed["mode"] != "tv":
                    allowed.add("5070")
                if feed.get("protocol") == "usenet":
                    allowed = {child.get("id") for child in root.iter("subcat")}
                for parent in root.findall("./categories/category"):
                    for child in list(parent):
                        if child.get("id") not in allowed:
                            parent.remove(child)
                payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            self.write_xml(payload)
            return
        if feed and not feed["enabled"]:
            self.send_error(503, "Feed is disabled")
            return
        if feed and feed.get("protocol") == "usenet":
            search_usenet(self, params, feed)
            return
        upstream = {key: list(value) for key, value in params.items() if key in {"t", "cat", "tvdbid", "imdbid", "offset", "limit", "q", "season", "ep"}}
        if feed:
            raw_categories = original_first(params, "cat", "")
            if raw_categories and not re.fullmatch(r"\d+(?:,\d+)*", raw_categories):
                self.send_error(400, "Invalid categories")
                return
            requested = set(raw_categories.split(",")) if raw_categories else set()
            allowed = set(str(value) for value in feed["tvCategories"] if feed["mode"] != "anime")
            if feed["mode"] != "tv":
                allowed.add("5070")
            selected = allowed if not requested or "5000" in requested else allowed.intersection(requested)
            if not selected:
                self.write_xml(module.feed_xml([], self.absolute_url()))
                return
            upstream["cat"] = sorted(selected)
        season = original_first(params, "season", "")
        episode = original_first(params, "ep", "")
        query = original_first(params, "q", "")
        if feed and feed["mode"] != "tv" and action == "search" and not season and not episode:
            absolute = re.search(r"\s+(\d{1,4})(?:v\d+)?$", query)
            if absolute and int(absolute.group(1)) < 1900:
                episode = absolute.group(1)
                query = query[:absolute.start()].strip()
                params = {**params, "q": [query]}
                upstream["_absolute"] = True
        if feed and re.fullmatch(r"\d{4}", season) and re.fullmatch(r"\d{2}/\d{2}", episode):
            upstream["_date"] = f"{season}-{episode.replace('/', '-')}"
        parameter_token = request_parameters.set(upstream if feed else None)
        rules_token = active_rules.set(load_rules())
        try:
            perform_search(self, params, season, episode, feed)
        except UpstreamUnavailable:
            # An empty feed would tell Sonarr that the search worked.
            self.send_error(503, "Upstream indexers are unavailable")
        finally:
            active_rules.reset(rules_token)
            request_parameters.reset(parameter_token)

    def series_titles(series: dict) -> List[str]:
        return [series.get("title") or ""] + [value.get("title") or "" for value in series.get("alternateTitles") or []]

    def find_series(tvdb_id: str, imdb_id: str, query: str, *, fresh: bool = False) -> List[dict]:
        found = []
        wanted = title_key(query)
        for series in original_fetch_sonarr_series(tvdb_id, fresh=fresh):
            if tvdb_id or imdb_id:
                if tvdb_id and str(series.get("tvdbId", "")) != tvdb_id:
                    continue
                if imdb_id and str(series.get("imdbId", "")).casefold() != imdb_id:
                    continue
            elif not wanted or wanted not in {title_key(title) for title in series_titles(series)}:
                continue
            found.append(series)
        return found

    def search_usenet(self: object, params, feed) -> None:
        """Pass a search through, except for the season options chosen for this feed."""
        request = {key: original_first(params, key, "").strip() for key in ("t", "q", "season", "ep", "tvdbid", "imdbid", "cat")}
        request["t"] = request["t"].lower() or "search"
        if not re.fullmatch(r"(?:\d+(?:,\d+)*)?", request["cat"]):
            self.send_error(400, "Invalid categories")
            return
        offset, limit = (int(value) if value.isdigit() else default for value, default in (
            (original_first(params, "offset", ""), 0), (original_first(params, "limit", ""), 100)))
        season_search = usenet_feeds.is_season_search(request)
        series: List[dict] = []
        if request["q"] or request["tvdbid"] or request["imdbid"]:
            try:
                series = find_series(request["tvdbid"], request["imdbid"].casefold(), request["q"])
            except Exception as error:
                # Without Sonarr's library the show counts as TV, so nothing is hidden.
                print(f"sonarr lookup failed: {type(error).__name__}")
        if season_search and feed.get("skipAnimeSeasons", True) and usenet_feeds.is_anime(series, feed.get("animeTagId")):
            self.write_xml(usenet_feeds.feed_xml([], feed["name"], self.absolute_url(), offset=0, total=0))
            return

        sources = [source for source in indexers_provider() if source["id"] in feed["sourceIds"]]
        found = usenet_feeds.search(
            sources, request, (series[0].get("title") or "") if series else "",
            user_agent=module.USER_AGENT, timeout=module.TORZNAB_TIMEOUT_SECONDS,
            search_timeout=search_timeout, ttl=module.CACHE_TTL_SECONDS,
        ) if sources else None
        if found is None:
            # An empty feed would tell Sonarr that the search worked.
            self.send_error(503, "Upstream indexers are unavailable")
            return

        season = int(request["season"]) if season_search else None
        other_names = season_names(series[0], season) if series and season_search else set()
        custom_rules = load_rules().get("customRules", [])
        preferred, others = [], []
        for source_id, item in found:
            title = item.findtext("title") or ""
            if season_search and feed.get("dropOtherSeasons", True):
                parsed = parse_release_title(title)
                # A year read as a season comes from a dated release.
                if (parsed.season is not None and parsed.season < 1900 and not parsed.covers_season(season)
                        and not any(contains_title(title, name) for name in other_names)):
                    continue
            excluded, is_preferred, new_title = apply_custom_rules(
                custom_rules, title, title, source_id,
                is_episode_search=bool(request["ep"]), is_season_search=season_search,
            )
            if not excluded:
                (preferred if is_preferred else others).append(usenet_feeds.with_title(item, new_title))
        items = preferred + others
        self.write_xml(usenet_feeds.feed_xml(
            items[offset:offset + min(limit or 100, 100)], feed["name"], self.absolute_url(),
            offset=offset, total=len(items)))

    def season_names(series: dict, season: Optional[int]) -> set:
        """Alternate titles that Sonarr links to one season."""
        names = set()
        for alternate in series.get("alternateTitles") or []:
            numbers = (alternate.get("sceneSeasonNumber"), alternate.get("seasonNumber"))
            number = next((value for value in numbers if value not in (None, -1)), None)
            if number is not None and number == season:
                names.add(title_key(alternate.get("title")))
        names.discard(title_key(series.get("title")))
        return names

    def perform_search(self: object, params, season, episode, feed) -> None:
        tvdb_id = original_first(params, "tvdbid", "").strip()
        imdb_id = original_first(params, "imdbid", "").strip().casefold()
        query = original_first(params, "q", "").strip()
        routed = bool(feed and (feed.get("animeTagId") or feed.get("tvTagId")))
        candidates = []
        if query or tvdb_id or imdb_id:
            try:
                candidates = find_series(tvdb_id, imdb_id, query)
            except Exception as error:
                if routed:
                    raise
                print(f"sonarr lookup failed: {type(error).__name__}")
        if routed and (query or tvdb_id or imdb_id):
            # Tag-based routing never changes series type or absolute numbering.
            def allowed_series(series):
                tags = series.get("tags", [])
                anime = feed.get("animeTagId") in tags
                tv = feed.get("tvTagId") in tags
                if feed["mode"] == "anime":
                    return anime
                if feed["mode"] == "tv":
                    return (tv if feed.get("tvTagId") else True) and not anime
                return anime or tv
            def allowed(found):
                return bool(found) and all(allowed_series(series) for series in found)
            if not allowed(candidates):
                # The show may have been added or tagged since the library was loaded.
                candidates = find_series(tvdb_id, imdb_id, query, fresh=True)
            if not allowed(candidates):
                self.write_xml(module.feed_xml([], self.absolute_url()))
                return
        series_year: Optional[int] = None
        season_titles = set()
        if candidates:
            series = candidates[0]
            series_year = int(series.get("year") or 0) or None
            season_titles = season_names(series, original_parse_season(season))
            # Search with the library's spelling, because Sonarr removes punctuation.
            spelling = next((title for title in series_titles(series) if query and title_key(title) == title_key(query)), None)
            if spelling:
                params = {**params, "q": [spelling]}
        queries = original_query_bases(params, season, candidates)
        releases = collect(queries, season, episode, series_year, season_titles,
                           latest=not (query or tvdb_id or imdb_id))
        offset, limit = (int(value) if value.isdigit() else default for value, default in (
            (original_first(params, "offset", ""), 0), (original_first(params, "limit", ""), 100)))
        releases = releases[offset:offset + min(limit or 100, 100)]
        payload = module.feed_xml(releases, self.absolute_url())
        if feed:
            root = ET.fromstring(payload)
            root.find("./channel/title").text = feed["name"]
            payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        self.write_xml(payload)

    def do_get(self: object) -> None:
        parsed_url = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed_url.query)
        if parsed_url.path in {"/", "/health"}:
            self.write_text("ok\n")
            return
        match = re.fullmatch(r"/feeds/([A-Za-z0-9_-]{1,64})/api", parsed_url.path)
        feed = None
        if match and feeds_provider:
            try:
                feed = next((value for value in feeds_provider() if value["id"] == match.group(1)), None)
            except (ValueError, OSError):
                self.send_error(503, "Feed configuration is unavailable")
                return
            if feed is None:
                self.send_error(404, "Feed not found")
                return
            key = feed_key_provider() if feed_key_provider else getattr(module, "PROXY_API_KEY", "")
            supplied_key = original_first(params, "apikey", "") or self.headers.get("X-Api-Key", "")
            if not key or not hmac.compare_digest(supplied_key.encode(), key.encode()):
                self.send_error(401)
                return
        elif parsed_url.path != "/api":
            self.send_error(404)
            return
        elif not self.authorized(params):
            self.send_error(401)
            return
        token = active_feed.set(feed)
        try:
            handle_search(self, parsed_url, params)
        except (ValueError, OSError):
            self.send_error(503, "Feed configuration is unavailable")
        finally:
            active_feed.reset(token)

    module._proxy_parse_release_title = parse_release_title
    module._proxy_rewrite_title = rewrite_title
    module._proxy_add_dual_audio_language_tokens = add_dual_audio_language_tokens
    module._proxy_add_torznab_language_attributes = add_torznab_language_attributes
    module._proxy_search_variants = search_variants
    module._proxy_collect = collect
    module._proxy_feed_context = active_feed
    module._proxy_request_context = request_parameters
    module.Handler.do_GET = do_get


def main() -> None:
    import nyaa_season_proxy as proxy
    install(proxy)
    proxy.run()


if __name__ == "__main__":
    main()
