"""Shared HTML/CSS components for the Streamlit front page.

The stylesheet lives in ``assets/theme.css`` so the design can be edited
without touching Python. Everything here is presentation only: it does not
read or write the database and it never handles student data.

Usage::

    from ui_theme import inject_theme, hero, stat_cards, feature_cards

    inject_theme()
    hero("Smart attendance", "powered by faces.", "Short description")
    stat_cards([{"label": "Students", "value": 12, "sub": "Enrolled"}])
"""

from __future__ import annotations

import base64
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import streamlit as st

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
CSS_PATH = ASSETS_DIR / "theme.css"
DEFAULT_HERO_IMAGE = ASSETS_DIR / "classroom.svg"
# A real photo wins over the bundled illustration when the file is present.
HERO_IMAGE_NAMES = (
    "classroom.jpg",
    "classroom.jpeg",
    "classroom.png",
    "classroom.webp",
    "classroom.svg",
)
_IMAGE_MIME = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_AUTO_IMAGE = object()


@lru_cache(maxsize=1)
def _css() -> str:
    """Read the stylesheet once per process."""
    try:
        return CSS_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


def inject_theme() -> None:
    """Apply ``assets/theme.css`` to the current page."""
    css = _css()
    if css:
        st.html(f"<style>{css}</style>")


def hero_image_path() -> Path:
    """Pick the hero image: a supplied classroom photo, else the illustration.

    Drop ``assets/classroom.jpg`` (or ``.jpeg`` / ``.png`` / ``.webp``) into the
    project and restart the app; it is used automatically. No code change is
    needed. Without a photo the bundled SVG illustration is used.
    """
    for name in HERO_IMAGE_NAMES:
        candidate = ASSETS_DIR / name
        if candidate.exists():
            return candidate
    return DEFAULT_HERO_IMAGE


@lru_cache(maxsize=16)
def _encode_image(path: str, mtime_ns: int, size: int, mime: str) -> str:
    encoded = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _image_data_uri(path: str | Path) -> str:
    """Return a base64 ``data:`` URI for a local image, or an empty string.

    Images are embedded so the hero works offline and does not depend on a
    remote URL. Missing or unsupported files simply render no image. The cache
    key includes mtime and size, so replacing the photo shows up on the next
    rerun once the file changes.
    """
    try:
        file_path = Path(path)
        mime = _IMAGE_MIME.get(file_path.suffix.lower())
        if not mime:
            return ""
        stat = file_path.stat()
        return _encode_image(str(file_path), stat.st_mtime_ns, stat.st_size, mime)
    except OSError:
        return ""


# Hand-drawn line icons keep the platform cards consistent without loading an
# icon font or external image. Each value is the inner markup of a 24x24 SVG.
_ICONS = {
    "camera": (
        '<path d="M23 7l-7 5 7 5V7z"/>'
        '<rect x="1" y="5" width="15" height="14" rx="2" ry="2"/>'
    ),
    "clipboard": (
        '<path d="M9 2h6a1 1 0 0 1 1 1v2H8V3a1 1 0 0 1 1-1z"/>'
        '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>'
        '<path d="M9 14l2 2 4-4"/>'
    ),
    "bell": (
        '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/>'
        '<path d="M13.7 21a2 2 0 0 1-3.4 0"/>'
    ),
    "document": (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<path d="M14 2v6h6"/>'
        '<path d="M16 13H8"/>'
        '<path d="M16 17H8"/>'
        '<path d="M10 9H8"/>'
    ),
    "wind": (
        '<path d="M9.6 4.6A2 2 0 1 1 11 8H2"/>'
        '<path d="M12.6 19.4A2 2 0 1 0 14 16H2"/>'
        '<path d="M17.7 7.7a2.5 2.5 0 1 1 1.8 4.3H2"/>'
    ),
    "shield": (
        '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'
        '<path d="M9 12l2 2 4-4"/>'
    ),
}


def _icon_svg(name: str) -> str:
    """Return inline SVG for a known icon key, or an empty string."""
    body = _ICONS.get(name)
    if not body:
        return ""
    return (
        '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
        f"{body}</svg>"
    )


