# Changelog

## Unreleased

### Before you update

- A search now reports an error to Sonarr when every selected source fails. Sonarr may show the proxy as unavailable during an outage, where it used to show an empty search.
- Upgrades keep the legacy `/api` feed open if it was open before. To protect it, add the proxy feed key to its Sonarr entry, then set `LEGACY_API_REQUIRE_KEY=true`. New installations require the key.

### Fixed: missing results

- Shows with an apostrophe, a leading "The", an ampersand, or an accent in the title were rejected by tag routing because Sonarr simplifies the spelling. Examples are *As a Reincarnated Aristocrat, I'll Use My Appraisal Skill to Rise in the World*, *Frieren: Beyond Journey's End*, and *The Duke of Death and His Maid*.
- Anime searches required the exact full title. They now leave out words whose spelling varies between releases, such as "I'll" and "Ill".
- Anime searches through Prowlarr asked for the season twice, which hid releases labelled "Season 1" or "- 01".
- `01v2`, `S01E01v2`, `S01E01E02`, `- 01.mkv`, and episode numbers above 999 are now recognized. The `v2` label is kept for Sonarr.
- A resolution after the season, as in `Show - S01 - 1080p`, is no longer read as an episode number.
- Multi-season packs such as `S01-S03` and `S01+2+3` now appear in searches for every season they contain.

### Fixed: wrong results

- A release that names no season was renamed to whichever season was requested, so a search for S02E01 could return season 1's first episode. Such releases now count as season 1, unless their name matches an alternate title that Sonarr links to the requested season.
- A different show whose title shares the same words is no longer included. For example, a short title such as "As a Reincarnated Aristocrat" also returned *The World's Finest Assassin Gets Reincarnated in Another World as an Aristocrat*. The title words must now appear together and in order.
- Single `v2` episodes, multi-episode files, and recap episodes no longer appear as season packs.

### Fixed: reliability and security

- Searches by TVDB ID ask Sonarr for that one show instead of the whole library, so a large library no longer makes them time out. If Sonarr is briefly unavailable, the last known result is used.
- The app starts when Sonarr is unavailable. With tag routing set up, it used to stop and restart until Sonarr answered.
- Slow trackers in Prowlarr, such as LimeTorrents, get up to 40 seconds to answer. The proxy used to stop waiting after 10. `TORZNAB_TIMEOUT_SECONDS` changes this limit.
- Sonarr's test asks a tracker for its newest releases instead of searching for "batch" and "complete". Trackers with a slow search now pass it. Nyaa still uses the old request.
- Paging now works. Sonarr no longer receives the same results again on every page.
- A damaged rules file is backed up before the default rules are used.
- Syncing recognizes the proxy's own Sonarr entries when Sonarr hides their API key.
- The manager rejects a save that would overwrite a newer change and loads the latest version.
- Adding a rule works when the manager is opened over plain HTTP on a local network address.
- Sign-in pauses for an address after 10 failed attempts within five minutes.
- Log messages appear right away in the container log.

### Changed: look and readability

- The smallest text in the manager and the project guide is now 12px, up from 8 to 11px, and descriptions are larger.
- Hints and labels have more contrast in both themes. Fields, dropdowns, switches, and secondary buttons have a clearer outline.
- The button that removes a feed is red, so it no longer looks like a save button.
- Built-in rules use the lock icon in the navigation. The cog is only for Settings.
- The project guide uses the same type sizes as the manager and sentence case headings.

### Added

- Usenet feeds. A feed can now search usenet indexers from Prowlarr, such as altHUB or NZBgeek, and appears in Sonarr as a Newznab entry. Titles, NZB links, and usenet details reach Sonarr unchanged unless a custom rule changes the title. Two options, both on at first, shorten season searches: skip them for anime, and remove results from other seasons when an indexer ignores the season. Anime episode searches and all TV searches still run. Each indexer gets one show ID, because some return far fewer results when they get both the TVDB and IMDb ID. Run **Discover Prowlarr indexers** once after updating to see your usenet indexers.
- Feeds can be removed in the manager and through MCP (`delete_feed`). The next sync disables their Sonarr entries without deleting them.
- `SEARCH_TIMEOUT_SECONDS` limits the total time of a search. The default is 45 seconds.
- `LEGACY_API_REQUIRE_KEY` controls whether the legacy feed needs a key.

### Faster

- The Sonarr library loads in the background when the app starts, and later refreshes no longer hold up a search. With a large library, a search by title could wait more than 30 seconds for it.
- When Nyaa has more releases than fit on one page, the proxy asks for several season or episode spellings at once. It used to send up to 12 separate searches per title. Batches that name no season, such as `(01-12) [Batch]`, are found more often.
- The proxy searches the title first and sends narrower queries only when a source returns a full page. Most searches need one request per title and source, where they used to need up to 12.
- Sources and titles are searched in parallel, with at most two requests at a time per source.
- Rules are loaded once per search instead of several times per release.
- Expired searches are removed from memory, and the cache is limited to 500 searches.
