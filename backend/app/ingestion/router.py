"""Document endpoints. HTTP concerns only."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, File, Request, UploadFile, status

from app.api.deps import CurrentUser, DocumentServiceDep, ProjectServiceDep
from app.core.config import settings
from app.core.rate_limit import limiter
from app.ingestion.errors import UploadTooLarge
from app.ingestion.schemas import DocumentRead
from app.ingestion.service import run_ingestion

router = APIRouter(prefix="/projects/{project_id}/documents", tags=["documents"])

_READ_CHUNK = 1024 * 1024


async def _read_within_budget(files: list[UploadFile], *, limit_mb: int) -> list[tuple[str, bytes]]:
    """Read every upload, aborting as soon as the combined size exceeds the cap.

    Reading in 1 MB slices and checking a running total means a 2 GB upload
    costs 20 MB of memory and stops early, rather than being buffered in full
    and only then rejected.
    """
    budget = limit_mb * 1024 * 1024
    total = 0
    uploads: list[tuple[str, bytes]] = []

    for upload in files:
        parts: list[bytes] = []
        while piece := await upload.read(_READ_CHUNK):
            total += len(piece)
            if total > budget:
                raise UploadTooLarge(limit_mb=limit_mb)
            parts.append(piece)
        uploads.append((upload.filename or "document.pdf", b"".join(parts)))
    return uploads


@router.post(
    "",
    response_model=list[DocumentRead],
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload PDFs to a project",
)
@limiter.limit(settings.RATE_LIMIT_DOCUMENT_UPLOAD)
async def upload_documents(
    request: Request,
    project_id: uuid.UUID,
    background: BackgroundTasks,
    user: CurrentUser,
    projects: ProjectServiceDep,
    documents: DocumentServiceDep,
    files: list[UploadFile] = File(...),
) -> list[DocumentRead]:
    """202, not 201: the rows exist but the work has only been queued.

    Ownership is checked before a single byte is read, so an upload aimed at
    someone else's project costs nothing and reveals nothing.
    """
    await projects.get_for_user(project_id=project_id, user_id=user.id)

    uploads = await _read_within_budget(files, limit_mb=settings.INGEST_MAX_TOTAL_MB)
    created = await documents.create_from_uploads(project_id=project_id, uploads=uploads)

    # Queued only after the commit, so the worker cannot race the rows it reads.
    background.add_task(
        run_ingestion, request.app.state.sessionmaker, [document.id for document in created]
    )
    return [DocumentRead.model_validate(document) for document in created]


@router.get("", response_model=list[DocumentRead], summary="List a project's documents")
async def list_documents(
    project_id: uuid.UUID,
    user: CurrentUser,
    projects: ProjectServiceDep,
    documents: DocumentServiceDep,
) -> list[DocumentRead]:
    await projects.get_for_user(project_id=project_id, user_id=user.id)
    rows = await documents.list_for_project(project_id=project_id)
    return [DocumentRead.model_validate(row) for row in rows]
