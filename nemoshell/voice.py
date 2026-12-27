"""Optional voice input. Off by default; one utterance per activation, never continuous.

Privacy: recognition uses Google's free web speech service through the SpeechRecognition
package, so the recorded audio clip is uploaded to Google when you finish speaking. The
settings page says so before voice can be enabled.
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QThread, Signal

MIC_SETTINGS_URI = "ms-settings:privacy-microphone"
MAX_SECONDS = 30


def explain_error(exc: BaseException) -> str:
    text = str(exc)
    if isinstance(exc, ImportError):
        return "Voice support is optional. Install it with: pip install -r requirements-voice.txt"
    if isinstance(exc, OSError) or "No Default Input Device" in text or "Microphone" in text:
        return ("NemoShell could not open a microphone. Check that one is connected and that Windows allows desktop apps "
                "to use it (Settings → Privacy & security → Microphone).")
    if exc.__class__.__name__ == "WaitTimeoutError":
        return "No speech was heard. Try again."
    if exc.__class__.__name__ == "UnknownValueError":
        return "I could not understand that. Try again or type the command."
    if exc.__class__.__name__ == "RequestError":
        return f"The speech service could not be reached: {text}"
    return f"Voice input failed: {text}"


def capture(sr, stop: threading.Event, push_to_talk: bool, on_listening=None):
    """Record one utterance and return SpeechRecognition AudioData."""
    recognizer = sr.Recognizer()
    with sr.Microphone() as source:
        if on_listening:
            on_listening()
        if push_to_talk:
            # Record until released (stop is set) or the time limit.
            frames: list[bytes] = []
            started = time.monotonic()
            while not stop.is_set() and time.monotonic() - started < MAX_SECONDS:
                frames.append(source.stream.read(source.CHUNK))
            if not frames:
                raise sr.WaitTimeoutError("No audio captured")
            return recognizer, sr.AudioData(b"".join(frames), source.SAMPLE_RATE, source.SAMPLE_WIDTH)
        recognizer.adjust_for_ambient_noise(source, duration=0.3)
        return recognizer, recognizer.listen(source, timeout=6, phrase_time_limit=15)


class VoiceWorker(QThread):
    listening = Signal()
    recognized = Signal(str)
    failed = Signal(str)

    def __init__(self, push_to_talk: bool = False):
        super().__init__()
        self.push_to_talk = push_to_talk
        self._stop = threading.Event()

    def stop_recording(self) -> None:
        """Called when the push-to-talk button is released, or to cancel a listening session."""
        self._stop.set()

    def run(self) -> None:
        try:
            import speech_recognition as sr
            recognizer, audio = capture(sr, self._stop, self.push_to_talk, self.listening.emit)
            self.recognized.emit(recognizer.recognize_google(audio))
        except BaseException as exc:  # noqa: BLE001 - surfaced to the user as a message
            self.failed.emit(explain_error(exc))
