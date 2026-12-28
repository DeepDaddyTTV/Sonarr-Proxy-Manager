---
layout: default
title: Rules that fit your sources
description: Protected built-ins, scoped custom rules, and a non-Nyaa walkthrough.
permalink: /rules/
---

## Choose the profile first

Open **Proxy feeds / Edit rules** or the **Rule profile** picker. A rule in `lime-tv` does not affect `nyaa-anime`, legacy `/api`, or raw Prowlarr entries.

## Built-in rules

Built-in rules apply to torrent feeds. Usenet feeds use custom rules only; their [season options]({{ '/feeds/#usenet-indexers' | relative_url }}) are in **Edit feed**.

All eight start **locked**, not permanently immutable. Click the lock icon to unlock first, then edit/toggle. Lock again when finished. Unlocking changes available settings, not the built-in algorithm.

| Built-in | Behavior |
| --- | --- |
| Strip release years | Prevents bracketed years becoming episode numbers |
| Normalize season packs | Rewrites accepted Season / ordinal / Sxx forms to Sxx, and episodes to SxxExx. Packs of several seasons keep their title |
| Episode scans stay episodic | Excludes packs, multi-episode files, ranges, and wrong episodes |
| Season scans stay seasonal | Excludes singles, recaps, and partial ranges |
| Anchor the series match | Requires the first meaningful title words together and in order |
| Expand release queries | Searches the title first, then padded, unpadded, ordinal and year forms if a source returns a full page |
| Provide torrent links | Returns upstream download links/enclosures |
| Annotate Dual Audio | Adds Japanese / English titles and language attributes |

Legacy/Anime defaults enable all eight. New TV/both profiles disable year stripping, Anime pack normalization, query expansion, and Dual Audio annotation. General episode/season/series filtering stays active. Anime profiles clone legacy rules once, then stay independent.

### How the proxy reads a title

| Title | Read as |
| --- | --- |
| `Show S01E02`, `Show 1x02`, `Show S1 - 02` | Season 1, episode 2 |
| `Show - 02` | Season 1, episode 2, because no season is named |
| `Show - 02v2` | The same episode; the `v2` label is kept |
| `Show S01`, `Show Season 1`, `Show 1st Season` | A season 1 pack |
| `Show S01-S03`, `Show S01+2+3` | A pack that appears in searches for seasons 1, 2, and 3 |
| `Show S01E01-E12` | A season 1 pack. A range needs at least 10 episodes, or a word such as `Batch` or `Complete` |
| `Show S01E01-E03`, `Show S01E01E02` | A partial range, left out of both search types |
| `Show (01-12) [Batch]` | A pack with no season. It appears in every season search with its title unchanged, and Sonarr decides whether it fits |
| `Show S01 - 1080p` | A pack; a resolution is not an episode number |

A title that names no season can also match a later season if it contains an alternate title that Sonarr links to that season.

### How the proxy matches a show

The first three meaningful words of the title must appear next to each other and in order. Small words such as "the" and "of", punctuation, accents, and apostrophes are ignored, and a season, episode, or year may sit between the words. *As a Reincarnated Aristocrat* therefore does not match *The World's Finest Assassin Gets Reincarnated in Another World as an Aristocrat*. When Sonarr identifies the show by TVDB or IMDb ID, its main title and its alternate titles for the requested season are each searched and checked this way.

## Walkthrough: A LimeTorrents TV rule

1. Discover LimeTorrents and create a **TV only** feed selecting it.
2. Select that feed's **Edit rules / Add rule**.
3. Name it **Exclude sample TV releases** and match `SAMPLE`.
4. Set **Search scope = Episodes and seasons**.
5. Set **Indexer = LimeTorrents**, not Nyaa or All indexers.
6. Set **Action = Exclude matching results**, then save.

<figure><a href="{{ '/assets/screenshots/proxy-lime-rule.jpg' | relative_url }}"><img src="{{ '/assets/screenshots/proxy-lime-rule.jpg' | relative_url }}" alt="Complete custom rule editor excluding SAMPLE from LimeTorrents" /></a><figcaption>Current non-Nyaa rule editor. Custom rules start editable; optional locks protect against accidental changes.</figcaption></figure>

| Candidate | Outcome |
| --- | --- |
| Lime: `Example.Show.S01E02.SAMPLE.1080p` | Excluded |
| Lime: `Example.Show.S01E02.1080p` | Eligible for the matching episode request |
| Same SAMPLE title from another source | Unchanged by this source-specific rule |
| Pack during episode search | Rejected before custom rules |

Use specific literal text: SAMPLE can also match legitimate titles containing that word.

## Matching, scope, and actions

Matching is a **case-insensitive plain substring of the original title**, not regex. Source and request scope must both match. Custom rules run after built-in parsing/filtering and cannot rescue rejected candidates. Rules run in displayed order; matching exclusions stop the release even if another rule prefers it.

| Scope | Applies when |
| --- | --- |
| Episodes and seasons | Either targeted search type |
| Single episodes only | `season` and `ep` are supplied |
| Season packs only | `season` is supplied without `ep` |

**All indexers in this profile** means only that feed's selected upstreams.

| Action | Example | Effect |
| --- | --- | --- |
| Prefer | Match `[EMBER]` in Anime | Ranks accepted matches first; seeders sort within each group |
| Exclude | Match `SAMPLE` from Lime | Drops the release |
| Replace text | `Example.Show` to `Example Show` | First occurrence in normalized title; original title controls matching |
| Add label | Match `Dual Audio`, label `Preferred Audio` | Appends `[Preferred Audio]`, not audio-stream metadata |

Replacement/label fields appear only when needed. Prefer does not force a download: Sonarr still applies quality, language, custom formats, and rejection rules. Avoid misleading quality/language labels.

## Save and protect

Rules apply to subsequent requests without redeploying or Sonarr sync. Built-in unlocking saves separately before edits. Profiles persist in `/data/feed-rules/`; exports contain only the selected profile, but your own text can still be private. XML is the response format, not how you author rules: see [Reference]({{ '/reference/' | relative_url }}).
