import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from .models import MediaMetadata

PHOTO_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".webp",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
    ".dng",
    ".cr2",
    ".cr3",
    ".nef",
    ".arw",
    ".orf",
    ".rw2",
}
VIDEO_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".m4v",
    ".avi",
    ".mkv",
    ".mpg",
    ".mpeg",
    ".3gp",
    ".mts",
    ".m2ts",
}
SUPPORTED_EXTENSIONS = PHOTO_EXTENSIONS | VIDEO_EXTENSIONS

_DATE_FIELDS = (
    "datetimeoriginal",
    "mediacreatedate",
    "trackcreatedate",
    "createdate",
    "creationdate",
    "datetimedigitized",
    "datetime",
    "creation_time",
)
_MODEL_FIELDS = ("model", "cameramodel", "cameramodelname", "com.apple.quicktime.model")
_MAKE_FIELDS = ("make", "com.apple.quicktime.make")
_UNSET = object()


class MetadataError(RuntimeError):
    pass


def parse_metadata_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        return None
    else:
        text = str(value).strip().strip("\x00")
        if not text:
            return None
        candidate = text.replace("Z", "+00:00")
        if len(candidate) >= 10 and candidate[4:5] == ":" and candidate[7:8] == ":":
            candidate = f"{candidate[:4]}-{candidate[5:7]}-{candidate[8:]}"
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            parsed = None
            for date_format in (
                "%Y:%m:%d %H:%M:%S%z",
                "%Y-%m-%d %H:%M:%S%z",
                "%Y:%m:%d %H:%M:%S",
                "%Y-%m-%d %H:%M:%S",
                "%Y:%m:%d",
                "%Y-%m-%d",
            ):
                try:
                    parsed = datetime.strptime(text, date_format)
                    break
                except ValueError:
                    continue
            if parsed is None:
                return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    text = str(value).strip().strip("\x00").strip()
    return text or None


def _camera(make: Any, model: Any) -> str | None:
    make_text = _text(make)
    model_text = _text(model)
    if model_text and make_text and not model_text.casefold().startswith(make_text.casefold()):
        return f"{make_text} {model_text}"
    return model_text or make_text


def _flatten(tags: dict[str, Any]) -> dict[str, list[Any]]:
    flattened: dict[str, list[Any]] = {}
    for key, value in tags.items():
        field = key.rsplit(":", 1)[-1].casefold()
        flattened.setdefault(field, []).append(value)
    return flattened


def _first(flattened: dict[str, list[Any]], fields: tuple[str, ...]) -> Any:
    for field in fields:
        for value in flattened.get(field, []):
            if _text(value) is not None:
                return value
    return None


def _metadata_from_tags(tags: dict[str, Any], source: str) -> MediaMetadata:
    flattened = _flatten(tags)
    captured_at = None
    date_source = None
    for field in _DATE_FIELDS:
        for value in flattened.get(field, []):
            captured_at = parse_metadata_datetime(value)
            if captured_at:
                date_source = f"{source}: {field}"
                break
        if captured_at:
            break
    model = _first(flattened, _MODEL_FIELDS)
    make = _first(flattened, _MAKE_FIELDS)
    camera = _camera(make, model)
    return MediaMetadata(
        captured_at=captured_at,
        camera=camera,
        date_source=date_source,
        camera_source=f"{source}: camera tags" if camera else None,
    )


def _merge(primary: MediaMetadata, secondary: MediaMetadata) -> MediaMetadata:
    return MediaMetadata(
        captured_at=primary.captured_at or secondary.captured_at,
        camera=primary.camera or secondary.camera,
        date_source=primary.date_source or secondary.date_source,
        camera_source=primary.camera_source or secondary.camera_source,
        warnings=primary.warnings + secondary.warnings,
    )


