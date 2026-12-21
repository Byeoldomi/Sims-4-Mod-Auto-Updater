"""프로그램 자동 업데이트 백엔드(src/app_updater.py) 및 pywebview 브리지 단위 테스트."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
import requests

from main import Sims4ModUpdaterAPI
from src.app_updater import (
    AppUpdateBridgeAPI,
    AppUpdateIntegrityError,
    AppUpdater,
    UpdateStatusCode,
    generate_windows_swap_script,
    safe_extract_update_zip,
)
from src.utils import ZipSlipSecurityError


class _FakeStreamResponse:
    """청크 단위 스트리밍 다운로드 테스트용 가짜 HTTP 응답."""

    def __init__(
        self,
        payload: bytes = b"",
        status_code: int = 200,
        headers: Dict[str, str] | None = None,
        text: str = "",
    ) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers = headers if headers is not None else {"Content-Length": str(len(payload))}
        self.text = text

    def __enter__(self) -> "_FakeStreamResponse":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def iter_content(self, chunk_size: int = 65536):
        for idx in range(0, len(self._payload), chunk_size):
            yield self._payload[idx : idx + chunk_size]


def test_semver_comparison_and_manifest_fields(tmp_path: Path) -> None:
    updater = AppUpdater(current_version="0.1.8", temp_root_dir=tmp_path)

    manifest_new = {
        "version": "v0.1.9",
        "release_notes": "- 자동 업데이트 기능 추가\n- UI 개선",
        "file_size": 15_728_640,
        "required_update_size": 12_582_912,
        "mandatory": False,
        "min_supported_version": "0.1.9",
        "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims4ModUpdater_v0.1.9.exe",
        "sha256": "a" * 64,
    }
    res_new = updater.evaluate_manifest(manifest_new)
    assert res_new["ok"] is True
    assert res_new["status_code"] == UpdateStatusCode.UPDATE_AVAILABLE
    assert res_new["has_update"] is True
    assert res_new["current_version"] == "v0.1.8"
    assert res_new["latest_version"] == "v0.1.9"
    assert "자동 업데이트 기능 추가" in res_new["release_notes"]
    assert res_new["file_size"] == 15_728_640
    assert res_new["file_size_formatted"] == "15.00 MB"
    assert res_new["mandatory"] is True
    assert res_new["required_update_size"] == 12_582_912
    assert res_new["required_update_size_formatted"] == "12.00 MB"

    manifest_same = {
        "version": "0.1.8",
        "release_notes": "현재 버전",
        "file_size": 15_728_640,
        "mandatory": True,
        "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.8/Sims4ModUpdater_v0.1.8.exe",
        "sha256": "b" * 64,
    }
    res_same = updater.evaluate_manifest(manifest_same)
    assert res_same["status_code"] == UpdateStatusCode.UP_TO_DATE
    assert res_same["has_update"] is False
    assert res_same["mandatory"] is False
    assert res_same["required_update_size"] == 0


def test_network_timeout_and_rate_limit_status_codes(tmp_path: Path) -> None:
    bridge = AppUpdateBridgeAPI(current_version="0.1.8", temp_root_dir=tmp_path)

    with patch(
        "src.app_updater.safe_https_get",
        side_effect=requests.exceptions.Timeout("timed out"),
    ):
        res_timeout = bridge.check_app_update()
    assert res_timeout["ok"] is False
    assert res_timeout["status_code"] == UpdateStatusCode.NETWORK_TIMEOUT

    with patch(
        "src.app_updater.safe_https_get",
        side_effect=requests.exceptions.ConnectionError("dns failed"),
    ):
        res_conn = bridge.check_app_update()
    assert res_conn["ok"] is False
    assert res_conn["status_code"] == UpdateStatusCode.NETWORK_ERROR

    rate_limited_resp = _FakeStreamResponse(
        status_code=403,
        headers={"X-RateLimit-Remaining": "0", "Retry-After": "120"},
        text="API rate limit exceeded",
    )
    with patch("src.app_updater.safe_https_get", return_value=rate_limited_resp):
        res_limit = bridge.check_app_update()
    assert res_limit["ok"] is False
    assert res_limit["status_code"] == UpdateStatusCode.API_RATE_LIMITED
    assert res_limit["http_status"] == 403
    assert res_limit["retry_after"] == 120


def test_chunked_download_and_sha256_verification_success(tmp_path: Path) -> None:
    payload = b"MZ" + (b"SIMS4UPDATER" * 20000)
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    updater = AppUpdater(current_version="0.1.8", temp_root_dir=tmp_path)
    info = updater.evaluate_manifest(
        {
            "version": "0.1.9",
            "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims4ModUpdater_v0.1.9.exe",
            "file_size": len(payload),
            "sha256": expected_sha256,
            "release_notes": "테스트 릴리스",
        }
    )

    events: List[Dict[str, Any]] = []
    with patch(
        "src.app_updater.safe_https_get",
        return_value=_FakeStreamResponse(payload),
    ):
        result = updater.download_and_verify_update(
            update_info=info,
            progress_callback=events.append,
        )

    assert result["ok"] is True
    assert result["verified"] is True
    assert result["sha256"] == expected_sha256
    assert result["is_zip"] is False
    downloaded_file = Path(result["downloaded_path"])
    assert downloaded_file.exists()
    assert downloaded_file.read_bytes() == payload

    stages = [e["stage"] for e in events]
    assert "downloading" in stages
    assert "verifying" in stages
    assert stages[-1] == "ready"
    assert events[-1]["percent"] == 100


def test_sha256_mismatch_blocks_and_cleans_staging(tmp_path: Path) -> None:
    payload = b"MZ_TAMPERED_BINARY_DATA"
    wrong_sha256 = "0" * 64

    updater = AppUpdater(current_version="0.1.8", temp_root_dir=tmp_path)
    info = updater.evaluate_manifest(
        {
            "version": "0.1.9",
            "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims4ModUpdater_v0.1.9.exe",
            "file_size": len(payload),
            "sha256": wrong_sha256,
        }
    )

    with patch(
        "src.app_updater.safe_https_get",
        return_value=_FakeStreamResponse(payload),
    ):
        with pytest.raises(AppUpdateIntegrityError):
            updater.download_and_verify_update(update_info=info)

    assert list(tmp_path.glob("update_*")) == []


def test_zip_download_and_safe_extraction(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Sims4ModUpdater_v0.1.9.exe", b"MZ_NEW_EXE_CONTENT")
        zf.writestr("checksum.txt", "ok")
    zip_bytes = buf.getvalue()
    expected_sha256 = hashlib.sha256(zip_bytes).hexdigest()

    updater = AppUpdater(current_version="0.1.8", temp_root_dir=tmp_path)
    info = updater.evaluate_manifest(
        {
            "version": "0.1.9",
            "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims4ModUpdater_v0.1.9.zip",
            "file_size": len(zip_bytes),
            "sha256": expected_sha256,
        }
    )

    events: List[Dict[str, Any]] = []
    with patch(
        "src.app_updater.safe_https_get",
        return_value=_FakeStreamResponse(zip_bytes),
    ):
        result = updater.download_and_verify_update(
            update_info=info,
            progress_callback=events.append,
        )

    assert result["ok"] is True
    assert result["is_zip"] is True
    extracted_dir = Path(result["extracted_dir"])
    assert (extracted_dir / "Sims4ModUpdater_v0.1.9.exe").read_bytes() == b"MZ_NEW_EXE_CONTENT"
    assert any(e["stage"] == "extracting" for e in events)


@pytest.mark.parametrize(
    "malicious_entry",
    [
        "../../outside_evil.exe",
        "..\\..\\outside_evil.exe",
        "/etc/passwd",
        "C:\\Windows\\System32\\evil.exe",
    ],
)
def test_zip_slip_attack_is_blocked(tmp_path: Path, malicious_entry: str) -> None:
    zip_path = tmp_path / "malicious.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(malicious_entry, b"evil")

    extract_dir = tmp_path / "isolated_extract"
    with pytest.raises(ZipSlipSecurityError):
        safe_extract_update_zip(zip_path, extract_dir)

    assert not extract_dir.exists()


def test_generate_windows_swap_script_contains_pid_backup_rollback_relaunch(tmp_path: Path) -> None:
    target_exe = tmp_path / "Sims4ModUpdater_v0.1.8.exe"
    new_exe = tmp_path / "staging" / "Sims4ModUpdater_v0.1.9.exe"
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    target_exe.write_bytes(b"MZ_OLD")
    new_exe.write_bytes(b"MZ_NEW")

    script_path = generate_windows_swap_script(
        old_pid=12345,
        target_exe=target_exe,
        new_exe=new_exe,
        staging_dir=staging_dir,
        script_dir=tmp_path,
    )
    assert script_path.exists()
    content = script_path.read_text(encoding="utf-8-sig")
    assert "$OldPid = 12345" in content
    assert "Get-Process -Id $OldPid" in content
    assert ".bak" in content
    assert "Move-Item -LiteralPath $TargetExe -Destination $BackupExe" in content
    assert "Copy-Item -LiteralPath $NewExe -Destination $TargetExe" in content
    assert "Move-Item -LiteralPath $BackupExe -Destination $TargetExe" in content
    assert "Start-Process -FilePath $TargetExe" in content
    assert "Remove-Item -LiteralPath $StagingDir -Recurse" in content


def test_standalone_bridge_launches_swap_helper_and_schedules_exit(tmp_path: Path) -> None:
    fake_exe = tmp_path / "Sims4ModUpdater_v0.1.8.exe"
    fake_exe.write_bytes(b"MZ_OLD_EXE")

    bridge = AppUpdateBridgeAPI(
        current_version="0.1.8",
        temp_root_dir=tmp_path / "staging_root",
        target_executable=fake_exe,
        auto_exit_on_swap=True,
    )
    mock_window = MagicMock()
    bridge.set_window(mock_window)

    payload = b"MZ" + b"NEW_DATA" * 256
    expected_sha256 = hashlib.sha256(payload).hexdigest()
    bridge.updater.evaluate_manifest(
        {
            "version": "0.1.9",
            "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims4ModUpdater_v0.1.9.exe",
            "file_size": len(payload),
            "sha256": expected_sha256,
        }
    )

    with (
        patch("src.app_updater.safe_https_get", return_value=_FakeStreamResponse(payload)),
        patch("src.app_updater.launch_windows_swap_helper") as mock_launch,
        patch.object(bridge, "_schedule_graceful_shutdown") as mock_shutdown,
    ):
        res = bridge.apply_app_update()

    assert res["ok"] is True
    assert res["status_code"] == UpdateStatusCode.UPDATE_INSTALLING
    assert res["restarting"] is True
    assert Path(res["helper_script"]).exists()
    mock_launch.assert_called_once()
    mock_shutdown.assert_called_once()
    assert mock_window.evaluate_js.call_count >= 2


def test_main_api_delegates_to_bridge_without_touching_frontend(tmp_path: Path) -> None:
    api = Sims4ModUpdaterAPI(tmp_path)
    mock_window = MagicMock()
    api.set_window(mock_window)

    info = api.get_app_info()
    assert info["name"] == "심즈4 모드 자동 업데이터"
    assert info["version"].startswith("v")
