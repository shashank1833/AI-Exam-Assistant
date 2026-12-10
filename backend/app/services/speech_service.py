"""Speech recognition service with pluggable providers.

Pipeline: Microphone/audio -> capture -> speech recognition -> text.

The provider is swappable (``SPEECH_PROVIDER``): ``google`` uses the free
Google Web Speech API via the ``SpeechRecognition`` package; ``mock`` is a
deterministic provider for offline/tests. Sound device recording is
optional (``sounddevice``) and degrades gracefully when unavailable.
"""
from __future__ import annotations

import base64
import io
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.core.config import get_settings

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2  # int16


class SpeechRecognizerError(Exception):
    def __init__(self, message: str, code: str = "SPEECH_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass
class TranscribeResult:
    text: str = ""
    success: bool = False
    message: str = ""
    duration_seconds: float | None = None
    provider: str = ""


class BaseSpeechProvider(ABC):
    name: str = "base"

    @abstractmethod
    def transcribe_audio(self, audio_bytes: bytes, fmt: str) -> TranscribeResult:
        raise NotImplementedError

    @abstractmethod
    def record_and_transcribe(self, duration_seconds: int) -> TranscribeResult:
        raise NotImplementedError

    def status(self) -> dict:
        return {"provider": self.name, "ok": True}


class GoogleSpeechProvider(BaseSpeechProvider):
    name = "google"

    def _recognizer(self):
        try:
            import speech_recognition as sr
        except ImportError as exc:  # pragma: no cover
            raise SpeechRecognizerError(
                "SpeechRecognition library is not installed.",
                code="SPEECH_UNAVAILABLE",
            ) from exc
        return sr

    def transcribe_audio(self, audio_bytes: bytes, fmt: str) -> TranscribeResult:
        sr = self._recognizer()
        settings = get_settings()
        recognizer = sr.Recognizer()
        try:
            with sr.AudioFile(io.BytesIO(audio_bytes)) as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.4)
                audio = recognizer.record(source)
        except Exception as exc:  # pragma: no cover - audio format rejected by library
            raise SpeechRecognizerError(
                "The audio file could not be decoded. Please provide WAV/FLAC/AIFF audio.",
                code="INVALID_AUDIO",
            ) from exc

        try:
            text = recognizer.recognize_google(audio, language=settings.SPEECH_LANGUAGE)
        except sr.UnknownValueError as exc:
            raise SpeechRecognizerError(
                "No speech could be recognized in the audio. Please try again or type your answer.",
                code="NO_SPEECH",
            ) from exc
        except sr.RequestError as exc:
            logger.warning("Speech recognition request failed: %s", exc)
            raise SpeechRecognizerError(
                "Speech recognition service could not be reached. "
                "Please try again or enter your answer manually.",
                code="SPEECH_SERVICE_UNAVAILABLE",
            ) from exc
        return TranscribeResult(
            text=text.strip(), success=True, message="Transcribed successfully.", provider=self.name
        )

    def record_and_transcribe(self, duration_seconds: int) -> TranscribeResult:
        try:
            import sounddevice as sd
            import numpy as np
        except ImportError as exc:
            raise SpeechRecognizerError(
                "Microphone recording backend (sounddevice) is not installed.",
                code="MIC_UNAVAILABLE",
            ) from exc
        settings = get_settings()

        try:
            sd.check_input_settings()
        except Exception as exc:  # pragma: no cover
            raise SpeechRecognizerError(
                "No microphone is available on this machine.", code="MIC_UNAVAILABLE"
            ) from exc

        duration = max(
            1,
            min(int(duration_seconds), int(settings.SPEECH_MAX_RECORD_SECONDS)),
        )

        try:
            recording = sd.rec(
                int(SAMPLE_RATE * duration), samplerate=SAMPLE_RATE, channels=1, dtype="int16"
            )
            sd.wait()
        except Exception as exc:  # pragma: no cover
            raise SpeechRecognizerError(
                "Microphone recording failed. Please check microphone permissions.",
                code="MIC_UNAVAILABLE",
            ) from exc

        audio_bytes = np.asarray(recording, dtype="int16").tobytes()
        sr = self._recognizer()
        recognizer = sr.Recognizer()
        audio = sr.AudioData(audio_bytes, SAMPLE_RATE, SAMPLE_WIDTH)
        try:
            text = recognizer.recognize_google(audio, language=settings.SPEECH_LANGUAGE)
        except sr.UnknownValueError as exc:
            raise SpeechRecognizerError(
                "No speech could be recognized. Please speak clearly and try again.",
                code="NO_SPEECH",
            ) from exc
        except sr.RequestError as exc:
            logger.warning("Speech recognition request failed: %s", exc)
            raise SpeechRecognizerError(
                "Speech recognition service could not be reached. "
                "Please try again or enter your answer manually.",
                code="SPEECH_SERVICE_UNAVAILABLE",
            ) from exc
        return TranscribeResult(
            text=text.strip(),
            success=True,
            message="Transcribed successfully.",
            duration_seconds=duration,
            provider=self.name,
        )

    def status(self) -> dict:
        return {"provider": self.name, "ok": True}


