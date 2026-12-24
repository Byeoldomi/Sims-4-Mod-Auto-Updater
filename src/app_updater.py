"""심즈 4 모드 자동 업데이터 - 프로그램 자체 자동 업데이트 백엔드 모듈.

주요 기능:
1. 현재 앱 버전과 원격 매니페스트(update_manifest.json 또는 GitHub Releases) 버전을
   시맨틱 버저닝(Semantic Versioning, packaging.version.Version)으로 비교
2. 업데이트 여부, 릴리스 노트, 파일 크기, 필수 업데이트 여부 및 필수 업데이트 크기 반환
3. Windows 임시 폴더(%TEMP%) 내부의 격리된 스테이징 디렉터리에 청크 단위 스트리밍 다운로드
4. pywebview 프론트엔드 브리지로 실시간 다운로드·검증·압축 해제 진행률 전달
5. 다운로드 완료 후 SHA-256 해시값(hmac.compare_digest)으로 파일 위변조 검증
6. ZIP 파일인 경우 다중 계층 Zip Slip(상위 경로 이탈) 및 Zip Bomb 방어 로직을 적용해 안전 압축 해제
7. Windows 실행 중인 .exe 덮어쓰기 제한 우회를 위한 PowerShell(.ps1) 헬퍼 스크립트 생성·실행
   (PID 종료 대기 → .bak 백업 → 새 파일 교체 → 실패 시 자동 롤백 → 재실행 → 임시 파일 정리)
8. 기존 프론트엔드에 영향 없이 pywebview js_api에 바로 등록 가능한 독립 클래스(AppUpdateBridgeAPI) 제공
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
from packaging.version import InvalidVersion, Version

from src.utils import (
    DEFAULT_DOWNLOAD_TIMEOUT,
    MAX_DOWNLOAD_BYTES,
    MAX_STREAM_ELAPSED_SECONDS,
    MAX_ZIP_ENTRIES,
    MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES,
    NetworkSecurityError,
    ZipSlipSecurityError,
    is_safe_subpath,
    log_security_warning,
    safe_https_get,
    validate_https_url,
)

APP_NAME = "심즈4 모드 자동 업데이터"
APP_VERSION = "0.1.8.2"
APP_PLATFORM = "Windows 데스크톱 앱"
APP_DESCRIPTION = "심즈 4 모드 버전 조회 · 백업 · 자동 업데이트"
APP_CHANNEL = "GitHub Releases 공식 배포"

DEFAULT_GITHUB_REPO = "Byeoldomi/Sims-4-Mod-Auto-Updater"
DEFAULT_MANIFEST_URL = (
    f"https://raw.githubusercontent.com/{DEFAULT_GITHUB_REPO}/main/update_manifest.json"
)
DEFAULT_GITHUB_RELEASES_API_URL = (
    f"https://api.github.com/repos/{DEFAULT_GITHUB_REPO}/releases/latest"
)

DOWNLOAD_CHUNK_SIZE = 64 * 1024  # 64 KiB 청크 단위 스트리밍 다운로드
EXTRACT_CHUNK_SIZE = 64 * 1024   # 64 KiB 청크 단위 안전 압축 해제
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
SHA256_EXTRACT_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
SHA256SUM_LINE_RE = re.compile(
    r"^\s*[`'\"\s]*([0-9a-fA-F]{64})[`'\"\s]+\*?([^\r\n`'\"<>|?*]+\.(?:exe|zip))[`'\"\s]*$",
    re.IGNORECASE,
)
HASH_FILENAME_LABEL_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:파일명|file\s*name|filename|file)\s*:\s*[`'\"]?([^\r\n`'\"]+\.(?:exe|zip))[`'\"]?\s*$",
    re.IGNORECASE,
)
HASH_VALUE_LABEL_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:sha-?256|checksum|해시)\s*:\s*[`'\"]?([0-9a-fA-F]{64})[`'\"]?\s*$",
    re.IGNORECASE,
)
INLINE_FILE_NAME_RE = re.compile(r"([A-Za-z0-9._-]+\.(?:exe|zip))", re.IGNORECASE)
EXE_VERSION_EXTRACT_RE = re.compile(r"(?:^|[_.\-\s])[vV]?(\d+\.\d+(?:\.\d+)*)")

ProgressCallback = Callable[[Dict[str, Any]], None]


class UpdateStatusCode:
    """프론트엔드 응답용 표준 상태 코드 상수."""

    UPDATE_AVAILABLE = "UPDATE_AVAILABLE"
    UP_TO_DATE = "UP_TO_DATE"
    UPDATE_INSTALLING = "UPDATE_INSTALLING"
    UPDATE_READY_SOURCE_MODE = "UPDATE_READY_SOURCE_MODE"
    UPDATE_IN_PROGRESS = "UPDATE_IN_PROGRESS"
    NETWORK_TIMEOUT = "NETWORK_TIMEOUT"
    NETWORK_ERROR = "NETWORK_ERROR"
    API_RATE_LIMITED = "API_RATE_LIMITED"
    MANIFEST_NOT_FOUND = "MANIFEST_NOT_FOUND"
    MANIFEST_INVALID = "MANIFEST_INVALID"
    SSL_OR_URL_SECURITY_ERROR = "SSL_OR_URL_SECURITY_ERROR"
    INTEGRITY_CHECK_FAILED = "INTEGRITY_CHECK_FAILED"
    ZIP_SLIP_BLOCKED = "ZIP_SLIP_BLOCKED"
    HELPER_LAUNCH_FAILED = "HELPER_LAUNCH_FAILED"
    UNKNOWN_ERROR = "UNKNOWN_ERROR"


class AppUpdateError(RuntimeError):
    """프로그램 자동 업데이트 과정에서 발생하는 기본 예외."""

    def __init__(
        self,
        message: str,
        *,
        status_code: str = UpdateStatusCode.UNKNOWN_ERROR,
        http_status: Optional[int] = None,
        retry_after: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.http_status = http_status
        self.retry_after = retry_after


class AppUpdateIntegrityError(AppUpdateError):
    """SHA-256 해시 검증 실패 또는 해시 누락 시 발생하는 무결성 보안 예외."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=UpdateStatusCode.INTEGRITY_CHECK_FAILED)


def normalize_version_string(raw_version: Any) -> str:
    """버전 문자열에서 앞쪽 'v'/'V' 접두사와 공백을 제거해 정규화합니다."""
    cleaned = str(raw_version or "").strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:].strip()
    return cleaned


def format_version_tag(raw_version: Any) -> str:
    """화면 표시용 'vX.Y.Z' 형식 문자열로 반환합니다."""
    norm = normalize_version_string(raw_version)
    return f"v{norm}" if norm else f"v{APP_VERSION}"


def _resolve_release_page_url(
    raw_url: Any = "",
    download_url: Any = "",
    tag_name: Any = "",
) -> str:
    """릴리스 페이지 URL을 우선순위에 따라 해석합니다.
    1) 명시적 release_url / html_url
    2) GitHub download_url에서 /releases/tag/<tag> 유추
    3) 기본 GitHub 저장소의 /releases/tag/<tag> 폴백
    """
    explicit = str(raw_url or "").strip()
    if explicit:
        return explicit

    dl = str(download_url or "").strip()
    if dl:
        parsed = urlparse(dl)
        host = (parsed.hostname or "").lower()
        if host in ("github.com", "www.github.com"):
            match = re.match(r"^/([^/]+/[^/]+)/releases/download/([^/]+)/", parsed.path or "")
            if match:
                repo_slug, dl_tag = match.group(1), match.group(2)
                return f"https://github.com/{repo_slug}/releases/tag/{dl_tag}"

    tag = str(tag_name or "").strip()
    if tag:
        if not tag.lower().startswith("v") and re.match(r"^\d+\.\d+", tag):
            tag = f"v{tag}"
        return f"https://github.com/{DEFAULT_GITHUB_REPO}/releases/tag/{tag}"

    return f"https://github.com/{DEFAULT_GITHUB_REPO}/releases"


def parse_semantic_version(raw_version: Any) -> Version:
    """시맨틱 버저닝 문자열을 packaging.version.Version 객체로 파싱합니다."""
    norm = normalize_version_string(raw_version)
    if not norm:
        raise ValueError("버전 문자열이 비어 있습니다.")
    try:
        return Version(norm)
    except InvalidVersion as exc:
        raise ValueError(f"유효하지 않은 시맨틱 버전 형식입니다: {raw_version!r}") from exc


def format_file_size(size_bytes: int) -> str:
    """바이트 단위 파일 크기를 사람이 읽기 쉬운 문자열(KB/MB/GB)로 변환합니다."""
    size = max(0, int(size_bytes or 0))
    if size == 0:
        return "0 B"
    units = ("B", "KB", "MB", "GB")
    value = float(size)
    unit_idx = 0
    while value >= 1024.0 and unit_idx < len(units) - 1:
        value /= 1024.0
        unit_idx += 1
    if unit_idx == 0:
        return f"{int(value)} B"
    return f"{value:.2f} {units[unit_idx]}"


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        parsed = int(value)
        return parsed if parsed >= 0 else default
    except (TypeError, ValueError):
        return default


