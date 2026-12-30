import os
from datetime import datetime
from pathlib import Path

import pytest

from media_renamer.models import MediaMetadata, RenameApplyError, RenameEntry, RenamePlan
from media_renamer.planner import apply_renames, create_rename_plan


class StubExtractor:
    def __init__(self, metadata_for) -> None:
        self.metadata_for = metadata_for

    def extract(self, path: Path) -> MediaMetadata:
        return self.metadata_for(path)


def metadata(
    year: int = 2024,
    month: int = 1,
    day: int = 2,
    hour: int = 3,
    minute: int = 4,
    camera: str | None = "Canon EOS R6",
) -> MediaMetadata:
    return MediaMetadata(
        captured_at=datetime(year, month, day, hour, minute),
        camera=camera,
        date_source="EXIF: DateTimeOriginal",
    )


def touch(path: Path, content: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if content is not None else str(path))
    return path


def test_plan_uses_capture_order_camera_model_and_folder_event(tmp_path: Path) -> None:
    folder = tmp_path / "Birthday Party"
    first = touch(folder / "b.jpg")
    second = touch(folder / "a.jpg")
    values = {
        "a.jpg": metadata(day=2, hour=3, minute=4),
        "b.jpg": metadata(day=2, hour=3, minute=5),
    }

    plan = create_rename_plan(
        [folder],
        extractor=StubExtractor(lambda path: values[path.name]),
    )

    assert plan.scanned == 2
    assert plan.can_apply
    assert [entry.source for entry in plan.entries] == [second, first]
    assert [entry.destination.name for entry in plan.entries] == [
        "20240102_0304-Canon_EOS_R6-Birthday_Party-0001.jpg",
        "20240102_0305-Canon_EOS_R6-Birthday_Party-0002.jpg",
    ]


def test_part_number_resets_for_each_event_folder(tmp_path: Path) -> None:
    first = touch(tmp_path / "One" / "a.jpg")
    second = touch(tmp_path / "Two" / "b.jpg")

    plan = create_rename_plan(
        [first.parent, second.parent],
        extractor=StubExtractor(lambda path: metadata()),
    )

    assert [entry.part for entry in plan.entries] == [1, 1]
    assert {entry.destination.name for entry in plan.entries} == {
        "20240102_0304-Canon_EOS_R6-One-0001.jpg",
        "20240102_0304-Canon_EOS_R6-Two-0001.jpg",
    }


def test_manual_event_applies_to_whole_batch_with_one_numbering_sequence(tmp_path: Path) -> None:
    first = touch(tmp_path / "One" / "a.jpg")
    second = touch(tmp_path / "Two" / "b.jpg")
    values = {first: metadata(day=1), second: metadata(day=2)}

    plan = create_rename_plan(
        [first.parent, second.parent],
        event_override="Summer Trip",
        extractor=StubExtractor(lambda path: values[path]),
    )

    assert [entry.part for entry in sorted(plan.entries, key=lambda entry: entry.captured_at)] == [1, 2]
    assert {entry.event for entry in plan.entries} == {"Summer Trip"}
    assert all("-Summer_Trip-" in entry.destination.name for entry in plan.entries)


def test_recursive_scan_uses_immediate_parent_as_event(tmp_path: Path) -> None:
    selected = tmp_path / "Selected"
    media = touch(selected / "Nested Event" / "photo.jpg")
    extractor = StubExtractor(lambda path: metadata())

    non_recursive = create_rename_plan([selected], extractor=extractor)
    recursive = create_rename_plan([selected], recursive=True, extractor=extractor)

    assert non_recursive.scanned == 0
    assert recursive.scanned == 1
    assert recursive.entries[0].source == media
    assert recursive.entries[0].event == "Nested Event"


def test_unsupported_files_are_ignored(tmp_path: Path) -> None:
    touch(tmp_path / "Event" / "notes.txt")
    touch(tmp_path / "Event" / "photo.jpg")

    plan = create_rename_plan([tmp_path / "Event"], extractor=StubExtractor(lambda path: metadata()))

    assert plan.scanned == 1


def test_exact_duplicates_are_reported_without_blocking_renames(tmp_path: Path) -> None:
    folder = tmp_path / "Event"
    first = touch(folder / "a.jpg", "identical")
    second = touch(folder / "b.jpg", "identical")
    touch(folder / "c.jpg", "different")

    plan = create_rename_plan([folder], extractor=StubExtractor(lambda path: metadata()))

    duplicate_issues = [issue for issue in plan.issues if "Exact duplicate" in issue.message]
    assert len(duplicate_issues) == 1
    assert duplicate_issues[0].path == second
    assert str(first) in duplicate_issues[0].message
    assert not duplicate_issues[0].blocking
    assert plan.can_apply


