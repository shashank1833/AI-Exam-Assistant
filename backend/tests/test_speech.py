"""Speech service tests (mock provider; no network or microphone needed)."""
import pytest

from app.services.speech_service import (
    GoogleSpeechProvider,
    MockSpeechProvider,
    SpeechRecognizerError,
    SpeechRecognitionService,
)


def test_mock_provider_transcribes():
    service = SpeechRecognitionService(provider=MockSpeechProvider("hello world"))
    result = service.record_and_transcribe(5)
    assert result.success
    assert result.text == "hello world"
    assert result.provider == "mock"


def test_mock_status():
    service = SpeechRecognitionService(provider=MockSpeechProvider())
    assert service.status()["ok"]


def test_service_never_raises_on_record_errors():
    class BrokenProvider(MockSpeechProvider):
        def record_and_transcribe(self, duration_seconds):
            raise SpeechRecognizerError("Mic exploded", code="MIC_UNAVAILABLE")

    service = SpeechRecognitionService(provider=BrokenProvider())
    result = service.record_and_transcribe(3)
    assert not result.success
    assert "Mic exploded" in result.message


def test_service_catches_unknown_errors():
    class ExplodingProvider(MockSpeechProvider):
        def record_and_transcribe(self, duration_seconds):
            raise RuntimeError("boom")

    service = SpeechRecognitionService(provider=ExplodingProvider())
    result = service.record_and_transcribe(3)
    assert not result.success
    assert result.message  # friendly fallback message


def test_google_provider_rejects_junk_audio():
    provider = GoogleSpeechProvider()
    with pytest.raises(SpeechRecognizerError) as excinfo:
        provider.transcribe_audio(b"this is not audio at all", "wav")
    assert excinfo.value.code in {"INVALID_AUDIO", "NO_SPEECH", "SPEECH_SERVICE_UNAVAILABLE"}


def test_base64_decode():
    import base64

    service = SpeechRecognitionService(provider=MockSpeechProvider())
    raw = service.decode_base64(base64.b64encode(b"payload"))
    assert raw == b"payload"


def test_speech_status_endpoint(client, candidate_headers):
    response = client.get("/api/speech/status", headers=candidate_headers)
    assert response.status_code == 200
    assert response.json()["provider"] == "mock"
    assert response.json()["available"] is True


def test_transcribe_endpoint_validates_payload(client, candidate_headers):
    import base64

    response = client.post(
        "/api/speech/transcribe",
        headers=candidate_headers,
        json={"audio_b64": base64.b64encode(b"garbage-not-wave").decode(), "format": "wav"},
    )
    # base64 decodes fine but content does not look like WAV -> 400
    assert response.status_code in (400, 422)


def test_transcribe_endpoint_rejects_bad_base64(client, candidate_headers):
    response = client.post(
        "/api/speech/transcribe",
        headers=candidate_headers,
        json={"audio_b64": "!!!not-base64!!!", "format": "wav"},
    )
    assert response.status_code == 400