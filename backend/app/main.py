"""FastAPI application entrypoint."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import (
    answers,
    attempts,
    auth,
    evaluation,
    exams,
    monitoring,
    questions,
    results,
    speech,
)
from app.api.deps import require_admin
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.middleware import (
    RequestLoggingMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
    app_metrics,
    sanitized_exception_handler,
)
from app.db import database
from app.db.models import User

logger = logging.getLogger(__name__)
setup_logging()


def _seed_admin() -> None:
    """Create the bootstrap administrator if the users table is empty."""
    settings = get_settings()
    db: Session = database.SessionLocal()
    try:
        if db.query(User).filter(User.role == "admin").first() is not None:
            return
        from app.services.auth_service import register_user

        existing = db.query(User).filter(User.email == settings.ADMIN_EMAIL.lower()).one_or_none()
        if existing is not None:
            return
        register_user(
            db,
            name=settings.ADMIN_NAME,
            email=settings.ADMIN_EMAIL,
            password=settings.ADMIN_PASSWORD,
            role="admin",
        )
        logger.info("Seeded administrator account: %s", settings.ADMIN_EMAIL)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Failed to seed administrator account: %s", exc)
    finally:
        db.close()


def _seed_demo_exam() -> None:
    """Seed a small demo exam so the system is demonstrable out of the box."""
    try:
        get_settings()
        from app.db.models import Exam

        db: Session = database.SessionLocal()
        try:
            if db.query(Exam).count() > 0:
                return
            admin = db.query(User).filter(User.role == "admin").first()
            if admin is None:
                return
            from app.services.exam_service import create_exam as _create_exam
            from app.services.exam_service import create_question as _create_question

            exam = _create_exam(
                db,
                admin=admin,
                title="Object-Oriented Programming Concepts",
                description="A short practice exam covering core OOP principles.",
                duration_minutes=10,
                total_marks=0,
            )
            _create_question(
                db,
                exam=exam,
                question_text=(
                    "Explain the concept of encapsulation in object-oriented programming. "
                    "Why is it important?"
                ),
                reference_answer=(
                    "Encapsulation is an object-oriented programming concept that bundles data "
                    "and methods together and restricts direct access to some components. It "
                    "hides the internal state of an object and exposes only a controlled public "
                    "interface, which protects data integrity and reduces coupling."
                ),
                marks=10,
                question_type="subjective",
            )
            _create_question(
                db,
                exam=exam,
                question_text=(
                    "What is inheritance in object-oriented programming? Give one example."
                ),
                reference_answer=(
                    "Inheritance allows a child class to acquire properties and behavior from a "
                    "parent class, enabling code reuse and an is-a relationship. For example, a "
                    "class Car can inherit from a base class Vehicle, reusing its attributes "
                    "such as speed while adding car-specific behavior."
                ),
                marks=10,
                question_type="subjective",
            )
            logger.info("Seeded demo exam '%s'", exam.title)
        except Exception:  # pragma: no cover - defensive
            pass
        finally:
            db.close()
    except Exception:  # pragma: no cover - defensive
        pass


def _validate_production_settings() -> None:
    """Fail closed if insecure development defaults are active in production."""
    settings = get_settings()
    if not settings.is_production:
        return
    if settings.SECRET_KEY == "dev-secret-key-change-me-in-production" or len(settings.SECRET_KEY) < 32:
        raise RuntimeError(
            "SECRET_KEY must be set to a strong (>=32 char) random value in production."
        )
    if settings.ADMIN_PASSWORD == "admin123":
        raise RuntimeError(
            "ADMIN_PASSWORD must be changed from the default 'admin123' in production."
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    _validate_production_settings()
    logger.info("Starting %s v%s (%s)", settings.APP_NAME, settings.APP_VERSION, settings.ENVIRONMENT)
    from app.db.migrations import upgrade

    database.create_tables()
    upgrade(database.engine)
    _seed_admin()
    _seed_demo_exam()
    yield
    logger.info("Shutting down %s", settings.APP_NAME)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "AI-Powered Exam Assistant and Evaluation System.\n\n"
            "Endpoints are organized under Authentication, Exams, Questions, Attempts, "
            "Answers, Evaluation, Speech, Monitoring and Results. Interactive docs at /docs."
        ),
        lifespan=lifespan,
        openapi_url=None if settings.is_production else f"{settings.API_PREFIX}/openapi.json",
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH", "HEAD"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "Origin",
            "X-Requested-With",
            "X-CSRF-Token",
        ],
        expose_headers=[
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
            "Content-Disposition",
        ],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestSizeLimitMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_exception_handler(Exception, sanitized_exception_handler)

    for router in (
        auth.router,
        exams.router,
        questions.router,
        attempts.router,
        answers.router,
        evaluation.router,
        speech.router,
        monitoring.router,
        monitoring.attempts_router,
        results.router,
    ):
        app.include_router(router, prefix=settings.API_PREFIX)

    @app.get(f"{settings.API_PREFIX}/health", tags=["System"])
    def health():
        db_ok = True
        try:
            with database.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            db_ok = False
        payload = {
            "status": "ok" if db_ok else "degraded",
            "database": "connected" if db_ok else "error",
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
        }
        if not db_ok:
            return JSONResponse(status_code=503, content=payload)
        return payload

    @app.get(f"{settings.API_PREFIX}/metrics", tags=["System"])
    def metrics(admin: User = Depends(require_admin)):
        return app_metrics.snapshot()

    return app


app = create_app()