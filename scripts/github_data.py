"""GitHub GraphQL data fetching and aggregation for profile components."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import urllib.request
from typing import Any

GRAPHQL_URL = "https://api.github.com/graphql"

BASE_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    name
    createdAt
    followers { totalCount }
    following { totalCount }
    repositories(first: 100, privacy: PUBLIC, ownerAffiliations: OWNER) {
      totalCount
      nodes {
        name
        url
        isFork
        stargazerCount
        forkCount
        pushedAt
        primaryLanguage { name }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
    pullRequests(first: 50, orderBy: {field: CREATED_AT, direction: DESC}) {
      totalCount
      nodes {
        state
        repository { nameWithOwner }
      }
    }
    issues {
      totalCount
    }
  }
}
"""

YEARLY_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      contributionCalendar {
        totalContributions
      }
    }
  }
}
"""


def get_token() -> str:
    """Resolve a GitHub token from the environment or gh CLI."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    result = subprocess.run(
        ["gh", "auth", "token"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def graphql_request(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    """Execute a GraphQL POST request against GitHub."""
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-stats-updater",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


def compute_streaks(weeks: list[dict[str, Any]]) -> tuple[int, int]:
    """Return (current_streak_days, best_streak_days) from calendar weeks."""
    days = [day for week in weeks for day in week["contributionDays"]]
    days.sort(key=lambda d: d["date"])

    best = 0
    running = 0
    for day in days:
        if day["contributionCount"] > 0:
            running += 1
            best = max(best, running)
        else:
            running = 0

    today_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    past_or_today = [d for d in days if d["date"] <= today_str]
    current = 0
    if past_or_today:
        idx = len(past_or_today) - 1
        if past_or_today[idx]["contributionCount"] == 0 and idx > 0:
            idx -= 1
        while idx >= 0 and past_or_today[idx]["contributionCount"] > 0:
            current += 1
            idx -= 1

    return current, best


def collect_stats(username: str, token: str) -> dict[str, Any]:
    """Fetch profile metadata, contributions, PR summary, and languages."""
    base = graphql_request(BASE_QUERY, {"login": username}, token)["user"]
    created_year = int(base["createdAt"][:4])
    current_year = dt.datetime.now(dt.timezone.utc).year

    all_time_contributions = 0
    all_time_commits = 0

    for year in range(created_year, current_year + 1):
        yr_data = graphql_request(
            YEARLY_QUERY,
            {
                "login": username,
                "from": f"{year}-01-01T00:00:00Z",
                "to": f"{year}-12-31T23:59:59Z",
            },
            token,
        )["user"]["contributionsCollection"]
        all_time_contributions += yr_data["contributionCalendar"]["totalContributions"]
        all_time_commits += yr_data["totalCommitContributions"]

    repos = base["repositories"]["nodes"]
    own_repos = [r for r in repos if not r["isFork"]]
    fork_repos = [r for r in repos if r["isFork"]]

    total_stars = sum(r["stargazerCount"] for r in repos)
    total_forks = sum(r["forkCount"] for r in repos)

    lang_totals: dict[str, dict[str, Any]] = {}
    for repo in own_repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#58a6ff"
            if name not in lang_totals:
                lang_totals[name] = {"size": 0, "color": color}
            lang_totals[name]["size"] += edge["size"]

    sorted_langs = sorted(
        (
            {"name": k, "size": v["size"], "color": v["color"]}
            for k, v in lang_totals.items()
        ),
        key=lambda item: item["size"],
        reverse=True,
    )
    total_lang_bytes = sum(item["size"] for item in sorted_langs) or 1
    for item in sorted_langs:
        item["pct"] = (item["size"] / total_lang_bytes) * 100.0

    pr_nodes = base["pullRequests"]["nodes"]
    merged_prs = sum(1 for p in pr_nodes if p["state"] == "MERGED")
    open_prs = sum(1 for p in pr_nodes if p["state"] == "OPEN")
    closed_prs = sum(1 for p in pr_nodes if p["state"] == "CLOSED")
    pr_repos_count = len({p["repository"]["nameWithOwner"] for p in pr_nodes})

    calendar = base["contributionsCollection"]["contributionCalendar"]
    weeks = calendar["weeks"]
    current_streak, best_streak = compute_streaks(weeks)
    created_dt = dt.datetime.strptime(base["createdAt"][:10], "%Y-%m-%d")

    return {
        "login": base["login"],
        "name": base["name"] or base["login"],
        "created_label": created_dt.strftime("%b %Y"),
        "followers": base["followers"]["totalCount"],
        "public_repos_total": base["repositories"]["totalCount"],
        "own_repos_count": len(own_repos),
        "fork_repos_count": len(fork_repos),
        "total_stars": total_stars,
        "total_forks": total_forks,
        "last_year_contributions": calendar["totalContributions"],
        "all_time_contributions": all_time_contributions,
        "all_time_commits": all_time_commits,
        "pr_total": base["pullRequests"]["totalCount"],
        "pr_merged": merged_prs,
        "pr_open": open_prs,
        "pr_closed": closed_prs,
        "pr_repos_count": pr_repos_count,
        "issues_total": base["issues"]["totalCount"],
        "current_streak": current_streak,
        "best_streak": best_streak,
        "weeks": weeks,
        "languages": sorted_langs,
        "own_repos": [
            r
            for r in sorted(own_repos, key=lambda r: r["pushedAt"] or "", reverse=True)
            if r["name"].lower() != username.lower()
        ],
    }
