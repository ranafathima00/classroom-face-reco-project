"""Checks for the app-window launcher and the PWA manifest."""

import launcher
import pwa_app


def test_manifest_uses_the_warm_gray_theme():
    manifest = pwa_app.MANIFEST
    assert manifest["theme_color"] == "#34322d"
    assert manifest["background_color"] == "#e8e5de"
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"


def test_manifest_shortcuts_open_key_pages():
    shortcuts = {item["url"] for item in pwa_app.MANIFEST["shortcuts"]}
    assert shortcuts == {"/Phase4_Attendance", "/Teacher_Dashboard"}


def test_service_worker_cache_is_versioned():
    assert 'classroom-attendance-shell-v4' in pwa_app.SERVICE_WORKER


def test_launcher_uses_localhost_for_fingerprint_login():
    assert launcher.URL == "http://localhost:8501"


def test_open_app_window_uses_chromium_app_mode(monkeypatch):
    calls = []

    class FakeProcess:
        pass

    def fake_popen(command, **kwargs):
        calls.append(command)
        return FakeProcess()

    monkeypatch.setattr(launcher, "find_app_browser", lambda: "C:/Edge/msedge.exe")
    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)

    assert launcher.open_app_window() is True
    assert calls and calls[0][0].endswith("msedge.exe")
    assert "--app=http://localhost:8501" in calls[0]


def test_open_app_window_falls_back_to_default_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(launcher, "find_app_browser", lambda: None)
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url))

    assert launcher.open_app_window() is False
    assert opened == [launcher.URL]
