"""Launch the Classroom Attendance app as an installable PWA.

Run:
    .\\.venv\\Scripts\\python.exe pwa_app.py

or double-click ``ClassroomAttendanceLauncher.exe``.

Why this file exists
--------------------
Streamlit does not serve a web-app manifest or a service worker, which a
browser needs before it offers **Install app**. This launcher wraps the normal
Streamlit server with a few extra root-level routes:

* ``/``                    -> Streamlit's index.html with PWA tags injected
* ``/manifest.webmanifest`` -> web app manifest
* ``/sw.js``                -> service worker (scope ``/``)
* ``/icon-*.png``           -> install icons

Everything else is handled by Streamlit exactly as usual, including the
WebSocket connection, camera pages and the fingerprint (WebAuthn) flow.
"""

from pathlib import Path

import streamlit as st
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"

APP_NAME = "Classroom Attendance"
APP_SHORT_NAME = "Attendance"
# Pastel lavender palette shared with assets/theme.css.
THEME_COLOR = "#7b6aa3"
BACKGROUND_COLOR = "#f3edf8"

MANIFEST = {
    "name": APP_NAME,
    "short_name": APP_SHORT_NAME,
    "description": (
        "Local-first face-recognition classroom attendance with automatic "
        "sessions, fingerprint, face and password login, reports and alerts."
    ),
    "id": "/",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "display_override": ["window-controls-overlay", "standalone", "minimal-ui"],
    "orientation": "any",
    "background_color": BACKGROUND_COLOR,
    "theme_color": THEME_COLOR,
    "lang": "en",
    "categories": ["education", "productivity"],
    "shortcuts": [
        {
            "name": "Start attendance",
            "short_name": "Attendance",
            "description": "Open the automatic attendance session page.",
            "url": "/Phase4_Attendance",
            "icons": [
                {
                    "src": "/icon-192.png",
                    "sizes": "192x192",
                    "type": "image/png",
                }
            ],
        },
        {
            "name": "Teacher dashboard",
            "short_name": "Dashboard",
            "description": "Open classroom occupancy, alerts and activity.",
            "url": "/Teacher_Dashboard",
            "icons": [
                {
                    "src": "/icon-192.png",
                    "sizes": "192x192",
                    "type": "image/png",
                }
            ],
        },
    ],
    "icons": [
        {
            "src": "/icon-192.png",
            "sizes": "192x192",
            "type": "image/png",
            "purpose": "any",
        },
        {
            "src": "/icon-512.png",
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "any",
        },
        {
            "src": "/icon-512.png",
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "maskable",
        },
    ],
}

SERVICE_WORKER = """\
/* Classroom Attendance service worker.
 * Keeps the install prompt working and serves the app shell when the local
 * server briefly restarts. Streamlit's own requests are network-first, so the
 * UI never shows stale data.
 */
const CACHE_NAME = "classroom-attendance-shell-v5";
const SHELL = ["/", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png"];

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL)).catch(() => {})
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") {
    return;
  }
  event.respondWith(
    fetch(request).catch(() => caches.match(request, { ignoreSearch: true }))
  );
});
"""

PWA_HEAD = """\
    <link rel="manifest" href="/manifest.webmanifest" />
    <meta name="theme-color" content="{theme}" />
    <meta name="application-name" content="{name}" />
    <meta name="apple-mobile-web-app-capable" content="yes" />
    <meta name="apple-mobile-web-app-title" content="{short}" />
    <meta name="apple-mobile-web-app-status-bar-style" content="default" />
    <link rel="apple-touch-icon" href="/icon-180.png" />
    <link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png" />
    <script>
      if ("serviceWorker" in navigator) {
        window.addEventListener("load", function () {
          navigator.serviceWorker
            .register("/sw.js", { scope: "/" })
            .catch(function (error) {
              console.warn("Service worker registration failed:", error);
            });
        });
      }
    </script>
"""


def _index_html() -> str:
    """Read Streamlit's index.html and inject the PWA tags."""
    from streamlit import file_util

    index_path = Path(file_util.get_static_dir()) / "index.html"
    html = index_path.read_text(encoding="utf-8")
    head = (
        PWA_HEAD.replace("{theme}", THEME_COLOR)
        .replace("{name}", APP_NAME)
        .replace("{short}", APP_SHORT_NAME)
    )
    return html.replace("</head>", head + "  </head>", 1)


async def index_page(_request):
    return HTMLResponse(
        _index_html(),
        headers={"Cache-Control": "no-cache"},
    )


async def manifest(_request):
    return JSONResponse(
        MANIFEST,
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


async def service_worker(_request):
    return Response(
        SERVICE_WORKER,
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache",
            "Service-Worker-Allowed": "/",
        },
    )


async def icon_180(_request):
    return FileResponse(ASSETS_DIR / "icon-180.png", media_type="image/png")


async def icon_192(_request):
    return FileResponse(ASSETS_DIR / "icon-192.png", media_type="image/png")


async def icon_512(_request):
    return FileResponse(ASSETS_DIR / "icon-512.png", media_type="image/png")


app = st.App(
    "app_streamlit.py",
    routes=[
        Route("/", index_page, methods=["GET"]),
        Route("/manifest.webmanifest", manifest, methods=["GET"]),
        Route("/sw.js", service_worker, methods=["GET"]),
        Route("/icon-180.png", icon_180, methods=["GET"]),
        Route("/icon-192.png", icon_192, methods=["GET"]),
        Route("/icon-512.png", icon_512, methods=["GET"]),
    ],
)


if __name__ == "__main__":
    app.run(
        config={
            "server.address": "127.0.0.1",
            "server.port": 8501,
            "server.headless": True,
            "browser.gatherUsageStats": False,
        }
    )
