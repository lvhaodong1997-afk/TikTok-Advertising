from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path


HEADER = ["日期", "执行次数", "关闭广告条数"]


@dataclass
class DailySummary:
    path: Path

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def record_round_finished(self, day: date | None = None) -> None:
        self._increment(day or date.today(), rounds=1, closed_ads=0)

    def record_ad_closed(self, day: date | None = None) -> None:
        self._increment(day or date.today(), rounds=0, closed_ads=1)

    def _increment(self, day: date, *, rounds: int, closed_ads: int) -> None:
        rows = self._read_rows()
        key = day.isoformat()
        current = rows.get(key, {"日期": key, "执行次数": "0", "关闭广告条数": "0"})
        current["执行次数"] = str(int(current.get("执行次数") or 0) + rounds)
        current["关闭广告条数"] = str(int(current.get("关闭广告条数") or 0) + closed_ads)
        rows[key] = current
        self._write_rows(rows)

    def _read_rows(self) -> dict[str, dict[str, str]]:
        if not self.path.exists():
            return {}
        with self.path.open("r", encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            return {
                str(row.get("日期") or ""): {
                    "日期": str(row.get("日期") or ""),
                    "执行次数": str(row.get("执行次数") or "0"),
                    "关闭广告条数": str(row.get("关闭广告条数") or "0"),
                }
                for row in reader
                if row.get("日期")
            }

    def _write_rows(self, rows: dict[str, dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            for key in sorted(rows):
                writer.writerow(rows[key])