def _action_links(actions: Sequence[tuple[str, str]], extra_class: str = "") -> str:
    """Render ``(label, href)`` pairs as pill links."""
    if not actions:
        return ""
    classes = f"cf-actions {extra_class}".strip()
    links = "".join(
        f'<a class="cf-btn{" secondary" if index else ""}" '
        f'href="{escape(str(href), quote=True)}">{escape(str(label))}</a>'
        for index, (label, href) in enumerate(actions)
    )
    return f'<div class="{classes}">{links}</div>'


def hero(
    title: str,
    highlight: str = "",
    subtitle: str = "",
    eyebrow: str = "",
    chips: Iterable[str] = (),
    image: str | Path | None | object = _AUTO_IMAGE,
    image_alt: str = "An empty classroom with rows of desks and a blackboard",
    image_caption: str = "Live classroom",
    actions: Sequence[tuple[str, str]] = (),
) -> None:
    """Render the split hero banner at the top of a page.

    The left side holds the copy; the right side shows the classroom image.
    By default the hero uses ``assets/classroom.jpg`` when present, otherwise
    the bundled illustration. Pass ``image=None`` to render the copy alone.
    ``actions`` is a sequence of ``(label, href)`` call-to-action links.
    """
    chip_html = "".join(f'<span class="cf-chip">{escape(str(c))}</span>' for c in chips)
    highlight_html = f" <span>{escape(highlight)}</span>" if highlight else ""
    eyebrow_html = (
        f'<div class="cf-eyebrow"><span class="cf-dot"></span>{escape(eyebrow)}</div>'
        if eyebrow
        else ""
    )
    subtitle_html = f"<p>{escape(subtitle)}</p>" if subtitle else ""
    actions_html = _action_links(actions, "cf-hero-actions")

    if image is _AUTO_IMAGE:
        image = hero_image_path()
    image_uri = _image_data_uri(image) if image else ""
    if image_uri:
        caption_html = (
            f'<figcaption><span class="cf-media-dot"></span>{escape(image_caption)}</figcaption>'
            if image_caption
            else ""
        )
        # A supplied photo is landscape, while the bundled illustration is a
        # portrait drawing. The extra class lets CSS use a natural aspect ratio.
        suffix = Path(image).suffix.lower() if image else ""
        media_class = "cf-hero-media" if suffix == ".svg" else "cf-hero-media photo"
        media_html = (
            f'<figure class="{media_class}">'
            f'<img src="{escape(image_uri, quote=True)}" '
            f'alt="{escape(image_alt, quote=True)}" decoding="async">'
            f"{caption_html}"
            "</figure>"
        )
        body_class = ""
    else:
        media_html = ""
        body_class = " solo"

    st.html(
        f"""
        <section class="cf-hero">
            <span class="cf-orb cf-orb-a"></span>
            <span class="cf-orb cf-orb-b"></span>
            <div class="cf-hero-grid">
                <div class="cf-hero-body{body_class}">
                    {eyebrow_html}
                    <h1>{escape(title)}{highlight_html}</h1>
                    {subtitle_html}
                    <div class="cf-chips">{chip_html}</div>
                    {actions_html}
                </div>
                {media_html}
            </div>
        </section>
        """
    )


def _section_header(
    title: str,
    subtitle: str = "",
    eyebrow: str = "",
    center: bool = False,
    anchor: str = "",
) -> str:
    """Build the shared kicker + heading + subtitle markup."""
    anchor_attr = f' id="{escape(anchor, quote=True)}"' if anchor else ""
    eyebrow_html = (
        f'<div class="cf-kicker"><span></span>{escape(eyebrow)}</div>'
        if eyebrow
        else ""
    )
    subtitle_html = f"<p>{escape(subtitle)}</p>" if subtitle else ""
    extra = " center" if center else ""
    return (
        f'<div class="cf-section{extra}"{anchor_attr}>'
        f"{eyebrow_html}"
        f"<h2>{escape(title)}</h2>"
        f"{subtitle_html}"
        "</div>"
    )


