# TikTokAdsMonitor EXE Release

This folder is safe to send to another Windows machine after building:

- `TikTokAdsMonitor.exe`
- `config/task.yaml`
- `run_once_dry.bat`
- `start_menu.bat`
- `README.md`

Do not include local runtime state when sharing:

- `.venv`
- `profiles`
- `logs`
- `build`
- `dist`

Each user must log in once in the robot-opened Chrome profile. The login state is saved locally under the generated profile directory on that user's machine.

Continuous mode is supervised by `start_menu.bat`. If the EXE exits abnormally, it restarts after 5 seconds and resumes the active logical round from `logs/round_checkpoint.json`. Exit codes `130` and `2` return to the menu instead of restarting.
