import hashlib
import os
import stat
import threading
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .models import PlanIssue


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    files: tuple[Path, ...]
    size: int

    @property
    def redundant_bytes(self) -> int:
        return (len(self.files) - 1) * self.size


@dataclass(frozen=True, slots=True)
class DuplicateScanIssue:
    path: Path
    message: str


@dataclass(frozen=True, slots=True)
class DuplicateProgress:
    phase: str
    scanned_files: int
    candidate_files: int
    hashed_files: int
    current_path: Path | None = None


@dataclass(frozen=True, slots=True)
class DuplicateScanResult:
    groups: tuple[DuplicateGroup, ...]
    scanned_files: int
    candidate_files: int
    issues: tuple[DuplicateScanIssue, ...]

    @property
    def duplicate_file_count(self) -> int:
        return sum(len(group.files) for group in self.groups)

    @property
    def redundant_bytes(self) -> int:
        return sum(group.redundant_bytes for group in self.groups)


class DuplicateScanCancelled(RuntimeError):
    pass


ProgressCallback = Callable[[DuplicateProgress], None]


def scan_duplicates(
    folders: Iterable[Path],
    recursive: bool = True,
    cancel_event: threading.Event | None = None,
    progress: ProgressCallback | None = None,
) -> DuplicateScanResult:
    files: list[Path] = []
    issues: list[DuplicateScanIssue] = []
    seen_folders: set[Path] = set()
    seen_files: set[Path] = set()

    for supplied_folder in folders:
        _check_cancelled(cancel_event)
        folder = supplied_folder.expanduser().resolve()
        if folder in seen_folders:
            continue
        seen_folders.add(folder)
        try:
            folder_stat = folder.stat()
        except OSError as error:
            issues.append(DuplicateScanIssue(folder, str(error)))
            continue
        if not stat.S_ISDIR(folder_stat.st_mode):
            issues.append(DuplicateScanIssue(folder, "Path is not a folder"))
            continue
        device = folder_stat.st_dev

        def on_error(error: OSError) -> None:
            issues.append(DuplicateScanIssue(Path(error.filename or folder), str(error)))

        for root, directory_names, file_names in os.walk(folder, followlinks=False, onerror=on_error):
            _check_cancelled(cancel_event)
            root_path = Path(root)
            if recursive:
                kept_directories = []
                for name in sorted(directory_names):
                    path = root_path / name
                    if os.path.ismount(path):
                        continue
                    try:
                        path_stat = path.stat(follow_symlinks=False)
                    except OSError as error:
                        issues.append(DuplicateScanIssue(path, str(error)))
                        continue
                    if not stat.S_ISDIR(path_stat.st_mode) or path_stat.st_dev != device:
                        continue
                    kept_directories.append(name)
                directory_names[:] = kept_directories
            else:
                directory_names[:] = []

            for name in sorted(file_names):
                _check_cancelled(cancel_event)
                path = root_path / name
                if os.path.ismount(path):
                    continue
                try:
                    path_stat = path.stat(follow_symlinks=False)
                except OSError as error:
                    issues.append(DuplicateScanIssue(path, str(error)))
                    continue
                if not stat.S_ISREG(path_stat.st_mode) or path_stat.st_dev != device:
                    continue
                if path in seen_files:
                    continue
                seen_files.add(path)
                files.append(path)
                if len(files) % 50 == 0:
                    _notify_progress(progress, "walking", len(files), 0, 0, path)

    _notify_progress(progress, "walking", len(files), 0, 0, None)
    return analyze_duplicate_files(files, cancel_event, progress, tuple(issues))


