"""01_stats_and_chart.py

Zero-dependency wikitiddler preprocessor for the Våre falne 1940 dashboard:
1. Computes each person's age at death, age group, normalized events, and family links.
2. Creates `$:/demo/Stats` with summary KPIs.
3. Generates `$:/demo/DailyChart` (inline SVG daily casualties bar chart).
4. Generates interactive dashboard widget tiddlers (using native TiddlyWiki
   `<$button>` filter controls):
   - `$:/demo/AgeChart`: clickable age-at-death distribution bars
   - `$:/demo/GenderChart`: clickable gender breakdown
   - `$:/demo/MannerChart`: clickable manner/cause of death bars
   - `$:/demo/EventsPanel`: clickable significant events + links to dedicated Event tiddlers
   - `$:/demo/FamilyPanel`: notable family connections + filter toggle
   - `$:/demo/BirthMap` & `$:/demo/DeathMap`: interactive Norway maps with clickable city dots
5. Creates dedicated `DemoEvent` tiddlers for significant historical events.
"""

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
import math
import re


CAMPAIGN_START = date(1940, 4, 9)
CAMPAIGN_END = date(1940, 6, 10)

AGE_GROUPS = [
    ("0-17", "0–17", 0, 17),
    ("18-24", "18–24", 18, 24),
    ("25-34", "25–34", 25, 34),
    ("35-44", "35–44", 35, 44),
    ("45-59", "45–59", 45, 59),
    ("60+", "60+", 60, 130),
]

_POINT_RE = re.compile(
    r"Point\(\s*([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s*\)",
    re.IGNORECASE,
)

# Simplified mainland Norway coastline polygon (lon, lat) for a crisp, offline SVG map.
NORWAY_OUTLINE: list[tuple[float, float]] = [
    (5.0, 59.0), (5.5, 58.6), (6.4, 58.1), (7.1, 58.0), (8.0, 58.1),
    (9.4, 58.8), (10.5, 59.9), (11.1, 59.1), (11.5, 59.3), (12.3, 60.0),
    (12.8, 61.3), (12.0, 62.3), (12.2, 63.1), (13.8, 64.0), (14.4, 65.0),
    (15.3, 66.2), (16.4, 67.3), (18.0, 68.4), (20.5, 69.0), (22.0, 68.8),
    (25.0, 68.9), (26.0, 69.9), (28.5, 70.1), (30.8, 69.7), (31.1, 70.4),
    (29.8, 70.8), (28.0, 71.1), (25.8, 71.15), (23.7, 70.6), (21.5, 70.1),
    (19.0, 69.7), (17.5, 68.9), (15.5, 68.3), (14.5, 67.3), (13.2, 66.4),
    (12.2, 65.5), (10.9, 64.5), (9.9, 63.6), (8.0, 63.1), (6.1, 62.5),
    (5.0, 61.8), (4.8, 60.8), (5.2, 59.8), (5.0, 59.0),
]

# Projection bounds for mainland Norway
MAP_LON_MIN, MAP_LON_MAX = 4.2, 31.6
MAP_LAT_MIN, MAP_LAT_MAX = 57.6, 71.6
MAP_W, MAP_H = 300.0, 380.0
MAP_COS_LAT = math.cos(math.radians(64.5))


def _project_norway(lon: float, lat: float) -> tuple[float, float] | None:
    """Project (lon, lat) into (x_pct, y_pct) inside the Norway map box."""
    if not (MAP_LON_MIN <= lon <= MAP_LON_MAX and MAP_LAT_MIN <= lat <= MAP_LAT_MAX):
        return None
    x_span = (MAP_LON_MAX - MAP_LON_MIN) * MAP_COS_LAT
    y_span = MAP_LAT_MAX - MAP_LAT_MIN
    scale = min((MAP_W - 24.0) / x_span, (MAP_H - 24.0) / y_span)
    used_w = x_span * scale
    used_h = y_span * scale
    offset_x = (MAP_W - used_w) / 2.0
    offset_y = (MAP_H - used_h) / 2.0

    x = offset_x + (lon - MAP_LON_MIN) * MAP_COS_LAT * scale
    y = offset_y + (MAP_LAT_MAX - lat) * scale
    return (x / MAP_W * 100.0, y / MAP_H * 100.0)


