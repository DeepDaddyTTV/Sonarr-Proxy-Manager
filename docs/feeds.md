---
layout: default
title: Feeds and Sonarr setup
description: Choose your search sources and add separate proxy entries to Sonarr.
permalink: /feeds/
---

A **feed** is an entry Sonarr searches through the proxy. You choose which indexers it searches and which rules it applies. For example, `Sonarr Proxy Nyaa` can search Nyaa for anime while `Sonarr Proxy Lime` searches LimeTorrents for TV. They appear as separate entries in Sonarr, alongside any entries Prowlarr already added.

## Discover sources

Add and test each tracker in Prowlarr first. After saving proxy Settings, choose **Proxy feeds / Discover Prowlarr indexers**. Discovery imports enabled searchable torrent and usenet indexers and skips proxy entries to prevent loops. It does not change Prowlarr.

<figure><a href="{{ '/assets/screenshots/prowlarr-indexers.jpg' | relative_url }}"><img src="{{ '/assets/screenshots/prowlarr-indexers.jpg' | relative_url }}" alt="Full Prowlarr indexer list with demo Nyaa and LimeTorrents sources" /></a><figcaption>Real Prowlarr interface with synthetic data. Tracker categories describe capabilities; your proxy feed chooses its search lane.</figcaption></figure>

## Separate Nyaa and LimeTorrents

1. **Add feed**: name `Sonarr Proxy Nyaa`, ID `nyaa-anime`, **Anime only**, built-in **Nyaa** source.
2. Add `Sonarr Proxy Lime`, ID `lime-tv`, **TV only (Standard / Daily)**, discovered **LimeTorrents** source.
3. Save each feed. Its ID forms `/feeds/<id>/api` and cannot be changed later.
4. Select **Edit rules** for the intended feed. Profiles are independent of each other and legacy `/api`.
5. Select **Sync feeds to Sonarr**. Startup never registers Sonarr entries automatically.

<figure><a href="{{ '/assets/screenshots/proxy-feeds-full.jpg' | relative_url }}"><img src="{{ '/assets/screenshots/proxy-feeds-full.jpg' | relative_url }}" alt="Full manager feed list with independent Anime and TV entries" /></a><figcaption>Several sources can share one feed/profile. Discovery does not automatically add sources to every feed.</figcaption></figure>

<figure><a href="{{ '/assets/screenshots/proxy-lime-feed.jpg' | relative_url }}"><img src="{{ '/assets/screenshots/proxy-lime-feed.jpg' | relative_url }}" alt="Complete Lime TV feed editor selecting only LimeTorrents" /></a><figcaption>Only LimeTorrents is selected here. Source-specific custom rules can narrow further in a multi-source feed.</figcaption></figure>

Repeated sync updates manager-owned entries without duplicates. Disable a feed and sync to disable its Sonarr entry; nothing is deleted. Feed name/category/enabled changes need another sync. Rule changes do not.

The built-in **Nyaa** source asks Nyaa directly, so it is faster than **Nyaa.si** through Prowlarr, which spaces out its requests. It also keeps Nyaa's own titles: with Prowlarr's *Sonarr compatibility* option on, batches that name no season can arrive labelled `S01`. Built-in Nyaa answers anime searches only.

To switch an existing feed, edit it, select **Nyaa** instead of **Nyaa.si**, and save. No sync is needed. Custom rules limited to **Nyaa.si** need their **Indexer** changed too.

## Usenet indexers

A usenet feed searches indexers such as altHUB or NZBgeek through Prowlarr. It shortens season searches, where some indexers return hundreds of releases that Sonarr then has to check one by one.

1. Select **Discover Prowlarr indexers**, then **Add feed**.
2. Set **Feed type** to **Usenet**. A feed holds torrents or usenet, not both, and its type cannot be changed later.
3. Choose the season options and the indexers, then save.
4. Select **Sync feeds to Sonarr**. The feed appears as a **Newznab** entry with no tags, so every show uses it.

| Option | What it does |
| --- | --- |
| Skip anime season searches | Returns nothing when Sonarr searches a whole season of an anime. Anime episode searches and all TV searches still run. |
| Remove results from other seasons | For indexers that ignore the requested season. Titles that name no season stay, and so do packs that include the requested one. |

Anime means shows with the anime tag from [Settings / Series routing]({{ '/routing/' | relative_url }}). When no tag is set, it means shows with **Series Type = Anime**. A show that Sonarr does not know, or a search made while Sonarr is unavailable, counts as TV.

Titles, NZB links, and usenet details are passed on unchanged. Built-in rules do not apply to usenet feeds. Custom rules do.