def _safe_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "y"):
            return True
        if low in ("false", "0", "no", "n"):
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _sanitize_download_filename(raw_name: str, fallback: str = "Sims4ModUpdater_update.bin") -> str:
    """다운로드 파일명에서 경로 구분자나 위험 문자를 제거하고 순수 파일명만 추출합니다."""
    candidate = str(raw_name or "").strip().replace("\\", "/")
    candidate = candidate.split("/")[-1].strip()
    candidate = re.sub(r'[<>:"|?*\x00-\x1f]', "_", candidate)
    if not candidate or candidate in (".", ".."):
        return fallback
    return candidate


def _infer_filename_from_url(url: str, fallback: str = "Sims4ModUpdater_update.exe") -> str:
    parsed = urlparse(str(url or "").strip())
    leaf = Path(parsed.path).name
    return _sanitize_download_filename(leaf, fallback=fallback)


def _extract_retry_after_seconds(headers: Any) -> Optional[int]:
    """HTTP 응답 헤더(Retry-After 또는 X-RateLimit-Reset)에서 재시도 대기 시간(초)을 추출합니다."""
    if not headers:
        return None
    retry_after = headers.get("Retry-After")
    if retry_after is not None:
        sec = _safe_int(retry_after, -1)
        if sec >= 0:
            return sec
    reset_ts = headers.get("X-RateLimit-Reset")
    if reset_ts is not None:
        reset_int = _safe_int(reset_ts, -1)
        if reset_int > 0:
            return max(1, int(reset_int - time.time()))
    return None


def _is_rate_limited_response(resp: Any) -> bool:
    """HTTP 429 또는 GitHub API 403 요청 제한(X-RateLimit-Remaining: 0) 여부를 판별합니다."""
    status_code = getattr(resp, "status_code", 0)
    if status_code == 429:
        return True
    if status_code == 403:
        headers = getattr(resp, "headers", None) or {}
        if str(headers.get("X-RateLimit-Remaining", "")).strip() == "0":
            return True
        try:
            body_low = str(getattr(resp, "text", "") or "").lower()
            if "rate limit" in body_low:
                return True
        except Exception:
            pass
    return False


