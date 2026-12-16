"""Live numbers for the profile: GitHub (GraphQL), Modrinth, CurseForge and the Steam Workshop, cached in
data/stats.json.

Every source falls back to the cached copy when it fails, so a flaky API never blanks a picture.
"""
import datetime as dt
import json
import os
import re
import urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parent.parent / "data" / "stats.json"

# Languages that are not really "what I write": markup, build glue and engine-generated files.
IGNORED_LANGUAGES = {
    "HTML", "CSS", "SCSS", "Less", "Makefile", "CMake", "Batchfile", "Dockerfile", "ShaderLab", "HLSL", "GLSL",
    "Mathematica", "Roff", "Procfile", "Blade", "Twig", "Smarty", "Jupyter Notebook", "MDX", "Vue",
}

QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    contributionsCollection {
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
      commitContributionsByRepository(maxRepositories: 100) {
        repository { name isPrivate primaryLanguage { name } }
        contributions { totalCount }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount nodes { name stargazerCount latestRelease { tagName } }
    }
  }
}
"""


def _read(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "ZIPender-profile/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def _request(url, data=None, headers=None):
    return json.loads(_read(url, data, headers))


def _versions(text):
    """The version numbers in `text` ("1.8.3", "1.21.1"), in order. Splitting on everything else keeps this linear."""
    words = (w.strip(".") for w in re.split(r"[^\d.]+", text))
    return [w for w in words if "." in w and all(w.split("."))]


def fetch_github(login, token, hide_repos=(), hide_languages=()):
    """Contribution calendar, account age, public stars, and the languages of this year's commits.

    Languages are weighted by commits rather than bytes: byte counts are dominated by mirrored and generated
    code, while commits are what I actually wrote this year. A repo counts as its primary language.
    """
    headers = {"Authorization": f"bearer {token}", "Content-Type": "application/json"}
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    res = _request("https://api.github.com/graphql", body, headers)
    if "errors" in res:
        raise RuntimeError(res["errors"])
    user = res["data"]["user"]
    contrib = user["contributionsCollection"]

    days = [
        {"date": d["date"], "count": d["contributionCount"]}
        for w in contrib["contributionCalendar"]["weeks"]
        for d in w["contributionDays"]
    ]
    commits, private_seen = {}, False
    for c in contrib["commitContributionsByRepository"]:
        repo = c["repository"]
        private_seen |= repo["isPrivate"]
        lang = (repo["primaryLanguage"] or {}).get("name")
        if lang and lang not in IGNORED_LANGUAGES and lang not in hide_languages and repo["name"] not in hide_repos:
            commits[lang] = commits.get(lang, 0) + c["contributions"]["totalCount"]
    return {
        "created_at": user["createdAt"],
        "contributions": contrib["contributionCalendar"]["totalContributions"],
        "days": days,
        "stars": {r["name"]: r["stargazerCount"] for r in user["repositories"]["nodes"]},
        "releases": {r["name"]: r["latestRelease"]["tagName"].lstrip("v")
                     for r in user["repositories"]["nodes"] if r["latestRelease"]},
        "public_repos": user["repositories"]["totalCount"],
        "languages": dict(sorted(commits.items(), key=lambda kv: -kv[1])),
        "languages_include_private": private_seen,
    }


def fetch_modrinth(slug):
    p = _request(f"https://api.modrinth.com/v2/project/{slug}")
    versions = _request(f"https://api.modrinth.com/v2/project/{slug}/version")  # newest first
    return {"downloads": p["downloads"], "followers": p["followers"],
            "version": versions[0]["version_number"] if versions else None}


def fetch_curseforge(project_id):
    """Downloads, favorites (the ★ on the project page) and latest release of a CurseForge project, by its numeric
    ID. CurseForge's own API wants a key, so this asks api.curse.tools, a keyless mirror of it."""
    p = _request(f"https://api.curse.tools/v1/mods/{project_id}")["data"]
    files = sorted(p["latestFiles"], key=lambda f: f["fileDate"])
    files = [f for f in files if f["releaseType"] == 1] or files  # 1 = release, before betas and alphas
    latest = _versions(files[-1]["displayName"]) if files else []
    return {"downloads": p["downloadCount"], "favorites": p["favoriteCount"],
            "version": latest[-1] if latest else None}