**Use one feed per indexer when results run high.** Sonarr reads at most 1,000 results from each entry. Several large indexers in one feed can pass that for a long TV season, and Sonarr then misses the rest.

**Avoid searching twice.** Sonarr still searches the indexer entries that Prowlarr added. For each indexer in the usenet feed, open its original entry in Sonarr and turn off **Automatic Search** and **Interactive Search**. Leave **RSS** on there, because the proxy entry does not use it. If Prowlarr uses **Full Sync**, it can turn those switches back on. In that case give the indexer a **Sync Profile** in Prowlarr with only RSS enabled.

<figure><a href="{{ '/assets/screenshots/proxy-usenet-feed.jpg' | relative_url }}"><img src="{{ '/assets/screenshots/proxy-usenet-feed.jpg' | relative_url }}" alt="Usenet feed editor with both season options on and three indexers selected" /></a><figcaption>One usenet feed can hold several indexers. Sample data.</figcaption></figure>

## Verify in Sonarr

<figure><a href="{{ '/assets/screenshots/sonarr-indexers.jpg' | relative_url }}"><img src="{{ '/assets/screenshots/sonarr-indexers.jpg' | relative_url }}" alt="Full Sonarr Indexers page retaining the original Prowlarr entry beside proxy entries" /></a><figcaption>The demo keeps the direct entry and adds Sonarr Proxy Nyaa and Sonarr Proxy Lime with anime / tv tags.</figcaption></figure>

Check names, categories, tags, and interactive search under **Sonarr / Settings / Indexers**. Run a separate interactive episode and season search. Packs should not appear as proxy episode candidates. No download is needed to test configuration.

## Manual Torznab configuration

For manual setup choose **Settings / Indexers / Add / Torznab / Custom**. **Show Advanced** reveals API Path.

| Field | Nyaa Anime | Lime TV |
| --- | --- | --- |
| Name | `Sonarr Proxy Nyaa` | `Sonarr Proxy Lime` |
| URL | `http://sonarr-proxy-manager:8787` | Same reachable base URL |
| API Path | `/feeds/nyaa-anime/api` | `/feeds/lime-tv/api` |
| API Key | Your proxy key | Your proxy key |
| RSS | Disabled | Disabled |
| Interactive / Automatic | Enabled / optional | Enabled / optional |
| Categories, Series Type routing | Empty | Specific TV subcategories |
| Anime Categories | `5070` | Empty |
| Categories, Standard anime tag routing | `5070` | Specific TV subcategories |
| Tags, tag routing | Existing `anime` tag | Existing `tv` tag |

Do not append API Path to URL as well. New feeds always require a key. Generated keys are sent directly by **Sync feeds to Sonarr**; for manual setup set a known key privately in Settings or `PROXY_API_KEY`. Then **Test / Save**. The screenshot key is not usable.

<figure><a href="{{ '/assets/screenshots/sonarr-torznab.jpg' | relative_url }}"><img src="{{ '/assets/screenshots/sonarr-torznab.jpg' | relative_url }}" alt="Real Sonarr Torznab editor with synthetic URL and per-feed API Path" /></a><figcaption>Advanced settings can scroll independently of the page. See Routing for tag/category details.</figcaption></figure>

For a usenet feed choose **Newznab / Custom** instead, with the same URL and API Path form. Use `5000` and `5070` as Categories, `5070` as Anime Categories, and no tags.

## Remove a feed

Select the bin icon on the feed's card and confirm. Its URL stops working right away, and its rules are set aside as `feed-rules/<id>.removed.json`. Run **Sync feeds to Sonarr** to disable the matching Sonarr entry; the proxy never deletes Sonarr entries.

## Declarative and legacy feeds

Use the [Compose override]({{ '/assets/examples/compose.feeds.yaml' | relative_url }}) after replacing sample source IDs with your Prowlarr IDs. `PROXY_FEEDS_JSON` makes definitions read-only, not rules. Environment-declared feeds discover at startup unless disabled; they still require an explicit Sonarr sync.

Built-in Nyaa needs no Prowlarr. `UPSTREAM_INDEXERS_JSON` adds individual Prowlarr / Jackett Torznab endpoints, not arbitrary tracker URLs. See the [README's source examples](https://github.com/DeepDaddyTTV/Sonarr-Proxy-Manager#add-more-indexers).

Legacy `/api` retains its original sources/rules and does not adopt discovered sources. Keep RSS disabled. See [Sonarr's official indexer settings](https://wiki.servarr.com/sonarr/settings#indexers) and the [API reference]({{ '/reference/' | relative_url }}).
