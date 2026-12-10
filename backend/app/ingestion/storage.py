"""Filesystem layout for uploaded PDFs and extracted images."""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

from app.core.config import settings

_MIME_SUFFIX = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_FILENAME_MAX = 255


def upload_root() -> Path:
    return Path(settings.UPLOAD_DIR).resolve()


def sanitize_filename(name: str) -> str:
    """Make a client-supplied name safe to *display* and store in a column.

    This value never becomes part of a path -- paths are built from the
    document's UUID -- so this is about keeping the column clean rather than
    about traversal. Taking only the final component and stripping separators
    means a crafted name cannot be reused as a path by some later caller.
    """
    stem = Path(name).name
    cleaned = _UNSAFE.sub("_", stem).strip("._") or "document.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned[:_FILENAME_MAX]


def document_path(project_id: uuid.UUID, document_id: uuid.UUID) -> Path:
    """Both components are UUIDs, so this cannot escape the upload root."""
    return upload_root() / str(project_id) / f"{document_id}.pdf"


def image_dir(project_id: uuid.UUID, document_id: uuid.UUID) -> Path:
    return upload_root() / str(project_id) / str(document_id) / "images"


def relative_to_root(path: Path) -> str:
    """Store paths relative to UPLOAD_DIR so the root can move."""
    return str(path.relative_to(upload_root()))


def write_document(project_id: uuid.UUID, document_id: uuid.UUID, data: bytes) -> str:
    path = document_path(project_id, document_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return relative_to_root(path)


def write_chunk_images(
    *,
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    chunk_index: int,
    images: list[tuple[bytes, str]],
) -> list[str]:
    """Write a chunk's images and return their paths relative to UPLOAD_DIR.

    Image bytes must never reach the database -- a handful of base64 crops
    would dwarf every other column and make the table unreadable.
    """
    if not images:
        return []
    directory = image_dir(project_id, document_id)
    directory.mkdir(parents=True, exist_ok=True)

    paths: list[str] = []
    for n, (data, mime_type) in enumerate(images):
        suffix = _MIME_SUFFIX.get(mime_type.lower(), "jpg")
        target = directory / f"{chunk_index}_{n}.{suffix}"
        target.write_bytes(data)
        paths.append(relative_to_root(target))
    return paths


def delete_project_files(project_id: uuid.UUID) -> bool:
    """Remove everything on disk for one project.

    The database cascades; the filesystem does not. Without this a deleted
    project leaves its PDFs and extracted page images behind for good.

    Returns True when a directory was removed, so the caller can tell
    "nothing to delete" from "deleted". Resolves the target and checks it is
    really inside the upload root before removing anything: ``project_id`` is
    a UUID and cannot traverse, but this function deletes a tree recursively
    and should not depend on its caller for that guarantee.
    """
    root = upload_root()
    target = (root / str(project_id)).resolve()
    if target == root or root not in target.parents:
        raise ValueError("refusing to delete a path outside the upload root")
    if not target.is_dir():
        return False
    shutil.rmtree(target)
    return True