class MetadataExtractor:
    def __init__(
        self,
        exiftool_path: str | None | object = _UNSET,
        ffprobe_path: str | None | object = _UNSET,
    ) -> None:
        self.exiftool_path = shutil.which("exiftool") if exiftool_path is _UNSET else exiftool_path
        self.ffprobe_path = shutil.which("ffprobe") if ffprobe_path is _UNSET else ffprobe_path

    def extract(self, path: Path) -> MediaMetadata:
        metadata = MediaMetadata()
        if self.exiftool_path:
            try:
                metadata = self._extract_exiftool(path)
            except MetadataError as error:
                metadata = MediaMetadata(warnings=(str(error),))
        suffix = path.suffix.casefold()
        if suffix in PHOTO_EXTENSIONS and (not metadata.captured_at or not metadata.camera):
            try:
                metadata = _merge(metadata, self._extract_pillow(path))
            except (OSError, UnidentifiedImageError, ValueError) as error:
                metadata = MediaMetadata(
                    captured_at=metadata.captured_at,
                    camera=metadata.camera,
                    date_source=metadata.date_source,
                    camera_source=metadata.camera_source,
                    warnings=metadata.warnings + (f"Pillow: {error}",),
                )
        if suffix in VIDEO_EXTENSIONS and self.ffprobe_path and (not metadata.captured_at or not metadata.camera):
            try:
                metadata = _merge(metadata, self._extract_ffprobe(path))
            except MetadataError as error:
                metadata = MediaMetadata(
                    captured_at=metadata.captured_at,
                    camera=metadata.camera,
                    date_source=metadata.date_source,
                    camera_source=metadata.camera_source,
                    warnings=metadata.warnings + (str(error),),
                )
        return metadata

    def _run_json(self, command: list[str], reader: str) -> Any:
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise MetadataError(f"{reader}: {error}") from error
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            detail = result.stderr.strip() or "invalid JSON output"
            raise MetadataError(f"{reader}: {detail}") from error
        if result.returncode != 0:
            detail = result.stderr.strip() or f"exit status {result.returncode}"
            raise MetadataError(f"{reader}: {detail}")
        return payload

    def _extract_exiftool(self, path: Path) -> MediaMetadata:
        payload = self._run_json(
            [str(self.exiftool_path), "-json", "-G1", "-a", "-s", str(path)],
            "ExifTool",
        )
        if not isinstance(payload, list) or not payload or not isinstance(payload[0], dict):
            raise MetadataError("ExifTool: no metadata returned")
        return _metadata_from_tags(payload[0], "ExifTool")

    def _extract_ffprobe(self, path: Path) -> MediaMetadata:
        payload = self._run_json(
            [
                str(self.ffprobe_path),
                "-v",
                "error",
                "-show_entries",
                "format_tags:stream_tags",
                "-of",
                "json",
                str(path),
            ],
            "ffprobe",
        )
        if not isinstance(payload, dict):
            raise MetadataError("ffprobe: no metadata returned")
        tags: dict[str, Any] = {}
        for stream in payload.get("streams", []):
            if isinstance(stream, dict) and isinstance(stream.get("tags"), dict):
                tags.update(stream["tags"])
        if isinstance(payload.get("format"), dict) and isinstance(payload["format"].get("tags"), dict):
            tags.update(payload["format"]["tags"])
        return _metadata_from_tags(tags, "ffprobe")

    def _extract_pillow(self, path: Path) -> MediaMetadata:
        with Image.open(path) as image:
            exif = image.getexif()
            values: dict[int, Any] = dict(exif)
            try:
                values.update(exif.get_ifd(34665))
            except (AttributeError, ValueError):
                pass
            raw_date = None
            date_source = None
            for tag, label in ((36867, "DateTimeOriginal"), (36868, "DateTimeDigitized"), (306, "DateTime")):
                if values.get(tag):
                    raw_date = values[tag]
                    date_source = f"EXIF: {label}"
                    break
            if raw_date is None:
                for key in ("creation_time", "date:create", "date:modify"):
                    if image.info.get(key):
                        raw_date = image.info[key]
                        date_source = f"Image metadata: {key}"
                        break
            captured_at = parse_metadata_datetime(raw_date)
            camera = _camera(values.get(271), values.get(272))
            camera_source = "EXIF: Model" if camera else None
            if camera is None:
                camera = _camera(image.info.get("make"), image.info.get("model"))
                camera_source = "Image metadata: Model" if camera else None
            return MediaMetadata(
                captured_at=captured_at,
                camera=camera,
                date_source=date_source if captured_at else None,
                camera_source=camera_source,
            )
