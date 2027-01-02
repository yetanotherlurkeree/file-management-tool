import threading
from pathlib import Path

import pytest

from media_renamer.duplicates import DuplicateScanCancelled, scan_duplicates


def test_recursive_scan_finds_duplicates_of_any_file_type(tmp_path: Path) -> None:
    first = tmp_path / "photo.jpg"
    second = tmp_path / "nested" / "copy.bin"
    third = tmp_path / "other" / "extensionless"
    same_size_different_content = tmp_path / "different.dat"
    unique = tmp_path / "unique.txt"
    for path in (first, second, third):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"same")
    same_size_different_content.write_bytes(b"diff")
    unique.write_bytes(b"unique")
    phases = []

    result = scan_duplicates(
        [tmp_path, second.parent],
        progress=lambda progress: phases.append(progress.phase),
    )

    assert result.scanned_files == 5
    assert result.candidate_files == 4
    assert len(result.groups) == 1
    group = result.groups[0]
    assert set(group.files) == {first, second, third}
    assert group.size == 4
    assert group.redundant_bytes == 8
    assert result.duplicate_file_count == 3
    assert result.redundant_bytes == 8
    assert result.issues == ()
    assert phases[0] == "walking"
    assert "hashing" in phases
    assert "comparing" in phases
    assert phases[-1] == "complete"


def test_scan_reports_multiple_independent_duplicate_groups(tmp_path: Path) -> None:
    for name in ("a1.jpg", "a2.jpg"):
        (tmp_path / name).write_bytes(b"group-a")
    for name in ("b1.bin", "b2.bin", "b3.bin"):
        (tmp_path / name).write_bytes(b"group-b-longer")
    (tmp_path / "unique.txt").write_bytes(b"unique")

    result = scan_duplicates([tmp_path])

    assert len(result.groups) == 2
    assert {len(group.files) for group in result.groups} == {2, 3}
    assert result.duplicate_file_count == 5
    assert result.redundant_bytes == 7 + 2 * 14


def test_non_recursive_scan_only_checks_selected_folder(tmp_path: Path) -> None:
    first = tmp_path / "a.jpg"
    second = tmp_path / "b.jpg"
    nested = tmp_path / "nested" / "c.jpg"
    nested.parent.mkdir()
    for path in (first, second, nested):
        path.write_bytes(b"duplicate")

    non_recursive = scan_duplicates([tmp_path], recursive=False)
    recursive = scan_duplicates([tmp_path], recursive=True)

    assert non_recursive.scanned_files == 2
    assert set(non_recursive.groups[0].files) == {first, second}
    assert recursive.scanned_files == 3
    assert set(recursive.groups[0].files) == {first, second, nested}


def test_zero_byte_files_are_duplicates(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.touch()
    second.touch()

    result = scan_duplicates([tmp_path])

    assert len(result.groups) == 1
    assert set(result.groups[0].files) == {first, second}
    assert result.groups[0].size == 0


def test_scan_can_be_cancelled_before_and_during_hashing(tmp_path: Path) -> None:
    first = tmp_path / "a.jpg"
    second = tmp_path / "b.jpg"
    first.write_bytes(b"same")
    second.write_bytes(b"same")
    already_cancelled = threading.Event()
    already_cancelled.set()

    with pytest.raises(DuplicateScanCancelled):
        scan_duplicates([tmp_path], cancel_event=already_cancelled)

    cancel_during_hashing = threading.Event()

    def cancel_on_hashing(progress) -> None:
        if progress.phase == "hashing":
            cancel_during_hashing.set()

    with pytest.raises(DuplicateScanCancelled):
        scan_duplicates(
            [tmp_path],
            cancel_event=cancel_during_hashing,
            progress=cancel_on_hashing,
        )


def test_symlinked_files_and_directories_are_skipped(tmp_path: Path) -> None:
    root = tmp_path / "drive"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    original = root / "original.jpg"
    external = outside / "external.jpg"
    original.write_bytes(b"same")
    external.write_bytes(b"same")
    try:
        (root / "linked.jpg").symlink_to(external)
        (root / "linked-directory").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not available")

    result = scan_duplicates([root])

    assert result.scanned_files == 1
    assert result.groups == ()


def test_invalid_folder_is_reported_without_raising(tmp_path: Path) -> None:
    missing = tmp_path / "missing"

    result = scan_duplicates([missing])

    assert result.scanned_files == 0
    assert result.groups == ()
    assert len(result.issues) == 1
    assert result.issues[0].path == missing
