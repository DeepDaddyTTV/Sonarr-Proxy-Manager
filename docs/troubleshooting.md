---
layout: default
title: Troubleshooting
description: Isolate the failing connection, feed, and request before changing settings.
permalink: /troubleshooting/
---

## Connection test fails

Save Settings first. Check base URL, API key, and reachability **from the proxy container**, not just your browser. Shared-network peers use service names; native Docker Desktop host apps use `host.docker.internal`. Sonarr, Prowlarr, and proxy keys are separate. Test saved connections independently.

## Source not discovered

Test it in Prowlarr: it must be enabled and searchable. After updating from a version without usenet feeds, discover again to see usenet indexers. The feed editor lists only indexers that match the feed type. Save the connection and discover again. Proxy entries are skipped to avoid recursion. Discovery alone does not add sources to feeds or the legacy endpoint.

## Standard anime uses the wrong feed

Check the show's existing anime tag, saved proxy routing label, and a fresh Sonarr sync. Anime needs `5070` in regular Categories for Standard numbering. TV must not use `5070` or broad parent `5000`. Unknown/ambiguous series fail closed; allow five minutes for cached metadata.

Check the **Indexer** column. A raw Prowlarr result is outside the proxy, not evidence that proxy routing failed. See [Routing]({{ '/routing/' | relative_url }}).

## Episodes and packs mix

Verify the result's indexer and feed profile. Episode/season isolation built-ins should be enabled. Episode requests have `season` and `ep`; season requests omit `ep`. Preferences do not override classification. Missing individual releases should return no proxy episode candidate, not a substituted pack.

## Empty / disabled feeds

Check selected sources, feed enable state, request categories, tags, and custom exclusions. Disable a feed and sync to disable its Sonarr entry. Rediscover after Prowlarr source changes. Environment-declared feeds remain read-only until `PROXY_FEEDS_JSON` is removed and the container recreated.

Sonarr reports the proxy as unavailable when every selected source fails, instead of showing an empty search. Look for `fetch failed` in the container log; it names the source.

## A usenet feed returns nothing for a season

If the show is anime, **Skip anime season searches** is on. Search a single episode, or turn the option off in **Edit feed**. For a TV show, check that it does not have the anime tag in Sonarr.

## A show is missing under its Japanese title

The proxy can only search names that Sonarr knows. Check the show's alternate titles in Sonarr, and make sure the Sonarr connection in Settings works.

A release that names no season, such as `Show - 01`, is treated as season 1. For a later season it is accepted only when its name matches an alternate title that Sonarr links to that season.

## A different show appears

Keep **Anchor the series match** enabled in that feed's profile. It compares title words, so a very short title or alternate title can still match a longer one that contains it. Exclude such a release with a custom rule. See [How the proxy matches a show]({{ '/rules/#how-the-proxy-matches-a-show' | relative_url }}).

## The first search after a restart is slow

The proxy loads the Sonarr library when it starts. With a large library this can take half a minute, and a search by title waits for it. Later refreshes run in the background. If the log says `sonarr library load failed`, test the Sonarr connection in Settings.

## The rules file is damaged

If `custom-rules.json` cannot be read, the proxy keeps a copy named `custom-rules.json.damaged-<id>` beside it, uses the default rules, and writes a message to the log. Repair the copy, put it back as `custom-rules.json`, and restart the container. A damaged feed profile stops that feed until you restore or delete its file in `feed-rules`.

## Manual Torznab test fails

Separate base URL and API Path. Use `/feeds/<id>/api` for new feeds, `/api` for legacy, never `/manager/`. New feeds need the proxy key. Generated keys are sent during sync; set a known key privately for manual setup. See the [setup table]({{ '/feeds/#manual-torznab-configuration' | relative_url }}).

## Manager 404 or login problems

Open `/manager/` on the actual proxy port. `/health` alone does not prove reverse-proxy backend/path correctness. Configure both auth variables. After 10 failed sign-ins within five minutes, the manager asks that address to wait. Secure cookies require HTTPS. DNS, VPN routes, ingress, and application health are separate layers.

## Safe bug reports

Include build number, source type, anonymized title, request shape, rule names, expected and actual outcome. Do not post API keys, cookies, private hostnames, environment dumps, `integrations.json`, or media paths. Review exports and images before attaching them publicly.
