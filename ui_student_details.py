"""Monochrome "Student Details" profile page components.

The design is a warm-gray, editorial profile card: a serif student name on the
left, a tall grayscale portrait on the right, and small labelled facts in
between. This module only renders HTML/CSS - the page keeps all database and
permission logic in ``pages/13_Student_Details.py``.

The stylesheet lives in ``assets/student_details.css`` and is scoped with
``body:has(.cfd-root)`` so it applies to this page only.
"""

from __future__ import annotations

from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Sequence

import streamlit as st

CSS_PATH = Path(__file__).resolve().parent / "assets" / "student_details.css"


@lru_cache(maxsize=1)
def _css() -> str:
    """Read the page stylesheet once per process."""
    try:
        return CSS_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


def inject_details_theme() -> None:
    """Apply the warm-gray page theme and mark the page for CSS scoping."""
    css = _css()
    if css:
        st.html(f"<style>{css}</style>")
    # Marker element: ``body:has(.cfd-root)`` makes the CSS page-scoped.
    st.html('<div class="cfd-root" aria-hidden="true"></div>')


def _name_html(name: str) -> str:
    """Escape the name and mute the last word for an editorial feel."""
    clean = " ".join(str(name).split()) or "Unnamed student"
    parts = clean.rsplit(" ", 1)
    if len(parts) == 2:
        return f"{escape(parts[0])} <span class=\"cfd-soft\">{escape(parts[1])}</span>"
    return escape(clean)


def profile_card(
    *,
    name: str,
    title: str = "Students Details",
    subtitle: str = "Student record",
    details: Sequence[tuple[str, str]] = (),
    tags: Sequence[str] = (),
    note: str = "",
    photo_uri: str = "",
    photo_caption: str = "",
    photo_meta: str = "",
) -> None:
    """Render the profile card. Every value is HTML-escaped before rendering."""
    detail_html = "".join(
        f'<div><div class="k">{escape(str(label))}</div>'
        f'<div class="v">{escape(str(value))}</div></div>'
        for label, value in details
    )
    tag_html = "".join(f'<span class="cfd-tag">{escape(str(tag))}</span>' for tag in tags)
    note_html = f'<p class="cfd-note">{escape(note)}</p>' if note else ""
    rule_html = '<div class="cfd-rule"></div>' if (note or tags) else ""

    if photo_uri:
        photo_html = (
            f'<div class="cfd-photo">'
            f'<img src="{escape(photo_uri, quote=True)}" alt="{escape(name, quote=True)}">'
            f"</div>"
        )
    else:
        photo_html = '<div class="cfd-photo empty">No photo on file</div>'

    meta_html = ""
    if photo_caption or photo_meta:
        meta_html = (
            '<div class="cfd-photo-meta">'
            f"<span>{escape(photo_caption)}</span>"
            f"<strong>{escape(photo_meta)}</strong>"
            "</div>"
        )

    st.html(
        f"""
        <section class="cfd-wrap">
            <div class="cfd-card">
                <div class="cfd-left">
                    <div class="cfd-eyebrow">{escape(subtitle)}</div>
                    <h1 class="cfd-title">{escape(title)}</h1>
                    <div class="cfd-name">{_name_html(name)}</div>
                    <div class="cfd-meta">{detail_html}</div>
                    {rule_html}
                    {note_html}
                    <div class="cfd-tags">{tag_html}</div>
                </div>
                <div class="cfd-right">
                    {photo_html}
                    {meta_html}
                </div>
            </div>
        </section>
        """
    )


def empty_card(
    message: str,
    title: str = "Students Details",
    subtitle: str = "Student record",
) -> None:
    """Render the same shell with a friendly empty state instead of a profile."""
    st.html(
        f"""
        <section class="cfd-wrap">
            <div class="cfd-card">
                <div class="cfd-left">
                    <div class="cfd-eyebrow">{escape(subtitle)}</div>
                    <h1 class="cfd-title">{escape(title)}</h1>
                    <p class="cfd-note">{escape(message)}</p>
                </div>
                <div class="cfd-right">
                    <div class="cfd-photo empty">No photo on file</div>
                </div>
            </div>
        </section>
        """
    )
