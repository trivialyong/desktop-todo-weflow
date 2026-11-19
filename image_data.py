"""Image attachment constraints shared by persistence and the desktop."""
MAX_IMAGE_BYTES = 10*1024*1024
MAX_TASK_IMAGES = 12
MAX_IMAGE_PIXELS = 40_000_000


def image_mime(data):
    if not isinstance(data,bytes) or not data or len(data)>MAX_IMAGE_BYTES:
        raise ValueError("每张图片须为 1 B 至 10 MB")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a",b"GIF89a")):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data.startswith(b"RIFF") and data[8:12]==b"WEBP":
        return "image/webp"
    raise ValueError("仅支持 PNG、JPEG、WebP、GIF 和 BMP 图片")
