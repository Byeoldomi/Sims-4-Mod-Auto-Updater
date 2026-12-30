import hashlib
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from main import Sims4ModUpdaterAPI
from src.utils import (
    calculate_sha256,
    extract_archive_member_sha256_map,
    normalize_mod_filename_key,
    probe_remote_mod_hashes,
)


class TestRar7zHashProbeAndAwfulHolidayMod(unittest.TestCase):
    def test_extract_archive_member_sha256_map_reads_package_inside_7z(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            pkg_content = b"DBPF" + b"\x00" * 64 + b"no-sad-holiday-moodlet"
            src_pkg = tmp_dir / "No sad holiday moodlet.package"
            src_pkg.write_bytes(pkg_content)
            expected_sha = hashlib.sha256(pkg_content).hexdigest().lower()

            archive_7z = tmp_dir / "No sad holiday moodlet.7z"
            proc = subprocess.run(
                ["tar", "-a", "-cf", str(archive_7z), "-C", str(tmp_dir), src_pkg.name],
                check=False,
                capture_output=True,
                timeout=30,
            )
            if proc.returncode != 0 or not archive_7z.exists():
                self.skipTest("bsdtar does not support creating .7z archives in this environment")

            hashes = extract_archive_member_sha256_map(archive_7z, check_base_dir=tmp_dir)
            self.assertEqual(hashes.get("no sad holiday moodlet.package"), expected_sha)
            self.assertEqual(hashes.get(normalize_mod_filename_key(src_pkg.name)), expected_sha)
            # 임시 추출 폴더가 남지 않았는지 확인
            leftovers = list(tmp_dir.glob("s4mu_tar_hash_*"))
            self.assertEqual(leftovers, [])

    def test_probe_remote_mod_hashes_detects_rar_magic_bytes_on_php_url(self) -> None:
        pkg_sha = "f44ab71084eeb34537359bb3805ef9918686566a22dda46580b0068c25aa08b3"
        fake_rar_bytes = b"Rar!\x1a\x07\x01\x00" + b"\x11\x22\x33\x44" * 16
        archive_sha = hashlib.sha256(fake_rar_bytes).hexdigest().lower()

        def _fake_download(url: str, dest_path: Path, **_kwargs) -> Path:
            dest_path.write_bytes(fake_rar_bytes)
            return dest_path

        with (
            patch("src.utils.download_file", side_effect=_fake_download),
            patch(
                "src.utils.extract_archive_member_sha256_map",
                return_value={
                    "no sad holiday moodlet.package": pkg_sha,
                    "nosadholidaymoodlet": pkg_sha,
                },
            ) as mock_extract_map,
        ):
            res = probe_remote_mod_hashes(
                "https://chii.modthesims.info/getfile.php?file=1861631&v=1563896913",
                page_url="https://modthesims.info/d/630589/no-more-quot-awful-holiday-quot-sad-moodlet.html",
                target_mod_name='No more "awful holiday" sad moodlet',
                expected_file_name="No sad holiday moodlet.package",
                force_refresh=True,
            )

        mock_extract_map.assert_called_once()
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["file_sha256"], pkg_sha)
        self.assertEqual(res["archive_sha256"], archive_sha)
        self.assertNotEqual(res["file_sha256"], res["archive_sha256"])

    def test_awful_holiday_mod_is_latest_when_rar_member_sha_matches_despite_mtime_20190723(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mod_dir = tmp_dir / "MOD"
            mod_dir.mkdir(parents=True, exist_ok=True)
            pkg_path = mod_dir / "No sad holiday moodlet.package"
            pkg_path.write_bytes(b"DBPF" + b"\x00" * 64 + b"awful-holiday-v2019")
            # .rar 압축 해제 시 복원되는 원본 수정 시각 (2019-07-23 23:40:38 KST)
            os.utime(pkg_path, (1563892838, 1563892838))
            local_sha = calculate_sha256(pkg_path)

            class _FakeUpdater:
                def check_mod_update(self, _mod_cfg):
                    return {
                        "latest_version": "MTS (2019.07.24)",
                        "has_update": True,
                        "sha256_verified_latest": False,
                        "local_sha256": local_sha,
                        "remote_sha256": "",
                        "direct_file_detected": True,
                        "requires_browser": False,
                        "download_url": "https://chii.modthesims.info/getfile.php?file=1861631&v=1563896913",
                        "asset_name": "No sad holiday moodlet.rar",
                        "detected_filename": "No sad holiday moodlet.rar",
                        "is_multi_file_bundle": False,
                        "all_remote_files": [
                            (
                                "No sad holiday moodlet.rar",
                                "https://chii.modthesims.info/getfile.php?file=1861631&v=1563896913",
                            )
                        ],
                        "remote_file_size": 1148,
                        "page_url": "https://modthesims.info/d/630589/no-more-quot-awful-holiday-quot-sad-moodlet.html",
                        "matched_creator": "Sigma1202",
                    }

                def pin_verified_url(self, *args, **kwargs):
                    self.pinned_calls = getattr(self, "pinned_calls", [])
                    self.pinned_calls.append((args, kwargs))

            api = Sims4ModUpdaterAPI()
            updater = _FakeUpdater()
            unit = {
                "name": "MOD › No sad holiday moodlet.package",
                "folder_name": "MOD",
                "install_folder": "MOD",
                "primary_file_name": "No sad holiday moodlet.package",
                "primary_file_path": str(pkg_path),
                "unit_files": [str(pkg_path)],
                "group_key": 'cat:No more "awful holiday" sad moodlet',
            }

            with patch(
                "main.probe_remote_mod_hashes",
                return_value={
                    "status": "ok",
                    "file_sha256": local_sha,
                    "archive_sha256": "1797eb910ff6206ba8f423ad0e330eaf1d5222d4996c28ded13fd85150370371",
                    "member_hashes": {
                        "no sad holiday moodlet.package": local_sha,
                        "nosadholidaymoodlet": local_sha,
                    },
                    "file_size": 1148,
                },
            ):
                _, bundle = api._build_mod_entry(
                    idx=1,
                    unit=unit,
                    duplicate_map={},
                    updater=updater,
                    check_remote=True,
                    manifest_ver_map={},
                )

            entry = bundle["entry"]
            self.assertEqual(entry["statusType"], "latest")
            self.assertEqual(entry["statusText"], "최신버전")
            self.assertEqual(entry["currentVersion"], "2019.07.24")
            self.assertEqual(entry["latestVersion"], "2019.07.24")
            self.assertTrue(bundle["update_info"]["sha256_verified_latest"])
            self.assertFalse(bundle["update_info"]["has_update"])

    def test_probe_remote_mod_hashes_extracts_nested_zip_even_when_expected_is_ts4script(self) -> None:
        import io
        import zipfile

        pkg_bytes = b"DBPF" + b"\x01" * 32
        script_bytes = b"PK\x03\x04fake-ts4script-content"
        pkg_sha = hashlib.sha256(pkg_bytes).hexdigest().lower()
        script_sha = hashlib.sha256(script_bytes).hexdigest().lower()

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("DISL_TO_NoOutfitChangePromoted.package", pkg_bytes)
            zf.writestr("DISL_TO_NoOutfitChangePromoted.ts4script", script_bytes)
        zip_bytes = buf.getvalue()

        def _fake_download(_url: str, dest_path: Path, **_kwargs) -> Path:
            dest_path.write_bytes(zip_bytes)
            return dest_path

        with patch("src.utils.download_file", side_effect=_fake_download):
            res = probe_remote_mod_hashes(
                "https://simfileshare.net/download/5174540/?dl",
                page_url="https://www.simfileshare.net/download/5174540/",
                target_mod_name="DISL_TO_NoOutfitChangePromoted.ts4script",
                expected_file_name="DISL_TO_NoOutfitChangePromoted.ts4script",
                force_refresh=True,
            )

        self.assertEqual(res["status"], "ok")
        self.assertTrue(res["is_archive"])
        self.assertEqual(res["file_sha256"], script_sha)
        self.assertEqual(res["member_hashes"].get("disl_to_nooutfitchangepromoted.package"), pkg_sha)
        self.assertEqual(res["member_hashes"].get("disl_to_nooutfitchangepromoted.ts4script"), script_sha)

    def test_size_check_does_not_cross_compare_ts4script_and_package_as_hotfix(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mod_dir = tmp_dir / "MOD Shorter Teens"
            mod_dir.mkdir(parents=True, exist_ok=True)
            pkg_path = mod_dir / "DISL_RSM_ShorterTeens.package"
            script_path = mod_dir / "DISL_RSM_ShorterTeens.ts4script"
            pkg_path.write_bytes(b"DBPF" + b"\x00" * 1822)
            script_path.write_bytes(b"PK\x03\x04" + b"\x00" * 4652)
            os.utime(pkg_path, (1740602714, 1740602714))
            os.utime(script_path, (1740602714, 1740602714))

            class _FakeUpdater:
                def check_mod_update(self, _mod_cfg):
                    return {
                        "latest_version": "SimFileShare (2025.02.26)",
                        "has_update": False,
                        "sha256_verified_latest": False,
                        "direct_file_detected": True,
                        "requires_browser": False,
                        "download_url": "https://simfileshare.net/download/5174570/?dl",
                        "asset_name": "DISL_RSM_ShorterTeens.ts4script",
                        "detected_filename": "DISL_RSM_ShorterTeens.ts4script",
                        "is_multi_file_bundle": False,
                        "remote_file_size": 4656,
                        "remote_file_sizes": {},
                        "page_url": "https://www.simfileshare.net/download/5174570/",
                        "matched_creator": "Down-In-Simsland",
                    }

            api = Sims4ModUpdaterAPI()
            unit = {
                "name": "MOD Shorter Teens › DISL_RSM_ShorterTeens.ts4script",
                "folder_name": "MOD Shorter Teens",
                "install_folder": "MOD Shorter Teens",
                "primary_file_name": "DISL_RSM_ShorterTeens.ts4script",
                "primary_file_path": str(script_path),
                "unit_files": [str(pkg_path), str(script_path)],
                "group_key": "cat:Shorter Teens",
            }
            _, bundle = api._build_mod_entry(
                idx=1,
                unit=unit,
                duplicate_map={},
                updater=_FakeUpdater(),
                check_remote=True,
                manifest_ver_map={},
            )
            entry = bundle["entry"]
            self.assertEqual(entry["statusType"], "latest")
            self.assertEqual(entry["latestVersion"], "2025.02.26")
            self.assertNotIn("핫픽스", entry["latestVersion"])

    def test_utopya_first_kiss_kor_matches_first_kiss_catalog_with_alpha_version(self) -> None:
        from src.finder import check_known_catalog, extract_version_from_filename

        fn = "[UTOPYA] First Kiss Mod a0.1_KOR_KR.package"
        self.assertEqual(extract_version_from_filename(fn), "a0.1")
        cat = check_known_catalog(fn)
        self.assertIsNotNone(cat)
        self.assertEqual(cat.get("matched_catalog"), "First Kiss Mod")
        self.assertEqual(cat.get("version"), "a0.3")
        self.assertIn("first-kiss-1-0-176476758", str(cat.get("primary_url") or ""))
        self.assertTrue(cat.get("requires_option_modal"))
        addons = cat.get("optional_addons") or []
        self.assertTrue(
            any("HeightSliderCompatibility" in str(a.get("file_name") or "") for a in addons)
        )
        cat_hs = check_known_catalog("[UTOPYA] HeightSliderCompatibility.ts4script")
        self.assertIsNotNone(cat_hs)
        self.assertEqual(cat_hs.get("matched_catalog"), "First Kiss Mod")

    def test_height_slider_compatibility_unversioned_local_version_is_v1(self) -> None:
        import zipfile
        from src.finder import extract_mod_file_metadata

        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "[UTOPYA] HeightSliderCompatibility.ts4script"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("height_compat.py", "# dummy script")
            meta = extract_mod_file_metadata(str(p))
            self.assertEqual(meta.get("binary_version"), "1")
            self.assertEqual(meta.get("version"), "1")

    def test_pure_cas_slider_package_excluded_even_in_prio_folder(self) -> None:
        import struct
        from src.finder import is_plain_cc_or_pose_package

        with TemporaryDirectory() as tmp:
            prio_dir = Path(tmp) / "PRIO"
            prio_dir.mkdir(parents=True, exist_ok=True)
            slider_pkg = prio_dir / "dani-paradise_cheek-slider.package"
            # 최소 DBPF 2.1 헤더 + HotspotControl(0x8B18FF6E) / SimModifier(0xC5F6763E) 인덱스 엔트리 생성
            index_pos = 96
            header = bytearray(96)
            header[0:4] = b"DBPF"
            struct.pack_into("<I", header, 4, 2)
            struct.pack_into("<I", header, 8, 1)
            struct.pack_into("<I", header, 36, 2)  # entry_count = 2
            struct.pack_into("<I", header, 40, index_pos)
            struct.pack_into("<I", header, 44, 4 + 2 * 32)
            struct.pack_into("<Q", header, 64, index_pos)
            idx_buf = bytearray()
            idx_buf += struct.pack("<I", 0)  # flags = 0
            for rtype in (0x8B18FF6E, 0xC5F6763E):
                idx_buf += struct.pack("<IIQQIIIH H", rtype, 0, 1, 0, 0, 0, 0, 0, 0)[:32]
            slider_pkg.write_bytes(bytes(header) + bytes(idx_buf))

            self.assertTrue(is_plain_cc_or_pose_package(slider_pkg, check_root_cc=False))


if __name__ == "__main__":
    unittest.main()
