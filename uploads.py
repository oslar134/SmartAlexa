"""Dependency-free image/receipt uploads.

The HTTP server otherwise speaks JSON, but photos don't fit in a 1 MB JSON
body. This module implements just enough multipart/form-data to receive one
file, checks its real type by magic bytes and writes it atomically to disk.
"""

from __future__ import annotations

import os
import re
import uuid

import config


def parse_multipart(body: bytes, content_type: str) -> tuple[dict[str, str], list[dict]]:
    """Return (text fields, files) from a multipart/form-data request body."""
    match = re.search(r'boundary=(?:"([^"]+)"|([^;]+))', content_type, re.IGNORECASE)
    if not match:
        raise ValueError("Begäran saknar multipart-boundary.")
    boundary = (match.group(1) or match.group(2)).strip().encode("ascii")
    if not boundary:
        raise ValueError("Multipart-boundary är tom.")

    fields: dict[str, str] = {}
    files: list[dict] = []
    for raw in body.split(b"--" + boundary):
        part = raw.lstrip(b"\r\n")
        if part in (b"", b"--", b"--\r\n"):
            continue
        if part.endswith(b"\r\n"):
            part = part[:-2]
        header_block, separator, data = part.partition(b"\r\n\r\n")
        if not separator:
            continue

        headers: dict[str, str] = {}
        for line in header_block.split(b"\r\n"):
            key, colon, value = line.partition(b":")
            if colon:
                headers[key.decode("ascii", "ignore").lower()] = value.decode(
                    "utf-8", "ignore"
                ).strip()

        disposition = headers.get("content-disposition", "")
        name_match = re.search(r'name="([^"]*)"', disposition)
        if not name_match:
            continue
        name = name_match.group(1)
        filename_match = re.search(r'filename="([^"]*)"', disposition)
        if filename_match:
            # Never trust a client-supplied path as a storage location.
            filename = filename_match.group(1).replace("\\", "/").split("/")[-1]
            files.append(
                {
                    "field": name,
                    "filename": filename,
                    "content_type": headers.get("content-type", "application/octet-stream"),
                    "data": data,
                }
            )
        else:
            fields[name] = data.decode("utf-8", "ignore")

    if not files:
        raise ValueError("Ingen fil hittades i uppladdningen.")
    return fields, files


def _detect(data: bytes) -> tuple[str, str]:
    """Return (canonical content type, extension) based on the file signature."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf", "pdf"
    raise ValueError("Bara JPEG, PNG, WebP och PDF går att bifoga.")


def save_attachment(filename: str, data: bytes) -> dict:
    """Write the bytes atomically and return metadata for the database row."""
    if not data:
        raise ValueError("Filen är tom.")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise ValueError("Filen är för stor.")

    content_type, extension = _detect(data)
    name = f"{uuid.uuid4().hex}.{extension}"
    config.ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
    final = config.ATTACHMENTS_DIR / name
    temporary = config.ATTACHMENTS_DIR / f".{name}.tmp"
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, final)
    finally:
        if temporary.exists():
            temporary.unlink()

    return {
        "filename": filename or f"bilaga.{extension}",
        "stored_path": f"attachments/{name}",
        "content_type": content_type,
        "size_bytes": len(data),
    }


def resolve_path(stored_path: str):
    """Resolve a stored path, refusing anything outside DATA_DIR."""
    data_dir = config.DATA_DIR.resolve()
    path = (data_dir / stored_path).resolve()
    if not path.is_relative_to(data_dir):
        raise ValueError("Ogiltig filsökväg.")
    return path


def remove_file(stored_path: str) -> None:
    path = resolve_path(stored_path)
    if path.is_file():
        path.unlink()