def analyze_duplicate_files(
    paths: Iterable[Path],
    cancel_event: threading.Event | None = None,
    progress: ProgressCallback | None = None,
    issues: tuple[DuplicateScanIssue, ...] = (),
) -> DuplicateScanResult:
    unique_paths: dict[Path, Path] = {}
    for path in paths:
        _check_cancelled(cancel_event)
        unique_paths.setdefault(Path(os.path.abspath(path)), path)
    files = sorted(unique_paths.values(), key=lambda path: str(path).casefold())
    issue_list = list(issues)
    size_groups: dict[int, list[Path]] = defaultdict(list)
    file_sizes: dict[Path, int] = {}

    for path in files:
        _check_cancelled(cancel_event)
        try:
            size = path.stat().st_size
        except OSError as error:
            issue_list.append(DuplicateScanIssue(path, f"Could not check duplicates: {error}"))
            continue
        file_sizes[path] = size
        size_groups[size].append(path)

    candidates = sorted(
        (path for group in size_groups.values() if len(group) > 1 for path in group),
        key=lambda path: (file_sizes[path], str(path).casefold()),
    )
    candidate_count = len(candidates)
    hashed_groups: dict[tuple[int, str], list[Path]] = defaultdict(list)
    hashed_files = 0
    _notify_progress(progress, "hashing", len(files), candidate_count, 0, None)

    for path in candidates:
        _check_cancelled(cancel_event)
        try:
            digest = _file_digest(path, cancel_event)
        except OSError as error:
            issue_list.append(DuplicateScanIssue(path, f"Could not hash file: {error}"))
            continue
        hashed_files += 1
        hashed_groups[(file_sizes[path], digest)].append(path)
        if hashed_files % 5 == 0:
            _notify_progress(progress, "hashing", len(files), candidate_count, hashed_files, path)

    _notify_progress(progress, "comparing", len(files), candidate_count, hashed_files, None)
    groups = _confirm_groups(hashed_groups, cancel_event, issue_list)
    groups.sort(key=lambda group: str(group.files[0]).casefold())
    _notify_progress(progress, "complete", len(files), candidate_count, hashed_files, None)
    return DuplicateScanResult(tuple(groups), len(files), candidate_count, tuple(issue_list))


def exact_duplicate_issues(paths: Iterable[Path]) -> tuple[PlanIssue, ...]:
    result = analyze_duplicate_files(paths)
    issues = [PlanIssue(issue.path, issue.message, blocking=False) for issue in result.issues]
    for group in result.groups:
        first = group.files[0]
        for path in group.files[1:]:
            issues.append(PlanIssue(path, f"Exact duplicate of {first}", blocking=False))
    return tuple(issues)


def _confirm_groups(
    hashed_groups: dict[tuple[int, str], list[Path]],
    cancel_event: threading.Event | None,
    issues: list[DuplicateScanIssue],
) -> list[DuplicateGroup]:
    groups: list[DuplicateGroup] = []
    for (size, _digest), paths in sorted(hashed_groups.items()):
        if len(paths) < 2:
            continue
        clusters: list[list[Path]] = []
        for path in sorted(paths, key=lambda item: str(item).casefold()):
            _check_cancelled(cancel_event)
            for cluster in clusters:
                try:
                    matches = _files_match(path, cluster[0], cancel_event)
                except OSError as error:
                    issues.append(DuplicateScanIssue(path, f"Could not compare duplicates: {error}"))
                    continue
                if matches:
                    cluster.append(path)
                    break
            else:
                clusters.append([path])
        for cluster in clusters:
            if len(cluster) > 1:
                groups.append(DuplicateGroup(tuple(cluster), size))
    return groups


def _files_match(first: Path, second: Path, cancel_event: threading.Event | None) -> bool:
    with first.open("rb") as first_file, second.open("rb") as second_file:
        while True:
            _check_cancelled(cancel_event)
            first_chunk = first_file.read(1024 * 1024)
            second_chunk = second_file.read(1024 * 1024)
            if first_chunk != second_chunk:
                return False
            if not first_chunk:
                return True


def _file_digest(path: Path, cancel_event: threading.Event | None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while True:
            _check_cancelled(cancel_event)
            chunk = file.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise DuplicateScanCancelled("Duplicate scan cancelled")


def _notify_progress(
    callback: ProgressCallback | None,
    phase: str,
    scanned_files: int,
    candidate_files: int,
    hashed_files: int,
    current_path: Path | None,
) -> None:
    if callback is not None:
        callback(DuplicateProgress(phase, scanned_files, candidate_files, hashed_files, current_path))
