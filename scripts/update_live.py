#!/usr/bin/env python3
"""
Live GitHub Profile Updater for Boerhan06.
Fetches real-time public repositories, contribution streak, and language stats
from GitHub API, updates README.md (between LIVE-REPOS markers), and generates
adaptive Light & Dark live telemetry SVGs in Montserrat & Inter.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

USERNAME = os.environ.get("GITHUB_USERNAME", "Boerhan06")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
ROOT = pathlib.Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
ASSETS_DIR = ROOT / "assets"

LANG_COLORS = {
    "TypeScript": "#3178C6",
    "JavaScript": "#F1E05A",
    "Python": "#3572A5",
    "Jupyter Notebook": "#DA5B0B",
    "Dart": "#00B4AB",
    "Rust": "#DEA584",
    "C++": "#F34B7D",
    "Java": "#B07219",
    "PHP": "#4F5D95",
    "HTML": "#E34C26",
    "CSS": "#563D7C",
    "Shell": "#89E051",
    "Other": "#64748B",
}


def http_get(url: str, headers: dict[str, str] | None = None) -> bytes:
    req_headers = {
        "User-Agent": f"{USERNAME}-live-profile-updater",
        "Accept": "application/vnd.github+json",
    }
    if TOKEN and "api.github.com" in url:
        req_headers["Authorization"] = f"Bearer {TOKEN}"
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read()


def http_graphql(query: str, variables: dict) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "User-Agent": f"{USERNAME}-live-profile-updater",
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_profile_and_repos() -> tuple[dict, list[dict]]:
    user = json.loads(http_get(f"https://api.github.com/users/{USERNAME}").decode("utf-8"))
    repos: list[dict] = []
    page = 1
    while page <= 5:
        batch = json.loads(
            http_get(
                f"https://api.github.com/users/{USERNAME}/repos?sort=pushed&per_page=100&page={page}"
            ).decode("utf-8")
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return user, repos


def compute_streaks(days: list[tuple[str, int]]) -> dict:
    """days: sorted list of (YYYY-MM-DD, count)."""
    if not days:
        return {
            "total": 0,
            "current_streak": 0,
            "longest_streak": 0,
            "current_range": "—",
            "longest_range": "—",
        }

    days_sorted = sorted(days, key=lambda x: x[0])
    total = sum(c for _, c in days_sorted)

    # Longest streak
    longest = 0
    longest_start = longest_end = ""
    run = 0
    run_start = ""
    for d_str, count in days_sorted:
        if count > 0:
            if run == 0:
                run_start = d_str
            run += 1
            if run >= longest:
                longest = run
                longest_start = run_start
                longest_end = d_str
        else:
            run = 0

    # Current streak in WIB (UTC+7), allowing today to have 0 commits if yesterday had > 0
    wib = dt.timezone(dt.timedelta(hours=7))
    today_wib = dt.datetime.now(wib).date()
    day_map = {d: c for d, c in days_sorted}
    cursor = today_wib
    if day_map.get(cursor.isoformat(), 0) == 0:
        cursor = cursor - dt.timedelta(days=1)

    current = 0
    curr_end = cursor
    curr_start = cursor
    while day_map.get(cursor.isoformat(), 0) > 0:
        current += 1
        curr_start = cursor
        cursor = cursor - dt.timedelta(days=1)

    def fmt_range(s: str, e: str) -> str:
        if not s or not e:
            return "—"
        ds = dt.date.fromisoformat(s)
        de = dt.date.fromisoformat(e)
        if ds == de:
            return ds.strftime("%b %d")
        return f"{ds.strftime('%b %d')} – {de.strftime('%b %d')}"

    return {
        "total": total,
        "current_streak": current,
        "longest_streak": longest,
        "current_range": fmt_range(curr_start.isoformat(), curr_end.isoformat()) if current > 0 else "Start today!",
        "longest_range": fmt_range(longest_start, longest_end) if longest > 0 else "—",
    }


def fetch_contributions() -> dict:
    # Prefer official GraphQL API when GITHUB_TOKEN is present (GitHub Actions)
    if TOKEN:
        wib = dt.timezone(dt.timedelta(hours=7))
        now_wib = dt.datetime.now(wib)
        to_iso = now_wib.replace(hour=23, minute=59, second=59, microsecond=0).isoformat()
        from_iso = (now_wib - dt.timedelta(days=365)).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        query = """
        query($login: String!, $from: DateTime!, $to: DateTime!) {
          user(login: $login) {
            contributionsCollection(from: $from, to: $to) {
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
          }
        }
        """
        try:
            res = http_graphql(query, {"login": USERNAME, "from": from_iso, "to": to_iso})
            cal = res["data"]["user"]["contributionsCollection"]["contributionCalendar"]
            days = [
                (d["date"], int(d["contributionCount"]))
                for w in cal["weeks"]
                for d in w["contributionDays"]
            ]
            stats = compute_streaks(days)
            stats["total"] = int(cal["totalContributions"])
            return stats
        except Exception as exc:
            print(f"[warn] GraphQL fallback to public calendar: {exc}")

    # Fallback: Fast public GitHub contributions JSON API (works without token)
    try:
        data = json.loads(
            http_get(
                f"https://github-contributions-api.jogruber.de/v4/{USERNAME}?y=last",
                headers={"Accept": "application/json"},
            ).decode("utf-8")
        )
        days = [(d["date"], int(d["count"])) for d in data.get("contributions", [])]
        stats = compute_streaks(days)
        if isinstance(data.get("total"), dict) and "lastYear" in data["total"]:
            stats["total"] = int(data["total"]["lastYear"])
        return stats
    except Exception as exc:
        print(f"[warn] Contributions fallback failed: {exc}")
        return compute_streaks([])


def badge_url(lang: str) -> str:
    label = lang or "Project"
    color = LANG_COLORS.get(label, "475569").lstrip("#")
    encoded = urllib.parse.quote(label.replace("-", "--").replace("_", "__"))
    return f"https://img.shields.io/badge/{encoded}-{color}?style=flat-square"


def build_live_repos_markdown(repos: list[dict], synced_wib: str) -> str:
    own_repos = [
        r for r in repos
        if not r.get("fork") and r.get("name", "").lower() != USERNAME.lower()
    ]
    latest = own_repos[:6]

    lines = [
        "| Repository | Primary Stack | Stars | Last Pushed | Description |",
        "| :--- | :--- | :---: | :---: | :--- |",
    ]
    for r in latest:
        name = r["name"]
        url = r["html_url"]
        lang = r.get("language") or "Multi-Stack"
        stars = r.get("stargazers_count", 0)
        pushed = (r.get("pushed_at") or "")[:10]
        desc = (r.get("description") or "Active repository — explore source code & commits.").strip()
        if len(desc) > 90:
            desc = desc[:87].rstrip() + "..."
        desc = desc.replace("|", "\\|")
        lines.append(
            f"| **[`{name}`]({url})** | ![{lang}]({badge_url(lang)}) | ⭐ `{stars}` | `{pushed}` | {desc} |"
        )

    lines.append("")
    lines.append(f"<sub>⚡ Auto-synced live from GitHub API • Last updated: **{synced_wib}**</sub>")
    return "\n".join(lines)


def render_live_stats_svg(
    *,
    dark: bool,
    streak: dict,
    public_repos: int,
    total_stars: int,
    followers: int,
    top_langs: list[tuple[str, float]],
    synced_wib: str,
) -> str:
    if dark:
        bg1, bg2, border = "#0D1117", "#111C28", "#1E293B"
        card_bg, card_border = "#161E2E", "#26334A"
        title_c, text_c, muted_c = "#F8FAFC", "#E2E8F0", "#94A3B8"
        accent_gold, accent_green, accent_blue = "#FACC15", "#22C55E", "#60A5FA"
        ring_track = "#1E293B"
        shadow_c, shadow_op = "#000000", "0.45"
        pill_bg, pill_stroke, pill_txt = "#14532D", "#22C55E", "#86EFAC"
    else:
        bg1, bg2, border = "#FFFFFF", "#FAF6EE", "#E2D9C8"
        card_bg, card_border = "#FFFFFF", "#E5DDD0"
        title_c, text_c, muted_c = "#0F172A", "#1E293B", "#64748B"
        accent_gold, accent_green, accent_blue = "#B45309", "#166534", "#1E3A8A"
        ring_track = "#E5E7EB"
        shadow_c, shadow_op = "#0F172A", "0.09"
        pill_bg, pill_stroke, pill_txt = "#DCFCE7", "#16A34A", "#166534"

    # Ring progress (cap visual fill at 30 days = 100%, min 12% if > 0)
    curr = streak["current_streak"]
    circumference = 2 * 3.14159 * 42  # ~263.89
    pct = min(1.0, max(0.12, curr / 30.0)) if curr > 0 else 0.04
    dash_offset = circumference * (1.0 - pct)

    # Stacked top languages bar (width 470)
    bar_x = 0.0
    bar_w = 470.0
    lang_rects = []
    lang_legend = []
    for idx, (lang, share) in enumerate(top_langs[:5]):
        seg_w = max(8.0, bar_w * share)
        color = LANG_COLORS.get(lang, "#64748B")
        lang_rects.append(
            f'<rect x="{bar_x:.1f}" y="0" width="{seg_w:.1f}" height="10" fill="{color}"/>'
        )
        bar_x += seg_w
        lx = (idx % 3) * 160
        ly = 30 + (idx // 3) * 20
        lang_legend.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{color}"/>'
            f'<text x="{lx + 15}" y="{ly}" fill="{text_c}" font-size="11.5" class="inter">'
            f'{html.escape(lang)} <tspan fill="{muted_c}">{share * 100:.0f}%</tspan></text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 250" width="1160" height="250" role="img" aria-label="Boerhan06 Live GitHub Streak and Telemetry">
  <defs>
    <linearGradient id="liveBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{bg1}"/>
      <stop offset="100%" stop-color="{bg2}"/>
    </linearGradient>
    <filter id="liveShadow" x="-4%" y="-8%" width="108%" height="122%">
      <feDropShadow dx="0" dy="7" stdDeviation="8" flood-color="{shadow_c}" flood-opacity="{shadow_op}"/>
    </filter>
    <clipPath id="langBarClip">
      <rect x="0" y="0" width="470" height="10" rx="5"/>
    </clipPath>
    <style>
      .mont {{ font-family: 'Montserrat', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }}
      .inter {{ font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }}
      @keyframes livePulse {{ 0%, 100% {{ opacity: 0.45; }} 50% {{ opacity: 1; }} }}
      .dot {{ animation: livePulse 2s ease-in-out infinite; }}
    </style>
  </defs>

  <!-- Main Card -->
  <rect x="14" y="10" width="1132" height="224" rx="18" fill="url(#liveBg)" stroke="{border}" stroke-width="1.6" filter="url(#liveShadow)"/>

  <!-- Header Row -->
  <text x="42" y="44" fill="{title_c}" font-size="16" font-weight="800" class="mont">LIVE SURVEY CORPS TELEMETRY</text>
  <rect x="330" y="27" width="96" height="22" rx="11" fill="{pill_bg}" stroke="{pill_stroke}" stroke-width="1"/>
  <circle class="dot" cx="344" cy="38" r="3.8" fill="{accent_green}"/>
  <text x="355" y="42" fill="{pill_txt}" font-size="10.5" font-weight="700" class="mont">LIVE SYNC</text>
  <text x="1118" y="42" fill="{muted_c}" font-size="11.5" text-anchor="end" class="inter">Updated: {html.escape(synced_wib)}</text>

  <line x1="42" y1="60" x2="1118" y2="60" stroke="{border}" stroke-width="1.2"/>

  <!-- COLUMN 1: CURRENT STREAK RING -->
  <g transform="translate(152, 138)">
    <circle cx="0" cy="0" r="42" fill="none" stroke="{ring_track}" stroke-width="7"/>
    <circle cx="0" cy="0" r="42" fill="none" stroke="{accent_gold}" stroke-width="7"
            stroke-linecap="round" stroke-dasharray="{circumference:.1f}" stroke-dashoffset="{dash_offset:.1f}"
            transform="rotate(-90)"/>
    <text x="0" y="6" fill="{title_c}" font-size="26" font-weight="800" text-anchor="middle" class="mont">{curr}</text>
    <text x="0" y="22" fill="{muted_c}" font-size="9.5" font-weight="700" text-anchor="middle" class="mont">DAYS</text>
    <text x="0" y="64" fill="{accent_blue}" font-size="12.5" font-weight="700" text-anchor="middle" class="mont">CURRENT STREAK</text>
    <text x="0" y="80" fill="{muted_c}" font-size="11" text-anchor="middle" class="inter">{html.escape(streak["current_range"])}</text>
  </g>

  <!-- COLUMN 2: 2x2 LIVE METRIC TILES -->
  <g transform="translate(278, 78)">
    <!-- Total Contributions -->
    <rect x="0" y="0" width="152" height="62" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <text x="16" y="26" fill="{title_c}" font-size="21" font-weight="800" class="mont">{streak["total"]:,}</text>
    <text x="16" y="46" fill="{muted_c}" font-size="11" font-weight="600" class="inter">Contributions (1Y)</text>

    <!-- Longest Streak -->
    <rect x="166" y="0" width="152" height="62" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <text x="182" y="26" fill="{accent_green}" font-size="21" font-weight="800" class="mont">{streak["longest_streak"]}d</text>
    <text x="182" y="46" fill="{muted_c}" font-size="11" font-weight="600" class="inter">Longest ({html.escape(streak["longest_range"])})</text>

    <!-- Public Repos -->
    <rect x="0" y="74" width="152" height="62" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <text x="16" y="100" fill="{accent_blue}" font-size="21" font-weight="800" class="mont">{public_repos}</text>
    <text x="16" y="120" fill="{muted_c}" font-size="11" font-weight="600" class="inter">Public Repositories</text>

    <!-- Stars & Followers -->
    <rect x="166" y="74" width="152" height="62" rx="12" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2"/>
    <text x="182" y="100" fill="{accent_gold}" font-size="20" font-weight="800" class="mont">⭐ {total_stars}  •  👥 {followers}</text>
    <text x="182" y="120" fill="{muted_c}" font-size="11" font-weight="600" class="inter">Stars &amp; Followers</text>
  </g>

  <!-- COLUMN 3: TOP LANGUAGES BAR -->
  <g transform="translate(646, 86)">
    <text x="0" y="12" fill="{title_c}" font-size="13.5" font-weight="700" class="mont">TOP LANGUAGES ACROSS REPOS</text>
    <text x="0" y="30" fill="{muted_c}" font-size="11.5" class="inter">Computed live from {public_repos} public repositories</text>

    <g transform="translate(0, 46)" clip-path="url(#langBarClip)">
      <rect x="0" y="0" width="470" height="10" fill="{ring_track}"/>
      {"".join(lang_rects)}
    </g>

    <g transform="translate(0, 62)">
      {"".join(lang_legend)}
    </g>
  </g>
</svg>
'''


def update_readme_section(md_block: str) -> None:
    content = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(<!-- LIVE-REPOS:START -->).*?(<!-- LIVE-REPOS:END -->)",
        re.DOTALL,
    )
    replacement = f"\\1\n{md_block}\n\\2"
    if not pattern.search(content):
        raise RuntimeError("Markers <!-- LIVE-REPOS:START --> / <!-- LIVE-REPOS:END --> not found in README.md")
    new_content = pattern.sub(replacement, content, count=1)
    README_PATH.write_text(new_content, encoding="utf-8")


def main() -> None:
    wib = dt.timezone(dt.timedelta(hours=7))
    synced_wib = dt.datetime.now(wib).strftime("%d %b %Y, %H:%M WIB")

    user, repos = fetch_profile_and_repos()
    streak = fetch_contributions()

    own_repos = [r for r in repos if not r.get("fork")]
    total_stars = sum(int(r.get("stargazers_count", 0)) for r in own_repos)
    public_repos = int(user.get("public_repos", len(repos)))
    followers = int(user.get("followers", 0))

    lang_counts = Counter(r["language"] for r in own_repos if r.get("language"))
    total_lang_repos = sum(lang_counts.values()) or 1
    top_langs = [(lang, cnt / total_lang_repos) for lang, cnt in lang_counts.most_common(5)]

    ASSETS_DIR.mkdir(exist_ok=True)
    for dark, fname in [(False, "live-stats-light.svg"), (True, "live-stats-dark.svg")]:
        svg = render_live_stats_svg(
            dark=dark,
            streak=streak,
            public_repos=public_repos,
            total_stars=total_stars,
            followers=followers,
            top_langs=top_langs,
            synced_wib=synced_wib,
        )
        (ASSETS_DIR / fname).write_text(svg, encoding="utf-8")

    md_block = build_live_repos_markdown(repos, synced_wib)
    update_readme_section(md_block)

    print(
        f"Synced live profile for {USERNAME}: {public_repos} repos, "
        f"{streak['total']} contribs, streak={streak['current_streak']}d "
        f"(longest={streak['longest_streak']}d), stars={total_stars}, followers={followers}"
    )


if __name__ == "__main__":
    main()
