"""Usenet feeds: search Newznab sources and pass their results to Sonarr unchanged."""

from __future__ import annotations

import copy
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

NEWZNAB_NS = "http://www.newznab.com/DTD/2010/feeds/attributes/"
ATOM_NS = "http://www.w3.org/2005/Atom"
PAGE_SIZE = 100
MAX_PAGES = 10
MAX_CACHED_SEARCHES = 50

ET.register_namespace("newznab", NEWZNAB_NS)

_CACHE: dict[str, tuple[float, list[ET.Element]]] = {}
_CACHE_LOCK = threading.Lock()


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def is_season_search(params: dict) -> bool:
    """A season without an episode. Daily shows send a year as the season."""
    return bool(re.fullmatch(r"\d{1,2}", params.get("season", ""))) and not params.get("ep")


def is_anime(series: list[dict], anime_tag_id: int | None) -> bool:
    """Use the anime tag when one is set up, and Sonarr's series type otherwise."""
    if not series:
        return False
    if anime_tag_id is not None:
        return all(anime_tag_id in (value.get("tags") or []) for value in series)
    return all(str(value.get("seriesType", "")).casefold() == "anime" for value in series)


def source_parameters(source: dict, params: dict, title: str) -> list[tuple[str, str]] | None:
    """Translate Sonarr's request into one that this source supports."""
    supported = {str(value).casefold() for value in source.get("tvSearchParams") or []}
    query, season, episode = (params.get(key, "") for key in ("q", "season", "ep"))
    identifiers = [(key, params[key]) for key in ("tvdbid", "imdbid") if params.get(key)]
    common = [("cat", params["cat"])] if params.get("cat") else []
    common.append(("extended", "1"))
    if not (query or identifiers):
        return [("t", "tvsearch" if supported else "search"), *common]

    # Some indexers return far fewer results when they get two IDs for one show.
    usable = [(key, value) for key, value in identifiers if key in supported][:1]
    if not usable:
        query = query or title
        if not query:
            return None
    if params.get("t") == "search" and query:
        return [("t", "search"), ("q", query), *common]
    if (season and "season" not in supported) or (episode and "ep" not in supported) or not supported:
        # Without season support, the season has to be part of the text.
        query = query or title
        if not query:
            return None
        if re.fullmatch(r"\d{4}", season) and re.fullmatch(r"\d{2}/\d{2}", episode):
            query += f" {season}-{episode.replace('/', '-')}"
        elif re.fullmatch(r"\d{4}", season):
            query += f" {season}"
        elif season.isdigit():
            query += f" S{int(season):02d}" + (f"E{int(episode):02d}" if episode.isdigit() else "")
        return [("t", "search"), ("q", query), *common]
    numbering = [(key, value) for key, value in (("season", season), ("ep", episode)) if value]
    return [("t", "tvsearch"), *([("q", query)] if query else []), *usable, *numbering, *common]


def fetch(source: dict, parameters: list[tuple[str, str]], *, pages: int, user_agent: str,
          timeout: float, deadline: float, ttl: float) -> list[ET.Element]:
    """Read a source page by page, because Sonarr only asks for more after a full page."""
    parts = urllib.parse.urlsplit(source["url"])
    cache_key = f"{source['url']}|{pages}|{urllib.parse.urlencode(parameters)}"
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
    if cached and time.time() - cached[0] < ttl:
        return cached[1]

    items: list[ET.Element] = []
    complete = True
    for page in range(pages):
        remaining = deadline - time.monotonic()
        query = [*parameters, ("offset", str(page * PAGE_SIZE)), ("limit", str(PAGE_SIZE))]
        if source.get("api_key"):
            query.append(("apikey", source["api_key"]))
        url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
        request = urllib.request.Request(url, headers={"User-Agent": user_agent})
        try:
            if remaining <= 0:
                raise TimeoutError
            with urllib.request.urlopen(request, timeout=min(timeout, remaining)) as response:
                root = ET.fromstring(response.read())
            if root.tag == "error":
                raise ValueError("Upstream Newznab request failed")
        except (OSError, ValueError, ET.ParseError):
            if not items:
                raise
            # Results that already arrived are better than none.
            complete = False
            break
        found = root.findall("./channel/item")
        items.extend(found)
        if len(found) < PAGE_SIZE:
            break

    if complete:
        with _CACHE_LOCK:
            now = time.time()
            for key in [key for key, value in _CACHE.items() if now - value[0] >= ttl]:
                del _CACHE[key]
            while len(_CACHE) >= MAX_CACHED_SEARCHES:
                del _CACHE[next(iter(_CACHE))]
            _CACHE[cache_key] = (now, items)
    return items


def search(sources: list[dict], params: dict, title: str, *, user_agent: str, timeout: float,
           search_timeout: float, ttl: float) -> list[tuple[str, ET.Element]] | None:
    """Return (source id, item) pairs, or None when every source failed."""
    requests = [(source, source_parameters(source, params, title)) for source in sources]
    requests = [(source, parameters) for source, parameters in requests if parameters is not None]
    if not requests:
        return []
    has_terms = any(params.get(key) for key in ("q", "tvdbid", "imdbid"))
    deadline = time.monotonic() + search_timeout
    results: list[tuple[str, ET.Element]] = []
    seen = set()
    answered = False
    pool = ThreadPoolExecutor(max_workers=len(requests), thread_name_prefix="usenet")
    try:
        futures = [(source, pool.submit(fetch, source, parameters, pages=MAX_PAGES if has_terms else 1,
                                        user_agent=user_agent, timeout=timeout, deadline=deadline, ttl=ttl))
                   for source, parameters in requests]
        for source, future in futures:
            try:
                items = future.result(timeout=max(0, deadline - time.monotonic()) + 1)
            except Exception as error:
                detail = f" {error.code}" if hasattr(error, "code") else ""
                print(f"fetch failed for indexer={source['id']!r}: {type(error).__name__}{detail}")
                continue
            answered = True
            for item in items:
                key = item.findtext("guid") or item.findtext("link") or item.findtext("title")
                if (source["id"], key) not in seen:
                    seen.add((source["id"], key))
                    results.append((source["id"], item))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return results if answered else None


def feed_xml(items: list[ET.Element], name: str, self_url: str, *, offset: int, total: int) -> bytes:
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = name
    ET.SubElement(channel, "description").text = "Usenet results from the sources selected for this feed"
    ET.SubElement(channel, "link").text = self_url
    ET.SubElement(channel, f"{{{ATOM_NS}}}link", href=self_url, rel="self", type="application/rss+xml")
    ET.SubElement(channel, f"{{{NEWZNAB_NS}}}response", offset=str(offset), total=str(total))
    channel.extend(items)
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def with_title(item: ET.Element, title: str) -> ET.Element:
    """Copy an item before renaming it, because cached items are shared."""
    if item.findtext("title") == title:
        return item
    item = copy.deepcopy(item)
    item.find("title").text = title
    return item