def test_mtime_fallback_is_visible_and_can_be_disabled(tmp_path: Path) -> None:
    path = touch(tmp_path / "Event" / "photo.jpg")
    timestamp = datetime(2020, 5, 6, 7, 8).timestamp()
    os.utime(path, (timestamp, timestamp))
    extractor = StubExtractor(lambda path: MediaMetadata())

    fallback = create_rename_plan([path.parent], extractor=extractor)
    disabled = create_rename_plan([path.parent], allow_mtime_fallback=False, extractor=extractor)

    expected_date = datetime.fromtimestamp(timestamp).astimezone().replace(tzinfo=None)
    assert fallback.entries[0].captured_at == expected_date
    assert fallback.entries[0].used_mtime_fallback
    assert fallback.entries[0].date_source == "File modification time (fallback)"
    assert not disabled.entries
    assert disabled.blocking_issues


def test_missing_camera_uses_explicit_placeholder(tmp_path: Path) -> None:
    path = touch(tmp_path / "Event" / "photo.jpg")

    plan = create_rename_plan(
        [path.parent],
        extractor=StubExtractor(lambda path: metadata(camera=None)),
    )

    assert "-UNKNOWN_CAMERA-" in plan.entries[0].destination.name


def test_already_correct_name_is_unchanged_and_new_file_gets_next_part(tmp_path: Path) -> None:
    folder = tmp_path / "Event"
    existing = touch(folder / "20240102_0304-Canon_EOS_R6-Event-0001.jpg")
    new = touch(folder / "new.jpg")
    values = {existing.name: metadata(day=2), new.name: metadata(day=3)}

    plan = create_rename_plan([folder], extractor=StubExtractor(lambda path: values[path.name]))

    assert plan.unchanged == 1
    assert len(plan.entries) == 1
    assert plan.entries[0].source == new
    assert plan.entries[0].destination.name == "20240103_0304-Canon_EOS_R6-Event-0002.jpg"


def test_existing_destination_blocks_plan(tmp_path: Path) -> None:
    folder = tmp_path / "Event"
    source = touch(folder / "a.jpg", "source")
    existing_name = "20240102_0304-Canon_EOS_R6-Event-0001.jpg"
    existing = touch(folder / existing_name, "existing")
    values = {"a.jpg": metadata(day=2)}

    plan = create_rename_plan(
        [folder],
        extractor=StubExtractor(lambda path: values.get(path.name, metadata(day=3))),
    )

    assert not plan.can_apply
    assert any("Destination already exists" in issue.message for issue in plan.blocking_issues)
    assert source.read_text() == "source"
    assert existing.read_text() == "existing"


def test_apply_renames_files_without_changing_content(tmp_path: Path) -> None:
    first = touch(tmp_path / "a.jpg", "first")
    second = touch(tmp_path / "b.jpg", "second")
    plan = manual_plan([first, second], tmp_path)

    completed = apply_renames(plan)

    assert len(completed) == 2
    assert (tmp_path / "first.jpg").read_text() == "first"
    assert (tmp_path / "second.jpg").read_text() == "second"
    assert not first.exists()
    assert not second.exists()


def test_apply_refuses_to_overwrite_an_existing_destination(tmp_path: Path) -> None:
    source = touch(tmp_path / "a.jpg", "source")
    destination = touch(tmp_path / "first.jpg", "existing")
    plan = manual_plan([source], tmp_path)

    with pytest.raises(RenameApplyError, match="Destination already exists"):
        apply_renames(plan)

    assert source.read_text() == "source"
    assert destination.read_text() == "existing"


def test_apply_rolls_back_completed_renames_after_failure(tmp_path: Path, monkeypatch) -> None:
    first = touch(tmp_path / "a.jpg", "first")
    second = touch(tmp_path / "b.jpg", "second")
    plan = manual_plan([first, second], tmp_path)
    original_rename = Path.rename

    def fail_second_rename(self: Path, target: Path) -> Path:
        if self == second:
            raise OSError("simulated failure")
        return original_rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_second_rename)

    with pytest.raises(RenameApplyError, match="all completed renames were restored"):
        apply_renames(plan)

    assert first.read_text() == "first"
    assert second.read_text() == "second"
    assert not (tmp_path / "first.jpg").exists()


def manual_plan(sources: list[Path], folder: Path) -> RenamePlan:
    destinations = [folder / "first.jpg", folder / "second.jpg"]
    entries = tuple(
        RenameEntry(
            source=source,
            destination=destination,
            captured_at=datetime(2024, 1, 2, 3, 4),
            camera="Canon EOS R6",
            event="Event",
            part=index,
            date_source="EXIF: DateTimeOriginal",
        )
        for index, (source, destination) in enumerate(zip(sources, destinations), start=1)
    )
    return RenamePlan(entries, (), len(entries), 0)
