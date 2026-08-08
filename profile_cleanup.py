from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


CACHE_DIRECTORY_NAMES = {
    "Cache",
    "Code Cache",
    "GPUCache",
    "DawnCache",
    "GrShaderCache",
    "ShaderCache",
}


@dataclass
class ProfileCleanupResult:
    scanned_files: int = 0
    deleted_files: int = 0
    freed_bytes: int = 0
    failures: list[dict[str, str]] = field(default_factory=list)


def cleanup_browser_cache(
    profile_dir: str | Path,
    retention_hours: float,
    *,
    now: datetime | None = None,
) -> ProfileCleanupResult:
    if retention_hours <= 0:
        raise ValueError("浏览器缓存保留时间必须大于 0 小时")

    root = Path(profile_dir)
    result = ProfileCleanupResult()
    if not root.exists():
        return result
    cutoff = (now or datetime.now()).timestamp() - retention_hours * 3600
    cache_directories = [
        path for path in root.rglob("*") if path.is_dir() and path.name in CACHE_DIRECTORY_NAMES
    ]
    for directory in cache_directories:
        for path in list(directory.rglob("*")):
            if not path.is_file():
                continue
            result.scanned_files += 1
            try:
                stat = path.stat()
                if stat.st_mtime >= cutoff:
                    continue
                path.unlink()
                result.deleted_files += 1
                result.freed_bytes += stat.st_size
            except OSError as exc:
                result.failures.append({"path": str(path), "error": str(exc)})
        for child in sorted(
            (path for path in directory.rglob("*") if path.is_dir()),
            key=lambda path: len(path.parts),
            reverse=True,
        ):
            try:
                child.rmdir()
            except OSError:
                pass
        try:
            directory.rmdir()
        except OSError:
            pass
    return result