class MockSpeechProvider(BaseSpeechProvider):
    """Deterministic provider for tests and offline demos."""

    name = "mock"

    def __init__(self, canned_text: str = "This is the transcribed mock answer.") -> None:
        self._canned = canned_text

    def transcribe_audio(self, audio_bytes: bytes, fmt: str) -> TranscribeResult:
        raise SpeechRecognizerError("Mock provider cannot transcribe audio files.", code="MOCK_ONLY")

    def record_and_transcribe(self, duration_seconds: int) -> TranscribeResult:
        return TranscribeResult(
            text=self._canned,
            success=True,
            message="Mock transcription succeeded.",
            duration_seconds=float(duration_seconds),
            provider=self.name,
        )

    def status(self) -> dict:
        return {"provider": self.name, "ok": True}


class SpeechRecognitionService:
    def __init__(self, provider: BaseSpeechProvider | None = None) -> None:
        settings = get_settings()
        self.provider = provider or _provider_from_settings(settings.SPEECH_PROVIDER)

    def transcribe_audio(self, audio_bytes: bytes, fmt: str) -> TranscribeResult:
        try:
            return self.provider.transcribe_audio(audio_bytes, fmt)
        except SpeechRecognizerError as exc:
            logger.info("Speech transcription error [%s]: %s", exc.code, exc.message)
            return TranscribeResult(success=False, message=exc.message, provider=self.provider.name)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected speech transcription error: %s", exc)
            return TranscribeResult(
                success=False,
                message="Speech recognition failed. Please try again or enter your answer manually.",
                provider=self.provider.name,
            )

    def decode_base64(self, audio_b64: str) -> bytes:
        return base64.b64decode(audio_b64)

    def record_and_transcribe(self, duration_seconds: int) -> TranscribeResult:
        try:
            return self.provider.record_and_transcribe(duration_seconds)
        except SpeechRecognizerError as exc:
            return TranscribeResult(success=False, message=exc.message, provider=self.provider.name)
        except Exception as exc:  # pragma: no cover
            logger.exception("Unexpected record+transcribe error: %s", exc)
            return TranscribeResult(
                success=False,
                message="Speech recognition failed. Please try again or enter your answer manually.",
                provider=self.provider.name,
            )

    def status(self) -> dict:
        return self.provider.status()


def _provider_from_settings(name: str) -> BaseSpeechProvider:
    if name.lower() == "mock":
        return MockSpeechProvider()
    if os.environ.get("SPEECH_MOCK_CANNED"):
        return MockSpeechProvider(os.environ["SPEECH_MOCK_CANNED"])
    return GoogleSpeechProvider()


speech_service = SpeechRecognitionService()