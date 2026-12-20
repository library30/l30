# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Makerspace certification routes: types, enrollment, training, quizzes."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.makerspace import (
    CertificationStatus,
)
from ...models.user import User
from ...schemas.makerspace import (
    CertificationTypeResponse,
    CertificationResponse,
    CertificationWithDetails,
    QuizSubmission,
    QuizResult,
)
from ...services.makerspace_service import (
    CertificationService,
)
from ...services.makerspace.certification_service import QUIZ_MAX_ATTEMPTS
from .auth import get_current_user

router = APIRouter()


# =============================================================================
# Certification Endpoints
# =============================================================================


@router.get("/certifications/types", response_model=list[CertificationTypeResponse])
@limiter.limit("60/minute")
async def list_certification_types(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """List all available certification types."""
    cert_types = await CertificationService.get_certification_types(db)
    return [CertificationTypeResponse.model_validate(ct) for ct in cert_types]


@router.get("/certifications/types/{type_id}", response_model=CertificationTypeResponse)
@limiter.limit("120/minute")
async def get_certification_type(
    request: Request,
    type_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get details of a certification type."""
    cert_type = await CertificationService.get_certification_type_by_id(db, type_id)
    if not cert_type or not cert_type.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Certification type not found"
        )

    return CertificationTypeResponse.model_validate(cert_type)


@router.get("/my/certifications", response_model=list[CertificationWithDetails])
@limiter.limit("60/minute")
async def get_my_certifications(
    request: Request,
    status: CertificationStatus | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's certifications."""
    certifications = await CertificationService.get_user_certifications(db, current_user.id, status)

    results = []
    for cert in certifications:
        cert_dict = CertificationResponse.model_validate(cert).model_dump()
        cert_dict["certification_type_name"] = (
            cert.certification_type.name if cert.certification_type else None
        )
        cert_dict["user_name"] = current_user.full_name
        results.append(CertificationWithDetails(**cert_dict))

    return results


@router.post(
    "/certifications/enroll/{type_id}",
    response_model=CertificationResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def enroll_in_certification(
    request: Request,
    type_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enroll in a certification program."""
    cert_type = await CertificationService.get_certification_type_by_id(db, type_id)
    if not cert_type or not cert_type.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Certification type not found"
        )

    try:
        certification = await CertificationService.start_certification(db, current_user.id, type_id)
        return CertificationResponse.model_validate(certification)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post(
    "/certifications/{certification_id}/complete-training", response_model=CertificationResponse
)
@limiter.limit("10/minute")
async def complete_training(
    request: Request,
    certification_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark training as completed (self-paced)."""
    certification = await CertificationService.get_certification(db, certification_id)
    if not certification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certification not found")

    if certification.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    if certification.status != CertificationStatus.pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Certification is not pending"
        )

    certification = await CertificationService.complete_training(db, certification)
    return CertificationResponse.model_validate(certification)


@router.post("/certifications/{certification_id}/submit-quiz", response_model=QuizResult)
@limiter.limit("10/minute")
async def submit_quiz(
    request: Request,
    certification_id: int,
    submission: QuizSubmission,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit quiz answers for certification."""
    certification = await CertificationService.get_certification(db, certification_id)
    if not certification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certification not found")

    if certification.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    if certification.status != CertificationStatus.pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Certification is not pending"
        )

    if not certification.training_completed_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Training must be completed first"
        )

    # For demo purposes, calculate a score based on answers
    # In production, this would verify against actual quiz questions
    score = min(100, len(submission.answers) * 10)  # Placeholder

    certification, passed = await CertificationService.submit_quiz(db, certification, score)

    cert_type = await CertificationService.get_certification_type_by_id(
        db, certification.certification_type_id
    )
    passing_score = cert_type.passing_score if cert_type else 80

    if passed:
        feedback = {"message": "Congratulations! Certification complete."}
    elif certification.status == CertificationStatus.expired:
        feedback = {
            "message": "You have used all quiz attempts. Contact staff to re-enroll.",
            "attempts_remaining": 0,
        }
    else:
        attempts_remaining = max(0, QUIZ_MAX_ATTEMPTS - certification.quiz_attempts)
        feedback = {
            "message": f"Not quite — {attempts_remaining} attempt(s) remaining. Review the material and try again.",
            "attempts_remaining": attempts_remaining,
        }

    return QuizResult(
        score=score,
        passed=passed,
        passing_score=passing_score,
        feedback=feedback,
    )
