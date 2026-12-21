"""Pydantic schemas for request/response validation."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.config import get_settings

Role = Literal["candidate", "admin"]
QuestionType = Literal["subjective"]
AnswerSource = Literal["typed", "voice"]

MONITORING_EVENT_TYPES = {
    "FACE_DETECTED",
    "FACE_NOT_DETECTED",
    "MULTIPLE_FACES",
    "CAMERA_INTERRUPTION",
    "WINDOW_FOCUS_LOST",
    "SUSPICIOUS_MOVEMENT",
}


# --------------------------------------------------------------------------- auth


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    role: Literal["candidate"] = "candidate"

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required.")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    role: str
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# --------------------------------------------------------------------------- exams / questions


class ExamCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = ""
    duration_minutes: int = Field(default=30, ge=1, le=1440)
    total_marks: float = Field(default=0.0, ge=0)


class ExamUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    total_marks: float | None = Field(default=None, ge=0)


class ExamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    duration_minutes: int
    total_marks: float
    created_by: int | None
    created_at: datetime
    question_count: int = 0


class QuestionCreate(BaseModel):
    question_text: str = Field(min_length=1, max_length=5000)
    reference_answer: str = Field(default="", max_length=5000)
    marks: float = Field(default=5.0, ge=0.5, le=100)
    question_type: QuestionType = "subjective"


class QuestionUpdate(BaseModel):
    question_text: str | None = Field(default=None, min_length=1, max_length=5000)
    reference_answer: str | None = Field(default=None, max_length=5000)
    marks: float | None = Field(default=None, ge=0.5, le=100)
    question_type: QuestionType | None = None


class QuestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    exam_id: int
    question_text: str
    reference_answer: str
    marks: float
    question_type: str
    created_at: datetime


# --------------------------------------------------------------------------- attempts / answers


class AttemptStartResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    exam_id: int
    user_id: int
    started_at: datetime
    status: str
    expires_at: datetime
    duration_seconds: int
    total_marks: float
    question_count: int


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    exam_id: int
    user_id: int
    started_at: datetime
    submitted_at: datetime | None
    status: str
    total_score: float | None
    expires_at: datetime
    is_expired: bool
    remaining_seconds: int = 0


class AnswerSave(BaseModel):
    question_id: int
    answer_text: str = Field(max_length=20_000)
    answer_source: AnswerSource = "typed"


class AnswerUpdate(BaseModel):
    answer_text: str = Field(max_length=20_000)
    answer_source: AnswerSource = "typed"


class AnswerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    attempt_id: int
    question_id: int
    answer_text: str
    answer_source: str
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------- evaluation


class EvaluationRequest(BaseModel):
    question_text: str = Field(min_length=1, max_length=5_000)
    reference_answer: str = Field(max_length=10_000)
    candidate_answer: str = Field(max_length=20_000)
    max_marks: float = Field(default=5.0, gt=0, le=1000.0)


class EvaluationResponse(BaseModel):
    semantic_score: float
    concept_score: float
    relevance_score: float
    final_score: float
    marks_awarded: float
    max_marks: float
    feedback: str
    backend: str
    concepts: list[str] = []
    overridden: bool = False


class EvaluationDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    answer_id: int
    semantic_score: float | None
    concept_score: float | None
    relevance_score: float | None
    final_score: float | None
    marks_awarded: float | None
    max_marks: float | None
    feedback: str | None
    evaluation_metadata: dict[str, Any] | None
    overridden: bool
    created_at: datetime


# --------------------------------------------------------------------------- speech


class TranscribeRequest(BaseModel):
    audio_b64: str = Field(min_length=8)
    format: Literal["wav", "flac", "aiff", "aiff-c", "m4a"] = "wav"
    source: AnswerSource = "voice"


class TranscribeResponse(BaseModel):
    text: str
    success: bool
    message: str = ""
    duration_seconds: float | None = None
    provider: str = ""


class SpeechStatusResponse(BaseModel):
    provider: str
    available: bool
    message: str


# --------------------------------------------------------------------------- monitoring


class MonitoringEventCreate(BaseModel):
    event_type: str
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    timestamp: datetime | None = None
    metadata: dict[str, Any] = {}

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        if v not in MONITORING_EVENT_TYPES:
            raise ValueError(f"Invalid event type. Allowed: {sorted(MONITORING_EVENT_TYPES)}")
        return v


class MonitoringEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    attempt_id: int
    event_type: str
    confidence: float | None
    timestamp: datetime
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="event_metadata")


# --------------------------------------------------------------------------- results


class QuestionScore(BaseModel):
    question_id: int
    question_text: str
    marks_awarded: float | None
    max_marks: float
    semantic_score: float | None
    concept_score: float | None
    relevance_score: float | None
    feedback: str | None
    status: str = "evaluated"


class ResultResponse(BaseModel):
    attempt_id: int
    exam_id: int
    exam_title: str
    total_marks: float
    marks_obtained: float
    percentage: float | None
    final_status: str
    suspicious_event_count: int
    evaluation_status: str
    question_scores: list[QuestionScore] = []
    strengths: list[str] = []
    improvements: list[str] = []
    created_at: datetime | None = None


class AdminResultRow(BaseModel):
    attempt_id: int
    candidate_id: int
    candidate_name: str
    candidate_email: str
    exam_id: int
    exam_title: str
    marks_obtained: float | None
    total_marks: float
    percentage: float | None
    final_status: str
    suspicious_event_count: int
    started_at: datetime
    submitted_at: datetime | None
    duration_seconds: int


class AdminStats(BaseModel):
    total_exams: int
    total_candidates: int
    completed_attempts: int
    average_score: float | None
    suspicious_events: int
    flagged_attempts: int


class AdminEvaluationDetail(BaseModel):
    question_id: int
    question_text: str
    reference_answer: str
    candidate_answer: str
    answer_source: str
    evaluation: EvaluationDetailResponse | None


class AdminAttemptDetail(BaseModel):
    attempt_id: int
    candidate_name: str
    candidate_email: str
    exam_title: str
    started_at: datetime
    submitted_at: datetime | None
    status: str
    total_score: float | None
    suspicious_event_count: int
    evaluations: list[AdminEvaluationDetail] = []
    monitoring_events: list[MonitoringEventResponse] = []


class EvaluationOverrideRequest(BaseModel):
    marks_awarded: float = Field(ge=0.0, le=1000.0)
    note: str = Field(default="", max_length=1_000)


def exam_response(exam) -> ExamResponse:
    return ExamResponse(
        id=exam.id,
        title=exam.title,
        description=exam.description,
        duration_minutes=exam.duration_minutes,
        total_marks=exam.total_marks,
        created_by=exam.created_by,
        created_at=exam.created_at,
        question_count=len(exam.questions),
    )


def max_marks_setting() -> float:
    return float(get_settings().SEMANTIC_WEIGHT + get_settings().CONCEPT_WEIGHT + get_settings().RELEVANCE_WEIGHT)