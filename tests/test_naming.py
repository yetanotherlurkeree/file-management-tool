from datetime import datetime

from media_renamer.naming import build_media_name, sanitize_component


def test_build_media_name_formats_and_sanitizes_all_components() -> None:
    name = build_media_name(
        datetime(2024, 3, 14, 15, 30),
        "Canon EOS R6",
        "Summer's Trip-2024",
        7,
        ".JPG",
    )

    assert name == "20240314_1530-Canon_EOS_R6-Summers_Trip_2024-0007.jpg"


def test_sanitize_component_handles_unsafe_and_empty_values() -> None:
    assert sanitize_component("  ../Bad/Name--Here  ", "EVENT") == "Bad_Name_Here"
    assert sanitize_component("///", "EVENT") == "EVENT"
    assert sanitize_component("Été 2024", "EVENT") == "Été_2024"


def test_part_number_expands_beyond_four_digits() -> None:
    name = build_media_name(datetime(2024, 1, 1), "Camera", "Event", 10000, ".mp4")

    assert name.endswith("-10000.mp4")
