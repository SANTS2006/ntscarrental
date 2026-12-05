"""Cloudinary file storage. The ONLY module that talks to Cloudinary (tests patch `_upload` / `_destroy`).

* Uploads happen server-side with the API secret, which never reaches the browser.
* Images are validated here (size, real image decoding, allowed formats) before anything is sent.
* Assets live under a per-company folder: rental/<tenant_id>/<area>/...
* `private=True` stores the asset with delivery type "authenticated" (needs signed, expiring URLs) for documents.
"""
import io
import logging

import cloudinary
import cloudinary.uploader
import cloudinary.utils
from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_PIXELS = 40_000_000
AVATAR_SIZE = 512


class UploadError(ValueError):
    """User-facing upload problem (bad file, too large, storage not configured/failing)."""


def _configure() -> None:
    if not (settings.CLOUDINARY_CLOUD_NAME and settings.CLOUDINARY_API_KEY and settings.CLOUDINARY_API_SECRET):
        raise UploadError("File storage is not configured.")
    cloudinary.config(cloud_name=settings.CLOUDINARY_CLOUD_NAME, api_key=settings.CLOUDINARY_API_KEY,
                      api_secret=settings.CLOUDINARY_API_SECRET, secure=True)


def validate_image(file) -> bytes:
    data = file.read(settings.UPLOAD_MAX_IMAGE_BYTES + 1)
    if not data:
        raise UploadError("The file is empty.")
    if len(data) > settings.UPLOAD_MAX_IMAGE_BYTES:
        raise UploadError(f"Image is too large (max {settings.UPLOAD_MAX_IMAGE_BYTES // (1024 * 1024)} MB).")
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = img.format
            if img.width * img.height > MAX_PIXELS:
                raise UploadError("The image dimensions are too large.")
            img.verify()  # decodes headers: rejects scripts/HTML/SVG disguised with an image extension
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise UploadError("The file is not a valid image.")
    if fmt not in ALLOWED_FORMATS:
        raise UploadError("Only JPEG, PNG or WebP images are allowed.")
    return data


def _upload(data: bytes, folder: str, private: bool) -> dict:
    _configure()
    return cloudinary.uploader.upload(
        data, folder=folder, resource_type="image", type="authenticated" if private else "upload",
        overwrite=False, unique_filename=True, use_filename=False)


def _destroy(public_id: str, private: bool) -> None:
    _configure()
    cloudinary.uploader.destroy(public_id, resource_type="image", type="authenticated" if private else "upload",
                                invalidate=True)


def upload_image(file, *, tenant, area: str, private: bool = False) -> tuple[str, str]:
    """Validate and upload. Returns (public_id, url). `url` is empty for private assets (use signed_url)."""
    data = validate_image(file)
    try:
        result = _upload(data, f"rental/{tenant.pk}/{area}", private)
    except UploadError:
        raise
    except Exception:
        logger.exception("Cloudinary upload failed")
        raise UploadError("The image could not be stored. Please try again.")
    return result["public_id"], ("" if private else result["secure_url"])


def delete_asset(public_id: str, *, private: bool = False) -> None:
    try:
        _destroy(public_id, private)
    except Exception:  # an orphaned asset is harmless; never fail the user's request over it
        logger.warning("Cloudinary delete failed for %s", public_id)


def upload_private_image(file, *, tenant, area: str) -> tuple[str, str]:
    """Private (authenticated) upload for sensitive documents. Returns (public_id, format)."""
    data = validate_image(file)
    try:
        result = _upload(data, f"rental/{tenant.pk}/{area}", True)
    except UploadError:
        raise
    except Exception:
        logger.exception("Cloudinary private upload failed")
        raise UploadError("The document could not be stored. Please try again.")
    return result["public_id"], result.get("format", "jpg")


def _private_download_url(public_id: str, fmt: str, expires_at: int) -> str:
    _configure()
    return cloudinary.utils.private_download_url(public_id, fmt, resource_type="image", type="authenticated",
                                                 expires_at=expires_at)


def signed_url(public_id: str, fmt: str, *, expires_in: int = 300) -> str:
    """Short-lived, API-signed download URL for a private asset. Never store or log the result."""
    import time

    return _private_download_url(public_id, fmt, int(time.time()) + expires_in)


def square_jpeg(data: bytes) -> bytes:
    """Centre-crop to a small square and re-encode, which also drops EXIF data such as GPS position."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            upright = ImageOps.exif_transpose(img).convert("RGBA")
            flat = Image.new("RGB", upright.size, "white")
            flat.paste(upright, mask=upright.getchannel("A"))
            out = io.BytesIO()
            ImageOps.fit(flat, (AVATAR_SIZE, AVATAR_SIZE)).save(out, "JPEG", quality=88)
    except (OSError, SyntaxError, ValueError):
        raise UploadError("The file is not a valid image.")
    return out.getvalue()


def upload_avatar(file, *, user) -> str:
    """Upload a profile picture under an unguessable name. Returns the public_id."""
    data = square_jpeg(validate_image(file))
    try:
        return _upload(data, f"rental/{user.tenant_id or 'platform'}/avatars", False)["public_id"]
    except UploadError:
        raise
    except Exception:
        logger.exception("Cloudinary upload failed")
        raise UploadError("The image could not be stored. Please try again.")


def avatar_url(public_id: str) -> str:
    if not (public_id and settings.CLOUDINARY_CLOUD_NAME):
        return ""
    return cloudinary.utils.cloudinary_url(public_id, cloud_name=settings.CLOUDINARY_CLOUD_NAME, secure=True)[0]


def belongs_to_tenant(public_id: str, tenant) -> bool:
    return public_id.startswith(f"rental/{tenant.pk}/")
