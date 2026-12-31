"""Generate minimalist GitHub profile SVGs (hero, telemetry, contribution pulse) for anant-unbound."""

from __future__ import annotations

import html
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "anant-unbound")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"
IST = timezone(timedelta(hours=5, minutes=30))

USER_SUMMARY_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    name
    createdAt
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
              color
            }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      totalPullRequestContributions
      totalIssueContributions
    }
    pullRequests(first: 1) {
      totalCount
    }
    issues(first: 1) {
      totalCount
    }
    repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) {
      totalCount
    }
  }
}
"""

CALENDAR_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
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

LANG_DISPLAY_ALIAS = {
    "Jupyter Notebook": "Jupyter",
}


def graphql(query: str, variables: dict) -> dict:
    if not TOKEN:
        raise RuntimeError("GITHUB_TOKEN environment variable is required")

    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "anant-unbound-Profile-Generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


def fmt_date_short(iso_date: str, include_year: bool = False) -> str:
    dt = datetime.strptime(iso_date, "%Y-%m-%d")
    return dt.strftime("%b %d, %Y" if include_year else "%b %d").replace(" 0", " ")


def fmt_range(start: str | None, end: str | None) -> str:
    if not start or not end:
        return "No active streak"
    if start == end:
        return fmt_date_short(start)
    cross_year = start[:4] != end[:4]
    return f"{fmt_date_short(start, cross_year)} – {fmt_date_short(end, cross_year)}"


def compute_streaks(days_map: dict[str, int], today_iso: str) -> dict:
    ordered = sorted(d for d in days_map if d <= today_iso)
    total = sum(days_map[d] for d in ordered)

    longest = 0
    l_start = l_end = None
    run = 0
    r_start = None
    for d in ordered:
        if days_map[d] > 0:
            if run == 0:
                r_start = d
            run += 1
            if run > longest:
                longest = run
                l_start, l_end = r_start, d
        else:
            run = 0
            r_start = None

    rev = list(reversed(ordered))
    idx = 1 if (rev and days_map[rev[0]] == 0) else 0
    current = 0
    c_start = c_end = None
    while idx < len(rev) and days_map[rev[idx]] > 0:
        if c_end is None:
            c_end = rev[idx]
        c_start = rev[idx]
        current += 1
        idx += 1

    recent_dates = ordered[-112:]
    recent_counts = [days_map[d] for d in recent_dates]
    peak_day = max(recent_counts) if recent_counts else 0

    return {
        "total_contributions": total,
        "current_streak": current,
        "current_range": fmt_range(c_start, c_end),
        "longest_streak": longest,
        "longest_range": fmt_range(l_start, l_end),
        "recent_counts": recent_counts,
        "peak_day": peak_day,
    }


def fetch_all_stats() -> dict:
    cursor = None
    stars = 0
    public_repos = 0
    lang_bytes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    user_meta = None

    while True:
        data = graphql(USER_SUMMARY_QUERY, {"login": USERNAME, "cursor": cursor})
        user = data["user"]
        if user_meta is None:
            user_meta = user

        repos = user["repositories"]
        public_repos = repos["totalCount"]
        for node in repos["nodes"]:
            stars += node["stargazerCount"]
            for edge in node["languages"]["edges"]:
                raw_name = edge["node"]["name"]
                name = LANG_DISPLAY_ALIAS.get(raw_name, raw_name)
                lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
                if edge["node"].get("color"):
                    lang_colors[name] = edge["node"]["color"]

        page_info = repos["pageInfo"]
        if not page_info["hasNextPage"]:
            break
        cursor = page_info["endCursor"]

    assert user_meta is not None
    contrib = user_meta["contributionsCollection"]
    commits = contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]

    total_lang_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: -kv[1])
    top_langs = [
        {
            "name": name,
            "pct": round(size * 100 / total_lang_bytes, 1),
            "color": lang_colors.get(name, "#8b949e"),
        }
        for name, size in sorted_langs[:4]
    ]
    top_sum = sum(item["pct"] for item in top_langs)
    if sorted_langs[4:] and top_sum < 99.5:
        top_langs.append(
            {
                "name": "Other",
                "pct": round(max(0.0, 100.0 - top_sum), 1),
                "color": "#484f58",
            }
        )

    created_iso = user_meta["createdAt"]
    created_year = int(created_iso[:4])
    now_ist = datetime.now(IST)
    today_iso = now_ist.date().isoformat()
    end_year = now_ist.year

    days_map: dict[str, int] = {}
    for year in range(created_year, end_year + 1):
        cal_data = graphql(
            CALENDAR_QUERY,
            {
                "login": USERNAME,
                "from": f"{year}-01-01T00:00:00Z",
                "to": f"{year}-12-31T23:59:59Z",
            },
        )
        weeks = cal_data["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
        for week in weeks:
            for day in week["contributionDays"]:
                days_map[day["date"]] = day["contributionCount"]

    streak_stats = compute_streaks(days_map, today_iso)
    created_label = datetime.strptime(created_iso[:10], "%Y-%m-%d").strftime("%b %Y").upper()

    return {
        "name": user_meta.get("name") or USERNAME,
        "login": USERNAME,
        "stars": stars,
        "commits": commits,
        "prs": user_meta["pullRequests"]["totalCount"],
        "issues": user_meta["issues"]["totalCount"],
        "contributed_to": user_meta["repositoriesContributedTo"]["totalCount"],
        "public_repos": public_repos,
        "top_langs": top_langs,
        "created_label": created_label,
        **streak_stats,
    }


def render_hero_svg(stats: dict) -> str:
    name = html.escape(stats["name"])
    login = html.escape(stats["login"])
    repos = stats["public_repos"]
    total_contrib = f"{stats['total_contributions']:,}"

    index_text = f"{repos} repos · {total_contrib} contribs"
    cursor_x = 64 + round(len(index_text) * 6.95) + 5

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="990" height="216" viewBox="0 0 990 216" fill="none" role="img" aria-label="{name} (@{login})">
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace; }}
    .eyebrow {{ font-size: 10.5px; font-weight: 600; letter-spacing: 1.5px; }}
    .title {{ font-size: 34px; font-weight: 700; letter-spacing: -0.9px; fill: #f0f6fc; }}
    .subtitle {{ font-size: 14.5px; font-weight: 400; fill: #8b949e; }}
    .stack {{ font-size: 11.5px; font-weight: 500; fill: #c9d1d9; }}
    .kv-k {{ font-size: 11.5px; fill: #6e7681; }}
    .kv-v {{ font-size: 11.5px; fill: #c9d1d9; }}
    .foot {{ font-size: 11px; fill: #7d8590; }}
    @keyframes pulse {{
      0%, 100% {{ opacity: 1; }}
      50% {{ opacity: 0.3; }}
    }}
    @keyframes blink {{
      0%, 49% {{ opacity: 1; }}
      50%, 100% {{ opacity: 0; }}
    }}
    .live-dot {{ animation: pulse 2.8s ease-in-out infinite; }}
    .cursor {{ animation: blink 1.15s steps(1, end) infinite; }}
  </style>

  <defs>
    <pattern id="micro-grid" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="1" cy="1" r="0.65" fill="#21262d" opacity="0.65"/>
    </pattern>
  </defs>

  <!-- Base canvas -->
  <rect x="0.5" y="0.5" width="989" height="215" rx="6" fill="#0d1117" stroke="#30363d"/>
  <rect x="1" y="42" width="988" height="130" fill="url(#micro-grid)" opacity="0.55"/>

  <!-- Registration corner hairlines -->
  <path d="M10 14h6M13 11v6M974 14h6M977 11v6M10 202h6M13 199v6M974 202h6M977 199v6" stroke="#30363d" stroke-width="1"/>

  <!-- Top editorial bar -->
  <line x1="1" y1="42" x2="989" y2="42" stroke="#21262d"/>
  <text x="28" y="25.5" class="mono eyebrow">
    <tspan fill="#2dd4bf">00</tspan><tspan fill="#484f58"> // </tspan><tspan fill="#8b949e">ENGINEER PROFILE</tspan>
  </text>

  <g transform="translate(962, 25.5)">
    <text x="-14" y="0" text-anchor="end" class="mono eyebrow" fill="#8b949e">@{login} · BHOPAL, IN</text>
    <circle cx="-3" cy="-3.5" r="3" fill="#2dd4bf" class="live-dot"/>
  </g>

  <!-- Main left editorial block -->
  <text x="28" y="92" class="sans title">{name}</text>
  <text x="28" y="119" class="sans subtitle">Building full-stack systems, developer tooling &amp; workflow automation.</text>

  <text x="28" y="151" class="mono stack">
    <tspan fill="#e6edf3">TypeScript</tspan><tspan fill="#3d444d">  ·  </tspan><tspan fill="#e6edf3">Next.js</tspan><tspan fill="#3d444d">  ·  </tspan><tspan fill="#e6edf3">Node.js</tspan><tspan fill="#3d444d">  ·  </tspan><tspan fill="#e6edf3">PostgreSQL</tspan><tspan fill="#3d444d">  ·  </tspan><tspan fill="#e6edf3">Redis</tspan><tspan fill="#3d444d">  ·  </tspan><tspan fill="#e6edf3">Python</tspan><tspan fill="#3d444d">  ·  </tspan><tspan fill="#e6edf3">Linux</tspan>
  </text>

  <!-- Vertical separator -->
  <line x1="628" y1="58" x2="628" y2="158" stroke="#21262d"/>

  <!-- Right terminal spec block -->
  <g transform="translate(654, 78)">
    <text x="0" y="0" class="mono kv-k">edu</text>
    <text x="64" y="0" class="mono kv-v">B.Tech CSE · VIT Bhopal '27</text>

    <text x="0" y="23" class="mono kv-k">env</text>
    <text x="64" y="23" class="mono kv-v">Win11 + WSL2 · Neovim</text>

    <text x="0" y="46" class="mono kv-k">infra</text>
    <text x="64" y="46" class="mono kv-v">BullMQ · Docker · GraphQL</text>

    <text x="0" y="69" class="mono kv-k">index</text>
    <text x="64" y="69" class="mono kv-v">
      <tspan fill="#e6edf3">{repos} repos</tspan><tspan fill="#484f58"> · </tspan><tspan fill="#2dd4bf">{total_contrib} contribs</tspan>
    </text>
    <rect x="{cursor_x}" y="60" width="6.5" height="11" rx="1" fill="#2dd4bf" class="cursor"/>
  </g>

  <!-- Bottom footer strip -->
  <line x1="1" y1="172" x2="989" y2="172" stroke="#21262d"/>
  <text x="28" y="198" class="mono foot">
    <tspan fill="#8b949e">github.com/{login}</tspan><tspan fill="#3d444d">   /   </tspan><tspan fill="#8b949e">anantkaurav53@gmail.com</tspan>
  </text>
  <text x="962" y="198" text-anchor="end" class="mono eyebrow" fill="#484f58">SYSTEMS · OSS · AUTOMATION</text>
</svg>
"""


