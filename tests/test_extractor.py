import pytest

from extractor import ExtractionError, parse_field_value


def test_parse_field_value_extracts_number_from_text():
    assert parse_field_value("当前消耗 1,234.50 元", "number") == 1234.5


def test_parse_field_value_raises_for_missing_number():
    with pytest.raises(ExtractionError):
        parse_field_value("暂无数据", "number")


def test_parse_field_value_normalizes_text():
    assert parse_field_value("  已开启 \n", "text") == "已开启"
