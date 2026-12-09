"""Small checks for the shared presentation helpers."""

from ui_theme import _ICONS, _icon_svg, hero_image_path


def test_every_platform_icon_renders_inline_svg():
    for name in ("camera", "clipboard", "bell", "document", "wind", "shield"):
        assert name in _ICONS
        svg = _icon_svg(name)
        assert svg.startswith("<svg")
        assert svg.endswith("</svg>")
        assert 'aria-hidden="true"' in svg


def test_unknown_icon_returns_empty_string():
    assert _icon_svg("does-not-exist") == ""


def test_hero_image_exists_and_is_supported():
    image = hero_image_path()
    assert image.exists()
    assert image.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".svg"}
