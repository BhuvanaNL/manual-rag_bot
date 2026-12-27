import io
import hashlib
from PIL import Image

MAX_SIZE_BYTES = 5 * 1024 * 1024  # 5 MiB
MIN_DIM = 64
MAX_DIM = 4096

class ImageValidationException(Exception):
    def __init__(self, message, code="INVALID_IMAGE"):
        super().__init__(message)
        self.message = message
        self.code = code

def validate_image_stream(file_bytes: bytes, filename: str = "specimen.png") -> dict:
    """
    Strict server-side validation:
    1. Size capped at 5 MiB
    2. Magic byte check (PNG: 89 50 4E 47, JPEG: FF D8 FF)
    3. Decode & dimension checks [64px to 4096px]
    4. Compute SHA-256 cryptographic hash
    """
    size = len(file_bytes)
    if size == 0:
        raise ImageValidationException("Uploaded file is empty (0 bytes).", code="EMPTY_FILE")

    if size > MAX_SIZE_BYTES:
        mb = size / (1024 * 1024)
        raise ImageValidationException(
            f"File size ({mb:.2f} MiB) exceeds the maximum allowed limit of 5.00 MiB.",
            code="FILE_TOO_LARGE"
        )

    # Magic byte check
    is_png = file_bytes[:4] == b'\x89PNG'
    is_jpeg = file_bytes[:3] == b'\xff\xd8\xff'
    
    if not (is_png or is_jpeg):
        raise ImageValidationException(
            "Magic byte verification failed. Only authentic PNG and JPEG images are accepted. "
            "Disguised text or executable files are rejected.",
            code="MAGIC_BYTE_MISMATCH"
        )

    # Decode and check dimensions
    try:
        bio = io.BytesIO(file_bytes)
        img = Image.open(bio)
        img.verify()
        
        # Reload to check dimensions
        bio.seek(0)
        img_load = Image.open(bio)
        img_load.load()
        width, height = img_load.size
    except Exception as e:
        raise ImageValidationException(f"Corrupted image payload. Failed to decode image: {str(e)}", code="CORRUPT_IMAGE")

    if width < MIN_DIM or height < MIN_DIM:
        raise ImageValidationException(
            f"Image dimensions ({width}x{height}) are smaller than required minimum of {MIN_DIM}x{MIN_DIM}px.",
            code="TOO_SMALL"
        )

    if width > MAX_DIM or height > MAX_DIM:
        raise ImageValidationException(
            f"Image dimensions ({width}x{height}) exceed maximum allowed limit of {MAX_DIM}x{MAX_DIM}px.",
            code="TOO_LARGE"
        )

    # Cryptographic hash
    sha256 = hashlib.sha256(file_bytes).hexdigest()

    return {
        "valid": True,
        "width": width,
        "height": height,
        "format": "PNG" if is_png else "JPEG",
        "sha256": sha256,
        "size_bytes": size,
        "filename": filename
    }

