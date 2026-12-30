import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .duplicates import exact_duplicate_issues
from .metadata import SUPPORTED_EXTENSIONS, MetadataExtractor
from .models import MediaMetadata, PlanIssue, RenameApplyError, RenameEntry, RenamePlan
from .naming import build_media_name, sanitize_component


@dataclass(frozen=True, slots=True)
class _PendingRename:
    source: Path
    captured_at: datetime
    camera: str
    event: str
    date_source: str
    used_mtime_fallback: bool


def _path_key(path: Path) -> str:
    return str(path.absolute()).casefold()


def _lexists(path: Path) -> bool:
    return os.path.lexists(path)


def collect_media_files(
    folders: Iterable[Path],
    recursive: bool = False,
) -> tuple[list[Path], tuple[PlanIssue, ...]]:
    files: list[Path] = []
    issues: list[PlanIssue] = []
    seen_folders: set[Path] = set()
    seen_files: set[Path] = set()
    for supplied_folder in folders:
        folder = supplied_folder.expanduser().resolve()
        if folder in seen_folders:
            continue
        seen_folders.add(folder)
        if not folder.exists():
            issues.append(PlanIssue(folder, "Folder does not exist"))
            continue
        if not folder.is_dir():
            issues.append(PlanIssue(folder, "Path is not a folder"))
            continue

        def on_error(error: OSError) -> None:
            issues.append(PlanIssue(Path(error.filename or folder), str(error)))

        for root, directory_names, file_names in os.walk(folder, followlinks=False, onerror=on_error):
            root_path = Path(root)
            directory_names[:] = sorted(
                name for name in directory_names if not (root_path / name).is_symlink()
            )
            if not recursive:
                directory_names[:] = []
            for name in sorted(file_names):
                path = root_path / name
                if path.suffix.casefold() not in SUPPORTED_EXTENSIONS or path.is_symlink():
                    continue
                if not path.is_file():
                    continue
                resolved = path.resolve()
                if resolved not in seen_files:
                    seen_files.add(resolved)
                    files.append(path)
    return files, tuple(issues)


def create_rename_plan(
    folders: Iterable[Path],
    recursive: bool = False,
    event_override: str | None = None,
    allow_mtime_fallback: bool = True,
    extractor: MetadataExtractor | None = None,
) -> RenamePlan:
    metadata_extractor = extractor or MetadataExtractor()
    files, issues = collect_media_files(folders, recursive)
    issue_list = list(issues)
    issue_list.extend(exact_duplicate_issues(files))
    groups: dict[tuple[str, str], list[_PendingRename]] = defaultdict(list)
    manual_event = event_override.strip() if event_override else ""

    for path in files:
        try:
            metadata = metadata_extractor.extract(path)
        except (OSError, ValueError) as error:
            issue_list.append(PlanIssue(path, f"Could not read metadata: {error}"))
            continue
        for warning in metadata.warnings:
            issue_list.append(PlanIssue(path, warning, blocking=False))
        try:
            captured_at, date_source, used_fallback = _capture_date(path, metadata, allow_mtime_fallback)
        except OSError as error:
            issue_list.append(PlanIssue(path, f"Could not read file timestamp: {error}"))
            continue
        if captured_at is None:
            issue_list.append(PlanIssue(path, "No camera creation date; file timestamp fallback is disabled"))
            continue
        event = manual_event or path.parent.name or "EVENT"
        camera = metadata.camera or "UNKNOWN_CAMERA"
        group_key = (
            ("manual", sanitize_component(manual_event, "EVENT").casefold())
            if manual_event
            else ("folder", str(path.parent.resolve()))
        )
        groups[group_key].append(
            _PendingRename(
                source=path,
                captured_at=captured_at,
                camera=camera,
                event=event,
                date_source=date_source or "Unknown",
                used_mtime_fallback=used_fallback,
            )
        )

    entries: list[RenameEntry] = []
    unchanged = 0
    for group_key in sorted(groups):
        pending_items = sorted(
            groups[group_key],
            key=lambda item: (item.captured_at, item.source.name.casefold(), str(item.source)),
        )
        for part, item in enumerate(pending_items, start=1):
            destination = item.source.with_name(
                build_media_name(
                    item.captured_at,
                    item.camera,
                    item.event,
                    part,
                    item.source.suffix,
                )
            )
            if destination.name == item.source.name:
                unchanged += 1
                continue
            entries.append(
                RenameEntry(
                    source=item.source,
                    destination=destination,
                    captured_at=item.captured_at,
                    camera=item.camera,
                    event=item.event,
                    part=part,
                    date_source=item.date_source,
                    used_mtime_fallback=item.used_mtime_fallback,
                )
            )

    entries.sort(key=lambda entry: (str(entry.source.parent), entry.part, entry.source.name.casefold()))
    issue_list.extend(_conflict_issues(entries))
    return RenamePlan(tuple(entries), tuple(issue_list), len(files), unchanged)


def _capture_date(
    path: Path,
    metadata: MediaMetadata,
    allow_mtime_fallback: bool,
) -> tuple[datetime | None, str | None, bool]:
    if metadata.captured_at:
        return metadata.captured_at, metadata.date_source, False
    if not allow_mtime_fallback:
        return None, None, False
    captured_at = datetime.fromtimestamp(path.stat().st_mtime).astimezone().replace(tzinfo=None)
    return captured_at, "File modification time (fallback)", True


def _conflict_issues(entries: list[RenameEntry]) -> list[PlanIssue]:
    issues: list[PlanIssue] = []
    destinations: dict[str, list[RenameEntry]] = defaultdict(list)
    for entry in entries:
        destinations[_path_key(entry.destination)].append(entry)
    for matching_entries in destinations.values():
        if len(matching_entries) > 1:
            for entry in matching_entries:
                issues.append(PlanIssue(entry.source, f"Multiple files map to {entry.destination.name}"))
    for entry in entries:
        if _lexists(entry.destination):
            issues.append(PlanIssue(entry.source, f"Destination already exists: {entry.destination.name}"))
    return issues


def apply_renames(plan: RenamePlan) -> tuple[RenameEntry, ...]:
    if not plan.can_apply:
        raise RenameApplyError("The plan has no applicable renames or contains blocking conflicts")
    for entry in plan.entries:
        if not entry.source.is_file():
            raise RenameApplyError(f"Source file is missing: {entry.source}")
        if _lexists(entry.destination):
            raise RenameApplyError(f"Destination already exists: {entry.destination}")

    completed: list[RenameEntry] = []
    try:
        for entry in plan.entries:
            entry.source.rename(entry.destination)
            completed.append(entry)
    except OSError as error:
        rollback_errors: list[str] = []
        for completed_entry in reversed(completed):
            try:
                if _lexists(completed_entry.destination) and not _lexists(completed_entry.source):
                    completed_entry.destination.rename(completed_entry.source)
            except OSError as rollback_error:
                rollback_errors.append(f"{completed_entry.destination}: {rollback_error}")
        message = (
            f"Rename failed at {entry.source}: {error}; "
            f"rollback attempted for {len(completed)} completed renames"
        )
        if rollback_errors:
            message += "; rollback errors: " + " | ".join(rollback_errors)
        else:
            message += "; all completed renames were restored"
        raise RenameApplyError(message) from error
    return tuple(completed)
