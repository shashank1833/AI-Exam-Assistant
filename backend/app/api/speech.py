"""Speech recognition endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.db.models import User
from app.db.schemas import SpeechStatusResponse, TranscribeRequest, TranscribeResponse
from app.services.speech_service import speech_service
from app.utils.validators import validate_audio_payload

router = APIRouter(prefix="/speech", tags=["Speech"])


class RecordRequest(BaseModel):
    duration_seconds: int = 10


@router.get("/status", response_model=SpeechStatusResponse)
def speech_status(current_user: User = Depends(get_current_user)):
    """Report which speech provider is active and whether it can run."""
    status_info = speech_service.status()
    return SpeechStatusResponse(
        provider=status_info.get("provider", "unknown"),
        available=bool(status_info.get("ok")),
        message="Speech recognition is available." if status_info.get("ok") else "Speech recognition unavailable.",
    )


@router.post("/transcribe", response_model=TranscribeResponse)
def transcribe_audio(
    payload: TranscribeRequest,
    current_user: User = Depends(get_current_user),
):
    """Transcribe a base64-encoded audio file (WAV/FLAC/AIFF) to text."""
    try:
        raw = speech_service.decode_base64(payload.audio_b64)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid base64 audio payload."
        ) from exc

    validation_error = validate_audio_payload(raw, payload.format)
    if validation_error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=validation_error)

    result = speech_service.transcribe_audio(raw, payload.format)
    if not result.success:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=result.message)
    return TranscribeResponse(
        text=result.text,
        success=True,
        message=result.message,
        duration_seconds=result.duration_seconds,
        provider=result.provider,
    )


@router.post("/record", response_model=TranscribeResponse)
def record_and_transcribe(
    payload: RecordRequest,
    current_user: User = Depends(get_current_user),
):
    """Record from the server's microphone for N seconds and transcribe.

    Useful for local single-machine demo setups where the microphone is
    attached to the server. Browsers normally transcribe client-side and
    send text straight to the answer API.
    """
    result = speech_service.record_and_transcribe(payload.duration_seconds)
    if not result.success:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=result.message)
    return TranscribeResponse(
        text=result.text,
        success=True,
        message=result.message,
        duration_seconds=result.duration_seconds,
        provider=result.provider,
    )