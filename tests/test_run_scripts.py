from pathlib import Path


def test_run_script_exposes_safe_modes():
    script = Path("run.ps1").read_text(encoding="utf-8")

    assert "config\\task.yaml" in script
    assert ".venv\\Scripts\\python.exe" in script
    assert "main.py" in script
    assert "--once" in script
    assert "dry_run" in script
    assert "Get-BrowserProcessName" in script
    assert "Get-Process $processName" in script
    assert "Close all" in script
    assert "KILL" in script
    assert "Stop-Process" in script
    assert "--dry-run" in script


def test_run_script_restarts_continuous_bot_after_process_exit():
    script = Path("run.ps1").read_text(encoding="utf-8")

    assert "Bot process exited; restarting" in script
    assert "$RestartDelaySeconds" in script
    assert "$LASTEXITCODE -eq 130" in script
    assert "$LASTEXITCODE -eq 2" in script


def test_start_menu_bat_launches_powershell_menu():
    script = Path("start_menu.bat").read_text(encoding="utf-8")

    assert "powershell" in script.lower()
    assert "run.ps1" in script


def test_run_once_bat_uses_powershell_preflight():
    script = Path("run_once_dry.bat").read_text(encoding="utf-8")

    assert "powershell" in script.lower()
    assert "run.ps1" in script
    assert "-OnceDryRun" in script


def test_release_start_script_runs_live_continuous_without_menu_or_confirm():
    script = Path("release_start_menu.bat").read_text(encoding="utf-8")

    assert ":continuous" in script
    assert "restarting in" in script
    assert "timeout /t" in script
    assert 'if "%exit_code%"=="130"' in script
    assert 'if "%exit_code%"=="2"' in script
    assert "Choose:" not in script
    assert "--dry-run" not in script
    assert "Type RUN" not in script
    assert '"TikTokAdsMonitor.exe" --config "config\\task.yaml"' in script


def test_release_start_script_has_no_dry_run_entrypoints():
    script = Path("release_start_menu.bat").read_text(encoding="utf-8")

    assert "Run one dry-run round" not in script
    assert "Run continuous dry-run" not in script


def test_copy_start_scripts_use_original_adgroup_mode():
    local_script = Path("start_copy_top3.bat").read_text(encoding="utf-8")
    release_script = Path("release_start_copy_top3.bat").read_text(encoding="utf-8")

    assert "--copy-original-adgroups" in local_script
    assert "main.py" in local_script
    assert "--copy-original-adgroups" in release_script
    assert "TikTokAdsMonitor.exe" in release_script