def fetch_github_releases(repo):
    """Downloads of every file of every release of `repo` ("owner/name"), added up."""
    token = os.environ.get("PROFILE_TOKEN") or os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": f"bearer {token}"} if token else {}
    total, page = 0, 1
    while True:
        releases = _request(f"https://api.github.com/repos/{repo}/releases?per_page=100&page={page}", headers=headers)
        total += sum(a["download_count"] for r in releases for a in r["assets"])
        if len(releases) < 100:
            return {"downloads": total, "releases": len(releases) + (page - 1) * 100}
        page += 1


def fetch_steam(file_id):
    """Current subscribers and favorites of a Steam Workshop item, by the ID in its link (Steam's public API wants no
    key), and its version: the number its latest change note starts with ("1.3.5 : ..."). The change notes are only
    on the item's page, so a version that can't be read there is left out and the cached one stays."""
    form = f"itemcount=1&publishedfileids%5B0%5D={file_id}".encode()
    item = _request("https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/", form)
    item = item["response"]["publishedfiledetails"][0]
    out = {"subscribers": item["subscriptions"], "favorites": item["favorited"]}
    try:
        page = _read(f"https://steamcommunity.com/sharedfiles/filedetails/changelog/{file_id}")
    except Exception as e:  # noqa: BLE001 - the counts are still good
        print(f"steam {file_id} change notes: {e}; keeping the cached version")
        return out
    for note in re.findall(r'<p id="\d+">([^<]*)', page):  # newest first; some updates have no note
        if found := _versions(note.partition(":")[0]):
            out["version"] = found[0]
            break
    return out


# Outside projects named in profile.toml's placeholders, e.g. {downloads:modrinth/cobblemon_expeditions}, or
# each part of a sum like {downloads:modrinth/cobblemon_expeditions+curseforge/1470428}, or {favorites:steam/<id>}.
PLACEHOLDER = re.compile(r"\{[^}]*\}")
PROJECT_REF = re.compile(r"(modrinth|curseforge|releases|steam)/([^+}]+)")
FETCHERS = {"modrinth": fetch_modrinth, "curseforge": fetch_curseforge, "releases": fetch_github_releases,
            "steam": fetch_steam}


def load(profile, offline=False):
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    if offline:
        return cache

    token = os.environ.get("PROFILE_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        try:
            hide = profile.get("stats", {})
            gh = fetch_github(profile["login"], token, set(hide.get("hide_repos", [])), set(hide.get("hide_languages", [])))
            # The Action's own token only sees public repos; keep the language mix from a run that saw the
            # private ones rather than shrinking it to a handful of public repos.
            old = cache.get("github", {})
            if not gh["languages_include_private"] and old.get("languages_include_private"):
                gh["languages"] = old["languages"]
                gh["languages_include_private"] = True
            cache["github"] = gh
        except Exception as e:  # noqa: BLE001 - any failure means "use the cache"
            print(f"github: {e}; using the cached numbers")
    else:
        print("github: no PROFILE_TOKEN or GITHUB_TOKEN; using the cached numbers")

    refs = {m for text in _all_text(profile) for ph in PLACEHOLDER.findall(text) for m in PROJECT_REF.findall(ph)}
    for site, project in sorted(refs):
        try:
            fresh = FETCHERS[site](project)
        except Exception as e:  # noqa: BLE001
            print(f"{site} {project}: {e}; using the cached numbers")
            continue
        # A number the source left out this time (a version it couldn't read) keeps its cached value.
        known = cache.setdefault(site, {}).get(project, {})
        cache[site][project] = {**known, **{k: v for k, v in fresh.items() if v is not None}}

    cache["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False) + "\n")
    return cache


def _all_text(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _all_text(v)
    elif isinstance(node, list):
        for v in node:
            yield from _all_text(v)
