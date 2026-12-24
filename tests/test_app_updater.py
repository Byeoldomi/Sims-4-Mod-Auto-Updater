"""프로그램 자동 업데이트 백엔드(src/app_updater.py) 및 pywebview 브리지 단위 테스트."""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import requests

from main import Sims4ModUpdaterAPI
from src.app_updater import (
    AppUpdateBridgeAPI,
    AppUpdateIntegrityError,
    AppUpdater,
    UpdateStatusCode,
    _build_clean_relaunch_env,
    generate_windows_swap_script,
    launch_windows_swap_helper,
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


def _case_semver_comparison_and_manifest_fields(tmp_path: Path) -> None:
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


def _case_network_timeout_and_rate_limit_status_codes(tmp_path: Path) -> None:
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


def _case_chunked_download_and_sha256_verification_success(tmp_path: Path) -> None:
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


def _assert_raises(exc_type: type[BaseException]):
    """표준 unittest와 pytest 양쪽 러너에서 외부 의존성 없이 예외 발생을 검증하는 컨텍스트 매니저."""
    tc = unittest.TestCase()
    return tc.assertRaises(exc_type)


def _case_sha256_mismatch_blocks_and_cleans_staging(tmp_path: Path) -> None:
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
        with _assert_raises(AppUpdateIntegrityError):
            updater.download_and_verify_update(update_info=info)

    assert list(tmp_path.glob("update_*")) == []


def _case_zip_download_and_safe_extraction(tmp_path: Path) -> None:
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


MALICIOUS_ZIP_SLIP_ENTRIES = (
    "../../outside_evil.exe",
    "..\\..\\outside_evil.exe",
    "/etc/passwd",
    "C:\\Windows\\System32\\evil.exe",
)


def _check_zip_slip_blocked(tmp_path: Path, malicious_entry: str) -> None:
    zip_path = tmp_path / "malicious.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(malicious_entry, b"evil")

    extract_dir = tmp_path / "isolated_extract"
    with _assert_raises(ZipSlipSecurityError):
        safe_extract_update_zip(zip_path, extract_dir)

    assert not extract_dir.exists()


def _case_zip_slip_attack_is_blocked(tmp_path: Path) -> None:
    for idx, malicious_entry in enumerate(MALICIOUS_ZIP_SLIP_ENTRIES):
        case_dir = tmp_path / f"case_{idx}"
        case_dir.mkdir(parents=True, exist_ok=True)
        _check_zip_slip_blocked(case_dir, malicious_entry)


def _case_generate_windows_swap_script_contains_pid_backup_rollback_relaunch(tmp_path: Path) -> None:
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
    assert "_PYI_*" in content
    assert "_MEIPASS*" in content
    assert "Remove-Item -LiteralPath $StagingDir -Recurse" in content


def _case_launch_windows_swap_helper_uses_safe_flags_and_strips_pyi_env(tmp_path: Path) -> None:
    """PowerShell 헬퍼 실행 시 DETACHED_PROCESS를 제외하고 PyInstaller 환경 변수를 제거하는지 확인."""
    script_path = tmp_path / "swap_test.ps1"
    script_path.write_text("Write-Output 'ok'\n", encoding="utf-8-sig")

    fake_env = {
        "PATH": os.environ.get("PATH", ""),
        "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEI12345",
        "_PYI_PARENT_PROCESS_LEVEL": "1",
        "_PYI_ARCHIVE_FILE": r"C:\App\old.exe",
        "_MEIPASS2": r"C:\Temp\_MEI12345",
        "KEEP_ME": "yes",
    }
    cleaned = _build_clean_relaunch_env(fake_env)
    assert "KEEP_ME" in cleaned
    assert "_PYI_APPLICATION_HOME_DIR" not in cleaned
    assert "_PYI_PARENT_PROCESS_LEVEL" not in cleaned
    assert "_PYI_ARCHIVE_FILE" not in cleaned
    assert "_MEIPASS2" not in cleaned

    with (
        patch.object(sys, "platform", "win32"),
        patch.dict(os.environ, fake_env, clear=True),
        patch("src.app_updater.subprocess.Popen") as mock_popen,
    ):
        launch_windows_swap_helper(script_path)

    mock_popen.assert_called_once()
    kwargs = mock_popen.call_args.kwargs
    flags = kwargs["creationflags"]
    detached_flag = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    new_group_flag = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    no_window_flag = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    assert (flags & detached_flag) == 0
    assert (flags & new_group_flag) == new_group_flag
    assert (flags & no_window_flag) == no_window_flag

    passed_env = kwargs["env"]
    assert passed_env["KEEP_ME"] == "yes"
    assert "_PYI_APPLICATION_HOME_DIR" not in passed_env
    assert "_MEIPASS2" not in passed_env


def _case_launch_windows_swap_helper_actually_executes_ps1_on_windows(tmp_path: Path) -> None:
    """Windows 환경에서 모킹 없이 launch_windows_swap_helper가 .ps1 스크립트를 실제로 실행하는지 검증."""
    if sys.platform != "win32":
        return

    marker_file = tmp_path / "helper_executed.txt"
    script_path = tmp_path / "real_exec_check.ps1"
    escaped_marker = str(marker_file.resolve()).replace("'", "''")
    script_path.write_text(
        f"Set-Content -LiteralPath '{escaped_marker}' -Value 'EXECUTED_OK' -Encoding UTF8\n",
        encoding="utf-8-sig",
    )

    launch_windows_swap_helper(script_path)

    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if marker_file.exists() and marker_file.read_text(encoding="utf-8-sig").strip() == "EXECUTED_OK":
            break
        time.sleep(0.15)

    assert marker_file.exists(), "launch_windows_swap_helper가 PowerShell 스크립트를 실행하지 못했습니다."
    assert marker_file.read_text(encoding="utf-8-sig").strip() == "EXECUTED_OK"


def _case_standalone_bridge_launches_swap_helper_and_schedules_exit(tmp_path: Path) -> None:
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


def _case_main_api_delegates_to_bridge_without_touching_frontend(tmp_path: Path) -> None:
    api = Sims4ModUpdaterAPI(tmp_path)
    mock_window = MagicMock()
    api.set_window(mock_window)

    info = api.get_app_info()
    assert info["name"] == "심즈4 모드 자동 업데이터"
    assert info["version"].startswith("v")


def _case_zip_release_with_inner_exe_sha256_passes_and_selects_matching_exe(tmp_path: Path) -> None:
    """ZIP으로 배포되면서 release_hash.txt / 매니페스트에는 내부 .exe의 SHA-256만 기재된 경우 정상 검증·선택되는지 확인."""
    old_exe_bytes = b"MZ_OLD_V018_BINARY"
    new_exe_bytes = b"MZ_NEW_V019_BINARY_PAYLOAD"
    expected_exe_sha256 = hashlib.sha256(new_exe_bytes).hexdigest()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 실수로 구버전 .exe가 함께 포함되어 있어도 해시/버전이 일치하는 v0.1.9.exe를 정확히 선택해야 함
        zf.writestr("Sims4ModUpdater_v0.1.8.exe", old_exe_bytes)
        zf.writestr("Sims4ModUpdater_v0.1.9.exe", new_exe_bytes)
        zf.writestr(
            "release_hash.txt",
            f"파일명: Sims4ModUpdater_v0.1.9.exe\nSHA-256: {expected_exe_sha256}\n",
        )
    zip_bytes = buf.getvalue()
    assert hashlib.sha256(zip_bytes).hexdigest() != expected_exe_sha256

    updater = AppUpdater(current_version="0.1.8", temp_root_dir=tmp_path)
    info = updater.evaluate_manifest(
        {
            "version": "v0.1.9",
            "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims.4.Mod.Auto.Updater.zip",
            "file_size": len(zip_bytes),
            "sha256": expected_exe_sha256,
        }
    )

    with patch(
        "src.app_updater.safe_https_get",
        return_value=_FakeStreamResponse(zip_bytes),
    ):
        result = updater.download_and_verify_update(update_info=info)

    assert result["ok"] is True
    assert result["verified"] is True
    assert result["is_zip"] is True
    assert result["verified_target"] == "executable"
    assert result["sha256"] == expected_exe_sha256
    replacement_exe = Path(result["replacement_exe"])
    assert replacement_exe.name == "Sims4ModUpdater_v0.1.9.exe"
    assert replacement_exe.read_bytes() == new_exe_bytes


def _case_zip_release_with_tampered_inner_exe_blocks_and_cleans_staging(tmp_path: Path) -> None:
    """ZIP 자체 해시와 내부 .exe 해시가 모두 기대값과 다를 경우 즉시 차단되고 격리 폴더가 삭제되는지 확인."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Sims4ModUpdater_v0.1.9.exe", b"MZ_TAMPERED_INNER_EXE")
    zip_bytes = buf.getvalue()

    updater = AppUpdater(current_version="0.1.8", temp_root_dir=tmp_path)
    info = updater.evaluate_manifest(
        {
            "version": "0.1.9",
            "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims.4.Mod.Auto.Updater.zip",
            "file_size": len(zip_bytes),
            "sha256": "f" * 64,
        }
    )

    with patch(
        "src.app_updater.safe_https_get",
        return_value=_FakeStreamResponse(zip_bytes),
    ):
        with _assert_raises(AppUpdateIntegrityError):
            updater.download_and_verify_update(update_info=info)

    assert list(tmp_path.glob("update_*")) == []


def _case_github_releases_fallback_zip_asset_with_exe_release_hash_end_to_end(tmp_path: Path) -> None:
    """GitHub Releases에 Sims.4.Mod.Auto.Updater.zip + release_hash.txt(.exe 해시) 조합으로 게시된 경우 전체 업데이트 흐름 검증."""
    new_exe_bytes = b"MZ_GITHUB_RELEASE_V019_EXE"
    exe_sha256 = hashlib.sha256(new_exe_bytes).hexdigest()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Sims4ModUpdater_v0.1.9.exe", new_exe_bytes)
    zip_bytes = buf.getvalue()
    zip_sha256 = hashlib.sha256(zip_bytes).hexdigest()

    release_hash_txt = (
        "파일명: Sims4ModUpdater_v0.1.9.exe\n"
        "파일 크기: 18.92 MB\n"
        f"SHA-256: {exe_sha256}\n\n"
        "# sha256sum / PowerShell 검증 호환 형식\n"
        f"{exe_sha256} *Sims4ModUpdater_v0.1.9.exe\n"
    )

    github_release_json = {
        "tag_name": "v0.1.9",
        "body": "v0.1.9 업데이트 배포",
        "published_at": "2026-12-21T12:00:00Z",
        "assets": [
            {
                "name": "Sims.4.Mod.Auto.Updater.zip",
                "size": len(zip_bytes),
                "digest": f"sha256:{zip_sha256}",
                "browser_download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims.4.Mod.Auto.Updater.zip",
            },
            {
                "name": "release_hash.txt",
                "size": len(release_hash_txt.encode("utf-8")),
                "browser_download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/release_hash.txt",
            },
        ],
    }

    class _FakeJsonResp:
        def __init__(self, status_code: int, data: Any = None, text: str = "") -> None:
            self.status_code = status_code
            self._data = data
            self.text = text
            self.headers: Dict[str, str] = {}

        def json(self) -> Any:
            return self._data

    def _fake_https_get(url: str, **kwargs: Any) -> Any:
        if url.endswith("/update_manifest.json"):
            return _FakeJsonResp(404)
        if url.endswith("/releases/latest"):
            return _FakeJsonResp(200, data=github_release_json)
        if url.endswith("/release_hash.txt"):
            return _FakeJsonResp(200, text=release_hash_txt)
        if url.endswith("/Sims.4.Mod.Auto.Updater.zip"):
            return _FakeStreamResponse(zip_bytes)
        raise AssertionError(f"Unexpected URL: {url}")

    fake_current_exe = tmp_path / "Sims4ModUpdater_v0.1.8.exe"
    fake_current_exe.write_bytes(b"MZ_CURRENT_V018")

    bridge = AppUpdateBridgeAPI(
        current_version="0.1.8",
        temp_root_dir=tmp_path / "staging_root",
        target_executable=fake_current_exe,
        auto_exit_on_swap=False,
    )

    with (
        patch("src.app_updater.safe_https_get", side_effect=_fake_https_get),
        patch("src.app_updater.launch_windows_swap_helper") as mock_launch,
    ):
        check_res = bridge.check_app_update()
        assert check_res["ok"] is True
        assert check_res["has_update"] is True
        assert check_res["archive_sha256"] == zip_sha256
        assert check_res["exe_sha256"] == exe_sha256
        assert check_res["target_exe_name"] == "Sims4ModUpdater_v0.1.9.exe"

        apply_res = bridge.apply_app_update()

    assert apply_res["ok"] is True
    assert apply_res["verified_target"] == "archive+executable"
    assert apply_res["sha256"] == exe_sha256
    assert Path(apply_res["replacement_exe"]).name == "Sims4ModUpdater_v0.1.9.exe"
    mock_launch.assert_called_once()
    script_text = Path(apply_res["helper_script"]).read_text(encoding="utf-8-sig")
    assert "Sims4ModUpdater_v0.1.9.exe" in script_text


def _case_release_url_resolution_and_open_release_page(tmp_path: Path) -> None:
    updater = AppUpdater(current_version="0.1.8.2", temp_root_dir=tmp_path)

    # 1) 명시적 html_url 우선 사용
    res_explicit = updater.evaluate_manifest(
        {
            "version": "v0.1.9",
            "html_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/tag/v0.1.9",
            "download_url": "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/download/v0.1.9/Sims4ModUpdater_v0.1.9.exe",
            "release_notes": "긴 릴리즈 로그",
        }
    )
    assert res_explicit["release_url"] == "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/tag/v0.1.9"

    # 2) release_url 미지정 시 download_url에서 /releases/tag/<tag> 유추
    res_inferred = updater.evaluate_manifest(
        {
            "version": "v0.2.0",
            "download_url": "https://github.com/CustomOwner/CustomRepo/releases/download/v0.2.0/app.exe",
        }
    )
    assert res_inferred["release_url"] == "https://github.com/CustomOwner/CustomRepo/releases/tag/v0.2.0"

    # 3) open_release_page 보안 검증 및 브라우저 열기
    bridge = AppUpdateBridgeAPI(current_version="0.1.8.2", temp_root_dir=tmp_path)
    bridge.updater._last_check_result = res_explicit

    with patch("src.app_updater.webbrowser.open") as mock_open:
        ok_res = bridge.open_release_page()
        assert ok_res["ok"] is True
        assert ok_res["release_url"] == "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/tag/v0.1.9"
        mock_open.assert_called_once_with(
            "https://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/tag/v0.1.9"
        )

    with patch("src.app_updater.webbrowser.open") as mock_open:
        bad_host = bridge.open_release_page("https://evil.example.com/releases/tag/v0.1.9")
        assert bad_host["ok"] is False
        mock_open.assert_not_called()

    with patch("src.app_updater.webbrowser.open") as mock_open:
        bad_scheme = bridge.open_release_page("http://github.com/Byeoldomi/Sims-4-Mod-Auto-Updater/releases/tag/v0.1.9")
        assert bad_scheme["ok"] is False
        mock_open.assert_not_called()


def _case_update_tab_ui_shows_release_log_button_and_hides_inline_notes(_tmp_path: Path) -> None:
    root_dir = Path(__file__).resolve().parent.parent
    index_html = (root_dir / "ui" / "index.html").read_text(encoding="utf-8")
    app_js = (root_dir / "ui" / "app.js").read_text(encoding="utf-8")

    status_text_idx = index_html.index('id="app-update-status-text"')
    release_btn_idx = index_html.index('id="btn-view-release-log"')
    subtext_idx = index_html.index('id="app-update-subtext"')
    assert status_text_idx < release_btn_idx < subtext_idx
    assert "릴리즈 로그 보기" in index_html

    assert "detailLines.push(String(res.release_notes)" not in app_js
    assert "open_app_release_page" in app_js
    assert "v0.1.8.2" in index_html


class AppUpdaterUnittestBridge(unittest.TestCase):
    """pytest가 설치되지 않은 가상환경(.venv)의 표준 unittest discover에서도
    모든 자동 업데이트 테스트가 누락 없이 실행되도록 연결하는 표준 테스트 스위트."""

    def _run_with_tmp_path(self, fn) -> None:
        with tempfile.TemporaryDirectory() as td:
            fn(Path(td))

    def test_semver_comparison_and_manifest_fields(self) -> None:
        self._run_with_tmp_path(_case_semver_comparison_and_manifest_fields)

    def test_network_timeout_and_rate_limit_status_codes(self) -> None:
        self._run_with_tmp_path(_case_network_timeout_and_rate_limit_status_codes)

    def test_chunked_download_and_sha256_verification_success(self) -> None:
        self._run_with_tmp_path(_case_chunked_download_and_sha256_verification_success)

    def test_sha256_mismatch_blocks_and_cleans_staging(self) -> None:
        self._run_with_tmp_path(_case_sha256_mismatch_blocks_and_cleans_staging)

    def test_zip_download_and_safe_extraction(self) -> None:
        self._run_with_tmp_path(_case_zip_download_and_safe_extraction)

    def test_zip_slip_attack_is_blocked(self) -> None:
        for malicious_entry in MALICIOUS_ZIP_SLIP_ENTRIES:
            with self.subTest(malicious_entry=malicious_entry):
                with tempfile.TemporaryDirectory() as td:
                    _check_zip_slip_blocked(Path(td), malicious_entry)

    def test_generate_windows_swap_script_contains_pid_backup_rollback_relaunch(self) -> None:
        self._run_with_tmp_path(_case_generate_windows_swap_script_contains_pid_backup_rollback_relaunch)

    def test_launch_windows_swap_helper_uses_safe_flags_and_strips_pyi_env(self) -> None:
        self._run_with_tmp_path(_case_launch_windows_swap_helper_uses_safe_flags_and_strips_pyi_env)

    def test_launch_windows_swap_helper_actually_executes_ps1_on_windows(self) -> None:
        self._run_with_tmp_path(_case_launch_windows_swap_helper_actually_executes_ps1_on_windows)

    def test_standalone_bridge_launches_swap_helper_and_schedules_exit(self) -> None:
        self._run_with_tmp_path(_case_standalone_bridge_launches_swap_helper_and_schedules_exit)

    def test_main_api_delegates_to_bridge_without_touching_frontend(self) -> None:
        self._run_with_tmp_path(_case_main_api_delegates_to_bridge_without_touching_frontend)

    def test_zip_release_with_inner_exe_sha256_passes_and_selects_matching_exe(self) -> None:
        self._run_with_tmp_path(_case_zip_release_with_inner_exe_sha256_passes_and_selects_matching_exe)

    def test_zip_release_with_tampered_inner_exe_blocks_and_cleans_staging(self) -> None:
        self._run_with_tmp_path(_case_zip_release_with_tampered_inner_exe_blocks_and_cleans_staging)

    def test_github_releases_fallback_zip_asset_with_exe_release_hash_end_to_end(self) -> None:
        self._run_with_tmp_path(_case_github_releases_fallback_zip_asset_with_exe_release_hash_end_to_end)

    def test_release_url_resolution_and_open_release_page(self) -> None:
        self._run_with_tmp_path(_case_release_url_resolution_and_open_release_page)

    def test_update_tab_ui_shows_release_log_button_and_hides_inline_notes(self) -> None:
        self._run_with_tmp_path(_case_update_tab_ui_shows_release_log_button_and_hides_inline_notes)


if __name__ == "__main__":
    unittest.main()