def _norway_svg_background() -> str:
    pts = []
    for lon, lat in NORWAY_OUTLINE:
        proj = _project_norway(lon, lat)
        if proj:
            x = proj[0] / 100.0 * MAP_W
            y = proj[1] / 100.0 * MAP_H
            pts.append(f"{x:.1f},{y:.1f}")
    poly = " ".join(pts)

    # Subtle reference city labels
    ref_cities = [
        ("Oslo", 10.75, 59.91),
        ("Bergen", 5.32, 60.39),
        ("Trondheim", 10.39, 63.43),
        ("Narvik", 17.42, 68.44),
        ("Tromsø", 18.95, 69.65),
    ]
    labels = []
    for cname, lon, lat in ref_cities:
        proj = _project_norway(lon, lat)
        if proj:
            x = proj[0] / 100.0 * MAP_W + 5
            y = proj[1] / 100.0 * MAP_H + 3
            labels.append(
                f'<text x="{x:.1f}" y="{y:.1f}" class="demo-map-ref">{escape(cname)}</text>'
            )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(MAP_W)} {int(MAP_H)}" '
        'class="demo-map-svg" aria-hidden="true">'
        f'<polygon points="{poly}" class="demo-map-land" />'
        + "".join(labels)
        + "</svg>"
    )


def _parse_tw_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    # Matches [[item]] or plain value
    bracketed = re.findall(r"\[\[(.*?)\]\]", raw)
    if bracketed:
        return [b.strip() for b in bracketed if b.strip()]
    return [raw.strip()] if raw.strip() else []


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


def _age_group_for(age: int) -> str:
    for key, _, lo, hi in AGE_GROUPS:
        if lo <= age <= hi:
            return key
    return "60+"


