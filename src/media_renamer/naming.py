import re
import unicodedata
from datetime import datetime


def sanitize_component(value: str, fallback: str, max_length: int = 80) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip()
    normalized = re.sub(r"['’]", "", normalized)
    normalized = "".join(character if character.isalnum() else "_" for character in normalized)
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    return (normalized or fallback)[:max_length].rstrip("_") or fallback


def build_media_name(
    captured_at: datetime,
    camera: str,
    event: str,
    part: int,
    suffix: str,
) -> str:
    camera_part = sanitize_component(camera, "UNKNOWN_CAMERA", 60)
    event_part = sanitize_component(event, "EVENT", 80)
    extension = sanitize_component(suffix.lstrip(".").lower(), "bin", 12)
    timestamp = captured_at.strftime("%Y%m%d_%H%M")
    return f"{timestamp}-{camera_part}-{event_part}-{part:04d}.{extension}"
