"""Loud alert sounds for local alerts.

The app runs locally on the teacher's laptop, so a server-side sound is audible.
Uses a generated max-volume square-wave siren on Windows for a hard/loud alarm.
Falls back to winsound.Beep or the terminal bell if needed.
"""

from __future__ import annotations

import io
import math
import wave


def _square_wave_siren_wav(cycles: int = 10) -> bytes:
    """Build a loud ambulance-siren WAV (square wave, max amplitude)."""
    sample_rate = 22050
    amplitude = 32767  # max volume for 16-bit audio
    duration_ms = 220  # per tone (fast, urgent)
    cycles = max(1, min(int(cycles), 30))

    frames = bytearray()
    for _ in range(cycles):
        for freq in (880, 1200):  # piercing hi-lo ambulance tones
            n_samples = int(sample_rate * duration_ms / 1000)
            period = sample_rate / float(freq)
            for i in range(n_samples):
                # Square wave = harsher/louder perceived sound than sine.
                value = amplitude if (i % period) < (period / 2) else -amplitude
                frames += int(value).to_bytes(2, byteorder="little", signed=True)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def play_ambulance_siren(cycles: int = 10) -> None:
    """Play a loud ambulance-style hi-lo siren. Safe no-op if unavailable."""
    cycles = max(1, min(int(cycles), 30))
    # Prefer a generated max-volume WAV through the normal speaker.
    try:
        import winsound

        wav = _square_wave_siren_wav(cycles)
        winsound.PlaySound(wav, winsound.SND_MEMORY)
        return
    except Exception:
        pass
    # Fallback: system beep (volume depends on system settings).
    try:
        import winsound

        for _ in range(cycles):
            winsound.Beep(880, 220)
            winsound.Beep(1200, 220)
        return
    except Exception:
        pass
    try:
        for _ in range(cycles):
            print("\a", end="", flush=True)
    except Exception:
        pass


def play_beep(frequency: int = 1200, duration_ms: int = 700) -> None:
    """Backward-compatible alert sound (now a loud ambulance siren)."""
    # Arguments kept for compatibility with existing callers.
    del frequency, duration_ms
    play_ambulance_siren()
