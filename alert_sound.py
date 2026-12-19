"""Small sound helpers for local alerts.

The app runs locally on the teacher's laptop, so a server-side sound is audible.
On non-Windows systems this falls back to the terminal bell (best-effort).
"""

from __future__ import annotations


def play_ambulance_siren(cycles: int = 10) -> None:
    """Play an ambulance-style hi-lo siren. Safe no-op if audio unavailable."""
    cycles = max(1, min(int(cycles), 20))
    try:
        import winsound

        for _ in range(cycles):
            winsound.Beep(700, 300)
            winsound.Beep(1000, 300)
        return
    except Exception:
        pass
    try:
        # Fallback for non-Windows environments.
        for _ in range(cycles):
            print("\a", end="", flush=True)
    except Exception:
        pass


def play_beep(frequency: int = 1200, duration_ms: int = 700) -> None:
    """Backward-compatible alert sound (now an ambulance siren)."""
    # Arguments kept for compatibility with existing callers.
    del frequency, duration_ms
    play_ambulance_siren()
