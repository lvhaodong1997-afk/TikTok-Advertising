from pathlib import Path


def test_build_exe_script_creates_clean_release_package():
    script = Path("build_exe.ps1").read_text(encoding="utf-8")

    assert "pyinstaller" in script.lower()
    assert "TikTokAdsMonitor.exe" in script
    assert "TikTokAdsMonitorGUI.exe" in script
    assert "gui_app.py" in script
    assert '[string]$ReleaseName = "TikTokAdsMonitor"' in script
    assert "config\\task.yaml" in script
    assert "USER_MANUAL.md" in script
    assert "release_start_copy_top3.bat" in script
    assert "dry_run:" in script
    assert "true|false" in script
    assert "'${1}false'" in script
    assert "Invoke-ZipDirectory" in script
    assert "Compress-Archive" not in script
    assert "Copy-Item -LiteralPath (Join-Path $Root \"profiles" not in script
    assert "Copy-Item -LiteralPath (Join-Path $Root \"logs" not in script
    assert "release_run_once_dry.bat" not in script


def test_project_test_collection_is_limited_to_tests_directory():
    script = Path("build_exe.ps1").read_text(encoding="utf-8")
    pytest_config = Path("pytest.ini")

    assert pytest_config.exists()
    config_text = pytest_config.read_text(encoding="utf-8")
    assert "testpaths = tests" in config_text
    assert "-m pytest tests -q" in script


def test_build_script_supports_a_separate_release_name():
    script = Path("build_exe.ps1").read_text(encoding="utf-8")

    assert '[string]$ReleaseName = "TikTokAdsMonitor"' in script
    assert 'Join-Path $Root "release\\$ReleaseName"' in script
    assert 'Join-Path $Root "release\\$ReleaseName.zip"' in script
