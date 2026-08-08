import os
from datetime import datetime, timedelta

from profile_cleanup import cleanup_browser_cache


def test_browser_cache_cleanup_never_touches_login_or_site_storage(tmp_path):
    now = datetime(2026, 7, 17, 12, 0, 0)
    cache_file = tmp_path / "Default" / "Cache" / "data.bin"
    code_cache_file = tmp_path / "Default" / "Code Cache" / "script.bin"
    cookies = tmp_path / "Default" / "Cookies"
    local_storage = tmp_path / "Default" / "Local Storage" / "state.bin"
    for path in (cache_file, code_cache_file, cookies, local_storage):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"1234")
        timestamp = (now - timedelta(hours=48)).timestamp()
        os.utime(path, (timestamp, timestamp))

    result = cleanup_browser_cache(tmp_path, retention_hours=24, now=now)

    assert not cache_file.exists()
    assert not code_cache_file.exists()
    assert cookies.exists()
    assert local_storage.exists()
    assert result.deleted_files == 2
    assert result.freed_bytes == 8
    assert result.failures == []
