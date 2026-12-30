import filecmp
import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from .models import PlanIssue


def exact_duplicate_issues(paths: Iterable[Path]) -> tuple[PlanIssue, ...]:
    issues: list[PlanIssue] = []
    size_groups: dict[int, list[Path]] = defaultdict(list)
    for path in sorted(paths, key=lambda item: str(item).casefold()):
        try:
            size_groups[path.stat().st_size].append(path)
        except OSError as error:
            issues.append(PlanIssue(path, f"Could not check duplicates: {error}", blocking=False))

    for _size, group in sorted(size_groups.items()):
        if len(group) < 2:
            continue
        hashes: dict[str, list[Path]] = defaultdict(list)
        for path in group:
            try:
                digest = _file_digest(path)
            except OSError as error:
                issues.append(PlanIssue(path, f"Could not check duplicates: {error}", blocking=False))
                continue
            duplicate_of = None
            for other in hashes.get(digest, []):
                try:
                    if filecmp.cmp(path, other, shallow=False):
                        duplicate_of = other
                        break
                except OSError as error:
                    issues.append(PlanIssue(path, f"Could not compare duplicates: {error}", blocking=False))
            if duplicate_of is not None:
                issues.append(PlanIssue(path, f"Exact duplicate of {duplicate_of}", blocking=False))
            else:
                hashes[digest].append(path)
    return tuple(issues)


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
