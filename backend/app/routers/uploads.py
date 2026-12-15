from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
from fastapi.responses import FileResponse
from app.utils.auth import get_current_user
from app.models import models
import os
import uuid
import shutil
from pathlib import Path
from PIL import Image
import io

router = APIRouter(prefix="/uploads", tags=["Uploads"])

# Create uploads directory
UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
(UPLOAD_DIR / "photos").mkdir(exist_ok=True)
(UPLOAD_DIR / "documents").mkdir(exist_ok=True)
(UPLOAD_DIR / "drive_cache").mkdir(exist_ok=True)

import httpx


@router.get("/drive/{drive_id}")
async def get_drive_photo(drive_id: str):
    """Serve or cache a Google Drive photo with zero 429 rate limit errors (async non-blocking)"""
    cache_file = UPLOAD_DIR / "drive_cache" / f"{drive_id}.jpg"

    if not cache_file.exists() or cache_file.stat().st_size == 0:
        url = f"https://drive.google.com/thumbnail?id={drive_id}&sz=w400"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 200 and len(resp.content) > 100:
                    with open(cache_file, "wb") as f:
                        f.write(resp.content)
                else:
                    alt_url = (
                        f"https://drive.google.com/uc?export=download&id={drive_id}"
                    )
                    resp2 = await client.get(alt_url, headers=headers)
                    if resp2.status_code == 200 and len(resp2.content) > 100:
                        with open(cache_file, "wb") as f:
                            f.write(resp2.content)
                    else:
                        raise HTTPException(
                            status_code=404, detail="Photo non accessible"
                        )
        except Exception:
            raise HTTPException(status_code=404, detail="Photo non disponible")

    if cache_file.exists() and cache_file.stat().st_size > 0:
        return FileResponse(
            cache_file,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
    raise HTTPException(status_code=404, detail="Photo introuvable")


@router.get("/photos/{filename}")
@router.get("/drive_cache/{filename}")
@router.get("/file/{filename}")
@router.get("/direct/{filename}")
@router.get("/{filename}")
async def get_root_upload(filename: str):
    """Serve any file located in uploads/, uploads/photos/, or uploads/drive_cache/"""
    safe_name = os.path.basename(filename)
    filepath = UPLOAD_DIR / safe_name
    if filepath.exists() and filepath.is_file():
        return FileResponse(
            filepath, headers={"Cache-Control": "public, max-age=31536000"}
        )

    # Also check uploads/photos
    sub_filepath = UPLOAD_DIR / "photos" / safe_name
    if sub_filepath.exists() and sub_filepath.is_file():
        return FileResponse(
            sub_filepath, headers={"Cache-Control": "public, max-age=31536000"}
        )

    # Also check uploads/drive_cache
    cache_filepath = UPLOAD_DIR / "drive_cache" / safe_name
    if cache_filepath.exists() and cache_filepath.is_file():
        return FileResponse(
            cache_filepath, headers={"Cache-Control": "public, max-age=31536000"}
        )

    raise HTTPException(status_code=404, detail="Fichier non trouvé")


ALLOWED_IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp", "image/gif"]
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 Mo maximum


def has_valid_image_magic_bytes(data: bytes) -> bool:
    """Vérification binaire stricte (magic bytes) anti-fichiers piégés"""
    if not data or len(data) < 12:
        return False
    if data[:3] == b"\xff\xd8\xff":  # JPEG
        return True
    if data[:8] == b"\x89PNG\r\n\x1a\n":  # PNG
        return True
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":  # WebP
        return True
    if data[:6] in (b"GIF87a", b"GIF89a"):  # GIF
        return True
    return False


def optimize_image(image_data: bytes, max_size=(1024, 1024), quality=80) -> bytes:
    """Optimize image: resize if needed and convert to WebP for maximum compression"""
    img = Image.open(io.BytesIO(image_data))

    # Convert RGBA to RGB if needed (WebP supports alpha but sometimes we want to flatten)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")

    # Resize while maintaining aspect ratio
    img.thumbnail(max_size, Image.LANCZOS)

    # Save to buffer
    output = io.BytesIO()
    img.save(
        output, format="WEBP", quality=quality, method=6
    )  # method 6 is highest compression speed/quality ratio
    return output.getvalue()


@router.post("/photo/{pupil_id}")
async def upload_pupil_photo(
    pupil_id: str,
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
):
    """Upload and optimize a photo for a pupil (authentifié + magic bytes)"""

    # Validate file type
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Type de fichier non autorisé. Types acceptés: {', '.join(ALLOWED_IMAGE_TYPES)}",
        )

    # Read file content
    content = await file.read()

    # Validate file size
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"Fichier trop volumineux. Maximum: {MAX_FILE_SIZE // (1024*1024)} Mo",
        )

    # Validate real binary signature (magic bytes)
    if not has_valid_image_magic_bytes(content):
        raise HTTPException(
            status_code=400,
            detail="Signature binaire d'image invalide (seuls JPEG, PNG, WebP et GIF réels sont acceptés).",
        )

    try:
        # Optimize on the fly
        optimized_content = optimize_image(content)

        # Save with randomized UUID filename
        filename = f"pupil_{uuid.uuid4().hex}.webp"
        filepath = UPLOAD_DIR / "photos" / filename

        with open(filepath, "wb") as f:
            f.write(optimized_content)

        # Return the URL
        photo_url = f"/uploads/photos/{filename}"

        return {
            "success": True,
            "photo_url": photo_url,
            "filename": filename,
            "original_size": len(content),
            "optimized_size": len(optimized_content),
            "ratio": f"{round((1 - len(optimized_content)/len(content)) * 100, 1)}%",
        }
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Erreur lors de l'optimisation: {str(e)}"
        )


