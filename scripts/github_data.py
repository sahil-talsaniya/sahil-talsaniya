"""GitHub GraphQL data fetching and PR aggregation for profile UI."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import urllib.request
from collections import OrderedDict
from typing import Any

GRAPHQL_URL = "https://api.github.com/graphql"

PR_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    login
    name
    pullRequests(first: 100, after: $cursor, orderBy: {field: CREATED_AT, direction: DESC}) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        state
        repository {
          name
          nameWithOwner
          owner {
            login
            avatarUrl(size: 64)
          }
        }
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


def fetch_avatar_data_uri(url: str) -> str:
    """Download an avatar image and return a base64 data URI for inline SVG use."""
    req = urllib.request.Request(url, headers={"User-Agent": "profile-stats-updater"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        content_type = resp.headers.get("Content-Type", "image/png").split(";")[0]
        raw = resp.read()
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{content_type};base64,{encoded}"


def collect_pr_profile(username: str) -> dict[str, Any]:
    """Fetch all external pull requests grouped by repository."""
    token = get_token()
    cursor: str | None = None
    all_nodes: list[dict[str, Any]] = []
    display_name = username

    while True:
        user_data = graphql_request(
            PR_QUERY, {"login": username, "cursor": cursor}, token
        )["user"]
        display_name = user_data["name"] or user_data["login"]
        pr_conn = user_data["pullRequests"]
        all_nodes.extend(pr_conn["nodes"])
        if not pr_conn["pageInfo"]["hasNextPage"]:
            break
        cursor = pr_conn["pageInfo"]["endCursor"]

    external = [
        node
        for node in all_nodes
        if node["repository"]["owner"]["login"].lower() != username.lower()
    ]

    merged_total = sum(1 for n in external if n["state"] == "MERGED")
    open_total = sum(1 for n in external if n["state"] == "OPEN")
    closed_total = sum(1 for n in external if n["state"] == "CLOSED")

    by_repo: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for node in external:
        repo = node["repository"]
        full_name = repo["nameWithOwner"]
        if full_name not in by_repo:
            label = repo["name"]
            if label.endswith(".github.io"):
                label = label[: -len(".github.io")]
            by_repo[full_name] = {
                "name": label,
                "name_with_owner": full_name,
                "owner": repo["owner"]["login"],
                "avatar_url": repo["owner"]["avatarUrl"],
                "merged": 0,
                "open": 0,
                "closed": 0,
            }
        state = node["state"]
        if state == "MERGED":
            by_repo[full_name]["merged"] += 1
        elif state == "OPEN":
            by_repo[full_name]["open"] += 1
        else:
            by_repo[full_name]["closed"] += 1

    repos_list = sorted(
        by_repo.values(),
        key=lambda r: (
            -(r["merged"] + r["open"] + r["closed"]),
            -r["merged"],
            -r["open"],
            r["name"].lower(),
        ),
    )

    avatar_cache: dict[str, str] = {}
    for item in repos_list:
        url = item["avatar_url"]
        if url not in avatar_cache:
            try:
                avatar_cache[url] = fetch_avatar_data_uri(url)
            except Exception:
                avatar_cache[url] = ""
        item["avatar_data_uri"] = avatar_cache[url]

    return {
        "login": username,
        "name": display_name,
        "total": len(external),
        "merged": merged_total,
        "open": open_total,
        "closed": closed_total,
        "repos": repos_list,
    }