def compute_file_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """대용량 파일도 메모리 부담 없이 청크 단위로 SHA-256 해시값을 계산합니다."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower()


def verify_file_sha256(file_path: Path, expected_sha256: str) -> str:
    """다운로드된 파일의 SHA-256 해시값을 기대값과 상수 시간 비교(hmac.compare_digest)로 검증합니다."""
    expected_clean = str(expected_sha256 or "").strip().lower()
    if not SHA256_HEX_RE.match(expected_clean):
        log_security_warning(
            f"[AppUpdater] 유효하지 않거나 누락된 SHA-256 해시값으로 업데이트 검증 차단: {file_path.name}"
        )
        raise AppUpdateIntegrityError(
            "원격 매니페스트에 유효한 SHA-256 무결성 해시값이 없어 업데이트를 중단했습니다."
        )

    if not file_path.exists() or not file_path.is_file():
        raise AppUpdateIntegrityError(f"검증할 다운로드 파일을 찾을 수 없습니다: {file_path}")

    actual_sha256 = compute_file_sha256(file_path)
    if not hmac.compare_digest(actual_sha256, expected_clean):
        log_security_warning(
            f"[AppUpdater] SHA-256 위변조 의심 감지 (파일: {file_path.name}, "
            f"기대: {expected_clean}, 실제: {actual_sha256})"
        )
        raise AppUpdateIntegrityError(
            "다운로드된 파일의 SHA-256 해시값이 일치하지 않아 위변조 방지를 위해 업데이트를 중단했습니다."
        )

    return actual_sha256


def _validate_zip_member_path(raw_name: str, extract_dir: Path) -> Path:
    """단일 ZIP 엔트리 경로에 대해 Zip Slip(상위 경로 이탈/절대경로/드라이브 문자) 방어 검증을 수행합니다."""
    if not raw_name or "\x00" in raw_name:
        raise ZipSlipSecurityError(f"ZIP 내부에 비정상(NUL/빈 이름) 경로가 감지되었습니다: {raw_name!r}")

    normalized_posix = raw_name.replace("\\", "/")

    if normalized_posix.startswith("/") or normalized_posix.startswith("//"):
        raise ZipSlipSecurityError(f"ZIP 내부에 절대 경로 엔트리가 감지되었습니다: {raw_name!r}")

    win_path = PureWindowsPath(raw_name)
    posix_path = PurePosixPath(normalized_posix)

    if win_path.is_absolute() or posix_path.is_absolute() or bool(win_path.drive):
        raise ZipSlipSecurityError(f"ZIP 내부에 드라이브/절대 경로 엔트리가 감지되었습니다: {raw_name!r}")

    for part in posix_path.parts:
        if part in ("..",) or ":" in part:
            raise ZipSlipSecurityError(f"ZIP 내부에 상위 경로 이탈(Zip Slip) 시도가 감지되었습니다: {raw_name!r}")

    for part in win_path.parts:
        if part in ("..",) or ":" in part:
            raise ZipSlipSecurityError(f"ZIP 내부에 상위 경로 이탈(Zip Slip) 시도가 감지되었습니다: {raw_name!r}")

    target_path = (extract_dir / Path(*posix_path.parts)).resolve()
    if not is_safe_subpath(target_path, extract_dir):
        raise ZipSlipSecurityError(
            f"ZIP 압축 해제 대상 경로가 격리 폴더 범위를 벗어났습니다: {raw_name!r}"
        )

    return target_path


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    """ZIP 엔트리가 유닉스 심볼릭 링크(S_IFLNK)인지 판별합니다."""
    mode = (info.external_attr >> 16) & 0o170000
    return mode == stat.S_IFLNK


def safe_extract_update_zip(
    zip_path: Path,
    extract_dir: Path,
    progress_callback: Optional[ProgressCallback] = None,
) -> List[Path]:
    """업데이트용 ZIP 아카이브에 Zip Slip 및 Zip Bomb 방어를 적용하여 격리 폴더에 안전하게 압축 해제합니다."""
    extract_dir = extract_dir.resolve()
    extract_dir.mkdir(parents=True, exist_ok=True)
    extracted_files: List[Path] = []

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ZipSlipSecurityError(
                    f"ZIP 내부 항목 수({len(infos)}개)가 허용 한도({MAX_ZIP_ENTRIES}개)를 초과했습니다."
                )

            declared_total_bytes = sum(max(0, int(info.file_size)) for info in infos)
            if declared_total_bytes > MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES:
                raise ZipSlipSecurityError(
                    "ZIP 압축 해제 총 용량이 보안 허용 한도(Zip Bomb 방어)를 초과했습니다."
                )

            # 1단계: 모든 엔트리 헤더 선행 검증 (단 하나라도 위반 시 아무 파일도 추출하지 않고 즉시 차단)
            validated_entries: List[Tuple[zipfile.ZipInfo, Path]] = []
            for info in infos:
                if _is_zip_symlink(info):
                    raise ZipSlipSecurityError(
                        f"ZIP 내부에 허용되지 않는 심볼릭 링크가 감지되었습니다: {info.filename!r}"
                    )
                target_path = _validate_zip_member_path(info.filename, extract_dir)
                validated_entries.append((info, target_path))

            # 2단계: 청크 단위 스트리밍 추출 (실제 해제 바이트 누적 감시)
            actual_total_bytes = 0
            total_entries = max(len(validated_entries), 1)
            for idx, (info, target_path) in enumerate(validated_entries, start=1):
                if info.is_dir() or info.filename.endswith(("/", "\\")):
                    target_path.mkdir(parents=True, exist_ok=True)
                    continue

                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_stream, open(target_path, "wb") as dst_stream:
                    while True:
                        chunk = src_stream.read(EXTRACT_CHUNK_SIZE)
                        if not chunk:
                            break
                        actual_total_bytes += len(chunk)
                        if actual_total_bytes > MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES:
                            raise ZipSlipSecurityError(
                                "ZIP 실제 압축 해제 용량이 보안 허용 한도(Zip Bomb 방어)를 초과했습니다."
                            )
                        dst_stream.write(chunk)

                extracted_files.append(target_path)

                if progress_callback is not None:
                    extract_pct = 92 + int(round((idx / total_entries) * 7))
                    progress_callback(
                        {
                            "stage": "extracting",
                            "percent": min(99, extract_pct),
                            "message": f"업데이트 파일 압축 해제 중... ({idx}/{total_entries})",
                        }
                    )
    except ZipSlipSecurityError as exc:
        log_security_warning(f"[AppUpdater] Zip Slip / 아카이브 보안 차단: {exc}")
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise
    except zipfile.BadZipFile as exc:
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise AppUpdateError(
            f"손상되었거나 유효하지 않은 ZIP 파일입니다: {exc}",
            status_code=UpdateStatusCode.MANIFEST_INVALID,
        ) from exc
    except Exception:
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise

    return extracted_files


def _ps_single_quote(value: str) -> str:
    """PowerShell 단일 따옴표 리터럴 이스케이프(' -> '')."""
    return "'" + str(value).replace("'", "''") + "'"


def _extract_version_from_filename(file_name: str) -> Optional[Version]:
    """파일명(예: Sims4ModUpdater_v0.1.9.exe)에서 시맨틱 버전 객체를 추출합니다."""
    stem = Path(str(file_name or "")).stem
    matches = EXE_VERSION_EXTRACT_RE.findall(stem)
    for raw_ver in reversed(matches):
        try:
            return Version(raw_ver)
        except InvalidVersion:
            continue
    return None


def _parse_hash_text_metadata(text: str) -> Dict[str, Any]:
    """release_hash.txt, checksum.txt 또는 GitHub 릴리스 본문에서 파일명별 SHA-256 해시 매핑을 추출합니다."""
    by_filename: Dict[str, Tuple[str, str]] = {}
    exe_hashes: List[Tuple[str, str]] = []
    zip_hashes: List[Tuple[str, str]] = []
    raw_hashes: List[str] = []

    def _record_file_hash(raw_fname: str, raw_hash: str) -> None:
        clean_fn = _sanitize_download_filename(raw_fname, fallback="")
        h_low = str(raw_hash or "").strip().lower()
        if not clean_fn or not SHA256_HEX_RE.match(h_low):
            return
        fn_low = clean_fn.lower()
        if fn_low not in by_filename:
            by_filename[fn_low] = (clean_fn, h_low)
            if fn_low.endswith(".exe"):
                exe_hashes.append((clean_fn, h_low))
            elif fn_low.endswith(".zip"):
                zip_hashes.append((clean_fn, h_low))

    pending_filename = ""
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m_sum = SHA256SUM_LINE_RE.match(line)
        if m_sum:
            _record_file_hash(m_sum.group(2), m_sum.group(1))
            pending_filename = ""
        else:
            m_fn = HASH_FILENAME_LABEL_RE.match(line)
            if m_fn:
                pending_filename = m_fn.group(1).strip()
            else:
                m_val = HASH_VALUE_LABEL_RE.match(line)
                if m_val and pending_filename:
                    _record_file_hash(pending_filename, m_val.group(1))
                    pending_filename = ""
                else:
                    inline_hashes = SHA256_EXTRACT_RE.findall(line)
                    inline_files = INLINE_FILE_NAME_RE.findall(line)
                    if len(inline_hashes) == 1 and len(inline_files) == 1:
                        _record_file_hash(inline_files[0], inline_hashes[0])
                        pending_filename = ""

        for h_match in SHA256_EXTRACT_RE.findall(line):
            h_low = h_match.lower()
            if h_low not in raw_hashes:
                raw_hashes.append(h_low)

    return {
        "by_filename": by_filename,
        "exe_hashes": exe_hashes,
        "zip_hashes": zip_hashes,
        "raw_hashes": raw_hashes,
    }


def _merge_hash_metadata(primary: Dict[str, Any], secondary: Dict[str, Any]) -> Dict[str, Any]:
    """우선순위가 높은 해시 메타데이터(release_hash.txt 등)에 보조 메타데이터(릴리스 본문 등)를 병합합니다."""
    by_filename: Dict[str, Tuple[str, str]] = dict(primary.get("by_filename") or {})
    exe_hashes: List[Tuple[str, str]] = list(primary.get("exe_hashes") or [])
    zip_hashes: List[Tuple[str, str]] = list(primary.get("zip_hashes") or [])
    raw_hashes: List[str] = list(primary.get("raw_hashes") or [])

    for fn_low, pair in (secondary.get("by_filename") or {}).items():
        if fn_low not in by_filename:
            by_filename[fn_low] = pair
            if fn_low.endswith(".exe"):
                exe_hashes.append(pair)
            elif fn_low.endswith(".zip"):
                zip_hashes.append(pair)

    for h_low in secondary.get("raw_hashes") or []:
        if h_low not in raw_hashes:
            raw_hashes.append(h_low)

    return {
        "by_filename": by_filename,
        "exe_hashes": exe_hashes,
        "zip_hashes": zip_hashes,
        "raw_hashes": raw_hashes,
    }


def _extract_github_asset_digest_sha256(asset: Optional[Dict[str, Any]]) -> str:
    """GitHub Releases API 에셋 객체의 digest 필드('sha256:<64hex>')에서 SHA-256 해시를 추출합니다."""
    if not isinstance(asset, dict):
        return ""
    raw_digest = str(asset.get("digest") or "").strip().lower()
    if raw_digest.startswith("sha256:"):
        candidate = raw_digest.split(":", 1)[1].strip()
        if SHA256_HEX_RE.match(candidate):
            return candidate
    return ""


def resolve_replacement_executable(
    downloaded_path: Path,
    extracted_files: List[str],
    *,
    expected_version: str = "",
    expected_sha256: str = "",
    expected_file_name: str = "",
) -> Path:
    """다운로드된 파일(.exe) 또는 ZIP 압축 해제 결과에서 교체할 실행 파일(.exe)을 선택합니다."""
    if (
        downloaded_path.suffix.lower() == ".exe"
        and downloaded_path.is_file()
        and not downloaded_path.is_symlink()
    ):
        return downloaded_path.resolve()

    exe_candidates = [
        Path(p).resolve()
        for p in extracted_files
        if Path(p).suffix.lower() == ".exe"
        and Path(p).is_file()
        and not Path(p).is_symlink()
    ]
    if not exe_candidates:
        raise AppUpdateError(
            "업데이트 패키지에서 교체할 Windows 실행 파일(.exe)을 찾을 수 없습니다.",
            status_code=UpdateStatusCode.MANIFEST_INVALID,
        )

    expected_hash_clean = str(expected_sha256 or "").strip().lower()
    if SHA256_HEX_RE.match(expected_hash_clean):
        for candidate in exe_candidates:
            if hmac.compare_digest(compute_file_sha256(candidate), expected_hash_clean):
                return candidate

    expected_ver_obj: Optional[Version] = None
    if str(expected_version or "").strip():
        try:
            expected_ver_obj = parse_semantic_version(expected_version)
        except ValueError:
            expected_ver_obj = None

    clean_expected_fn = _sanitize_download_filename(expected_file_name, fallback="")
    expected_fn_low = clean_expected_fn.lower() if clean_expected_fn.lower().endswith(".exe") else ""

    def _candidate_sort_key(cand: Path) -> Tuple[int, int, int, Version, int]:
        name_low = cand.name.lower()
        cand_ver = _extract_version_from_filename(cand.name)
        exact_name_match = 1 if (expected_fn_low and name_low == expected_fn_low) else 0
        exact_ver_match = (
            1
            if (expected_ver_obj is not None and cand_ver is not None and cand_ver == expected_ver_obj)
            else 0
        )
        prefix_match = 1 if name_low.startswith("sims4modupdater") else 0
        effective_ver = cand_ver if cand_ver is not None else Version("0")
        shallow_depth = -len(cand.parts)
        return (exact_name_match, exact_ver_match, prefix_match, effective_ver, shallow_depth)

    exe_candidates.sort(key=_candidate_sort_key, reverse=True)
    return exe_candidates[0]


def generate_windows_swap_script(
    *,
    old_pid: int,
    target_exe: Path,
    new_exe: Path,
    staging_dir: Path,
    script_dir: Path,
    wait_timeout_sec: int = 30,
) -> Path:
    """Windows 실행 중인 .exe 덮어쓰기 제한 우회용 PowerShell(.ps1) 헬퍼 스크립트를 생성합니다.

    수행 순서:
    1. 기존 앱 PID 종료 대기 및 파일 잠금 해제 대기
    2. 기존 실행 파일을 '<원본>.bak'으로 백업
    3. 새 실행 파일로 교체 및 크기 검증
    4. 권한 부족/백신 오진 등으로 실패 시 '.bak' 백업을 원본 경로로 자동 롤백 후 기존 앱 재실행
    5. 성공 시 새 앱 재실행, .bak 및 격리 임시 폴더 정리, 헬퍼 스크립트 자체 삭제
    """
    script_dir.mkdir(parents=True, exist_ok=True)
    script_path = (script_dir / f"apply_update_{uuid.uuid4().hex[:8]}.ps1").resolve()
    backup_exe = Path(f"{target_exe}.bak")
    error_log = (script_dir / "last_update_error.log").resolve()

    script_content = f"""$ErrorActionPreference = 'Stop'

$OldPid = {int(old_pid)}
$TargetExe = {_ps_single_quote(str(target_exe.resolve()))}
$TargetDir = Split-Path -Parent $TargetExe
$BackupExe = {_ps_single_quote(str(backup_exe.resolve()))}
$NewExe = {_ps_single_quote(str(new_exe.resolve()))}
$StagingDir = {_ps_single_quote(str(staging_dir.resolve()))}
$ErrorLog = {_ps_single_quote(str(error_log))}
$SelfScript = $MyInvocation.MyCommand.Path
$MaxWaitSec = {max(5, int(wait_timeout_sec))}

function Write-UpdateErrorLog([string]$Message) {{
    try {{
        $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        Add-Content -LiteralPath $ErrorLog -Value "[$ts] $Message" -Encoding UTF8
    }} catch {{}}
}}

# 1. 기존 앱 PID 종료 대기
$deadline = (Get-Date).AddSeconds($MaxWaitSec)
while ((Get-Date) -lt $deadline) {{
    $proc = Get-Process -Id $OldPid -ErrorAction SilentlyContinue
    if ($null -eq $proc) {{ break }}
    Start-Sleep -Milliseconds 250
}}

# 파일 핸들 해제 추가 대기 (최대 15초 — PyInstaller onefile 부트로더 정리 대기 포함)
for ($i = 0; $i -lt 60; $i++) {{
    if (-not (Test-Path -LiteralPath $TargetExe)) {{ break }}
    try {{
        $fs = [System.IO.File]::Open($TargetExe, 'Open', 'ReadWrite', 'None')
        $fs.Close()
        break
    }} catch {{
        Start-Sleep -Milliseconds 250
    }}
}}

$backupCreated = $false
$replacedOk = $false

try {{
    if (-not (Test-Path -LiteralPath $NewExe)) {{
        throw "새 업데이트 실행 파일을 찾을 수 없습니다: $NewExe"
    }}

    # 2. 기존 실행 파일 .bak 백업
    if (Test-Path -LiteralPath $BackupExe) {{
        Remove-Item -LiteralPath $BackupExe -Force -ErrorAction Stop
    }}
    if (Test-Path -LiteralPath $TargetExe) {{
        Move-Item -LiteralPath $TargetExe -Destination $BackupExe -Force -ErrorAction Stop
        $backupCreated = $true
    }}

    # 3. 새 실행 파일로 교체
    Copy-Item -LiteralPath $NewExe -Destination $TargetExe -Force -ErrorAction Stop

    # 교체 결과 무결성(존재 여부 및 크기 > 0) 확인
    $newInfo = Get-Item -LiteralPath $TargetExe -ErrorAction Stop
    if ($newInfo.Length -le 0) {{
        throw "교체된 실행 파일 크기가 0 바이트입니다."
    }}
    $replacedOk = $true
}} catch {{
    $errMsg = $_.Exception.Message
    Write-UpdateErrorLog "파일 교체 실패 (권한 문제 또는 백신 차단 가능성): $errMsg"

    # 4. 실패 시 .bak 백업 파일을 원본으로 자동 롤백
    if ($backupCreated -and (Test-Path -LiteralPath $BackupExe)) {{
        try {{
            if (Test-Path -LiteralPath $TargetExe) {{
                Remove-Item -LiteralPath $TargetExe -Force -ErrorAction SilentlyContinue
            }}
            Move-Item -LiteralPath $BackupExe -Destination $TargetExe -Force -ErrorAction Stop
            Write-UpdateErrorLog "백업 파일(.bak)을 원본 실행 파일로 복구했습니다."
        }} catch {{
            Write-UpdateErrorLog "롤백 중 추가 오류 발생: $($_.Exception.Message)"
        }}
    }}
}}

# 5. 앱 재실행 (성공 시 새 버전, 롤백 시 복구된 기존 버전)
# 구버전 PyInstaller 부트로더 환경 변수가 새 프로세스로 상속되지 않도록 제거
try {{
    Get-ChildItem Env: -ErrorAction SilentlyContinue |
        Where-Object {{ $_.Name -like '_PYI_*' -or $_.Name -like '_MEIPASS*' }} |
        ForEach-Object {{ Remove-Item -LiteralPath ("Env:" + $_.Name) -ErrorAction SilentlyContinue }}
}} catch {{}}

try {{
    if (Test-Path -LiteralPath $TargetExe) {{
        Start-Process -FilePath $TargetExe -WorkingDirectory $TargetDir
    }}
}} catch {{
    Write-UpdateErrorLog "앱 재실행 실패: $($_.Exception.Message)"
}}

# 6. 성공 시 .bak 정리 및 격리 임시 파일·스크립트 정리
if ($replacedOk -and (Test-Path -LiteralPath $BackupExe)) {{
    Remove-Item -LiteralPath $BackupExe -Force -ErrorAction SilentlyContinue
}}
if (Test-Path -LiteralPath $StagingDir) {{
    Remove-Item -LiteralPath $StagingDir -Recurse -Force -ErrorAction SilentlyContinue
}}
if ($SelfScript -and (Test-Path -LiteralPath $SelfScript)) {{
    Remove-Item -LiteralPath $SelfScript -Force -ErrorAction SilentlyContinue
}}
"""

    # Windows PowerShell 5.1에서 한글 경로 및 메시지를 안전하게 파싱하도록 UTF-8 BOM 저장
    script_path.write_text(script_content, encoding="utf-8-sig")
    return script_path


def _build_clean_relaunch_env(base_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """PyInstaller(--onefile) 부트로더 환경 변수가 재실행 프로세스에 상속되지 않도록 정제한 환경 변수를 반환합니다."""
    source = os.environ if base_env is None else base_env
    return {
        k: v
        for k, v in source.items()
        if not k.upper().startswith(("_PYI_", "_MEIPASS"))
    }


def launch_windows_swap_helper(script_path: Path) -> None:
    """생성된 PowerShell 헬퍼 스크립트를 부모 프로세스와 분리된 백그라운드 프로세스로 실행합니다."""
    if sys.platform != "win32":
        raise AppUpdateError(
            "Windows 실행 파일 자동 교체 헬퍼는 Windows 환경에서만 지원됩니다.",
            status_code=UpdateStatusCode.HELPER_LAUNCH_FAILED,
        )

    # 주의: Windows PowerShell 5.1에 DETACHED_PROCESS를 지정하면 콘솔 핸들 부재로
    # 스크립트를 전혀 실행하지 않고 종료 코드 0으로 즉시 종료되므로 사용하지 않습니다.
    creation_flags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path.resolve()),
    ]
    try:
        subprocess.Popen(
            cmd,
            close_fds=True,
            creationflags=creation_flags,
            env=_build_clean_relaunch_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
    except Exception as exc:
        raise AppUpdateError(
            f"업데이트 교체 헬퍼 스크립트 실행에 실패했습니다: {exc}",
            status_code=UpdateStatusCode.HELPER_LAUNCH_FAILED,
        ) from exc


class AppUpdater:
    """심즈 4 모드 자동 업데이터 자체 업데이트 확인 및 안전한 스테이징 다운로더."""

    def __init__(
        self,
        current_version: str = APP_VERSION,
        manifest_url: Optional[str] = None,
        github_releases_api_url: Optional[str] = None,
        temp_root_dir: Optional[Path] = None,
    ) -> None:
        self.current_version = normalize_version_string(current_version) or APP_VERSION
        env_manifest_url = str(os.environ.get("SIMS4_APP_UPDATE_MANIFEST_URL") or "").strip()
        self.manifest_url = (
            str(manifest_url or env_manifest_url or DEFAULT_MANIFEST_URL).strip()
        )
        self.github_releases_api_url = (
            str(github_releases_api_url or DEFAULT_GITHUB_RELEASES_API_URL).strip()
        )
        self.temp_root_dir = (
            Path(temp_root_dir).resolve()
            if temp_root_dir is not None
            else (Path(tempfile.gettempdir()) / "Sims4ModUpdater_Updates").resolve()
        )
        self._last_check_result: Optional[Dict[str, Any]] = None

    def get_app_info(self) -> Dict[str, Any]:
        """프론트엔드 '프로그램 정보' 탭에 전달할 기초 앱 메타데이터를 반환합니다."""
        return {
            "name": APP_NAME,
            "version": format_version_tag(self.current_version),
            "raw_version": self.current_version,
            "platform": APP_PLATFORM,
            "description": APP_DESCRIPTION,
            "channel": APP_CHANNEL,
            "manifest_url": self.manifest_url,
        }

    def _safe_http_get_with_status(
        self,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: Any = (10.0, 15.0),
        stream: bool = False,
    ) -> Any:
        """HTTPS 요청을 수행하며 네트워크 타임아웃·연결 오류를 표준 상태 코드 예외로 변환합니다."""
        validate_https_url(url)
        try:
            return safe_https_get(url, headers=headers, timeout=timeout, stream=stream)
        except requests.exceptions.Timeout as exc:
            raise AppUpdateError(
                "업데이트 서버 응답 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요.",
                status_code=UpdateStatusCode.NETWORK_TIMEOUT,
            ) from exc
        except requests.exceptions.RequestException as exc:
            raise AppUpdateError(
                f"네트워크 연결에 실패했습니다. 인터넷 연결을 확인해 주세요. ({exc})",
                status_code=UpdateStatusCode.NETWORK_ERROR,
            ) from exc

    def _fetch_remote_manifest_json(self) -> Dict[str, Any]:
        """원격 매니페스트 JSON을 HTTPS로 조회하며, 404 시 GitHub Releases API로 폴백합니다."""
        resp = self._safe_http_get_with_status(
            self.manifest_url,
            headers={"Accept": "application/json"},
            timeout=(10.0, 15.0),
        )
        if _is_rate_limited_response(resp):
            retry_after = _extract_retry_after_seconds(getattr(resp, "headers", None))
            raise AppUpdateError(
                "API 요청 제한에 도달했습니다. 잠시 후 다시 시도해 주세요.",
                status_code=UpdateStatusCode.API_RATE_LIMITED,
                http_status=resp.status_code,
                retry_after=retry_after,
            )
        if resp.status_code == 200:
            try:
                data = resp.json()
            except ValueError as exc:
                raise AppUpdateError(
                    "원격 매니페스트 JSON 파싱에 실패했습니다.",
                    status_code=UpdateStatusCode.MANIFEST_INVALID,
                ) from exc
            if not isinstance(data, dict):
                raise AppUpdateError(
                    "원격 매니페스트 응답 형식이 올바른 JSON 객체가 아닙니다.",
                    status_code=UpdateStatusCode.MANIFEST_INVALID,
                )
            return data

        if resp.status_code == 404 and self.github_releases_api_url:
            return self._fetch_github_release_as_manifest()

        raise AppUpdateError(
            f"원격 업데이트 매니페스트를 불러오지 못했습니다 (HTTP {resp.status_code}).",
            status_code=(
                UpdateStatusCode.MANIFEST_NOT_FOUND
                if resp.status_code == 404
                else UpdateStatusCode.NETWORK_ERROR
            ),
            http_status=resp.status_code,
        )

    def _fetch_github_release_as_manifest(self) -> Dict[str, Any]:
        """GitHub Releases 최신 릴리스 API 응답을 내부 매니페스트 형식으로 정규화합니다."""
        resp = self._safe_http_get_with_status(
            self.github_releases_api_url,
            headers={"Accept": "application/vnd.github+json"},
            timeout=(10.0, 15.0),
        )
        if _is_rate_limited_response(resp):
            retry_after = _extract_retry_after_seconds(getattr(resp, "headers", None))
            raise AppUpdateError(
                "GitHub API 요청 제한에 도달했습니다. 잠시 후 다시 시도해 주세요.",
                status_code=UpdateStatusCode.API_RATE_LIMITED,
                http_status=resp.status_code,
                retry_after=retry_after,
            )
        if resp.status_code == 404:
            raise AppUpdateError(
                "원격 릴리스 정보를 찾을 수 없습니다 (HTTP 404).",
                status_code=UpdateStatusCode.MANIFEST_NOT_FOUND,
                http_status=404,
            )
        if resp.status_code != 200:
            raise AppUpdateError(
                f"GitHub 릴리스 정보를 불러오지 못했습니다 (HTTP {resp.status_code}).",
                status_code=UpdateStatusCode.NETWORK_ERROR,
                http_status=resp.status_code,
            )

        try:
            release = resp.json()
        except ValueError as exc:
            raise AppUpdateError(
                "GitHub 릴리스 JSON 응답 파싱에 실패했습니다.",
                status_code=UpdateStatusCode.MANIFEST_INVALID,
            ) from exc
        if not isinstance(release, dict):
            raise AppUpdateError(
                "GitHub 릴리스 응답 형식이 올바르지 않습니다.",
                status_code=UpdateStatusCode.MANIFEST_INVALID,
            )

        tag_name = str(release.get("tag_name") or release.get("name") or "").strip()
        body = str(release.get("body") or "").strip()
        assets = release.get("assets") if isinstance(release.get("assets"), list) else []

        expected_ver_obj: Optional[Version] = None
        if tag_name:
            try:
                expected_ver_obj = parse_semantic_version(tag_name)
            except ValueError:
                expected_ver_obj = None

        exe_assets: List[Dict[str, Any]] = []
        zip_assets: List[Dict[str, Any]] = []
        hash_assets: List[Tuple[int, Dict[str, Any]]] = []

        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name_low = str(asset.get("name") or "").strip().lower()
            if name_low.endswith(".exe"):
                exe_assets.append(asset)
            elif name_low.endswith(".zip"):
                zip_assets.append(asset)
            elif name_low == "release_hash.txt":
                hash_assets.append((0, asset))
            elif name_low == "checksum.txt":
                hash_assets.append((1, asset))
            elif name_low.endswith(".sha256") or name_low in ("sha256sums.txt", "sha256sum.txt"):
                hash_assets.append((2, asset))

        hash_assets.sort(key=lambda item: item[0])
        body_hash_meta = _parse_hash_text_metadata(body)
        asset_hash_meta: Dict[str, Any] = {
            "by_filename": {},
            "exe_hashes": [],
            "zip_hashes": [],
            "raw_hashes": [],
        }

        for _, hash_asset in hash_assets:
            hash_url = str(hash_asset.get("browser_download_url") or "").strip()
            if not hash_url:
                continue
            try:
                hash_resp = self._safe_http_get_with_status(hash_url, timeout=(10.0, 15.0))
                if hash_resp.status_code == 200 and str(hash_resp.text or "").strip():
                    asset_hash_meta = _merge_hash_metadata(
                        asset_hash_meta,
                        _parse_hash_text_metadata(hash_resp.text),
                    )
                    break
            except Exception:
                continue

        merged_hash_meta = _merge_hash_metadata(asset_hash_meta, body_hash_meta)
        by_filename: Dict[str, Tuple[str, str]] = merged_hash_meta["by_filename"]
        exe_hashes: List[Tuple[str, str]] = merged_hash_meta["exe_hashes"]
        zip_hashes: List[Tuple[str, str]] = merged_hash_meta["zip_hashes"]
        raw_hashes: List[str] = merged_hash_meta["raw_hashes"]

        def _score_release_asset(asset: Dict[str, Any]) -> Tuple[int, int, int, Version]:
            a_name = str(asset.get("name") or "").strip()
            a_low = a_name.lower()
            a_ver = _extract_version_from_filename(a_name)
            in_hash_map = 1 if a_low in by_filename else 0
            ver_matched = (
                1
                if (expected_ver_obj is not None and a_ver is not None and a_ver == expected_ver_obj)
                else 0
            )
            brand_matched = (
                1
                if ("sims4modupdater" in a_low or "sims.4.mod.auto.updater" in a_low)
                else 0
            )
            return (in_hash_map, ver_matched, brand_matched, a_ver or Version("0"))

        target_asset: Optional[Dict[str, Any]] = None
        if exe_assets:
            target_asset = sorted(exe_assets, key=_score_release_asset, reverse=True)[0]
        elif zip_assets:
            target_asset = sorted(zip_assets, key=_score_release_asset, reverse=True)[0]

        download_url = str(target_asset.get("browser_download_url") or "") if target_asset else ""
        file_size = _safe_int(target_asset.get("size"), 0) if target_asset else 0
        file_name = str(target_asset.get("name") or "") if target_asset else ""
        file_name_low = file_name.strip().lower()
        asset_digest_sha256 = _extract_github_asset_digest_sha256(target_asset)

        sha256_value = ""
        archive_sha256 = ""
        exe_sha256 = ""
        target_exe_name = ""

        if file_name_low.endswith(".zip"):
            if file_name_low in by_filename:
                archive_sha256 = by_filename[file_name_low][1]
            elif zip_hashes:
                archive_sha256 = zip_hashes[0][1]

            if exe_hashes:
                best_exe_pair = exe_hashes[0]
                if expected_ver_obj is not None:
                    for cand_fn, cand_hash in exe_hashes:
                        if _extract_version_from_filename(cand_fn) == expected_ver_obj:
                            best_exe_pair = (cand_fn, cand_hash)
                            break
                target_exe_name, exe_sha256 = best_exe_pair

            if not archive_sha256 and asset_digest_sha256:
                archive_sha256 = asset_digest_sha256
                if not exe_sha256 and asset_hash_meta["raw_hashes"]:
                    first_asset_hash = asset_hash_meta["raw_hashes"][0]
                    if first_asset_hash != asset_digest_sha256:
                        exe_sha256 = first_asset_hash
                elif not exe_sha256 and body_hash_meta["raw_hashes"]:
                    first_body_hash = body_hash_meta["raw_hashes"][0]
                    if first_body_hash != asset_digest_sha256:
                        exe_sha256 = first_body_hash

            sha256_value = exe_sha256 or archive_sha256 or (raw_hashes[0] if raw_hashes else "")
        else:
            if file_name_low and file_name_low in by_filename:
                target_exe_name, exe_sha256 = by_filename[file_name_low]
            elif exe_hashes:
                target_exe_name, exe_sha256 = exe_hashes[0]

            sha256_value = exe_sha256 or (raw_hashes[0] if raw_hashes else "") or asset_digest_sha256
            if sha256_value and not exe_sha256:
                exe_sha256 = sha256_value

        release_url = _resolve_release_page_url(
            raw_url=release.get("html_url"),
            download_url=download_url,
            tag_name=tag_name,
        )

        return {
            "version": tag_name,
            "download_url": download_url,
            "release_url": release_url,
            "file_name": file_name,
            "file_size": file_size,
            "required_update_size": file_size,
            "release_notes": body,
            "sha256": sha256_value,
            "archive_sha256": archive_sha256,
            "exe_sha256": exe_sha256,
            "target_exe_name": target_exe_name,
            "mandatory": "[필수]" in body or "[mandatory]" in body.lower(),
            "published_at": str(release.get("published_at") or ""),
        }

    def evaluate_manifest(self, manifest: Dict[str, Any]) -> Dict[str, Any]:
        """원격 매니페스트 딕셔너리를 현재 앱 버전과 시맨틱 버저닝으로 비교하여 결과 객체를 생성합니다."""
        raw_latest = (
            manifest.get("version")
            or manifest.get("latest_version")
            or manifest.get("tag_name")
            or ""
        )
        try:
            current_ver_obj = parse_semantic_version(self.current_version)
            latest_ver_obj = parse_semantic_version(raw_latest)
        except ValueError as exc:
            raise AppUpdateError(
                str(exc),
                status_code=UpdateStatusCode.MANIFEST_INVALID,
            ) from exc

        has_update = latest_ver_obj > current_ver_obj

        release_notes = str(
            manifest.get("release_notes")
            or manifest.get("changelog")
            or manifest.get("notes")
            or ""
        ).strip()

        file_size = _safe_int(
            manifest.get("file_size")
            if manifest.get("file_size") is not None
            else manifest.get("size"),
            default=0,
        )

        mandatory = _safe_bool(
            manifest.get("mandatory")
            if manifest.get("mandatory") is not None
            else manifest.get("is_mandatory", manifest.get("required", False)),
            default=False,
        )
        min_supported_raw = manifest.get("min_supported_version") or manifest.get("min_version")
        if min_supported_raw:
            try:
                if current_ver_obj < parse_semantic_version(min_supported_raw):
                    mandatory = True
            except ValueError:
                pass

        if not has_update:
            mandatory = False

        raw_required_size = (
            manifest.get("required_update_size")
            if manifest.get("required_update_size") is not None
            else manifest.get("required_size")
        )
        if raw_required_size is not None:
            required_update_size = _safe_int(raw_required_size, 0) if has_update else 0
        else:
            required_update_size = file_size if has_update else 0

        download_url = str(
            manifest.get("download_url")
            or manifest.get("url")
            or manifest.get("asset_url")
            or ""
        ).strip()

        release_url = _resolve_release_page_url(
            raw_url=(
                manifest.get("release_url")
                or manifest.get("html_url")
                or manifest.get("release_page_url")
                or ""
            ),
            download_url=download_url,
            tag_name=manifest.get("tag_name") or raw_latest or format_version_tag(latest_ver_obj),
        )

        archive_sha256_value = str(
            manifest.get("archive_sha256")
            or manifest.get("zip_sha256")
            or ""
        ).strip().lower()

        exe_sha256_value = str(
            manifest.get("exe_sha256")
            or manifest.get("executable_sha256")
            or manifest.get("target_exe_sha256")
            or ""
        ).strip().lower()

        sha256_value = str(
            manifest.get("sha256")
            or manifest.get("checksum_sha256")
            or manifest.get("hash")
            or exe_sha256_value
            or archive_sha256_value
            or ""
        ).strip().lower()

        target_exe_name = _sanitize_download_filename(
            str(
                manifest.get("target_exe_name")
                or manifest.get("executable_name")
                or manifest.get("exe_name")
                or ""
            ),
            fallback="",
        )

        file_name = _sanitize_download_filename(
            str(manifest.get("file_name") or ""),
            fallback=_infer_filename_from_url(
                download_url,
                fallback=f"Sims4ModUpdater_v{latest_ver_obj}.exe",
            ),
        )

        result = {
            "ok": True,
            "status_code": (
                UpdateStatusCode.UPDATE_AVAILABLE if has_update else UpdateStatusCode.UP_TO_DATE
            ),
            "has_update": has_update,
            "update_available": has_update,
            "current_version": format_version_tag(current_ver_obj),
            "latest_version": format_version_tag(latest_ver_obj),
            "current_semver": str(current_ver_obj),
            "latest_semver": str(latest_ver_obj),
            "release_notes": release_notes,
            "file_size": file_size,
            "file_size_formatted": format_file_size(file_size),
            "mandatory": mandatory,
            "is_mandatory": mandatory,
            "required_update_size": required_update_size,
            "required_update_size_formatted": format_file_size(required_update_size),
            "download_url": download_url,
            "release_url": release_url,
            "file_name": file_name,
            "sha256": sha256_value,
            "archive_sha256": archive_sha256_value,
            "exe_sha256": exe_sha256_value,
            "target_exe_name": target_exe_name,
            "published_at": str(manifest.get("published_at") or ""),
        }
        self._last_check_result = result
        return result

    def check_for_update(self) -> Dict[str, Any]:
        """원격 매니페스트를 조회해 현재 버전과 비교한 업데이트 검사 결과를 반환합니다."""
        manifest = self._fetch_remote_manifest_json()
        return self.evaluate_manifest(manifest)

    def _create_isolated_staging_dir(self, version_label: str) -> Path:
        """Windows 임시 폴더(%TEMP%) 아래에 업데이트 전용 격리 스테이징 폴더를 생성합니다."""
        self.temp_root_dir.mkdir(parents=True, exist_ok=True)
        safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", normalize_version_string(version_label) or "latest")
        staging_dir = (self.temp_root_dir / f"update_{safe_ver}_{uuid.uuid4().hex[:8]}").resolve()
        if not is_safe_subpath(staging_dir, self.temp_root_dir):
            raise AppUpdateError(
                "격리된 임시 다운로드 경로 생성에 실패했습니다.",
                status_code=UpdateStatusCode.UNKNOWN_ERROR,
            )
        staging_dir.mkdir(parents=True, exist_ok=True)
        return staging_dir

    def download_and_verify_update(
        self,
        update_info: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> Dict[str, Any]:
        """새 버전 파일을 Windows 임시 폴더에 청크 단위로 격리 다운로드한 뒤,
        SHA-256 위변조 검증 및 ZIP 파일 시 Zip Slip 방어 압축 해제를 수행합니다.
        """
        info = update_info or self._last_check_result
        if not info:
            info = self.check_for_update()

        if not info.get("has_update"):
            cur = info.get("current_version", format_version_tag(self.current_version))
            return {
                "ok": True,
                "status_code": UpdateStatusCode.UP_TO_DATE,
                "has_update": False,
                "current_version": cur,
                "latest_version": info.get("latest_version", cur),
                "message": "이미 최신 버전입니다!",
            }

        download_url = str(info.get("download_url") or "").strip()
        if not download_url:
            raise AppUpdateError(
                "원격 매니페스트에 다운로드 URL이 포함되어 있지 않습니다.",
                status_code=UpdateStatusCode.MANIFEST_INVALID,
            )

        validate_https_url(download_url)

        expected_sha256 = str(info.get("sha256") or "").strip().lower()
        expected_archive_sha256 = str(info.get("archive_sha256") or "").strip().lower()
        expected_exe_sha256 = str(info.get("exe_sha256") or "").strip().lower()
        target_exe_name = str(info.get("target_exe_name") or "").strip()

        provided_hashes = [
            h for h in (expected_sha256, expected_archive_sha256, expected_exe_sha256) if h
        ]
        if not provided_hashes or any(not SHA256_HEX_RE.match(h) for h in provided_hashes):
            log_security_warning(
                f"[AppUpdater] 다운로드 시작 전 SHA-256 해시 누락/형식 오류로 차단: {download_url}"
            )
            raise AppUpdateIntegrityError(
                "원격 매니페스트에 유효한 SHA-256 해시값이 없어 다운로드를 진행할 수 없습니다."
            )

        latest_version = str(info.get("latest_version") or "").strip()
        expected_size = _safe_int(info.get("file_size"), 0)
        file_name = _sanitize_download_filename(
            str(info.get("file_name") or ""),
            fallback=_infer_filename_from_url(download_url),
        )

        staging_dir = self._create_isolated_staging_dir(latest_version)
        part_path = (staging_dir / f"{file_name}.part").resolve()
        final_path = (staging_dir / file_name).resolve()

        if not is_safe_subpath(part_path, staging_dir) or not is_safe_subpath(final_path, staging_dir):
            raise AppUpdateError(
                "격리된 다운로드 파일 경로 검증에 실패했습니다.",
                status_code=UpdateStatusCode.UNKNOWN_ERROR,
            )

        def _emit(payload: Dict[str, Any]) -> None:
            if progress_callback is not None:
                try:
                    progress_callback(payload)
                except Exception:
                    pass

        _emit(
            {
                "stage": "downloading",
                "percent": 0,
                "downloadedBytes": 0,
                "totalBytes": expected_size,
                "version": latest_version,
                "message": f"새 버전({latest_version}) 다운로드를 시작합니다...",
            }
        )

        downloaded_bytes = 0
        total_bytes = expected_size
        started_at = time.monotonic()
        last_emit_at = 0.0

        try:
            with self._safe_http_get_with_status(
                download_url,
                stream=True,
                timeout=DEFAULT_DOWNLOAD_TIMEOUT,
            ) as resp:
                if _is_rate_limited_response(resp):
                    retry_after = _extract_retry_after_seconds(getattr(resp, "headers", None))
                    raise AppUpdateError(
                        "다운로드 서버 API 요청 제한에 도달했습니다. 잠시 후 다시 시도해 주세요.",
                        status_code=UpdateStatusCode.API_RATE_LIMITED,
                        http_status=resp.status_code,
                        retry_after=retry_after,
                    )
                if resp.status_code != 200:
                    raise AppUpdateError(
                        f"업데이트 파일 다운로드에 실패했습니다 (HTTP {resp.status_code}).",
                        status_code=UpdateStatusCode.NETWORK_ERROR,
                        http_status=resp.status_code,
                    )

                content_length = _safe_int(resp.headers.get("Content-Length"), 0)
                if content_length > 0:
                    total_bytes = content_length
                if total_bytes > MAX_DOWNLOAD_BYTES:
                    raise AppUpdateError(
                        f"업데이트 파일 크기({format_file_size(total_bytes)})가 허용 한도를 초과했습니다.",
                        status_code=UpdateStatusCode.MANIFEST_INVALID,
                    )

                with open(part_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=DOWNLOAD_CHUNK_SIZE):
                        if not chunk:
                            continue
                        if (time.monotonic() - started_at) > MAX_STREAM_ELAPSED_SECONDS:
                            raise AppUpdateError(
                                "다운로드 제한 시간을 초과했습니다.",
                                status_code=UpdateStatusCode.NETWORK_TIMEOUT,
                            )

                        downloaded_bytes += len(chunk)
                        if downloaded_bytes > MAX_DOWNLOAD_BYTES:
                            raise AppUpdateError(
                                "다운로드 파일 크기가 보안 허용 한도를 초과했습니다.",
                                status_code=UpdateStatusCode.MANIFEST_INVALID,
                            )

                        f.write(chunk)

                        now = time.monotonic()
                        if (now - last_emit_at) >= 0.08 or (
                            total_bytes > 0 and downloaded_bytes >= total_bytes
                        ):
                            last_emit_at = now
                            if total_bytes > 0:
                                raw_pct = (downloaded_bytes / total_bytes) * 85.0
                                pct = int(min(85, max(1, round(raw_pct))))
                                msg = (
                                    f"다운로드 중... {format_file_size(downloaded_bytes)} / "
                                    f"{format_file_size(total_bytes)} ({int(round((downloaded_bytes / total_bytes) * 100))}%)"
                                )
                            else:
                                pct = 50
                                msg = f"다운로드 중... {format_file_size(downloaded_bytes)}"
                            _emit(
                                {
                                    "stage": "downloading",
                                    "percent": pct,
                                    "downloadedBytes": downloaded_bytes,
                                    "totalBytes": total_bytes,
                                    "version": latest_version,
                                    "message": msg,
                                }
                            )

            os.replace(part_path, final_path)

            extracted_dir: Optional[Path] = None
            extracted_files: List[str] = []
            replacement_exe: Optional[Path] = None
            verified_sha256 = ""
            verified_target = ""
            is_zip = final_path.suffix.lower() == ".zip" or zipfile.is_zipfile(final_path)

            if not is_zip:
                # 단일 실행 파일(.exe) 직접 다운로드 시 파일 자체의 SHA-256 무결성 검증
                _emit(
                    {
                        "stage": "verifying",
                        "percent": 90,
                        "downloadedBytes": downloaded_bytes,
                        "totalBytes": total_bytes or downloaded_bytes,
                        "version": latest_version,
                        "message": "SHA-256 해시값으로 실행 파일 무결성을 검증하고 있습니다...",
                    }
                )
                target_exe_hash = expected_exe_sha256 or expected_sha256 or expected_archive_sha256
                verified_sha256 = verify_file_sha256(final_path, target_exe_hash)
                replacement_exe = resolve_replacement_executable(final_path, [])
                verified_target = "executable"
            else:
                # ZIP 패키지 배포 시:
                # 1) archive_sha256이 명시되어 있으면 ZIP 자체 해시를 필수 검증하고,
                #    단일 sha256만 주어진 경우 ZIP 자체 해시와 일치하는지 먼저 확인합니다.
                archive_verified = False
                verified_archive_hash = ""
                _emit(
                    {
                        "stage": "verifying",
                        "percent": 88,
                        "downloadedBytes": downloaded_bytes,
                        "totalBytes": total_bytes or downloaded_bytes,
                        "version": latest_version,
                        "message": "다운로드된 패키지 무결성을 확인하고 있습니다...",
                    }
                )
                if expected_archive_sha256:
                    verified_archive_hash = verify_file_sha256(final_path, expected_archive_sha256)
                    archive_verified = True
                elif expected_sha256:
                    actual_zip_sha256 = compute_file_sha256(final_path)
                    if hmac.compare_digest(actual_zip_sha256, expected_sha256):
                        verified_archive_hash = actual_zip_sha256
                        archive_verified = True

                # 2) Zip Slip / Zip Bomb / 심볼릭 링크 방어 로직으로 격리 폴더에 안전 압축 해제
                _emit(
                    {
                        "stage": "extracting",
                        "percent": 92,
                        "downloadedBytes": downloaded_bytes,
                        "totalBytes": total_bytes or downloaded_bytes,
                        "version": latest_version,
                        "message": "ZIP 파일 보안 검사(Zip Slip 방어) 및 압축 해제를 진행하고 있습니다...",
                    }
                )
                extracted_dir = (staging_dir / "extracted").resolve()
                extracted_paths = safe_extract_update_zip(
                    final_path,
                    extracted_dir,
                    progress_callback=lambda p: _emit(
                        {
                            "stage": "extracting",
                            "percent": p.get("percent", 95),
                            "downloadedBytes": downloaded_bytes,
                            "totalBytes": total_bytes or downloaded_bytes,
                            "version": latest_version,
                            "message": p.get("message", "압축 해제 중..."),
                        }
                    ),
                )
                extracted_files = [str(p) for p in extracted_paths]

                # 3) 교체 대상 .exe 식별 및 실행 파일 SHA-256 검증
                #    (release_hash.txt 등에 .exe 해시가 기록된 ZIP 배포 방식 완벽 호환)
                required_exe_hash = expected_exe_sha256 or (
                    "" if archive_verified else expected_sha256
                )
                replacement_exe = resolve_replacement_executable(
                    final_path,
                    extracted_files,
                    expected_version=latest_version,
                    expected_sha256=required_exe_hash,
                    expected_file_name=target_exe_name,
                )

                exe_verified = False
                verified_exe_hash = ""
                if required_exe_hash:
                    _emit(
                        {
                            "stage": "verifying",
                            "percent": 98,
                            "downloadedBytes": downloaded_bytes,
                            "totalBytes": total_bytes or downloaded_bytes,
                            "version": latest_version,
                            "message": "추출된 실행 파일(.exe)의 SHA-256 무결성을 검증하고 있습니다...",
                        }
                    )
                    verified_exe_hash = verify_file_sha256(replacement_exe, required_exe_hash)
                    exe_verified = True

                if not archive_verified and not exe_verified:
                    raise AppUpdateIntegrityError(
                        "다운로드된 ZIP 패키지 및 내부 실행 파일(.exe)의 SHA-256 해시 검증에 실패했습니다."
                    )

                verified_sha256 = verified_exe_hash or verified_archive_hash
                if archive_verified and exe_verified:
                    verified_target = "archive+executable"
                elif exe_verified:
                    verified_target = "executable"
                else:
                    verified_target = "archive"

            _emit(
                {
                    "stage": "ready",
                    "percent": 100,
                    "downloadedBytes": downloaded_bytes,
                    "totalBytes": total_bytes or downloaded_bytes,
                    "version": latest_version,
                    "message": f"새 버전({latest_version}) 다운로드 및 SHA-256 무결성 검증이 완료되었습니다.",
                }
            )

            return {
                "ok": True,
                "status_code": UpdateStatusCode.UPDATE_INSTALLING,
                "has_update": True,
                "version": latest_version,
                "current_version": info.get("current_version", format_version_tag(self.current_version)),
                "latest_version": latest_version,
                "staging_dir": str(staging_dir),
                "downloaded_path": str(final_path),
                "extracted_dir": str(extracted_dir) if extracted_dir else "",
                "extracted_files": extracted_files,
                "replacement_exe": str(replacement_exe) if replacement_exe else "",
                "is_zip": is_zip,
                "file_size": downloaded_bytes,
                "file_size_formatted": format_file_size(downloaded_bytes),
                "sha256": verified_sha256,
                "verified_target": verified_target,
                "verified": True,
                "message": f"새 버전({latest_version}) 다운로드 및 무결성 검증이 완료되었습니다.",
            }

        except Exception:
            shutil.rmtree(staging_dir, ignore_errors=True)
            raise


class AppUpdateBridgeAPI:
    """pywebview js_api에 독립적으로 등록하거나 기존 API 클래스에 조합해 사용하는 자체 업데이트 브리지 클래스.

    기존 프론트엔드 코드(ui/app.js)를 변경하지 않고 바로 연동할 수 있도록
    get_app_info / check_app_update / apply_app_update 메서드를 제공합니다.
    """

    def __init__(
        self,
        *,
        current_version: str = APP_VERSION,
        manifest_url: Optional[str] = None,
        github_releases_api_url: Optional[str] = None,
        temp_root_dir: Optional[Path] = None,
        target_executable: Optional[Path] = None,
        auto_exit_on_swap: bool = True,
    ) -> None:
        self.updater = AppUpdater(
            current_version=current_version,
            manifest_url=manifest_url,
            github_releases_api_url=github_releases_api_url,
            temp_root_dir=temp_root_dir,
        )
        self._window: Optional[Any] = None
        self._lock = threading.Lock()
        self._target_executable = Path(target_executable).resolve() if target_executable else None
        self._auto_exit_on_swap = auto_exit_on_swap

    def set_window(self, window: Any) -> None:
        """pywebview 윈도우 인스턴스를 주입합니다."""
        self._window = window

    def _emit_progress(self, payload: Dict[str, Any]) -> None:
        """실시간 업데이트 진행률을 pywebview 프론트엔드(onAppUpdateProgress)로 전달합니다."""
        if self._window is None:
            return
        try:
            serialized = json.dumps(payload, ensure_ascii=False)
            self._window.evaluate_js(
                f"window.Sims4UpdaterUI && window.Sims4UpdaterUI.onAppUpdateProgress && "
                f"window.Sims4UpdaterUI.onAppUpdateProgress({serialized});"
            )
        except Exception:
            pass

    def _build_error_response(
        self,
        *,
        status_code: str,
        message: str,
        error: str,
        http_status: Optional[int] = None,
        retry_after: Optional[int] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "ok": False,
            "status_code": status_code,
            "has_update": False,
            "current_version": format_version_tag(self.updater.current_version),
            "message": message,
            "error": error,
        }
        if http_status is not None:
            payload["http_status"] = http_status
        if retry_after is not None:
            payload["retry_after"] = retry_after
        return payload

    def _resolve_current_executable(self) -> Optional[Path]:
        """현재 실행 중인 배포용 .exe 경로를 반환합니다 (소스 코드 실행 환경에서는 None)."""
        if self._target_executable is not None:
            return self._target_executable
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve()
        return None

    def _schedule_graceful_shutdown(self, delay_sec: float = 0.35) -> None:
        """프론트엔드가 JSON 응답을 수신한 직후 pywebview 창과 현재 프로세스를 종료합니다."""

        def _shutdown() -> None:
            try:
                if self._window is not None and hasattr(self._window, "destroy"):
                    self._window.destroy()
            except Exception:
                pass
            finally:
                os._exit(0)

        timer = threading.Timer(delay_sec, _shutdown)
        timer.daemon = True
        timer.start()

    def get_app_info(self) -> Dict[str, Any]:
        """설정 > 프로그램 정보 탭용 앱 메타데이터를 반환합니다."""
        return self.updater.get_app_info()

    def check_app_update(self) -> Dict[str, Any]:
        """원격 매니페스트와 현재 버전을 시맨틱 버저닝으로 비교하고 표준 상태 코드와 함께 반환합니다."""
        try:
            return self.updater.check_for_update()
        except AppUpdateError as exc:
            return self._build_error_response(
                status_code=exc.status_code,
                message=str(exc),
                error=str(exc),
                http_status=exc.http_status,
                retry_after=exc.retry_after,
            )
        except NetworkSecurityError as exc:
            return self._build_error_response(
                status_code=UpdateStatusCode.SSL_OR_URL_SECURITY_ERROR,
                message="보안 연결(HTTPS/SSL) 검증에 실패했습니다.",
                error=str(exc),
            )
        except Exception as exc:
            return self._build_error_response(
                status_code=UpdateStatusCode.UNKNOWN_ERROR,
                message="원격 업데이트 정보를 불러오지 못했습니다.",
                error=str(exc),
            )

    def open_release_page(self, release_url: str = "") -> Dict[str, Any]:
        """지정한 버전의 GitHub 릴리스 페이지를 기본 웹 브라우저로 안전하게 엽니다."""
        target_url = str(release_url or "").strip()
        if not target_url and isinstance(self.updater._last_check_result, dict):
            target_url = str(self.updater._last_check_result.get("release_url") or "").strip()

        if not target_url:
            return {
                "ok": False,
                "error": "열 수 있는 릴리즈 페이지 주소가 없습니다.",
            }

        try:
            validate_https_url(target_url, allow_fragment=True, purpose="GitHub 릴리스 페이지 열기")
            parsed = urlparse(target_url)
            host = (parsed.hostname or "").lower()
            if host not in ("github.com", "www.github.com"):
                log_security_warning(f"허용되지 않은 릴리스 페이지 호스트 차단: {target_url!r}")
                return {
                    "ok": False,
                    "error": "안전한 GitHub 릴리즈 주소만 열 수 있습니다.",
                }
            webbrowser.open(target_url)
            return {
                "ok": True,
                "release_url": target_url,
                "message": "해당 버전의 GitHub 릴리즈 페이지를 브라우저에서 열었습니다.",
            }
        except NetworkSecurityError as exc:
            return {
                "ok": False,
                "error": str(exc),
            }
        except Exception as exc:
            return {
                "ok": False,
                "error": f"릴리즈 페이지를 열지 못했습니다: {exc}",
            }

    def apply_app_update(self) -> Dict[str, Any]:
        """새 버전 격리 다운로드 → SHA-256 검증 → Zip Slip 방어 → Windows .ps1 교체 헬퍼 실행 및 종료."""
        if not self._lock.acquire(blocking=False):
            return self._build_error_response(
                status_code=UpdateStatusCode.UPDATE_IN_PROGRESS,
                message="이미 프로그램 업데이트가 진행 중입니다.",
                error="업데이트 작업이 중복 요청되었습니다.",
            )

        try:
            result = self.updater.download_and_verify_update(
                progress_callback=self._emit_progress,
            )
            if not result.get("has_update"):
                return result

            target_exe = self._resolve_current_executable()
            if target_exe is None:
                # 개발용 python main.py 실행 환경에서는 python.exe를 덮어쓰지 않고 검증 완료만 보고
                result["status_code"] = UpdateStatusCode.UPDATE_READY_SOURCE_MODE
                result["restarting"] = False
                result["message"] = (
                    f"새 버전({result['version']}) 다운로드 및 SHA-256 검증이 완료되었습니다. "
                    f"(소스 실행 환경에서는 .exe 자동 교체를 건너뜁니다)"
                )
                return result

            verified_replacement = str(result.get("replacement_exe") or "").strip()
            if verified_replacement and Path(verified_replacement).is_file():
                new_exe = Path(verified_replacement).resolve()
            else:
                new_exe = resolve_replacement_executable(
                    Path(result["downloaded_path"]),
                    result.get("extracted_files") or [],
                    expected_version=str(result.get("version") or ""),
                    expected_sha256=str(result.get("sha256") or ""),
                )
            staging_dir = Path(result["staging_dir"])

            self._emit_progress(
                {
                    "stage": "installing",
                    "percent": 100,
                    "version": result["version"],
                    "message": "업데이트 적용을 위해 프로그램을 종료하고 새 버전으로 교체합니다...",
                }
            )

            script_path = generate_windows_swap_script(
                old_pid=os.getpid(),
                target_exe=target_exe,
                new_exe=new_exe,
                staging_dir=staging_dir,
                script_dir=self.updater.temp_root_dir,
            )
            launch_windows_swap_helper(script_path)

            result["status_code"] = UpdateStatusCode.UPDATE_INSTALLING
            result["helper_script"] = str(script_path)
            result["target_executable"] = str(target_exe)
            result["restarting"] = True
            result["message"] = (
                f"새 버전({result['version']}) 교체를 시작합니다. 잠시 후 프로그램이 자동으로 재시작됩니다."
            )

            if self._auto_exit_on_swap:
                self._schedule_graceful_shutdown(delay_sec=0.35)

            return result

        except AppUpdateIntegrityError as exc:
            self._emit_progress({"stage": "error", "percent": 0, "message": str(exc)})
            return self._build_error_response(
                status_code=UpdateStatusCode.INTEGRITY_CHECK_FAILED,
                message="파일 무결성(SHA-256) 검증에 실패하여 업데이트를 중단했습니다.",
                error=str(exc),
            )
        except ZipSlipSecurityError as exc:
            self._emit_progress({"stage": "error", "percent": 0, "message": str(exc)})
            return self._build_error_response(
                status_code=UpdateStatusCode.ZIP_SLIP_BLOCKED,
                message="압축 파일 보안 검사(Zip Slip 방어)에 위반되어 업데이트를 중단했습니다.",
                error=str(exc),
            )
        except NetworkSecurityError as exc:
            self._emit_progress({"stage": "error", "percent": 0, "message": str(exc)})
            return self._build_error_response(
                status_code=UpdateStatusCode.SSL_OR_URL_SECURITY_ERROR,
                message="보안 연결(HTTPS/SSL) 검증에 실패했습니다.",
                error=str(exc),
            )
        except AppUpdateError as exc:
            self._emit_progress({"stage": "error", "percent": 0, "message": str(exc)})
            return self._build_error_response(
                status_code=exc.status_code,
                message=str(exc),
                error=str(exc),
                http_status=exc.http_status,
                retry_after=exc.retry_after,
            )
        except Exception as exc:
            self._emit_progress({"stage": "error", "percent": 0, "message": str(exc)})
            return self._build_error_response(
                status_code=UpdateStatusCode.UNKNOWN_ERROR,
                message="예상치 못한 오류로 업데이트를 완료하지 못했습니다.",
                error=str(exc),
            )
        finally:
            self._lock.release()
