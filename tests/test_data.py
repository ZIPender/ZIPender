"""data.py's reading of what the sites answer, with the network replaced by canned replies."""
import json

import pytest

import data

# The Workshop change notes page, cut down: newest first, and an update can have an empty note.
CHANGELOG = """
<div class="changelog headline">Update: 16 Dec @ 9:00am</div><p id="1797400000"></p>
<div class="changelog headline">Update: 15 Dec @ 6:22am</div>
<p id="1797344567">1.3.5 : Update on 12/15/2026 03:22:47 PM<br>Show Me Your Hands: compatibility.</p>
<div class="changelog headline">Update: 21 Nov @ 2:29pm</div><p id="1795300156">1.3.3 : Update on 11/21/2026</p>
"""


def steam_api(subscriptions=3768, favorited=608):
    return {"response": {"publishedfiledetails": [{"subscriptions": subscriptions, "favorited": favorited}]}}


@pytest.mark.parametrize(("text", "expected"), [
    ("cobblemon_expeditions-fabric-1.21.1-1.8.3.jar", ["1.21.1", "1.8.3"]),
    ("Shadowbound 1.0.2.", ["1.0.2"]),
    ("1.3.5 ", ["1.3.5"]),
    ("Update on 12/15/2026 03:22:47 PM", []),
    ("1..2 and 7", []),
    ("", []),
])
def test_versions(text, expected):
    assert data._versions(text) == expected


def test_request_reads_json(tmp_path):
    reply = tmp_path / "reply.json"
    reply.write_text('{"downloads": 352815, "title": "Prison Expanded — 1.3.5"}', encoding="utf-8")
    assert data._request(reply.as_uri()) == {"downloads": 352815, "title": "Prison Expanded — 1.3.5"}


def test_fetch_steam_reads_counts_and_latest_version(monkeypatch):
    asked = []
    monkeypatch.setattr(data, "_request", lambda *args: asked.append(args[1:]) or steam_api())
    monkeypatch.setattr(data, "_read", lambda *_: CHANGELOG)
    assert data.fetch_steam("3827258534") == {"subscribers": 3768, "favorites": 608, "version": "1.3.5"}
    assert asked == [(b"itemcount=1&publishedfileids%5B0%5D=3827258534",)]


def test_fetch_steam_keeps_counts_when_change_notes_fail(monkeypatch):
    def offline(*_):
        raise OSError("timed out")

    monkeypatch.setattr(data, "_request", lambda *_: steam_api())
    monkeypatch.setattr(data, "_read", offline)
    assert data.fetch_steam("1") == {"subscribers": 3768, "favorites": 608}


def test_fetch_steam_without_a_version_in_the_notes(monkeypatch):
    monkeypatch.setattr(data, "_request", lambda *_: steam_api())
    monkeypatch.setattr(data, "_read", lambda *_: '<p id="1">Fixed a typo: thanks!</p>')
    assert "version" not in data.fetch_steam("1")


def test_fetch_curseforge_takes_the_newest_release(monkeypatch):
    files = [
        {"fileDate": "2026-12-01", "releaseType": 1, "displayName": "mod-fabric-1.21.1-1.8.3"},
        {"fileDate": "2026-12-05", "releaseType": 2, "displayName": "mod-fabric-1.21.1-1.9.0-beta"},
        {"fileDate": "2026-11-01", "releaseType": 1, "displayName": "mod-fabric-1.21.1-1.8.2"},
    ]
    reply = {"data": {"downloadCount": 10, "favoriteCount": 2, "latestFiles": files}}
    monkeypatch.setattr(data, "_request", lambda *_: reply)
    assert data.fetch_curseforge("1") == {"downloads": 10, "favorites": 2, "version": "1.8.3"}


@pytest.fixture
def cache(monkeypatch, tmp_path):
    path = tmp_path / "stats.json"
    path.write_text(json.dumps({"steam": {"7": {"subscribers": 1, "favorites": 1, "version": "1.0.0"}}}))
    monkeypatch.setattr(data, "CACHE", path)
    monkeypatch.delenv("PROFILE_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return path


PROFILE = {"login": "someone", "fetch": {"lines": [["Mods", "{subscribers:steam/7} subscribers"]]}}


def test_load_keeps_a_cached_number_the_source_left_out(monkeypatch, cache):
    monkeypatch.setitem(data.FETCHERS, "steam", lambda *_: {"subscribers": 5, "favorites": 2})
    expected = {"subscribers": 5, "favorites": 2, "version": "1.0.0"}
    assert data.load(PROFILE)["steam"]["7"] == expected
    assert json.loads(cache.read_text())["steam"]["7"] == expected


@pytest.mark.usefixtures("cache")
def test_load_keeps_the_cache_when_a_source_fails(monkeypatch):
    def down(*_):
        raise OSError("503")

    monkeypatch.setitem(data.FETCHERS, "steam", down)
    assert data.load(PROFILE)["steam"]["7"] == {"subscribers": 1, "favorites": 1, "version": "1.0.0"}
