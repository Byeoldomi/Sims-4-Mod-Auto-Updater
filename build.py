import datetime
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

APP_NAME = "Sims4ModUpdater_v0.1.8.2"
RELEASE_ZIP_NAME = "Sims.4.Mod.Auto.Updater.zip"
ENTRY_SCRIPT = "main.py"
ICON_PATH = Path(__file__).parent.resolve() / "ui" / "app_icon.ico"


def compute_sha256(file_path: Path) -> str:
    """지정된 파일의 SHA-256 해시값을 계산하여 16진수 문자열로 반환합니다."""
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            sha256_hash.update(chunk)
    return sha256_hash.hexdigest()


def package_clean_release_zip(zip_path: Path, target_files: list[Path]) -> str:
    """구버전 실행 파일이나 로컬 캐시·설정 파일을 제외하고 지정된 현재 버전 배포 산출물만 선별해 ZIP으로 패키징합니다."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in target_files:
            if item.exists() and item.is_file():
                zf.write(item, arcname=item.name)
    return compute_sha256(zip_path)


def build_executable() -> int:
    project_root = Path(__file__).parent.resolve()
    os.chdir(project_root)

    # Windows PyInstaller --add-data 구분자(';')
    sep = ";" if os.name == "nt" else ":"

    add_data_args = []
    ui_dir = project_root / "ui"
    if ui_dir.exists() and ui_dir.is_dir():
        for asset_name in ("index.html", "styles.css", "app.js", "app_icon.ico"):
            asset_path = ui_dir / asset_name
            if asset_path.exists():
                add_data_args.extend(["--add-data", f"ui/{asset_name}{sep}."])
        add_data_args.extend(["--add-data", f"ui{sep}ui"])

    icon_args = []
    if ICON_PATH.exists() and ICON_PATH.is_file():
        icon_args = ["--icon", str(ICON_PATH)]

    dist_dir = project_root / "배포용" / "dist" / "main"
    dist_dir.mkdir(parents=True, exist_ok=True)
    legacy_release_dist_dir = project_root / "배포용" / "Sims 4 Mod Auto Updater" / "dist" / "main"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--distpath",
        str(dist_dir),
        "--collect-all",
        "webview",
        "--collect-data",
        "certifi",
        "--hidden-import",
        "src.finder",
        "--exclude-module",
        "rich",
        "--exclude-module",
        "numpy",
        "--exclude-module",
        "PIL",
        "--exclude-module",
        "pygame",
        "--exclude-module",
        "lxml",
        "--exclude-module",
        "generate_release_hash",
        *icon_args,
        *add_data_args,
        "--name",
        APP_NAME,
        ENTRY_SCRIPT,
    ]

    print("=" * 70)
    print(f"[Build] '{APP_NAME}.exe' 단일 실행 파일 빌드를 시작합니다...")
    print(f"[Target] {dist_dir}")
    print(f"[Command] {' '.join(cmd)}")
    print("=" * 70)

    result = subprocess.run(cmd, cwd=str(project_root), timeout=600)
    if result.returncode != 0:
        print(f"\n[Error] PyInstaller 빌드가 실패했습니다 (종료 코드: {result.returncode}).")
        return result.returncode

    exe_suffix = ".exe" if os.name == "nt" else ""
    exe_path = dist_dir / f"{APP_NAME}{exe_suffix}"
    if not exe_path.exists():
        print(f"\n[Error] 빌드 결과 파일을 찾을 수 없습니다: {exe_path}")
        return 1

    sha256_value = compute_sha256(exe_path)
    file_size_bytes = exe_path.stat().st_size
    file_size_mb = file_size_bytes / (1024 * 1024)
    built_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    checksum_content = (
        f"파일명: {exe_path.name}\n"
        f"빌드 일시: {built_at}\n"
        f"파일 크기: {file_size_mb:.2f} MB ({file_size_bytes:,} bytes)\n"
        f"SHA-256: {sha256_value}\n"
    )

    root_checksum_path = project_root / "checksum.txt"
    dist_checksum_path = dist_dir / "checksum.txt"
    root_checksum_path.write_text(checksum_content, encoding="utf-8")
    dist_checksum_path.write_text(checksum_content, encoding="utf-8")

    print("\n" + "=" * 70)
    print("[Build Success] 단일 실행 파일 빌드 및 SHA-256 해시 생성 완료")
    print("-" * 70)
    print(checksum_content.strip())
    print("=" * 70)

    post_build_script = project_root / "generate_release_hash.py"
    if post_build_script.exists():
        subprocess.run([sys.executable, str(post_build_script), str(exe_path)], cwd=str(project_root), check=False)

    dist_rel_hash = dist_dir / "release_hash.txt"
    release_zip_path = project_root / "배포용" / RELEASE_ZIP_NAME
    selected_release_files = [
        p for p in (exe_path, dist_checksum_path, dist_rel_hash) if p.exists() and p.is_file()
    ]
    zip_sha256 = package_clean_release_zip(release_zip_path, selected_release_files)
    zip_size_bytes = release_zip_path.stat().st_size
    zip_size_mb = zip_size_bytes / (1024 * 1024)

    print("\n" + "=" * 70)
    print(f"[Release Package] '{release_zip_path.name}' 선별 패키징 완료")
    print("-" * 70)
    print(f"출력 경로: {release_zip_path}")
    print(f"포함 항목 ({len(selected_release_files)}개): {', '.join(p.name for p in selected_release_files)}")
    print(f"ZIP 크기: {zip_size_mb:.2f} MB ({zip_size_bytes:,} bytes)")
    print(f"ZIP SHA-256: {zip_sha256}")
    print("=" * 70)

    if legacy_release_dist_dir.exists() and legacy_release_dist_dir.is_dir():
        try:
            shutil.copy2(exe_path, legacy_release_dist_dir / exe_path.name)
            shutil.copy2(dist_checksum_path, legacy_release_dist_dir / "checksum.txt")
            if dist_rel_hash.exists():
                shutil.copy2(dist_rel_hash, legacy_release_dist_dir / "release_hash.txt")
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    raise SystemExit(build_executable())
