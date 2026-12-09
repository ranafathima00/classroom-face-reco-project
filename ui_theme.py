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


def hero(
    title: str,
    highlight: str = "",
    subtitle: str = "",
    eyebrow: str = "",
    chips: Iterable[str] = (),
    image: str | Path | None | object = _AUTO_IMAGE,
    image_alt: str = "A quiet classroom with rows of desks and a tall window",
    image_caption: str = "Live classroom",
) -> None:
    """Render the split hero banner at the top of a page.

    The left side holds the copy; the right side shows the classroom image.
    By default the hero uses ``assets/classroom.jpg`` when present, otherwise
    the bundled illustration. Pass ``image=None`` to render the copy alone.
    """
    chip_html = "".join(f'<span class="cf-chip">{escape(str(c))}</span>' for c in chips)
    highlight_html = f" <span>{escape(highlight)}</span>" if highlight else ""
    eyebrow_html = (
        f'<div class="cf-eyebrow"><span class="cf-dot"></span>{escape(eyebrow)}</div>'
        if eyebrow
        else ""
    )
    subtitle_html = f"<p>{escape(subtitle)}</p>" if subtitle else ""

    if image is _AUTO_IMAGE:
        image = hero_image_path()
    image_uri = _image_data_uri(image) if image else ""
    if image_uri:
        caption_html = (
            f'<figcaption><span class="cf-media-dot"></span>{escape(image_caption)}</figcaption>'
            if image_caption
            else ""
        )
        media_html = (
            '<figure class="cf-hero-media">'
            f'<img src="{escape(image_uri, quote=True)}" '
            f'alt="{escape(image_alt, quote=True)}" loading="lazy">'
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
                </div>
                {media_html}
            </div>
        </section>
        """
    )


def section(title: str, subtitle: str = "", center: bool = False) -> None:
    """Render a section heading above a block of widgets."""
    subtitle_html = f"<p>{escape(subtitle)}</p>" if subtitle else ""
    extra = " center" if center else ""
    st.html(
        f"""
        <div class="cf-section{extra}">
            <h2>{escape(title)}</h2>
            {subtitle_html}
        </div>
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


def feature_cards(
    title: str, subtitle: str, items: Sequence[Mapping[str, str]]
) -> None:
    """Render a responsive grid of feature cards.

    Each item supports ``icon`` (emoji or short text), ``title`` and ``text``.
    """
    cards = []
    for item in items:
        cards.append(
            '<article class="cf-card">'
            f'<div class="ico">{escape(str(item.get("icon", "•")))}</div>'
            f'<h3>{escape(str(item.get("title", "")))}</h3>'
            f'<p>{escape(str(item.get("text", "")))}</p>'
            "</article>"
        )
    subtitle_html = f"<p>{escape(subtitle)}</p>" if subtitle else ""
    st.html(
        '<div class="cf-section">'
        f"<h2>{escape(title)}</h2>{subtitle_html}"
        "</div>"
        f'<div class="cf-grid">{"".join(cards)}</div>'
    )


def footer(text: str) -> None:
    """Render a muted caption-style footer line."""
    st.html(f'<p class="cf-foot">{text}</p>')
