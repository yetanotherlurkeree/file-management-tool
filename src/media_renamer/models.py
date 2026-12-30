from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class MediaMetadata:
    captured_at: datetime | None = None
    camera: str | None = None
    date_source: str | None = None
    camera_source: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PlanIssue:
    path: Path
    message: str
    blocking: bool = True


@dataclass(frozen=True, slots=True)
class RenameEntry:
    source: Path
    destination: Path
    captured_at: datetime
    camera: str
    event: str
    part: int
    date_source: str
    used_mtime_fallback: bool = False


@dataclass(frozen=True, slots=True)
class RenamePlan:
    entries: tuple[RenameEntry, ...]
    issues: tuple[PlanIssue, ...]
    scanned: int
    unchanged: int

    @property
    def blocking_issues(self) -> tuple[PlanIssue, ...]:
        return tuple(issue for issue in self.issues if issue.blocking)

    @property
    def can_apply(self) -> bool:
        return bool(self.entries) and not self.blocking_issues


class RenameApplyError(RuntimeError):
    pass
