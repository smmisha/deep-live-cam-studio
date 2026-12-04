import os
import cv2
import numpy as np


_PIL_FORMAT_MAP = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".jfif": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".bmp": "BMP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".avif": "AVIF",
}


def _pil_imread(path, flags=cv2.IMREAD_COLOR):
    try:
        from PIL import Image, ImageOps

        with Image.open(path) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img)
            if flags == cv2.IMREAD_GRAYSCALE:
                return np.asarray(pil_img.convert("L"), dtype=np.uint8)
            has_alpha = "A" in pil_img.getbands() or "transparency" in pil_img.info
            if flags == cv2.IMREAD_UNCHANGED and has_alpha:
                rgba = np.asarray(pil_img.convert("RGBA"), dtype=np.uint8)
                return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA)
            rgb = np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def _pil_imwrite(path, ext: str, img) -> bool:
    fmt = _PIL_FORMAT_MAP.get(ext.lower())
    if not fmt:
        return False
    try:
        from PIL import Image

        arr = np.asarray(img)
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        if arr.ndim == 2:
            pil_img = Image.fromarray(arr, mode="L")
        elif arr.ndim == 3 and arr.shape[2] == 4:
            pil_img = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA), mode="RGBA")
        else:
            pil_img = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB), mode="RGB")
        if fmt == "JPEG" and pil_img.mode not in ("RGB", "L"):
            pil_img = pil_img.convert("RGB")
        pil_img.save(path, format=fmt)
        return True
    except Exception:
        return False


# Utility function to support unicode characters in file paths for reading.
# OpenCV's cv2.imread() encodes the path with the locale ANSI code page on
# Windows, so it silently returns None for paths containing non-ASCII
# characters (Chinese, Japanese, Cyrillic, accents, ...). Reading the bytes
# through NumPy (which uses Python's unicode-aware file I/O) and decoding them
# in memory sidesteps that limitation, with a Pillow fallback for formats such
# as AVIF, JFIF, EXIF-rotated photos, or CMYK images. Returns None on failure.
def imread_unicode(path, flags=cv2.IMREAD_COLOR):
    try:
        data = np.fromfile(path, dtype=np.uint8)
        if data.size == 0:
            return None
        decoded = cv2.imdecode(data, flags)
        if decoded is not None:
            return decoded
    except Exception:
        pass
    return _pil_imread(path, flags)


# Utility function to support unicode characters in file paths for writing.
# cv2.imwrite() has the same ANSI-path limitation, so we encode the image in
# memory and write the bytes out with NumPy's unicode-aware file I/O, falling
# back to Pillow when OpenCV has no encoder for the extension (e.g. .jfif, .avif).
def imwrite_unicode(path, img, params=None):
    _, ext = os.path.splitext(path)
    if not ext:
        ext = ".png"
    try:
        result, encoded_img = cv2.imencode(ext, img, params if params is not None else [])
        if result:
            encoded_img.tofile(path)
            return True
    except Exception:
        pass
    return _pil_imwrite(path, ext, img)
