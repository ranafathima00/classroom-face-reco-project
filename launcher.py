"""Tiny Windows launcher for the Classroom Attendance app.

Double-click the built EXE (or run this file) to:

1. Start the local Streamlit server (if it is not already running).
2. Open the app in your default browser at http://localhost:8501 .
3. Show a small window with "Open app again", "Create desktop shortcut"
   and "Stop server & exit".

The app is opened at ``localhost`` (not ``127.0.0.1``) because browsers only
allow Windows Hello / WebAuthn fingerprint login on ``localhost``.
"""

import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import messagebox

PORT = 8501
# Bind the server to loopback but visit it through "localhost" so that
# fingerprint (WebAuthn) login is allowed by the browser.
HOST = "127.0.0.1"
URL = f"http://localhost:{PORT}"


def project_dir() -> Path:
    """Find the project folder whether running as .py or as frozen .exe."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE = project_dir()
PYTHON_EXE = BASE / ".venv" / "Scripts" / "python.exe"
APP_FILE = BASE / "app_streamlit.py"
PWA_FILE = BASE / "pwa_app.py"
ICON_FILE = BASE / "assets" / "app.ico"


def port_is_open() -> bool:
    """Return True if something is already listening on 127.0.0.1:8501."""
    try:
        with socket.create_connection((HOST, PORT), timeout=0.4):
            return True
    except OSError:
        return False


def start_streamlit():
    """Start the app (PWA mode) hidden. Returns (process, already_running)."""
    if port_is_open():
        return None, True

    if not PYTHON_EXE.exists():
        raise FileNotFoundError(
            f"Virtual environment not found:\n{PYTHON_EXE}\n\n"
            "Run: python -m venv .venv  then  pip install -r requirements.txt"
        )

    if not APP_FILE.exists():
        raise FileNotFoundError(f"App file not found:\n{APP_FILE}")

    if PWA_FILE.exists():
        command = [str(PYTHON_EXE), str(PWA_FILE)]
    else:
        # Fallback: plain Streamlit mode without the installable PWA assets.
        command = [
            str(PYTHON_EXE),
            "-m",
            "streamlit",
            "run",
            str(APP_FILE),
            "--server.address",
            HOST,
            "--server.port",
            str(PORT),
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
        ]

    process = subprocess.Popen(
        command,
        cwd=str(BASE),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return process, False


def wait_until_ready(timeout_seconds: int = 45) -> bool:
    """Wait until the local server accepts connections."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if port_is_open():
            return True
        time.sleep(0.25)
    return False


def create_desktop_shortcut() -> Path:
    """Create (or refresh) a desktop shortcut that starts this app."""
    desktop = Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    shortcut = desktop / "Classroom Attendance.lnk"

    if getattr(sys, "frozen", False):
        target = Path(sys.executable).resolve()
        arguments = ""
    else:
        target = PYTHON_EXE
        arguments = f'"{Path(__file__).resolve()}"'

    icon = ICON_FILE if ICON_FILE.exists() else target
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f'$s = $ws.CreateShortcut("{shortcut}"); '
        f'$s.TargetPath = "{target}"; '
        f'$s.Arguments = \'{arguments}\'; '
        f'$s.WorkingDirectory = "{BASE}"; '
        f'$s.IconLocation = "{icon}"; '
        '$s.Description = "Classroom Face Attendance"; '
        '$s.Save()'
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return shortcut


class LauncherWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Classroom Attendance")
        self.root.geometry("480x280")
        self.root.resizable(False, False)
        if ICON_FILE.exists():
            try:
                self.root.iconbitmap(str(ICON_FILE))
            except tk.TclError:
                pass

        self.process = None
        self.result = None  # ("ok" | "error", message)

        self.status = tk.StringVar(value="Starting the local server...")

        tk.Label(
            root,
            text="Classroom Face Attendance",
            font=("Segoe UI", 15, "bold"),
        ).pack(pady=(18, 2))

        tk.Label(
            root,
            text="Fingerprint, face and password login - installable app",
            font=("Segoe UI", 9),
            fg="#555555",
        ).pack(pady=(0, 6))

        tk.Label(
            root,
            text="In Chrome/Edge use the Install icon in the address bar to add it as an app.",
            font=("Segoe UI", 8),
            fg="#777777",
            wraplength=440,
        ).pack(pady=(0, 2))

        tk.Label(root, textvariable=self.status, wraplength=440).pack(pady=4)

        button_frame = tk.Frame(root)
        button_frame.pack(pady=16)

        self.open_button = tk.Button(
            button_frame,
            text="Open app again",
            width=18,
            state="disabled",
            command=lambda: webbrowser.open(URL),
        )
        self.open_button.pack(side=tk.LEFT, padx=5)

        tk.Button(
            button_frame,
            text="Desktop shortcut",
            width=18,
            command=self.on_shortcut,
        ).pack(side=tk.LEFT, padx=5)

        tk.Button(
            button_frame,
            text="Stop & exit",
            width=14,
            command=self.on_close,
        ).pack(side=tk.LEFT, padx=5)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        threading.Thread(target=self._startup_worker, daemon=True).start()
        self.root.after(300, self._check_worker)

    def on_shortcut(self) -> None:
        try:
            path = create_desktop_shortcut()
            messagebox.showinfo(
                "Shortcut created",
                f"Desktop shortcut created:\n{path}",
            )
        except Exception as exc:  # pragma: no cover - UI feedback only
            messagebox.showerror("Shortcut error", str(exc))

    def _startup_worker(self) -> None:
        try:
            self.process, already_running = start_streamlit()
            ready = wait_until_ready()
            if not ready:
                raise RuntimeError("Server did not start within 45 seconds.")
            message = (
                "Server was already running."
                if already_running
                else "Server started successfully."
            )
            self.result = ("ok", message)
        except Exception as exc:
            self.result = ("error", str(exc))

    def _check_worker(self) -> None:
        if self.result is None:
            self.root.after(300, self._check_worker)
            return

        kind, message = self.result
        if kind == "ok":
            webbrowser.open(URL)
            self.status.set(f"{message}\nOpen this link: {URL}")
            self.open_button.configure(state="normal")
        else:
            messagebox.showerror("Launcher error", message)
            self.root.destroy()

    def on_close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    LauncherWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