def section(
    title: str,
    subtitle: str = "",
    center: bool = False,
    eyebrow: str = "",
    anchor: str = "",
) -> None:
    """Render a section heading above a block of widgets."""
    st.html(_section_header(title, subtitle, eyebrow, center, anchor))


def site_header(
    brand: str,
    tagline: str = "",
    links: Sequence[tuple[str, str]] = (),
    badge: str = "",
    home: str = "/",
) -> None:
    """Render a modern top brand bar with in-page links and a status pill."""
    link_html = "".join(
        f'<a href="{escape(str(href), quote=True)}">{escape(str(label))}</a>'
        for label, href in links
    )
    nav_html = f'<nav class="cf-site-nav">{link_html}</nav>' if link_html else ""
    tagline_html = f"<small>{escape(tagline)}</small>" if tagline else ""
    badge_html = (
        f'<span class="cf-site-pill"><span class="cf-live-dot"></span>{escape(badge)}</span>'
        if badge
        else ""
    )
    st.html(
        f"""
        <header class="cf-site-head">
            <a class="cf-brand" href="{escape(str(home), quote=True)}">
                <span class="cf-brand-mark">CF</span>
                <span class="cf-brand-text">
                    <strong>{escape(brand)}</strong>
                    {tagline_html}
                </span>
            </a>
            {nav_html}
            {badge_html}
        </header>
        """
    )


def workflow(
    title: str,
    steps: Sequence[Mapping[str, str]],
    subtitle: str = "",
    eyebrow: str = "",
    center: bool = False,
    anchor: str = "",
) -> None:
    """Render numbered steps joined by a rule, like a product how-it-works row."""
    cards = "".join(
        '<article class="cf-step">'
        f'<span class="n">{index:02d}</span>'
        f'<h3>{escape(str(step.get("title", "")))}</h3>'
        f'<p>{escape(str(step.get("text", "")))}</p>'
        "</article>"
        for index, step in enumerate(steps, start=1)
    )
    st.html(
        _section_header(title, subtitle, eyebrow, center, anchor)
        + f'<div class="cf-steps">{cards}</div>'
    )


def callout(
    eyebrow: str,
    title: str,
    text: str,
    actions: Sequence[tuple[str, str]] = (),
    points: Sequence[str] = (),
) -> None:
    """Render a dark, high-contrast band with a short privacy/trust message."""
    points_html = "".join(f"<li>{escape(str(point))}</li>" for point in points)
    points_html = f'<ul class="cf-callout-points">{points_html}</ul>' if points_html else ""
    st.html(
        f"""
        <section class="cf-callout">
            <span class="cf-orb cf-orb-a"></span>
            <div class="cf-callout-body">
                <div class="cf-eyebrow"><span class="cf-dot"></span>{escape(eyebrow)}</div>
                <h2>{escape(title)}</h2>
                <p>{escape(text)}</p>
                {points_html}
                {_action_links(actions, "cf-callout-actions")}
            </div>
        </section>
        """
    )


def site_footer(
    brand: str,
    tagline: str = "",
    columns: Sequence[tuple[str, Sequence[tuple[str, str]]]] = (),
    note: str = "",
    home: str = "/",
) -> None:
    """Render a multi-column site footer with brand, links and a small note."""
    column_html = ""
    for heading, links in columns:
        link_html = "".join(
            f'<li><a href="{escape(str(href), quote=True)}">{escape(str(label))}</a></li>'
            for label, href in links
        )
        column_html += (
            f'<div class="cf-foot-col"><h3>{escape(str(heading))}</h3>'
            f"<ul>{link_html}</ul></div>"
        )
    note_html = f'<p class="cf-foot-note">{escape(note)}</p>' if note else ""
    tagline_html = f"<p>{escape(tagline)}</p>" if tagline else ""
    st.html(
        f"""
        <footer class="cf-site-foot">
            <div class="cf-foot-brand">
                <a class="cf-brand" href="{escape(str(home), quote=True)}">
                    <span class="cf-brand-mark">CF</span>
                    <span class="cf-brand-text"><strong>{escape(brand)}</strong></span>
                </a>
                {tagline_html}
            </div>
            <div class="cf-foot-cols">{column_html}</div>
            {note_html}
        </footer>
        """
    )


