from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


class ExtractionError(Exception):
    """Raised when configured page data cannot be read safely."""


@dataclass(frozen=True)
class ExtractionResult:
    values: dict[str, Any]
    field_selectors: dict[str, str]


def parse_field_value(raw_value: Any, field_type: str) -> Any:
    if field_type == "text":
        return " ".join(str(raw_value or "").split())

    if field_type == "number":
        text = str(raw_value or "").replace(",", "")
        match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", text)
        if not match:
            raise ExtractionError(f"无法从文本中提取数字: {raw_value!r}")
        number = float(match.group(0))
        return int(number) if number.is_integer() else number

    if field_type == "element":
        return raw_value

    raise ExtractionError(f"不支持的字段类型: {field_type}")


class DataExtractor:
    def __init__(self, data_extract_config: dict[str, Any], timeout_seconds: int = 30):
        self.config = data_extract_config
        self.timeout_ms = timeout_seconds * 1000

    def extract(self, page: Any) -> ExtractionResult:
        mode = self.config.get("mode", "dom")
        if mode != "dom":
            raise ExtractionError(f"当前仅内置 DOM 抽取，未启用 OCR 扩展: {mode}")

        values: dict[str, Any] = {}
        selectors: dict[str, str] = {}
        for field in self.config.get("fields") or []:
            name = str(field.get("name") or "")
            selector = str(field.get("selector") or "")
            field_type = str(field.get("type") or "text")
            if not name or not selector:
                raise ExtractionError(f"字段配置缺少 name 或 selector: {field}")

            locator = page.locator(selector)
            try:
                locator.wait_for(state="visible", timeout=self.timeout_ms)
                if field_type == "element":
                    values[name] = True
                else:
                    values[name] = parse_field_value(locator.text_content(timeout=self.timeout_ms), field_type)
                selectors[name] = selector
            except Exception as exc:
                raise ExtractionError(f"读取字段失败: {name} ({selector})") from exc

        return ExtractionResult(values=values, field_selectors=selectors)