def render_stats_svg(stats: dict) -> str:
    name = html.escape(stats["name"])
    rows = [
        (
            "Commits (12m)",
            f"{stats['commits']:,}",
            '<circle cx="6" cy="6" r="4.5" stroke="#2dd4bf" stroke-width="1.3"/><path d="M6 3.5V6l1.7 1.2" stroke="#2dd4bf" stroke-width="1.3" stroke-linecap="round"/>',
        ),
        (
            "Pull Requests",
            f"{stats['prs']:,}",
            '<circle cx="3.2" cy="3" r="1.4" stroke="#2dd4bf" stroke-width="1.3"/><circle cx="3.2" cy="9" r="1.4" stroke="#2dd4bf" stroke-width="1.3"/><circle cx="9" cy="9" r="1.4" stroke="#2dd4bf" stroke-width="1.3"/><path d="M3.2 4.4v3.2M9 7.6V4.8A1.8 1.8 0 0 0 7.2 3H6" stroke="#2dd4bf" stroke-width="1.3" stroke-linecap="round"/>',
        ),
        (
            "Issues",
            f"{stats['issues']:,}",
            '<circle cx="6" cy="6" r="4.5" stroke="#2dd4bf" stroke-width="1.3"/><circle cx="6" cy="6" r="0.9" fill="#2dd4bf"/>',
        ),
        (
            "Contributed To",
            f"{stats['contributed_to']:,}",
            '<path d="M2.5 2h7v8h-7A1.2 1.2 0 0 1 1.3 8.8V3.2A1.2 1.2 0 0 1 2.5 2z" stroke="#2dd4bf" stroke-width="1.3"/><path d="M4.2 2v8" stroke="#2dd4bf" stroke-width="1.3"/>',
        ),
        (
            "Public Repos",
            f"{stats['public_repos']:,}",
            '<rect x="1.5" y="2" width="9" height="8" rx="1.5" stroke="#2dd4bf" stroke-width="1.3"/><path d="M1.5 5h9" stroke="#2dd4bf" stroke-width="1.3"/>',
        ),
    ]

    row_svg = []
    for i, (label, val, icon) in enumerate(rows):
        y = 54 + i * 24
        row_svg.append(
            f'  <g transform="translate(20, {y})">\n'
            f'    <g transform="translate(0, 1)">{icon}</g>\n'
            f'    <text x="20" y="10.5" class="sans label">{html.escape(label)}</text>\n'
            f'    <text x="218" y="10.5" text-anchor="end" class="mono val">{html.escape(val)}</text>\n'
            f'  </g>'
        )

    lang_rows = []
    bar_segments = []
    total_bar_w = 455.0
    cur_x = 20.0
    top_langs = stats["top_langs"]
    for i, lang in enumerate(top_langs):
        lname = html.escape(lang["name"])
        lpct = lang["pct"]
        lcol = html.escape(lang["color"])
        if i < 4:
            ly = 68 + i * 26
            fill_w = max(3.0, round(lpct / 100.0 * 201.0, 1))
            lang_rows.append(
                f'  <g transform="translate(274, {ly})">\n'
                f'    <circle cx="3.5" cy="4" r="3" fill="{lcol}"/>\n'
                f'    <text x="12" y="7" class="sans lang-name">{lname}</text>\n'
                f'    <text x="201" y="7" text-anchor="end" class="mono lang-pct">{lpct:.1f}%</text>\n'
                f'    <rect x="0" y="14" width="201" height="2.5" rx="1.25" fill="#161b22"/>\n'
                f'    <rect x="0" y="14" width="{fill_w}" height="2.5" rx="1.25" fill="{lcol}"/>\n'
                f'  </g>'
            )
        seg_w = round((lpct / 100.0) * total_bar_w, 2)
        if i == len(top_langs) - 1:
            seg_w = round(max(0.0, 20.0 + total_bar_w - cur_x), 2)
        if seg_w > 0:
            bar_segments.append(
                f'    <rect x="{cur_x:.2f}" y="180" width="{seg_w:.2f}" height="3" fill="{lcol}"/>'
            )
            cur_x += seg_w

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="495" height="195" viewBox="0 0 495 195" fill="none" role="img" aria-label="{name} GitHub Telemetry">
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace; font-variant-numeric: tabular-nums; }}
    .eyebrow {{ font-size: 10px; font-weight: 600; letter-spacing: 1.2px; }}
    .meta {{ font-size: 9.5px; font-weight: 500; letter-spacing: 0.9px; fill: #6e7681; }}
    .label {{ font-size: 12.5px; font-weight: 500; fill: #8b949e; }}
    .val {{ font-size: 12.5px; font-weight: 700; fill: #f0f6fc; }}
    .lang-name {{ font-size: 11.5px; font-weight: 500; fill: #c9d1d9; }}
    .lang-pct {{ font-size: 10.5px; font-weight: 500; fill: #8b949e; }}
  </style>

  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="20" y="180" width="455" height="3" rx="1.5"/>
    </clipPath>
  </defs>

  <rect x="0.5" y="0.5" width="494" height="194" rx="6" fill="#0d1117" stroke="#30363d"/>
  <line x1="1" y1="36" x2="494" y2="36" stroke="#21262d"/>

  <text x="20" y="22.5" class="mono eyebrow">
    <tspan fill="#2dd4bf">01</tspan><tspan fill="#484f58"> // </tspan><tspan fill="#8b949e">TELEMETRY</tspan>
  </text>
  <text x="475" y="22.5" text-anchor="end" class="mono meta">12M WINDOW</text>

  <!-- Left stats column -->
{chr(10).join(row_svg)}

  <!-- Divider -->
  <line x1="256" y1="48" x2="256" y2="167" stroke="#21262d"/>

  <!-- Right language breakdown -->
  <text x="274" y="57" class="mono meta">TOP LANGUAGES</text>
{chr(10).join(lang_rows)}

  <!-- Bottom language spectrum -->
  <g clip-path="url(#lang-bar-clip)">
    <rect x="20" y="180" width="455" height="3" fill="#161b22"/>
{chr(10).join(bar_segments)}
  </g>
</svg>
"""


def _pulse_color(count: int, peak: int) -> str:
    if count <= 0:
        return "#161b22"
    ratio = count / max(peak, 1)
    if ratio <= 0.2:
        return "#0f3d38"
    if ratio <= 0.45:
        return "#115e59"
    if ratio <= 0.75:
        return "#0d9488"
    return "#2dd4bf"


def render_streak_svg(stats: dict) -> str:
    name = html.escape(stats["name"])
    total = f"{stats['total_contributions']:,}"
    curr = stats["current_streak"]
    curr_range = html.escape(stats["current_range"])
    longest = stats["longest_streak"]
    longest_range = html.escape(stats["longest_range"])
    created_label = html.escape(stats["created_label"])

    counts = stats["recent_counts"]
    peak = stats["peak_day"]
    # Pad left with zeros if account < 112 days old
    if len(counts) < 112:
        counts = [0] * (112 - len(counts)) + counts

    bars = []
    bar_w = 2.85
    step = 4.08
    base_y = 182.0
    max_h = 26.0
    for idx, c in enumerate(counts):
        x = 20.0 + idx * step
        if c <= 0:
            h = 2.5
        else:
            h = max(4.0, round(4.0 + (c / max(peak, 1)) * (max_h - 4.0), 1))
        y = round(base_y - h, 1)
        col = _pulse_color(c, peak)
        bars.append(f'  <rect x="{x:.2f}" y="{y}" width="{bar_w}" height="{h}" rx="1" fill="{col}"/>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="495" height="195" viewBox="0 0 495 195" fill="none" role="img" aria-label="{name} Contribution Pulse">
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace; font-variant-numeric: tabular-nums; }}
    .eyebrow {{ font-size: 10px; font-weight: 600; letter-spacing: 1.2px; }}
    .meta {{ font-size: 9.5px; font-weight: 500; letter-spacing: 0.9px; fill: #6e7681; }}
    .big-num {{ font-size: 26px; font-weight: 700; letter-spacing: -0.6px; fill: #f0f6fc; }}
    .curr-num {{ font-size: 28px; font-weight: 800; letter-spacing: -0.8px; fill: #2dd4bf; }}
    .col-label {{ font-size: 11px; font-weight: 500; fill: #8b949e; }}
    .col-label-active {{ font-size: 11px; font-weight: 600; fill: #c9d1d9; }}
    .col-date {{ font-size: 9.5px; fill: #6e7681; }}
  </style>

  <rect x="0.5" y="0.5" width="494" height="194" rx="6" fill="#0d1117" stroke="#30363d"/>
  <line x1="1" y1="36" x2="494" y2="36" stroke="#21262d"/>

  <text x="20" y="22.5" class="mono eyebrow">
    <tspan fill="#2dd4bf">02</tspan><tspan fill="#484f58"> // </tspan><tspan fill="#8b949e">CONTRIBUTION PULSE</tspan>
  </text>
  <text x="475" y="22.5" text-anchor="end" class="mono meta">SINCE {created_label}</text>

  <!-- 3-Column Metrics -->
  <line x1="165" y1="48" x2="165" y2="114" stroke="#21262d"/>
  <line x1="330" y1="48" x2="330" y2="114" stroke="#21262d"/>

  <!-- Column 1: Total -->
  <g transform="translate(82.5, 0)">
    <text x="0" y="72" text-anchor="middle" class="mono big-num">{total}</text>
    <text x="0" y="92" text-anchor="middle" class="sans col-label">Total Contributions</text>
    <text x="0" y="108" text-anchor="middle" class="mono col-date">{created_label.title()} – Present</text>
  </g>

  <!-- Column 2: Current Streak -->
  <g transform="translate(247.5, 0)">
    <text x="0" y="73" text-anchor="middle" class="mono curr-num">{curr}<tspan font-size="14" font-weight="600" fill="#5eead4">d</tspan></text>
    <text x="0" y="92" text-anchor="middle" class="sans col-label-active">Current Streak</text>
    <text x="0" y="108" text-anchor="middle" class="mono col-date">{curr_range}</text>
  </g>

  <!-- Column 3: Longest Streak -->
  <g transform="translate(412.5, 0)">
    <text x="0" y="72" text-anchor="middle" class="mono big-num">{longest}<tspan font-size="14" font-weight="600" fill="#8b949e">d</tspan></text>
    <text x="0" y="92" text-anchor="middle" class="sans col-label">Longest Streak</text>
    <text x="0" y="108" text-anchor="middle" class="mono col-date">{longest_range}</text>
  </g>

  <!-- 112-Day Cadence Strip -->
  <line x1="20" y1="126" x2="475" y2="126" stroke="#21262d"/>
  <text x="20" y="142" class="mono meta">16-WEEK CADENCE</text>
  <text x="475" y="142" text-anchor="end" class="mono meta">PEAK {peak}/DAY</text>

{chr(10).join(bars)}
</svg>
"""


def main() -> None:
    stats = fetch_all_stats()
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    outputs = {
        ASSETS_DIR / "hero.svg": render_hero_svg(stats),
        ASSETS_DIR / "github-stats.svg": render_stats_svg(stats),
        ASSETS_DIR / "github-streak.svg": render_streak_svg(stats),
    }
    for path, content in outputs.items():
        path.write_text(content, encoding="utf-8")
        print(f"Generated {path.name}")


if __name__ == "__main__":
    main()