def stat_cards(
    items: Sequence[Mapping[str, object]], columns: int = 3
) -> None:
    """Render small KPI cards.

    Each item supports ``label``, ``value``, ``sub`` and ``tone`` where tone is
    ``"good"``, ``"bad"`` or empty.
    """
    if not items:
        return
    cells = []
    for item in items:
        tone = str(item.get("tone", "") or "")
        cells.append(
            f'<div class="cf-stat {escape(tone)}">'
            f'<div class="k">{escape(str(item.get("label", "")))}</div>'
            f'<div class="v">{escape(str(item.get("value", "")))}</div>'
            f'<div class="s">{escape(str(item.get("sub", "")))}</div>'
            "</div>"
        )
    st.html(
        '<div class="cf-stats" '
        f'style="grid-template-columns:repeat({int(columns)},minmax(0,1fr))">'
        + "".join(cells)
        + "</div>"
    )


def _trend_points(
    values: Sequence[float],
    width: float,
    height: float,
    left: float,
    right: float,
    top: float,
    bottom: float,
) -> list[tuple[float, float]]:
    """Map 0-100 percentages to evenly spaced chart coordinates."""
    count = len(values)
    if not count:
        return []
    span = width - left - right
    plot = height - top - bottom
    if count == 1:
        xs = [left + span / 2]
    else:
        xs = [left + index * span / (count - 1) for index in range(count)]
    points = []
    for x, value in zip(xs, values):
        clamped = max(0.0, min(100.0, float(value)))
        points.append((x, top + (1 - clamped / 100.0) * plot))
    return points


def _smooth_path(
    points: Sequence[tuple[float, float]],
    min_y: float | None = None,
    max_y: float | None = None,
) -> str:
    """Build a Catmull-Rom style cubic path through the points.

    Optional ``min_y``/``max_y`` clamp the control handles so the curve never
    dips outside the plot area.
    """
    if not points:
        return ""
    if len(points) == 1:
        x, y = points[0]
        return f"M{x:.1f},{y:.1f}"

    def clamp_y(value: float) -> float:
        if min_y is not None:
            value = max(min_y, value)
        if max_y is not None:
            value = min(max_y, value)
        return value

    parts = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    for index in range(len(points) - 1):
        p0 = points[index - 1] if index > 0 else points[index]
        p1 = points[index]
        p2 = points[index + 1]
        p3 = points[index + 2] if index + 2 < len(points) else p2
        c1x = p1[0] + (p2[0] - p0[0]) / 6
        c1y = clamp_y(p1[1] + (p2[1] - p0[1]) / 6)
        c2x = p2[0] - (p3[0] - p1[0]) / 6
        c2y = clamp_y(p2[1] - (p3[1] - p1[1]) / 6)
        parts.append(
            f"C{c1x:.1f},{c1y:.1f} {c2x:.1f},{c2y:.1f} {p2[0]:.1f},{p2[1]:.1f}"
        )
    return " ".join(parts)