@router.post("/photo/user/{user_id}")
async def upload_user_photo(
    user_id: str,
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
):
    """Upload and optimize a photo for a team member (authentifié + magic bytes)"""

    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Type de fichier non autorisé")

    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="Fichier trop volumineux (max 5 Mo)")
    if not has_valid_image_magic_bytes(content):
        raise HTTPException(status_code=400, detail="Signature binaire d'image invalide.")

    try:
        optimized_content = optimize_image(
            content, max_size=(512, 512), quality=75
        )  # Smaller for team members
        filename = f"user_{user_id}_{uuid.uuid4().hex[:8]}.webp"
        filepath = UPLOAD_DIR / "photos" / filename

        with open(filepath, "wb") as f:
            f.write(optimized_content)

        return {
            "success": True,
            "photo_url": f"/uploads/photos/{filename}",
            "filename": filename,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur: {str(e)}")


def _safe_contained_path(base_dir: Path, filename: str) -> Path:
    safe_name = Path(str(filename or "")).name
    if not safe_name or safe_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Nom de fichier invalide")
    resolved_base = base_dir.resolve()
    candidate = (resolved_base / safe_name).resolve()
    if not candidate.is_relative_to(resolved_base):
        raise HTTPException(status_code=403, detail="Accès fichier refusé")
    return candidate


def _detect_document_magic(content: bytes) -> str | None:
    if len(content) < 8:
        return None
    if content[:5] == b"%PDF-":
        return "pdf"
    if content[:3] == b"\xff\xd8\xff":
        return "jpg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


@router.get("/photos/{filename}")
async def get_photo(filename: str):
    """Serve a photo (confinement anti path-traversal)"""
    filepath = _safe_contained_path(UPLOAD_DIR / "photos", filename)

    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Photo non trouvée")

    return FileResponse(filepath)


@router.delete("/photo/{filename}")
async def delete_photo(
    filename: str,
    current_user: models.User = Depends(get_current_user),
):
    """Delete a photo (authentification requise + anti path-traversal)"""
    filepath = _safe_contained_path(UPLOAD_DIR / "photos", filename)

    if filepath.exists():
        os.remove(filepath)
        return {"success": True, "message": "Photo supprimée"}

    raise HTTPException(status_code=404, detail="Photo non trouvée")


@router.post("/document")
async def upload_document(
    file: UploadFile = File(...),
    document_type: str = "other",
    current_user: models.User = Depends(get_current_user),
):
    """Upload a document (PDF, images) — authentification + magic bytes stricts"""
    allowed_types = ALLOWED_IMAGE_TYPES + ["application/pdf"]

    if file.content_type not in allowed_types:
        raise HTTPException(status_code=400, detail="Type de fichier non autorisé")

    content = await file.read()

    if len(content) > 10 * 1024 * 1024:  # 10MB for documents
        raise HTTPException(
            status_code=400, detail="Fichier trop volumineux. Maximum: 10MB"
        )

    ext = _detect_document_magic(content)
    if not ext:
        raise HTTPException(
            status_code=400,
            detail="Signature binaire non conforme (seuls PDF, JPEG, PNG, WebP et GIF sont autorisés)",
        )

    safe_doc_type = "".join(c for c in str(document_type or "other") if c.isalnum() or c in ("_", "-"))[:30] or "other"
    filename = f"{safe_doc_type}_{uuid.uuid4().hex}.{ext}"
    filepath = _safe_contained_path(UPLOAD_DIR / "documents", filename)

    with open(filepath, "wb") as f:
        f.write(content)

    return {
        "success": True,
        "document_url": f"/uploads/documents/{filename}",
        "filename": filename,
    }


@router.get("/documents/{filename}")
async def get_document(
    filename: str,
    current_user: models.User = Depends(get_current_user),
):
    """Serve a confidential document (authentification requise + anti path-traversal)"""
    filepath = _safe_contained_path(UPLOAD_DIR / "documents", filename)

    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Document non trouvé")

    return FileResponse(filepath)
