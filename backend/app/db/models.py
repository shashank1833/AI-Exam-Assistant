"""SQLAlchemy ORM models.

All sensitive / binary payloads are stored as JSON text. Passwords are
stored only as bcrypt hashes.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.utils.encryption import encryption_service


class EncryptedText(TypeDecorator):
    """Transparently encrypts sensitive text columns at rest with Fernet."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect) -> str | None:
        if not value:
            return value
        return encryption_service.encrypt(value)

    def process_result_value(self, value: str | None, dialect) -> str | None:
        if not value:
            return value
        if not value.startswith("gAAAAA"):
            # Backward compatibility for legacy unencrypted rows
            return value
        return encryption_service.decrypt(value)


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite has no tz-aware storage; stays consistent)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="candidate")  # candidate|admin
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    attempts: Mapped[list["Attempt"]] = relationship(back_populates="candidate", cascade="all, delete-orphan")


class Exam(Base):
    __tablename__ = "exams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    total_marks: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    questions: Mapped[list["Question"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan", order_by="Question.id"
    )
    attempts: Mapped[list["Attempt"]] = relationship(back_populates="exam", cascade="all, delete-orphan")

    @property
    def computed_total_marks(self) -> float:
        return round(sum(q.marks or 0.0 for q in self.questions), 2)


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    reference_answer: Mapped[str] = mapped_column(EncryptedText, default="")
    marks: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    # subjective now; design leaves room for "mcq" variants later
    question_type: Mapped[str] = mapped_column(String(20), nullable=False, default="subjective")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    exam: Mapped["Exam"] = relationship(back_populates="questions")
    answers: Mapped[list["Answer"]] = relationship(back_populates="question", cascade="all, delete-orphan")


class Attempt(Base):
    __tablename__ = "attempts"
    __table_args__ = (
        Index("ix_attempts_user_exam", "user_id", "exam_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="in_progress"
    )  # in_progress | submitted | expired
    duration_minutes_snapshot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    candidate: Mapped["User"] = relationship(back_populates="attempts")
    exam: Mapped["Exam"] = relationship(back_populates="attempts")
    answers: Mapped[list["Answer"]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan"
    )
    monitoring_events: Mapped[list["MonitoringEvent"]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan"
    )
    result: Mapped["Result | None"] = relationship(back_populates="attempt", uselist=False)

    @property
    def expires_at(self) -> datetime:
        minutes = (
            self.duration_minutes_snapshot
            if self.duration_minutes_snapshot is not None
            else (self.exam.duration_minutes if self.exam else 0)
        )
        return self.started_at + timedelta(minutes=int(minutes or 0))

    @property
    def duration_seconds(self) -> int:
        minutes = (
            self.duration_minutes_snapshot
            if self.duration_minutes_snapshot is not None
            else (self.exam.duration_minutes if self.exam else 0)
        )
        return int(minutes or 0) * 60

    @property
    def is_expired(self) -> bool:
        return utcnow() > self.expires_at


class Answer(Base):
    __tablename__ = "answers"
    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_answer_attempt_question"),
        Index("ix_answers_attempt_id", "attempt_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    answer_text: Mapped[str] = mapped_column(EncryptedText, default="")
    answer_source: Mapped[str] = mapped_column(String(20), nullable=False, default="typed")  # typed|voice
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    attempt: Mapped["Attempt"] = relationship(back_populates="answers")
    question: Mapped["Question"] = relationship(back_populates="answers")
    evaluation: Mapped["Evaluation | None"] = relationship(back_populates="answer", uselist=False)


class Evaluation(Base):
    __tablename__ = "evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    answer_id: Mapped[int] = mapped_column(ForeignKey("answers.id", ondelete="CASCADE"), nullable=False, unique=True)
    semantic_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    concept_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    final_score: Mapped[float | None] = mapped_column(Float, nullable=True)  # normalized 0..1
    marks_awarded: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluation_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    answer: Mapped["Answer"] = relationship(back_populates="evaluation")


class MonitoringEvent(Base):
    __tablename__ = "monitoring_events"
    __table_args__ = (
        Index("ix_monitoring_events_attempt_id", "attempt_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    event_metadata: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)

    attempt: Mapped["Attempt"] = relationship(back_populates="monitoring_events")


class Result(Base):
    __tablename__ = "results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False, unique=True)
    total_marks: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    marks_obtained: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    evaluation_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    suspicious_event_count: Mapped[int] = mapped_column(Integer, default=0)
    final_status: Mapped[str] = mapped_column(String(20), default="completed")  # completed|flagged|in_review|failed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    attempt: Mapped["Attempt"] = relationship(back_populates="result")


class RevokedToken(Base):
    """Persistent store of revoked JWT IDs so logout/refresh survives restarts and multiple workers."""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[float] = mapped_column(Float, nullable=False, index=True)