def trend_card(
    title: str,
    value: str,
    caption: str = "",
    series: Sequence[float] = (),
    labels: Sequence[str] = (),
    metrics: Sequence[tuple[str, str]] = (),
    note: str = "",
) -> None:
    """Render a wide card with a smooth trend line and a metric row.

    ``series`` holds percentages on a fixed 0-100 scale. With no series the
    card still renders a dashed placeholder, so the layout reads as a chart
    before the first class session. ``metrics`` is ``(label, value)`` pairs.
    """
    width, height = 700.0, 200.0
    left, right, top, bottom = 14.0, 14.0, 16.0, 30.0
    plot_bottom = height - bottom
    points = _trend_points(series, width, height, left, right, top, bottom)

    grid = []
    for pct in (0, 25, 50, 75, 100):
        y = top + (1 - pct / 100.0) * (plot_bottom - top)
        grid.append(
            f'<line class="cf-graph-grid" x1="{left:.1f}" y1="{y:.1f}" '
            f'x2="{width - right:.1f}" y2="{y:.1f}"/>'
        )

    if points:
        line_path = _smooth_path(points, min_y=top, max_y=plot_bottom)
        area_path = (
            f"{line_path} L{points[-1][0]:.1f},{plot_bottom:.1f} "
            f"L{points[0][0]:.1f},{plot_bottom:.1f} Z"
        )
        area_html = f'<path class="cf-graph-area" d="{area_path}"/>'
        line_html = f'<path class="cf-graph-line" d="{line_path}"/>'
        dots_html = "".join(
            f'<circle class="cf-graph-dot" cx="{x:.1f}" cy="{y:.1f}" r="4"/>'
            for x, y in points
        )
    else:
        mid = top + (1 - 0.5) * (plot_bottom - top)
        area_html = ""
        line_html = (
            f'<path class="cf-graph-line empty" '
            f'd="M{left:.1f},{mid:.1f} L{width - right:.1f},{mid:.1f}"/>'
        )
        dots_html = ""

    x_labels = []
    if labels and points:
        step = max(1, len(points) // 7)
        for index, (x, _) in enumerate(points):
            if index % step and index != len(points) - 1:
                continue
            text = escape(str(labels[index]))
            x_labels.append(
                f'<text class="cf-graph-x" x="{x:.1f}" y="{height - 8:.1f}" '
                f'text-anchor="middle">{text}</text>'
            )

    metric_html = "".join(
        f'<li><span class="v">{escape(str(metric_value))}</span>'
        f'<span class="k">{escape(str(metric_label))}</span></li>'
        for metric_label, metric_value in metrics
    )
    note_html = f'<p class="cf-graph-note">{escape(note)}</p>' if note else ""

    st.markdown(
        f"""
        <section class="cf-graph">
            <div class="cf-graph-head">
                <div>
                    <div class="cf-graph-kicker">{escape(title)}</div>
                    <div class="cf-graph-value">{escape(value)}</div>
                    <p class="cf-graph-caption">{escape(caption)}</p>
                </div>
                <span class="cf-graph-badge">
                    <span class="cf-graph-pulse"></span>Live data
                </span>
            </div>
            <div class="cf-graph-plot">
                <svg viewBox="0 0 700 200" role="img"
                     aria-label="Attendance trend across recent sessions">
                    <defs>
                        <linearGradient id="cfGraphFill" x1="0" y1="0"
                                        x2="0" y2="1">
                            <stop class="cf-graph-fill-top" offset="0%"/>
                            <stop class="cf-graph-fill-bottom" offset="100%"/>
                        </linearGradient>
                    </defs>
                    {''.join(grid)}
                    {area_html}
                    {line_html}
                    {dots_html}
                    {''.join(x_labels)}
                </svg>
            </div>
            {note_html}<ul class="cf-graph-metrics">{metric_html}</ul>
        </section>
        """,
        unsafe_allow_html=True,
    )


def feature_cards(
    title: str,
    subtitle: str,
    items: Sequence[Mapping[str, str]],
    eyebrow: str = "",
    center: bool = False,
    anchor: str = "",
) -> None:
    """Render a responsive grid of feature cards.

    Each item supports ``icon`` (a key from :data:`_ICONS`, or short text),
    ``title`` and ``text``.
    """
    cards = []
    for item in items:
        raw_icon = str(item.get("icon", ""))
        svg = _icon_svg(raw_icon)
        icon_html = svg if svg else escape(raw_icon or "•")
        cards.append(
            '<article class="cf-card">'
            f'<div class="ico">{icon_html}</div>'
            f'<h3>{escape(str(item.get("title", "")))}</h3>'
            f'<p>{escape(str(item.get("text", "")))}</p>'
            "</article>"
        )
    # ``st.markdown(..., unsafe_allow_html=True)`` keeps the inline SVG icons;
    # ``st.html`` sanitises SVG elements out of the payload.
    st.markdown(
        _section_header(title, subtitle, eyebrow, center, anchor)
        + f'<div class="cf-grid">{"".join(cards)}</div>',
        unsafe_allow_html=True,
    )


def footer(text: str) -> None:
    """Render a muted caption-style footer line."""
    st.html(f'<p class="cf-foot">{text}</p>')