def _build_daily_svg(counts: Counter[date]) -> str:
    days: list[date] = []
    cur = CAMPAIGN_START
    while cur <= CAMPAIGN_END:
        days.append(cur)
        cur += timedelta(days=1)

    max_count = max((counts.get(d, 0) for d in days), default=1)
    y_max = (
        max(10, ((max_count + 49) // 50) * 50)
        if max_count > 50
        else max(10, ((max_count + 9) // 10) * 10)
    )

    width = 760
    height = 220
    pad_left = 44
    pad_right = 16
    pad_top = 20
    pad_bottom = 34
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom

    bar_step = plot_w / len(days)
    bar_w = max(2.0, bar_step - 2.0)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="Daily casualties during the 1940 Norwegian Campaign">',
        "<style>"
        ".grid { stroke: #e2e8f0; stroke-width: 1; } "
        ".axis { stroke: #94a3b8; stroke-width: 1; } "
        ".lbl { font-family: system-ui, -apple-system, sans-serif; font-size: 11px; fill: #475569; } "
        ".bar { fill: #2563eb; } "
        ".bar-peak { fill: #dc2626; } "
        ".peak-lbl { font-family: system-ui, -apple-system, sans-serif; font-size: 11px; font-weight: 600; fill: #b91c1c; }"
        "</style>",
    ]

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

    peak_day = max(days, key=lambda d: counts.get(d, 0))
    for idx, d in enumerate(days):
        cnt = counts.get(d, 0)
        x = pad_left + idx * bar_step + 1.0
        h = (cnt / y_max) * plot_h if y_max else 0.0
        y = pad_top + plot_h - h
        cls = "bar-peak" if d == peak_day and cnt > 0 else "bar"
        lines.append(
            f'<rect class="{cls}" x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(0.0, h):.1f}" rx="1" />'
        )
        if d == peak_day and cnt > 0:
            lbl_x = min(width - 90, x + bar_w + 6)
            lbl_y = max(pad_top + 12, y + 10)
            lines.append(
                f'<text class="peak-lbl" x="{lbl_x:.1f}" y="{lbl_y:.1f}">'
                f"{d.strftime('%d %b')}: {cnt}</text>"
            )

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


def _tw_toggle_button(
    state_tiddler: str, value: str, css_class: str, inner_html: str, tooltip: str = ""
) -> str:
    """Build a TiddlyWiki <$button> that toggles a filter state tiddler."""
    esc_val = value.replace('"', "&quot;")
    tip_attr = f' tooltip="{escape(tooltip, quote=True)}"' if tooltip else ""
    active_expr = (
        f'{{{{{{ [{{{state_tiddler}}}match[{value}]then[{css_class} demo-active]else[{css_class}]] }}}}}}'
    )
    set_expr = (
        f'{{{{{{ [{{{state_tiddler}}}match[{value}]then[]else[{value}]] }}}}}}'
    )
    return (
        f'<$button class={active_expr} set="{state_tiddler}" setTo={set_expr}{tip_attr}>'
        f"{inner_html}"
        "</$button>"
    )


def _build_age_chart_wikitext(age_group_counts: Counter[str], total_with_age: int) -> str:
    max_cnt = max(age_group_counts.values(), default=1)
    rows = ['<div class="demo-bar-list">']
    for key, label, _, _ in AGE_GROUPS:
        cnt = age_group_counts.get(key, 0)
        pct_bar = (cnt / max_cnt * 100.0) if max_cnt else 0.0
        pct_tot = (cnt / total_with_age * 100.0) if total_with_age else 0.0
        inner = (
            f'<span class="demo-bar-label">{label}</span>'
            f'<span class="demo-bar-track"><span class="demo-bar-fill demo-fill-blue" style="width:{pct_bar:.1f}%;"></span></span>'
            f'<span class="demo-bar-val">{cnt} <small>({pct_tot:.0f}%)</small></span>'
        )
        rows.append(
            _tw_toggle_button(
                "$:/temp/demo-filter/agegroup",
                key,
                "demo-bar-row",
                inner,
                f"Filter to age group {label} ({cnt} fallen)",
            )
        )
    rows.append("</div>")
    return "\n".join(rows)


def _build_gender_wikitext(gender_counts: Counter[str]) -> str:
    total = sum(gender_counts.values()) or 1
    male = gender_counts.get("male", 0)
    female = gender_counts.get("female", 0)
    male_pct = male / total * 100.0
    female_pct = female / total * 100.0

    parts = [
        '<div class="demo-segmented-bar" aria-label="Gender distribution">',
        f'<div class="demo-seg-male" style="width:{male_pct:.1f}%;" title="Male: {male} ({male_pct:.1f}%)"></div>',
        f'<div class="demo-seg-female" style="width:{female_pct:.1f}%;" title="Female: {female} ({female_pct:.1f}%)"></div>',
        "</div>",
        '<div class="demo-pill-row">',
        _tw_toggle_button(
            "$:/temp/demo-filter/gender",
            "male",
            "demo-filter-pill demo-pill-male",
            f'<span class="demo-dot-swatch demo-swatch-male"></span> Male <strong>{male}</strong> <small>({male_pct:.1f}%)</small>',
            "Filter to male casualties",
        ),
        _tw_toggle_button(
            "$:/temp/demo-filter/gender",
            "female",
            "demo-filter-pill demo-pill-female",
            f'<span class="demo-dot-swatch demo-swatch-female"></span> Female <strong>{female}</strong> <small>({female_pct:.1f}%)</small>',
            "Filter to female casualties",
        ),
        "</div>",
    ]
    return "\n".join(parts)


def _build_manner_wikitext(manner_counts: Counter[str]) -> str:
    if not manner_counts:
        return "<p>No manner-of-death data available.</p>"
    max_cnt = max(manner_counts.values(), default=1)
    rows = ['<div class="demo-bar-list">']
    for label, cnt in manner_counts.most_common(8):
        pct_bar = (cnt / max_cnt * 100.0) if max_cnt else 0.0
        inner = (
            f'<span class="demo-bar-label demo-bar-label-wide">{escape(label)}</span>'
            f'<span class="demo-bar-track"><span class="demo-bar-fill demo-fill-amber" style="width:{pct_bar:.1f}%;"></span></span>'
            f'<span class="demo-bar-val">{cnt}</span>'
        )
        rows.append(
            _tw_toggle_button(
                "$:/temp/demo-filter/manner",
                label,
                "demo-bar-row",
                inner,
                f"Filter by manner of death: {label}",
            )
        )
    rows.append("</div>")
    return "\n".join(rows)


def _build_events_wikitext(event_meta: dict[str, dict]) -> str:
    if not event_meta:
        return "<p>No linked events available.</p>"
    ordered = sorted(event_meta.values(), key=lambda e: (-e["count"], e["label"]))
    max_cnt = ordered[0]["count"] if ordered else 1

    rows = ['<div class="demo-event-list">']
    for ev in ordered:
        qid = ev["qid"]
        label = ev["label"]
        cnt = ev["count"]
        pct = cnt / max_cnt * 100.0
        btn = _tw_toggle_button(
            "$:/temp/demo-filter/event",
            qid,
            "demo-event-filter-btn",
            f'<span class="demo-bar-label demo-bar-label-wide">{escape(label)}</span>'
            f'<span class="demo-bar-track"><span class="demo-bar-fill demo-fill-red" style="width:{pct:.1f}%;"></span></span>'
            f'<span class="demo-bar-val">{cnt}</span>',
            f"Filter Home to {label} ({cnt} fallen)",
        )
        rows.append(
            '<div class="demo-event-row">'
            f"{btn}"
            f'<$link to="{qid}" class="demo-event-open" tooltip="Open dedicated event page">Details →</$link>'
            "</div>"
        )
    rows.append("</div>")
    return "\n".join(rows)


def _build_map_wikitext(
    place_counts: Counter[str],
    place_coords: dict[str, tuple[float, float]],
    state_tiddler: str,
    dot_class: str,
    noun: str,
) -> str:
    bg_svg = _norway_svg_background()
    dots = []
    plotted = 0
    outside = 0

    max_cnt = max(place_counts.values(), default=1)
    for place, cnt in sorted(place_counts.items(), key=lambda kv: -kv[1]):
        coord = place_coords.get(place)
        if not coord:
            continue
        proj = _project_norway(coord[0], coord[1])
        if not proj:
            outside += 1
            continue
        plotted += 1
        x_pct, y_pct = proj
        # Proportional bubble diameter: 8px..24px
        size = 8.0 + 16.0 * math.sqrt(cnt / max_cnt)
        tip = f"{place}: {cnt} {noun}"
        active_expr = (
            f'{{{{{{ [{{{state_tiddler}}}match[{place}]then[demo-map-dot {dot_class} demo-dot-active]else[demo-map-dot {dot_class}]] }}}}}}'
        )
        set_expr = (
            f'{{{{{{ [{{{state_tiddler}}}match[{place}]then[]else[{place}]] }}}}}}'
        )
        dots.append(
            f'<$button class={active_expr} set="{state_tiddler}" setTo={set_expr} '
            f'tooltip="{escape(tip, quote=True)}" '
            f'style="left:{x_pct:.2f}%; top:{y_pct:.2f}%; width:{size:.1f}px; height:{size:.1f}px;"></$button>'
        )

    pills = ['<div class="demo-pill-row demo-map-pills">']
    for place, cnt in place_counts.most_common(8):
        pills.append(
            _tw_toggle_button(
                state_tiddler,
                place,
                "demo-filter-pill",
                f"{escape(place)} <strong>{cnt}</strong>",
                f"Filter by {place} ({cnt})",
            )
        )
    pills.append("</div>")

    extra = f" ({outside} outside mainland Norway)" if outside else ""
    summary = (
        f'<div class="demo-map-caption">{sum(place_counts.values())} records across '
        f"{len(place_counts)} locations ({plotted} plotted{extra}). Click any dot or city to filter.</div>"
    )

    return (
        '<div class="demo-map-stage">'
        f"{bg_svg}"
        '<div class="demo-map-overlay">'
        + "\n".join(dots)
        + "</div></div>"
        + summary
        + "\n".join(pills)
    )


def _build_family_wikitext(
    family_highlights: list[dict], total_people_with_family: int, total_links: int
) -> str:
    toggle_btn = _tw_toggle_button(
        "$:/temp/demo-filter/family",
        "yes",
        "demo-filter-pill demo-pill-family",
        f"Filter to all <strong>{total_people_with_family}</strong> fallen with family links",
        "Show only people who have family relationships recorded on Wikidata",
    )

    items = []
    for h in family_highlights[:8]:
        rel_str = ", ".join(
            f'{escape(r["rel"])}: <a href="https://www.wikidata.org/wiki/{r["qid"]}" target="_blank" rel="noopener">{escape(r["label"])}</a>'
            for r in h["links"][:3]
        )
        items.append(
            f'<li><$link to="{h["qid"]}">{escape(h["name"])}</$link> '
            f'<span class="demo-fam-rels">— {rel_str}</span></li>'
        )

    return (
        f'<div class="demo-fam-header">{toggle_btn} '
        f'<span class="demo-muted">{total_links} total Wikidata links (parents, siblings, spouses, children)</span></div>'
        '<ul class="demo-fam-list">'
        + "\n".join(items)
        + "</ul>"
    )


def process(tiddlers: list[dict]) -> list[dict]:
    daily_counts: Counter[date] = Counter()
    age_group_counts: Counter[str] = Counter()
    gender_counts: Counter[str] = Counter()
    manner_counts: Counter[str] = Counter()
    birthplace_counts: Counter[str] = Counter()
    deathplace_counts: Counter[str] = Counter()
    birthplace_coords: dict[str, tuple[float, float]] = {}
    deathplace_coords: dict[str, tuple[float, float]] = {}
    event_meta: dict[str, dict] = {}
    family_highlights: list[dict] = []

    ages: list[int] = []
    total_fallen = 0
    total_event_links = 0
    total_family_people = 0
    total_family_links = 0
    with_birthplace = 0
    with_deathplace = 0
    with_portrait = 0

    cohort_qids = {
        t["title"] for t in tiddlers if "[[WikidataItem]]" in t.get("tags", "")
    }

    for t in tiddlers:
        if "[[WikidataItem]]" not in t.get("tags", ""):
            continue

        total_fallen += 1

        if t.get("itemlabel") and not t.get("caption"):
            t["caption"] = t["itemlabel"]

        # Portrait HTTPS upgrade
        if t.get("image"):
            if t["image"].startswith("http://commons.wikimedia.org/"):
                t["image"] = "https://" + t["image"][len("http://") :]
            with_portrait += 1

        # Gender
        gender = t.get("gender", "").strip().lower()
        if gender:
            t["gender"] = gender
            gender_counts[gender] += 1

        # Manner of death
        manner = t.get("mannerofdeath", "").strip()
        if manner:
            manner_counts[manner] += 1

        # Birthplace & coords
        pob = t.get("placeofbirthlabel", "").strip()
        if pob:
            with_birthplace += 1
            birthplace_counts[pob] += 1
            m = _POINT_RE.search(t.get("placeofbirthcoord", ""))
            if m and pob not in birthplace_coords:
                birthplace_coords[pob] = (float(m.group(1)), float(m.group(2)))

        # Deathplace & coords
        pod = t.get("placeofdeathlabel", "").strip()
        if pod:
            with_deathplace += 1
            deathplace_counts[pod] += 1
            m = _POINT_RE.search(t.get("placeofdeathcoord", ""))
            if m and pod not in deathplace_coords:
                deathplace_coords[pod] = (float(m.group(1)), float(m.group(2)))

        # Dates & Age
        born = _parse_tw_date(t.get("dateofbirth"))
        died = _parse_tw_date(t.get("dateofdeath"))
        if died:
            daily_counts[died] += 1
        if born and died:
            age = _compute_age(born, died)
            if age is not None:
                t["age"] = str(age)
                grp = _age_group_for(age)
                t["agegroup"] = grp
                age_group_counts[grp] += 1
                ages.append(age)

        # Normalize single-value list fields so TiddlyWiki enlist preserves spaces
        for list_field in ("occupations", "conflicts"):
            raw_list = _parse_tw_list(t.get(list_field, ""))
            if raw_list:
                t[list_field] = " ".join(f"[[{item}]]" for item in raw_list)

        # Significant Events (P793)
        raw_events = _parse_tw_list(t.pop("events_raw", ""))
        ev_qids = []
        ev_labels = []
        for entry in raw_events:
            if "::" not in entry:
                continue
            eqid, elbl = entry.split("::", 1)
            eqid, elbl = eqid.strip(), elbl.strip()
            if not eqid or eqid == "Q21091870":  # skip generic "declared dead"
                continue
            ev_qids.append(eqid)
            ev_labels.append(elbl)
            if eqid not in event_meta:
                event_meta[eqid] = {"qid": eqid, "label": elbl, "count": 0}
            event_meta[eqid]["count"] += 1
        if ev_qids:
            total_event_links += 1
            t["events"] = " ".join(f"[[{q}]]" for q in ev_qids)
            t["eventlabels"] = " | ".join(ev_labels)

        # Family links (P22/P25/P3373/P40/P26)
        raw_fam = _parse_tw_list(t.pop("family_raw", ""))
        fam_links = []
        for entry in raw_fam:
            parts = entry.split("::", 2)
            if len(parts) != 3:
                continue
            rel, rqid, rlbl = (p.strip() for p in parts)
            if not rqid:
                continue
            fam_links.append({"rel": rel, "qid": rqid, "label": rlbl})

        if fam_links:
            total_family_people += 1
            total_family_links += len(fam_links)
            t["hasfamily"] = "yes"
            # Pre-render clean family HTML/wikitext links for the item infobox
            rendered_fam = []
            for fl in fam_links:
                if fl["qid"] in cohort_qids:
                    link_str = f'<$link to="{fl["qid"]}">{escape(fl["label"])}</$link>'
                else:
                    link_str = (
                        f'<a href="https://www.wikidata.org/wiki/{fl["qid"]}" '
                        f'target="_blank" rel="noopener">{escape(fl["label"])}</a>'
                    )
                rendered_fam.append(
                    f'<span class="demo-fam-tag"><strong>{escape(fl["rel"])}:</strong> {link_str}</span>'
                )
            t["family_html"] = " ".join(rendered_fam)

            # Prioritize entries with named relatives (not raw QIDs) for dashboard highlights
            named_links = [fl for fl in fam_links if not fl["label"].startswith("Q")]
            if named_links:
                family_highlights.append(
                    {
                        "qid": t["title"],
                        "name": t.get("itemlabel", t["title"]),
                        "links": named_links,
                        "score": len(named_links)
                        + (5 if any(fl["qid"] == "Q80889" for fl in named_links) else 0),
                    }
                )

    family_highlights.sort(key=lambda h: (-h["score"], h["name"]))

    if daily_counts:
        peak_day, peak_count = daily_counts.most_common(1)[0]
        peak_date_str = peak_day.strftime("%d %B %Y")
    else:
        peak_date_str = "—"
        peak_count = 0

    avg_age = f"{sum(ages) / len(ages):.1f}" if ages else "—"
    min_age = str(min(ages)) if ages else "—"
    max_age = str(max(ages)) if ages else "—"

    # Summary stats tiddler
    tiddlers.append(
        {
            "title": "$:/demo/Stats",
            "total_fallen": str(total_fallen),
            "with_birthplace": str(with_birthplace),
            "with_deathplace": str(with_deathplace),
            "with_portrait": str(with_portrait),
            "event_links": str(total_event_links),
            "event_count": str(len(event_meta)),
            "family_people": str(total_family_people),
            "family_links": str(total_family_links),
            "peak_date": peak_date_str,
            "peak_count": str(peak_count),
            "avg_age": avg_age,
            "min_age": min_age,
            "max_age": max_age,
            "generated_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "text": "",
        }
    )

    # Interactive Dashboard Widget Tiddlers
    tiddlers.append({"title": "$:/demo/DailyChart", "text": _build_daily_svg(daily_counts)})
    tiddlers.append(
        {"title": "$:/demo/AgeChart", "text": _build_age_chart_wikitext(age_group_counts, len(ages))}
    )
    tiddlers.append(
        {"title": "$:/demo/GenderChart", "text": _build_gender_wikitext(gender_counts)}
    )
    tiddlers.append(
        {"title": "$:/demo/MannerChart", "text": _build_manner_wikitext(manner_counts)}
    )
    tiddlers.append(
        {"title": "$:/demo/EventsPanel", "text": _build_events_wikitext(event_meta)}
    )
    tiddlers.append(
        {
            "title": "$:/demo/FamilyPanel",
            "text": _build_family_wikitext(
                family_highlights, total_family_people, total_family_links
            ),
        }
    )
    tiddlers.append(
        {
            "title": "$:/demo/BirthMap",
            "text": _build_map_wikitext(
                birthplace_counts,
                birthplace_coords,
                "$:/temp/demo-filter/birthplace",
                "demo-dot-birth",
                "born here",
            ),
        }
    )
    tiddlers.append(
        {
            "title": "$:/demo/DeathMap",
            "text": _build_map_wikitext(
                deathplace_counts,
                deathplace_coords,
                "$:/temp/demo-filter/deathplace",
                "demo-dot-death",
                "died here",
            ),
        }
    )

    # Dedicated Event tiddlers so clicking any event opens a full event page
    for ev in event_meta.values():
        tiddlers.append(
            {
                "title": ev["qid"],
                "tags": "[[DemoEvent]]",
                "caption": ev["label"],
                "event_label": ev["label"],
                "casualty_count": str(ev["count"]),
                "text": "",
            }
        )

    return tiddlers
