"""Tiny Windows launcher for the Streamlit browser version.

Double-click the built EXE to:
1. Start the local Streamlit server (if it is not already running).
2. Open http://127.0.0.1:8501 in the default browser.
3. Show a small window with 'Open again' and 'Stop server & exit'.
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
HOST = "127.0.0.1"
URL = f"http://{HOST}:{PORT}"


def project_dir() -> Path:
    """Find the project folder whether running as .py or as frozen .exe."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE = project_dir()
PYTHON_EXE = BASE / ".venv" / "Scripts" / "python.exe"
APP_FILE = BASE / "app_streamlit.py"


def port_is_open() -> bool:
    """Return True if something is already listening on 127.0.0.1:8501."""
    try:
        with socket.create_connection((HOST, PORT), timeout=0.4):
            return True
    except OSError:
        return False


def start_streamlit():
    """Start Streamlit as a hidden child process. Returns (process, already_running)."""
    if port_is_open():
        return None, True

    if not PYTHON_EXE.exists():
        raise FileNotFoundError(
            f"Virtual environment not found:\n{PYTHON_EXE}\n\n"
            "Run: python -m venv .venv  then  pip install -r requirements.txt"
        )

    if not APP_FILE.exists():
        raise FileNotFoundError(f"App file not found:\n{APP_FILE}")

    process = subprocess.Popen(
        [
            str(PYTHON_EXE),
            "-m",
            "streamlit",
            "run",
            str(APP_FILE),
            "--server.address", HOST,
            "--server.port", str(PORT),
            "--server.headless", "true",
            "--browser.gatherUsageStats", "false",
        ],
        cwd=str(BASE),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return process, False


def wait_until_ready(timeout_seconds: int = 30) -> bool:
    """Wait until the local server accepts connections."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if port_is_open():
            return True
        time.sleep(0.25)
    return False


class LauncherWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Classroom Attendance Launcher")
        self.root.geometry("460x190")
        self.root.resizable(False, False)

        self.process = None
        self.result = None  # ("ok" | "error", message)

        self.status = tk.StringVar(value="Starting local server...")

        title = tk.Label(
            root,
            text="Classroom Face Attendance",
            font=("Segoe UI", 14, "bold"),
        )
        title.pack(pady=(16, 4))

        status_label = tk.Label(root, textvariable=self.status, wraplength=420)
        status_label.pack(pady=4)

        button_frame = tk.Frame(root)
        button_frame.pack(pady=14)

        self.open_button = tk.Button(
            button_frame,
            text="Open browser again",
            width=20,
            state="disabled",
            command=lambda: webbrowser.open(URL),
        )
        self.open_button.pack(side=tk.LEFT, padx=6)

        tk.Button(
            button_frame,
            text="Stop server & exit",
            width=20,
            command=self.on_close,
        ).pack(side=tk.LEFT, padx=6)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        threading.Thread(target=self._startup_worker, daemon=True).start()
        self.root.after(300, self._check_worker)

    def _startup_worker(self) -> None:
        try:
            self.process, already_running = start_streamlit()
            ready = wait_until_ready()
            if not ready:
                raise RuntimeError("Server did not start within 30 seconds.")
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


def main() -> None:
    root = tk.Tk()
    LauncherWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
