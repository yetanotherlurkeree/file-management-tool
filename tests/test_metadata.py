from datetime import datetime
from pathlib import Path

from PIL import Image

from media_renamer.metadata import MetadataExtractor, _metadata_from_tags, parse_metadata_datetime


def test_parse_metadata_datetime_accepts_exif_and_iso_values() -> None:
    assert parse_metadata_datetime("2024:03:14 15:30:45") == datetime(2024, 3, 14, 15, 30, 45)
    assert parse_metadata_datetime("2024-03-14T15:30:45") == datetime(2024, 3, 14, 15, 30, 45)
    assert parse_metadata_datetime("not-a-date") is None


def test_parse_metadata_datetime_converts_aware_values_to_local_time() -> None:
    parsed = parse_metadata_datetime("2024-03-14T15:30:45Z")
    expected = datetime.fromisoformat("2024-03-14T15:30:45+00:00").astimezone().replace(tzinfo=None)

    assert parsed == expected
    assert parsed.tzinfo is None


def test_pillow_extractor_reads_exif_creation_date_and_camera(tmp_path: Path) -> None:
    path = tmp_path / "photo.jpg"
    image = Image.new("RGB", (2, 2), "blue")
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "Canon EOS R6"
    exif[36867] = "2024:03:14 15:30:45"
    image.save(path, exif=exif)

    metadata = MetadataExtractor(exiftool_path=None, ffprobe_path=None).extract(path)

    assert metadata.captured_at == datetime(2024, 3, 14, 15, 30, 45)
    assert metadata.camera == "Canon EOS R6"
    assert metadata.date_source == "EXIF: DateTimeOriginal"


def test_tag_extractor_uses_next_valid_date_and_combines_make_and_model() -> None:
    metadata = _metadata_from_tags(
        {
            "EXIF:DateTimeOriginal": "invalid",
            "QuickTime:CreateDate": "2024:03:14 15:30:45",
            "QuickTime:Make": "Apple",
            "QuickTime:Model": "iPhone 15 Pro",
        },
        "ExifTool",
    )

    assert metadata.captured_at == datetime(2024, 3, 14, 15, 30, 45)
    assert metadata.date_source == "ExifTool: createdate"
    assert metadata.camera == "Apple iPhone 15 Pro"


def test_ffprobe_extractor_reads_video_tags(monkeypatch, tmp_path: Path) -> None:
    extractor = MetadataExtractor(exiftool_path=None, ffprobe_path="ffprobe")
    monkeypatch.setattr(
        extractor,
        "_run_json",
        lambda command, reader: {
            "streams": [{"tags": {"model": "iPhone 15 Pro", "make": "Apple"}}],
            "format": {"tags": {"creation_time": "2024-03-14T15:30:45Z"}},
        },
    )

    metadata = extractor.extract(tmp_path / "movie.mov")
    expected = datetime.fromisoformat("2024-03-14T15:30:45+00:00").astimezone().replace(tzinfo=None)

    assert metadata.captured_at == expected
    assert metadata.camera == "Apple iPhone 15 Pro"
    assert metadata.date_source == "ffprobe: creation_time"
