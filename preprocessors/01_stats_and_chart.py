"""01_stats_and_chart.py

Zero-dependency wikitiddler preprocessor for the Våre falne 1940 demo:
1. Computes each person's age at death and sets a human-readable `caption`.
2. Creates `$:/demo/Stats` with summary metrics for the Home page.
3. Generates `$:/demo/DailyChart`, an inline SVG bar chart of daily casualties
   across the Norwegian Campaign (9 April – 10 June 1940).
"""

from collections import Counter
from datetime import date, datetime, timedelta, timezone


CAMPAIGN_START = date(1940, 4, 9)
CAMPAIGN_END = date(1940, 6, 10)


def _parse_tw_date(tw_str: str | None) -> date | None:
    if not tw_str or len(tw_str) < 8 or not tw_str[:8].isdigit():
        return None
    try:
        return date(int(tw_str[0:4]), int(tw_str[4:6]), int(tw_str[6:8]))
    except ValueError:
        return None


def _compute_age(born: date, died: date) -> int | None:
    years = died.year - born.year - ((died.month, died.day) < (born.month, born.day))
    if 0 <= years <= 120:
        return years
    return None


def _build_daily_svg(counts: Counter[date]) -> str:
    days: list[date] = []
    cur = CAMPAIGN_START
    while cur <= CAMPAIGN_END:
        days.append(cur)
        cur += timedelta(days=1)

    max_count = max((counts.get(d, 0) for d in days), default=1)
    # Round y-axis ceiling up to a clean step
    y_max = max(10, ((max_count + 49) // 50) * 50) if max_count > 50 else max(10, ((max_count + 9) // 10) * 10)

    width = 760
    height = 240
    pad_left = 44
    pad_right = 16
    pad_top = 24
    pad_bottom = 38
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    bar_step = plot_w / len(days)
    bar_w = max(2.0, bar_step - 2.0)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="Daily casualties during the 1940 Norwegian Campaign">',
        '<style>'
        '.grid { stroke: #e2e8f0; stroke-width: 1; } '
        '.axis { stroke: #94a3b8; stroke-width: 1; } '
        '.lbl { font-family: system-ui, -apple-system, sans-serif; font-size: 11px; fill: #475569; } '
        '.bar { fill: #2563eb; } '
        '.bar:hover { fill: #1d4ed8; } '
        '.bar-peak { fill: #dc2626; } '
        '.bar-peak:hover { fill: #b91c1c; } '
        '.peak-lbl { font-family: system-ui, -apple-system, sans-serif; font-size: 11px; font-weight: 600; fill: #b91c1c; }'
        '</style>',
    ]

    # Horizontal gridlines and y-axis labels
    ticks = 4
    for i in range(ticks + 1):
        val = int(round(y_max * i / ticks))
        y = pad_top + plot_h - (plot_h * i / ticks)
        lines.append(
            f'<line class="grid" x1="{pad_left}" y1="{y:.1f}" x2="{width - pad_right}" y2="{y:.1f}" />'
        )
        lines.append(
            f'<text class="lbl" x="{pad_left - 8}" y="{y + 4:.1f}" text-anchor="end">{val}</text>'
        )

    # Bars
    peak_day = max(days, key=lambda d: counts.get(d, 0))
    for idx, d in enumerate(days):
        cnt = counts.get(d, 0)
        x = pad_left + idx * bar_step + 1.0
        h = (cnt / y_max) * plot_h if y_max else 0.0
        y = pad_top + plot_h - h
        cls = "bar-peak" if d == peak_day and cnt > 0 else "bar"
        date_str = d.strftime("%d %b %Y")
        lines.append(
            f'<rect class="{cls}" x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(0.0, h):.1f}" rx="1">'
            f"<title>{date_str}: {cnt} fallen</title></rect>"
        )
        if d == peak_day and cnt > 0:
            lbl_x = min(width - 90, x + bar_w + 6)
            lbl_y = max(pad_top + 12, y + 10)
            lines.append(
                f'<text class="peak-lbl" x="{lbl_x:.1f}" y="{lbl_y:.1f}">'
                f"{d.strftime('%d %b')}: {cnt}</text>"
            )

    # X-axis baseline & key date ticks
    base_y = pad_top + plot_h
    lines.append(
        f'<line class="axis" x1="{pad_left}" y1="{base_y}" x2="{width - pad_right}" y2="{base_y}" />'
    )
    label_dates = [
        date(1940, 4, 9),
        date(1940, 4, 20),
        date(1940, 5, 1),
        date(1940, 5, 15),
        date(1940, 6, 1),
        date(1940, 6, 10),
    ]
    for ld in label_dates:
        idx = (ld - CAMPAIGN_START).days
        x = pad_left + idx * bar_step + bar_w / 2
        lines.append(
            f'<line class="axis" x1="{x:.1f}" y1="{base_y}" x2="{x:.1f}" y2="{base_y + 5}" />'
        )
        lines.append(
            f'<text class="lbl" x="{x:.1f}" y="{base_y + 18}" text-anchor="middle">'
            f"{ld.strftime('%d %b')}</text>"
        )

    lines.append("</svg>")
    return "\n".join(lines)


def process(tiddlers: list[dict]) -> list[dict]:
    daily_counts: Counter[date] = Counter()
    ages: list[int] = []
    total_fallen = 0
    with_birthplace = 0
    with_deathplace = 0
    with_portrait = 0

    for t in tiddlers:
        if "[[WikidataItem]]" not in t.get("tags", ""):
            continue

        total_fallen += 1

        if t.get("itemlabel") and not t.get("caption"):
            t["caption"] = t["itemlabel"]

        if t.get("placeofbirthlabel"):
            with_birthplace += 1
        if t.get("placeofdeathlabel"):
            with_deathplace += 1
        if t.get("image"):
            if t["image"].startswith("http://commons.wikimedia.org/"):
                t["image"] = "https://" + t["image"][len("http://"):]
            with_portrait += 1

        born = _parse_tw_date(t.get("dateofbirth"))
        died = _parse_tw_date(t.get("dateofdeath"))
        if died:
            daily_counts[died] += 1
        if born and died:
            age = _compute_age(born, died)
            if age is not None:
                t["age"] = str(age)
                ages.append(age)

    if daily_counts:
        peak_day, peak_count = daily_counts.most_common(1)[0]
        peak_date_str = peak_day.strftime("%d %B %Y")
    else:
        peak_date_str = "—"
        peak_count = 0

    avg_age = f"{sum(ages) / len(ages):.1f}" if ages else "—"
    min_age = str(min(ages)) if ages else "—"
    max_age = str(max(ages)) if ages else "—"

    tiddlers.append(
        {
            "title": "$:/demo/Stats",
            "total_fallen": str(total_fallen),
            "with_birthplace": str(with_birthplace),
            "with_deathplace": str(with_deathplace),
            "with_portrait": str(with_portrait),
            "peak_date": peak_date_str,
            "peak_count": str(peak_count),
            "avg_age": avg_age,
            "min_age": min_age,
            "max_age": max_age,
            "generated_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "text": "",
        }
    )

    tiddlers.append(
        {
            "title": "$:/demo/DailyChart",
            "text": _build_daily_svg(daily_counts),
        }
    )

    return tiddlers
