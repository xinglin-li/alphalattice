"""The installed company's display-name lookup has one lazy resource read."""

from pathlib import Path

import pytest

from alphalattice.interface.local_application import company_names as display

TEST_SOURCE = "src/alphalattice/interface/local_application/company_names.py"


@pytest.mark.proves("local_application.chinese_company_names_are_display_only")
def test_names_read_once_and_only_for_chinese(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    reads = []
    fixture = tmp_path / "company_names_zh.json"
    fixture.write_text('{"names":{"0000000001":"示例"}}', encoding="utf-8")

    def resource(package: str | None) -> Path:
        reads.append(package)
        return tmp_path

    monkeypatch.setattr(display, "files", resource)
    lookup = display.CompanyNames()
    rows = [
        ("0000000001", "en", "English"),
        (None, "zh", "English"),
        ("0000000001", "zh", "示例"),
        ("0000000002", "zh", "English"),
        ("0000000001", "zh", "示例"),
    ]
    for index, (cik, language, expected) in enumerate(rows):
        assert lookup.name(cik, "English", language) == expected
        assert len(reads) == (0 if index < 2 else 1)
