"""Ingestion-specific errors, mapped through the shared envelope."""

from __future__ import annotations

from typing import Any

from fastapi import status

from app.core.errors import AppError


def _detail(field: str, code: str, message: str) -> list[dict[str, Any]]:
    """Shaped like the handler in app/core/errors.py emits for 422s."""
    return [{"field": field, "code": code, "message": message}]


class TooManyFiles(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "too_many_files"
    message = "Too many files."

    def __init__(self, *, limit: int, received: int) -> None:
        super().__init__(
            f"Upload at most {limit} PDF{'s' if limit != 1 else ''} at a time.",
            details=_detail(
                "files", "too_many_files", f"You selected {received}; the limit is {limit}."
            ),
        )


class NoFilesProvided(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "no_files"
    message = "Select at least one PDF."

    def __init__(self) -> None:
        super().__init__(
            self.message, details=_detail("files", "no_files", "Select at least one PDF.")
        )


class NotAPdf(AppError):
    """Raised on the magic bytes, not the extension or the declared type.

    A client controls both of those; only the first five bytes say what the
    file actually is.
    """

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "not_a_pdf"
    message = "That file is not a PDF."

    def __init__(self, *, filename: str) -> None:
        super().__init__(
            f"{filename} is not a PDF.",
            details=_detail("files", "not_a_pdf", f"{filename} is not a PDF."),
        )


class UploadTooLarge(AppError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "upload_too_large"
    message = "Those files are too large."

    def __init__(self, *, limit_mb: int) -> None:
        super().__init__(
            f"Keep the combined size under {limit_mb} MB.",
            details=_detail(
                "files", "upload_too_large", f"Keep the combined size under {limit_mb} MB."
            ),
        )


class DocumentNotFound(AppError):
    """404 for missing and for another user's document alike -- see ProjectNotFound."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "document_not_found"
    message = "Document not found."


class EmbeddingUnavailable(AppError):
    """No API key, or the provider failed after retries.

    Surfaces on the document row as `error`; it never reaches a request, since
    ingestion runs in the background.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "embedding_unavailable"
    message = "The embedding service is unavailable."
