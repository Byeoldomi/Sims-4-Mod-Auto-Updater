import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import main as app_main
from src.backup import BackupManager
from src.finder import check_known_catalog
from src.updater import ModUpdater


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class V018HighSeverityFixesTests(unittest.TestCase):
    """v0.1.8 코드 리뷰 High 심각도 결함 2건 회귀 방지 테스트."""

    def test_catalog_hit_exposes_only_include_names_and_hide_creator(self):
        hit = check_known_catalog("blob_remover.package")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["matched_catalog"], "Blob Remover")
        self.assertTrue(hit["hide_creator"])
        self.assertEqual(hit["only_include_names"], ["blob_remover.package"])

    def test_blob_remover_extracts_only_target_package_from_shared_zip(self):
        shared_zip = _make_zip_bytes(
            {
                "blob_remover.package": b"DBPF\x02\x00\x00\x00blob_new_v2",
                "vellasim  - CAS BG - Aelia Autumn - Burnt Orange.package": b"DBPF\x02\x00\x00\x00bg_1",
                "vellasim  - CAS BG - Aelia Autumn - Chocolate.package": b"DBPF\x02\x00\x00\x00bg_2",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods" / "CAS_Tools"
            mods_dir.mkdir(parents=True)
            local_blob = mods_dir / "blob_remover.package"
            local_blob.write_bytes(b"DBPF\x02\x00\x00\x00blob_old_v1")

            updater = ModUpdater(
                tmp_dir / "Mods",
                tmp_dir / "mods_manifest.json",
                BackupManager(tmp_dir / "backups"),
            )

            def _fake_download(dl_url, dest_path, **kwargs):
                Path(dest_path).write_bytes(shared_zip)

            mod_obj = {
                "name": "CustomSubfolderName",
                "file_path": str(local_blob),
                "unit_files": [str(local_blob)],
            }
            upd_info = {
                "download_url": "https://download1500.mediafire.com/abc/146jf6qlact9cs8/vellasim+-+CAS+Background+Colors.zip",
                "asset_name": "vellasim - CAS Background Colors.zip",
                "page_url": "https://www.mediafire.com/?146jf6qlact9cs8",
                "latest_version": "2016.07.26",
            }

            with patch("src.updater.download_file", side_effect=_fake_download):
                installed = updater.update_mod(mod_obj, upd_info, overwrite_mode="all")

            self.assertEqual(installed, ["blob_remover.package"])
            self.assertEqual(local_blob.read_bytes(), b"DBPF\x02\x00\x00\x00blob_new_v2")
            installed_files = sorted(p.name for p in mods_dir.glob("*.package"))
            self.assertEqual(installed_files, ["blob_remover.package"])

    def test_catalog_option_presets_without_url_resolves_selected_and_cleans_other_variant(self):
        cat_hit = check_known_catalog("SimsiPhone2.package")
        self.assertIsNotNone(cat_hit)
        self.assertEqual(cat_hit["matched_catalog"], "SimsiPhone 2")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods" / "SimsiPhone"
            mods_dir.mkdir(parents=True)
            old_v20 = mods_dir / "SimsiPhone2.package"
            old_v20.write_bytes(b"DBPF\x02\x00\x00\x00simsiphone_v20")

            updater = ModUpdater(
                tmp_dir / "Mods",
                tmp_dir / "mods_manifest.json",
                BackupManager(tmp_dir / "backups"),
            )
            api = app_main.Sims4ModUpdaterAPI(tmp_dir)

            url_v20 = "https://www.patreon.com/file?h=121866020&m=111"
            url_v21 = "https://www.patreon.com/file?h=121866020&m=222"
            payloads = {
                url_v20: b"DBPF\x02\x00\x00\x00simsiphone_v20_remote",
                url_v21: b"DBPF\x02\x00\x00\x00simsiphone_v21_remote",
            }
            downloaded_urls: list[str] = []

            def _fake_download(dl_url, dest_path, **kwargs):
                downloaded_urls.append(dl_url)
                Path(dest_path).write_bytes(payloads[dl_url])

            # 스크래핑 시 구버전(v2.0)이 먼저 대표 파일로 잡히고 remote variant_choices가 비어 있는 상황 재현
            fake_upd = {
                "has_update": True,
                "latest_version": "Patreon (v2.1)",
                "download_url": url_v20,
                "asset_name": "SimsiPhone2.package",
                "page_url": "https://www.patreon.com/Simsiboy/posts/simsiphone-2-121866020",
                "is_multi_file_bundle": True,
                "variant_choices": [],
                "requires_option_modal": True,
                "catalog_option_presets": cat_hit["option_presets"],
                "all_remote_files": [
                    ("SimsiPhone2.package", url_v20),
                    ("SimsiPhone2_1.package", url_v21),
                ],
            }
            unit = {
                "name": "SimsiPhone2.package",
                "folder_name": "SimsiPhone",
                "install_folder": "SimsiPhone",
                "primary_file": "SimsiPhone2.package",
                "primary_file_name": "SimsiPhone2.package",
                "file_path": str(old_v20),
                "primary_file_path": str(old_v20),
                "unit_files": [str(old_v20)],
            }
            with patch.object(updater, "check_mod_update", return_value=dict(fake_upd)):
                mod_id, built = api._build_mod_entry(
                    1, unit, updater, {}, check_remote=True, manifest_ver_map={}
                )
            api._mod_cache[mod_id] = built

            # 사용자가 옵션 모달에서 최신 권장 버전(SimsiPhone2_1.package) 선택
            set_res = api.set_mod_variant(mod_id, "SimsiPhone2_1.package")
            self.assertTrue(set_res["ok"])

            with patch("src.updater.download_file", side_effect=_fake_download):
                installed = updater.update_mod(
                    built["mod_cfg"],
                    built["update_info"],
                    overwrite_mode="all",
                )

            self.assertEqual(downloaded_urls, [url_v21])
            self.assertEqual(installed, ["SimsiPhone2_1.package"])
            self.assertTrue((mods_dir / "SimsiPhone2_1.package").exists())
            self.assertFalse((mods_dir / "SimsiPhone2.package").exists())

    def test_mts_catalog_presets_filter_unselected_archives_and_timestamped_urls(self):
        cat_unspoil = check_known_catalog("Unspoilable coffee.package")
        self.assertIsNotNone(cat_unspoil)
        self.assertEqual(cat_unspoil["matched_catalog"], "Unspoilable Drinks")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods" / "Unspoilable"
            mods_dir.mkdir(parents=True)
            local_coffee = mods_dir / "Unspoilable coffee.package"
            local_coffee.write_bytes(b"DBPF\x02\x00\x00\x00old_coffee")

            updater = ModUpdater(
                tmp_dir / "Mods",
                tmp_dir / "mods_manifest.json",
                BackupManager(tmp_dir / "backups"),
            )

            # MTS 실제 페이지 링크처럼 &v= 타임스탬프가 붙어 있고, 스크래핑 대표 파일이 애드온으로 잡힌 상황 재현
            url_all = "https://chii.modthesims.info/getfile.php?file=2001480&v=1620500001"
            url_coffee = "https://chii.modthesims.info/getfile.php?file=2001482&v=1620500002"
            url_tray = "https://chii.modthesims.info/getfile.php?file=1929748&v=1620500003"
            url_fizz = "https://chii.modthesims.info/getfile.php?file=2013696&v=1620500004"
            url_bar_dlc = "https://chii.modthesims.info/getfile.php?file=1961069&v=1620500005"

            zip_payloads = {
                url_all: _make_zip_bytes(
                    {
                        "Unspoilable water.package": b"DBPF\x02\x00\x00\x00water",
                        "Unspoilable coffee.package": b"DBPF\x02\x00\x00\x00coffee_all",
                    }
                ),
                url_coffee: _make_zip_bytes(
                    {"Unspoilable coffee.package": b"DBPF\x02\x00\x00\x00coffee_only_new"}
                ),
                url_tray: _make_zip_bytes(
                    {"Unspoilable tray drinks.package": b"DBPF\x02\x00\x00\x00tray_only"}
                ),
                url_fizz: _make_zip_bytes(
                    {"Unspoilable_Fizz_drink.package": b"DBPF\x02\x00\x00\x00fizz_addon"}
                ),
                url_bar_dlc: _make_zip_bytes(
                    {"Unspoilable bar drinks DLCs update.package": b"DBPF\x02\x00\x00\x00bar_dlc"}
                ),
            }
            downloaded_urls: list[str] = []

            def _fake_download(dl_url, dest_path, **kwargs):
                downloaded_urls.append(dl_url)
                # tar/zip 추출 테스트를 위해 ZIP 매직 바이트 저장 (extract_zip이 확장자 기반이므로 테스트에서는 .zip 아카이브 검증도 병행)
                Path(dest_path).write_bytes(zip_payloads[dl_url])

            upd_info = {
                "download_url": url_fizz,
                "asset_name": "Unspoilable_Fizz_drink.rar",
                "page_url": "https://modthesims.info/d/641778/unspoilable-drinks.html",
                "latest_version": "2021.05.08",
                "variant_choices": [],
                "catalog_option_presets": cat_unspoil["option_presets"],
                "requires_option_modal": True,
                "selected_variant": "Unspoilable_coffee.rar",
                "optional_addons": cat_unspoil["optional_addons"],
                "selected_addons": ["Unspoilable_Fizz_drink.rar"],
                "all_remote_files": [
                    ("Unspoilable_drinks.rar", url_all),
                    ("Unspoilable_coffee.rar", url_coffee),
                    ("Unspoilable_tray_drinks (backyard stuff dlc).rar", url_tray),
                    ("Unspoilable_Fizz_drink.rar", url_fizz),
                    ("Unspoilable_bar_drinks_DLCs_update.rar", url_bar_dlc),
                ],
            }
            mod_obj = {
                "name": "Unspoilable coffee.package",
                "file_path": str(local_coffee),
                "unit_files": [str(local_coffee)],
            }

            def _fake_extract(zp, td, **kw):
                out_paths = []
                with zipfile.ZipFile(zp) as zf:
                    for info in zf.infolist():
                        dest = td / info.filename
                        dest.write_bytes(zf.read(info.filename))
                        out_paths.append(dest)
                return out_paths

            with patch("src.updater.download_file", side_effect=_fake_download), patch(
                "src.updater.verify_downloaded_mod_file", return_value=None
            ), patch("src.updater.extract_zip", side_effect=_fake_extract):
                updater.update_mod(mod_obj, upd_info, overwrite_mode="all")

            # 선택된 본체(Unspoilable_coffee.rar)와 체크된 애드온(Unspoilable_Fizz_drink.rar)만 다운로드되어야 함
            self.assertEqual(downloaded_urls, [url_coffee, url_fizz])
            self.assertEqual(local_coffee.read_bytes(), b"DBPF\x02\x00\x00\x00coffee_only_new")
            self.assertTrue((mods_dir / "Unspoilable_Fizz_drink.package").exists())
            self.assertFalse((mods_dir / "Unspoilable water.package").exists())
            self.assertFalse((mods_dir / "Unspoilable tray drinks.package").exists())
            self.assertFalse((mods_dir / "Unspoilable bar drinks DLCs update.package").exists())

    def test_playground_variant_switch_cleans_conflicting_package(self):
        cat_pg = check_known_catalog("PlaygroundAllAges.package")
        self.assertIsNotNone(cat_pg)
        self.assertEqual(cat_pg["matched_catalog"], "Teens and Adults Can Play on Playgrounds")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods" / "Playground"
            mods_dir.mkdir(parents=True)
            old_all_ages = mods_dir / "PlaygroundAllAges.package"
            old_all_ages.write_bytes(b"DBPF\x02\x00\x00\x00all_ages_old")

            updater = ModUpdater(
                tmp_dir / "Mods",
                tmp_dir / "mods_manifest.json",
                BackupManager(tmp_dir / "backups"),
            )

            url_inc = "https://chii.modthesims.info/getfile.php?file=2041787&v=1629276736"
            url_all = "https://chii.modthesims.info/getfile.php?file=1899781&v=1579702681"
            url_teens = "https://chii.modthesims.info/getfile.php?file=1899782&v=1579702705"
            downloaded_urls: list[str] = []

            def _fake_download(dl_url, dest_path, **kwargs):
                downloaded_urls.append(dl_url)
                Path(dest_path).write_bytes(
                    _make_zip_bytes({"PlaygroundTeens.package": b"DBPF\x02\x00\x00\x00teens_new"})
                )

            def _fake_extract(zp, td, **kw):
                out_paths = []
                with zipfile.ZipFile(zp) as zf:
                    for info in zf.infolist():
                        dest = td / info.filename
                        dest.write_bytes(zf.read(info.filename))
                        out_paths.append(dest)
                return out_paths

            upd_info = {
                "download_url": url_inc,
                "asset_name": "PlaygroundAllAges-IncToddlers.rar",
                "page_url": "https://modthesims.info/d/637343/teens-and-adults-can-play-on-playgrounds.html",
                "latest_version": "2023.03.28",
                "variant_choices": [],
                "catalog_option_presets": cat_pg["option_presets"],
                "requires_option_modal": True,
                "selected_variant": "PlaygroundTeens.rar",
                "all_remote_files": [
                    ("PlaygroundAllAges-IncToddlers.rar", url_inc),
                    ("PlaygroundAllAges.rar", url_all),
                    ("PlaygroundTeens.rar", url_teens),
                ],
            }
            mod_obj = {
                "name": "PlaygroundAllAges.package",
                "file_path": str(old_all_ages),
                "unit_files": [str(old_all_ages)],
            }

            with patch("src.updater.download_file", side_effect=_fake_download), patch(
                "src.updater.verify_downloaded_mod_file", return_value=None
            ), patch("src.updater.extract_zip", side_effect=_fake_extract):
                installed = updater.update_mod(mod_obj, upd_info, overwrite_mode="all")

            self.assertEqual(downloaded_urls, [url_teens])
            self.assertEqual(installed, ["PlaygroundTeens.package"])
            self.assertTrue((mods_dir / "PlaygroundTeens.package").exists())
            self.assertFalse((mods_dir / "PlaygroundAllAges.package").exists())


class V018MediumSeverityFixesTests(unittest.TestCase):
    """v0.1.8 코드 리뷰 Medium 심각도 결함 3건 회귀 방지 테스트."""

    def test_open_mod_folder_and_config_reject_dot_or_empty_mods_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            (tmp_dir / "config.json").write_text(
                '{"mods_folder": ".", "scan_subfolder": "tests"}',
                encoding="utf-8",
            )
            outside_file = Path.cwd() / "main.py"

            with patch("src.config.detect_sims4_mods_folder", return_value=None), patch(
                "main.detect_sims4_mods_folder", return_value=None
            ):
                api = app_main.Sims4ModUpdaterAPI(tmp_dir)
                self.assertEqual(api.config_manager.config.get("mods_folder"), "")

                resolved_mods = api._resolve_mods_folder()
                self.assertFalse(api._is_valid_mods_folder(resolved_mods))

                _, sub_rel = api._resolve_scan_target(resolved_mods)
                self.assertEqual(sub_rel, "")

                api._mod_cache["1_test"] = {
                    "unit": {
                        "primary_file_path": str(outside_file),
                        "file_path": str(outside_file),
                        "unit_files": [str(outside_file)],
                    },
                    "entry": {"name": "TestMod", "conflictPaths": []},
                }
                res = api.open_mod_folder("1_test")
                self.assertFalse(res["ok"])
                self.assertIn("Mods 폴더", res["error"])

    def test_archive_variant_and_addon_installed_detection_and_toggle(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods"
            pg_dir = mods_dir / "Playground"
            ud_dir = mods_dir / "Unspoilable"
            rm_dir = mods_dir / "MainMenu"
            for d in (pg_dir, ud_dir, rm_dir):
                d.mkdir(parents=True)

            updater = ModUpdater(mods_dir, tmp_dir / "mods_manifest.json")
            api = app_main.Sims4ModUpdaterAPI(tmp_dir)

            # 1) PlaygroundTeens.package 설치 시 PlaygroundTeens.rar 프리셋이 자동 선택되어야 함
            pg_pkg = pg_dir / "PlaygroundTeens.package"
            pg_pkg.write_bytes(b"DBPF\x02\x00\x00\x00teens")
            _, pg_built = api._build_mod_entry(
                1,
                {
                    "name": "PlaygroundTeens.package",
                    "folder_name": "Playground",
                    "primary_file": "PlaygroundTeens.package",
                    "primary_file_name": "PlaygroundTeens.package",
                    "file_path": str(pg_pkg),
                    "primary_file_path": str(pg_pkg),
                    "unit_files": [str(pg_pkg)],
                },
                updater,
                {},
                check_remote=False,
                manifest_ver_map={},
            )
            self.assertEqual(pg_built["entry"]["selectedVariant"], "PlaygroundTeens.rar")

            # 2) Unspoilable Drinks: 커피 단독 + 탄산음료 애드온 설치 시 단독 프리셋과 애드온이 모두 감지되어야 함
            ud_coffee = ud_dir / "Unspoilable coffee.package"
            ud_fizz = ud_dir / "Unspoilable_Fizz_drink.package"
            ud_coffee.write_bytes(b"DBPF\x02\x00\x00\x00coffee")
            ud_fizz.write_bytes(b"DBPF\x02\x00\x00\x00fizz")
            _, ud_built = api._build_mod_entry(
                2,
                {
                    "name": "Unspoilable coffee.package",
                    "folder_name": "Unspoilable",
                    "primary_file": "Unspoilable coffee.package",
                    "primary_file_name": "Unspoilable coffee.package",
                    "file_path": str(ud_coffee),
                    "primary_file_path": str(ud_coffee),
                    "unit_files": [str(ud_coffee), str(ud_fizz)],
                },
                updater,
                {},
                check_remote=False,
                manifest_ver_map={},
            )
            self.assertEqual(ud_built["entry"]["selectedVariant"], "Unspoilable_coffee.rar")
            self.assertEqual(ud_built["entry"]["selectedAddons"], ["Unspoilable_Fizz_drink.rar"])

            # 통합팩 파일(water)이 함께 있으면 통합 메인팩 프리셋(Unspoilable_drinks.rar)으로 감지되어야 함
            ud_water = ud_dir / "Unspoilable water.package"
            ud_water.write_bytes(b"DBPF\x02\x00\x00\x00water")
            _, ud_all_built = api._build_mod_entry(
                3,
                {
                    "name": "Unspoilable coffee.package",
                    "folder_name": "Unspoilable",
                    "primary_file": "Unspoilable coffee.package",
                    "primary_file_name": "Unspoilable coffee.package",
                    "file_path": str(ud_coffee),
                    "primary_file_path": str(ud_coffee),
                    "unit_files": [str(ud_coffee), str(ud_water), str(ud_fizz)],
                },
                updater,
                {},
                check_remote=False,
                manifest_ver_map={},
            )
            self.assertEqual(ud_all_built["entry"]["selectedVariant"], "Unspoilable_drinks.rar")

            # 3) Refreshed Main Menu 3: 배경 팩(.zip)에서 풀린 .package로 애드온 설치 상태 감지 및 해제 시 '옵션 변경' 전환
            rm_base = rm_dir / "SimMattically_RefreshedMainMenu3_BASE.package"
            rm_orig_bg = rm_dir / "SimMattically_OriginalGameBackgrounds_BaseGame_#cc2aaadd481bc64d.package"
            rm_base.write_bytes(b"DBPF\x02\x00\x00\x00rm_base")
            rm_orig_bg.write_bytes(b"DBPF\x02\x00\x00\x00rm_orig_bg")
            cat_rm = check_known_catalog("SimMattically_RefreshedMainMenu3_BASE.package")
            fake_rm_upd = {
                "has_update": False,
                "sha256_verified_latest": True,
                "latest_version": "Patreon (v3.2.1)",
                "download_url": "https://www.patreon.com/file?h=133777443&m=1",
                "asset_name": "SimMattically_RefreshedMainMenu3_BASE.zip",
                "page_url": "https://www.patreon.com/SimMattically/posts/refreshed-main-3-133777443",
                "requires_option_modal": True,
                "catalog_option_presets": cat_rm["option_presets"],
                "optional_addons": cat_rm["optional_addons"],
                "all_remote_files": [
                    ("SimMattically_RefreshedMainMenu3_BASE.zip", "https://www.patreon.com/file?h=133777443&m=1"),
                    ("SimMattically_OriginalGameBackgroundsPack.zip", "https://www.patreon.com/file?h=133777443&m=2"),
                ],
            }
            with patch.object(updater, "check_mod_update", return_value=dict(fake_rm_upd)):
                rm_id, rm_built = api._build_mod_entry(
                    4,
                    {
                        "name": "SimMattically_RefreshedMainMenu3_BASE.package",
                        "folder_name": "MainMenu",
                        "primary_file": "SimMattically_RefreshedMainMenu3_BASE.package",
                        "primary_file_name": "SimMattically_RefreshedMainMenu3_BASE.package",
                        "file_path": str(rm_base),
                        "primary_file_path": str(rm_base),
                        "unit_files": [str(rm_base), str(rm_orig_bg)],
                    },
                    updater,
                    {},
                    check_remote=True,
                    manifest_ver_map={},
                )
            self.assertEqual(
                rm_built["entry"]["selectedAddons"],
                ["SimMattically_OriginalGameBackgroundsPack.zip"],
            )
            self.assertEqual(rm_built["entry"]["statusType"], "latest")

            api._mod_cache[rm_id] = rm_built
            toggle_res = api.set_mod_variant(
                rm_id,
                "SimMattically_RefreshedMainMenu3_BASE.zip",
                selected_addons=[],
            )
            self.assertTrue(toggle_res["ok"])
            self.assertEqual(toggle_res["entry"]["statusType"], "update")
            self.assertEqual(toggle_res["entry"]["statusText"], "옵션 변경")

    def test_unchecking_archive_addon_removes_extracted_member_packages(self):
        cat_rm = check_known_catalog("SimMattically_RefreshedMainMenu3_BASE.package")
        self.assertIsNotNone(cat_rm)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            rm_dir = tmp_dir / "Mods" / "MainMenu"
            rm_dir.mkdir(parents=True)
            base_pkg = rm_dir / "SimMattically_RefreshedMainMenu3_BASE.package"
            def_bg_pkg = rm_dir / "SimMattically_RefreshedMainMenu3_DefaultBackground_#e7f1bfe1a7b056c9.package"
            orig_bg_pkg = rm_dir / "SimMattically_OriginalGameBackgrounds_BaseGame_#cc2aaadd481bc64d.package"
            legacy_bg_pkg = rm_dir / "SimMattically_LegacyBackgrounds_Garden_#f2bd81485e071775.package"
            for p in (base_pkg, def_bg_pkg, orig_bg_pkg, legacy_bg_pkg):
                p.write_bytes(b"DBPF\x02\x00\x00\x00old")

            updater = ModUpdater(
                tmp_dir / "Mods",
                tmp_dir / "mods_manifest.json",
                BackupManager(tmp_dir / "backups"),
            )

            base_url = "https://www.patreon.com/file?h=133777443&m=1"
            orig_url = "https://www.patreon.com/file?h=133777443&m=2"
            legacy_url = "https://www.patreon.com/file?h=133777443&m=3"

            base_zip = _make_zip_bytes(
                {
                    base_pkg.name: b"DBPF\x02\x00\x00\x00base_new",
                    def_bg_pkg.name: b"DBPF\x02\x00\x00\x00def_bg_new",
                }
            )
            downloaded_urls: list[str] = []

            def _fake_download(dl_url, dest_path, **kwargs):
                downloaded_urls.append(dl_url)
                Path(dest_path).write_bytes(base_zip)

            upd_info = {
                "download_url": base_url,
                "asset_name": "SimMattically_RefreshedMainMenu3_BASE.zip",
                "page_url": "https://www.patreon.com/SimMattically/posts/refreshed-main-3-133777443",
                "latest_version": "3.2.1",
                "requires_option_modal": True,
                "catalog_option_presets": cat_rm["option_presets"],
                "selected_variant": "SimMattically_RefreshedMainMenu3_BASE.zip",
                "optional_addons": cat_rm["optional_addons"],
                "selected_addons": [],
                "all_remote_files": [
                    ("SimMattically_RefreshedMainMenu3_BASE.zip", base_url),
                    ("SimMattically_OriginalGameBackgroundsPack.zip", orig_url),
                    ("SimMattically_LegacyBackgroundsPack.zip", legacy_url),
                ],
            }
            mod_obj = {
                "name": base_pkg.name,
                "file_path": str(base_pkg),
                "unit_files": [str(base_pkg), str(def_bg_pkg), str(orig_bg_pkg), str(legacy_bg_pkg)],
            }

            with patch("src.updater.download_file", side_effect=_fake_download):
                updater.update_mod(mod_obj, upd_info, overwrite_mode="all")

            self.assertEqual(downloaded_urls, [base_url])
            self.assertTrue(base_pkg.exists())
            self.assertTrue(def_bg_pkg.exists())
            self.assertFalse(orig_bg_pkg.exists())
            self.assertFalse(legacy_bg_pkg.exists())

    def test_objectives_package_keyword_does_not_collide_with_other_mods(self):
        exact_hit = check_known_catalog("Objectives.package")
        self.assertIsNotNone(exact_hit)
        self.assertEqual(exact_hit["matched_catalog"], "Career Mega Pack")

        subpath_hit = check_known_catalog("MOD/AllCareers/Objectives.package")
        self.assertIsNotNone(subpath_hit)
        self.assertEqual(subpath_hit["matched_catalog"], "Career Mega Pack")

        display_hit = check_known_catalog("MOD\\AllCareers › Objectives.package")
        self.assertIsNotNone(display_hit)
        self.assertEqual(display_hit["matched_catalog"], "Career Mega Pack")

        folder_hit = check_known_catalog("MOD\\AllCareers")
        self.assertIsNotNone(folder_hit)
        self.assertEqual(folder_hit["matched_catalog"], "Career Mega Pack")

        mega_extra_hit = check_known_catalog("Midnitetech_Careers_Banking.package")
        self.assertIsNotNone(mega_extra_hit)
        self.assertEqual(mega_extra_hit["matched_catalog"], "Career Mega Pack")

        standalone_banking_hit = check_known_catalog("Midnitetech_Career_Banking.package")
        self.assertIsNotNone(standalone_banking_hit)
        self.assertEqual(standalone_banking_hit["matched_catalog"], "Banking")

        self.assertIsNone(check_known_catalog("CustomAspiration_Objectives.package"))
        self.assertIsNone(check_known_catalog("SomeCreator_QuestObjectives.package"))

    def test_career_mega_pack_in_mod_allcareers_invalidates_daily_cache_and_scans(self):
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            mods_dir = base_dir / "Mods"
            mod_root = mods_dir / "MOD"
            mod_root.mkdir(parents=True)
            (base_dir / "config.json").write_text(
                json.dumps({"mods_folder": str(mods_dir)}), encoding="utf-8"
            )

            api = app_main.Sims4ModUpdaterAPI(base_dir=base_dir)
            api._save_daily_scan_cache(
                mods_dir,
                mods_list=[],
                summary={"total": 0, "update": 0, "conflict": 0, "latest": 0},
                mod_cache={},
                scan_subfolder="",
            )
            self.assertIsNotNone(api._load_daily_scan_cache(mods_dir))

            all_careers_dir = mod_root / "AllCareers"
            all_careers_dir.mkdir(parents=True)
            (all_careers_dir / "Midnitetech_Careers_Accounting.package").write_bytes(b"DBPF" + b"\x00" * 64)
            (all_careers_dir / "Midnitetech_Careers_Banking.package").write_bytes(b"DBPF" + b"\x00" * 64)
            (all_careers_dir / "Objectives.package").write_bytes(b"DBPF" + b"\x00" * 64)

            self.assertIsNone(api._load_daily_scan_cache(mods_dir))

            scan_res = api.scan_mods(check_remote=False)
            self.assertTrue(scan_res.get("ok"))
            mods = scan_res.get("mods") or []
            self.assertEqual(len(mods), 1)
            self.assertEqual(mods[0]["name"], "Career Mega Pack")
            self.assertEqual(mods[0]["author"], "midnitetech")

    def test_scan_cache_schema_version_bumped_for_v018(self):
        self.assertGreaterEqual(app_main.Sims4ModUpdaterAPI.SCAN_CACHE_SCHEMA_VERSION, 42)

    def test_refreshed_main_menu_3_alternative_logo_groups_and_verifies_without_legacy_collision(self):
        from src.scanner import ModScanner
        from src.utils import verify_downloaded_mod_file

        v3_hit = check_known_catalog("SimMattically_RefreshedMainMenu3_Optional_AlternativeLogo.package")
        self.assertIsNotNone(v3_hit)
        self.assertEqual(v3_hit["matched_catalog"], "Refreshed Main Menu 3")

        legacy_hit = check_known_catalog("SimMattically_RefreshedMainMenu_Optional_AlternativeLogo.package")
        self.assertIsNotNone(legacy_hit)
        self.assertEqual(
            legacy_hit["matched_catalog"],
            "SimMattically_RefreshedMainMenu_Optional_AlternativeLogo",
        )

        self.assertIsNone(check_known_catalog("SomeOtherMod_Optional_AlternativeLogo.package"))

        with tempfile.TemporaryDirectory() as tmp:
            mods_dir = Path(tmp) / "Mods"
            rm3_dir = mods_dir / "MOD" / "Refreshed Main Menu 3"
            rm3_dir.mkdir(parents=True)
            base_p = rm3_dir / "SimMattically_RefreshedMainMenu3_BASE.package"
            logo_p = rm3_dir / "SimMattically_RefreshedMainMenu3_Optional_AlternativeLogo.package"
            base_p.write_bytes(b"DBPF" + b"\x00" * 128)
            logo_p.write_bytes(b"DBPF" + b"\x00" * 128)

            units = ModScanner(mods_dir).scan_updatable_mod_units()
            self.assertEqual(len(units), 1)
            self.assertEqual(units[0]["package_count"], 2)

            verify_downloaded_mod_file(
                logo_p,
                expected_target_name="SimMattically_RefreshedMainMenu3_BASE.package",
                target_dir=rm3_dir,
            )

    def test_pin_verified_url_does_not_overwrite_manifest_on_transient_read_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods_dir = root / "Mods"
            mods_dir.mkdir(parents=True)
            manifest_path = root / "mods_manifest.json"
            updater = ModUpdater(mods_dir, manifest_path)
            existing_mods = [
                {
                    "name": "ExistingA.package",
                    "local_file": "ExistingA.package",
                    "pinned_page_url": "https://www.patreon.com/posts/existing-a-1",
                },
                {
                    "name": "ExistingB.package",
                    "local_file": "ExistingB.package",
                    "pinned_page_url": "https://www.patreon.com/posts/existing-b-2",
                },
            ]
            updater.save_manifest(existing_mods)
            ModUpdater._MANIFEST_CACHE.clear()

            orig_open = open

            def _locked_read_open(file, mode="r", *args, **kwargs):
                if Path(file).resolve() == manifest_path.resolve() and "r" in mode:
                    raise PermissionError("Transient file lock during read")
                return orig_open(file, mode, *args, **kwargs)

            with patch("builtins.open", side_effect=_locked_read_open):
                updater.pin_verified_url(
                    {"name": "NewMod.package", "folder_name": "MOD"},
                    "https://www.patreon.com/posts/new-mod-3",
                    latest_ver="1.0",
                    local_file_name="NewMod.package",
                )

            preserved = updater.load_manifest()
            self.assertEqual(len(preserved), 2)
            self.assertEqual(
                {m["name"] for m in preserved},
                {"ExistingA.package", "ExistingB.package"},
            )

    def test_playground_duplicate_package_presets_disambiguate_and_allow_variant_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            mods_dir = base_dir / "Mods"
            pg_dir = mods_dir / "MOD" / "Playgrounds"
            pg_dir.mkdir(parents=True)
            pg_pkg = pg_dir / "PlaygroundAllAges.package"
            pg_pkg.write_bytes(b"DBPF" + b"\x00" * 128)
            (base_dir / "config.json").write_text(
                json.dumps({"mods_folder": str(mods_dir)}), encoding="utf-8"
            )
            (base_dir / "mods_manifest.json").write_text(
                json.dumps(
                    {
                        "mods": [
                            {
                                "name": "PlaygroundAllAges.package",
                                "local_file": "PlaygroundAllAges.package",
                                "pinned_page_url": "https://modthesims.info/d/637343/teens-and-adults-can-play-on-playgrounds.html",
                                "current_version": "2023.03.28",
                                "installed_asset_name": "PlaygroundAllAges-IncToddlers.rar",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            api = app_main.Sims4ModUpdaterAPI(base_dir=base_dir)
            scan_res = api.scan_mods(check_remote=False)
            self.assertTrue(scan_res.get("ok"))
            entry = scan_res["mods"][0]
            installed_vcs = [vc["file_name"] for vc in entry["variantChoices"] if vc.get("installed")]
            self.assertEqual(installed_vcs, ["PlaygroundAllAges-IncToddlers.rar"])

            # 최신 상태에서 PlaygroundAllAges.rar(유아·노인 제외)로 전환 시 '옵션 변경' 활성화 확인
            mod_id = entry["id"]
            with api._cache_lock:
                api._mod_cache[mod_id]["entry"]["statusType"] = "latest"
                api._mod_cache[mod_id]["entry"]["statusText"] = "최신버전"
            sw_res = api.set_mod_variant(mod_id, "PlaygroundAllAges.rar")
            self.assertTrue(sw_res.get("ok"))
            self.assertEqual(sw_res["entry"]["statusType"], "update")
            self.assertEqual(sw_res["entry"]["statusText"], "옵션 변경")

    def test_local_fingerprint_detects_ww_animation_changes_inside_top_cc_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            mods_dir = base_dir / "Mods"
            cc_dir = mods_dir / "7 CC"
            cc_dir.mkdir(parents=True)
            (cc_dir / "PlainHairCC.package").write_bytes(b"DBPF" + b"\x00" * 64)
            (base_dir / "config.json").write_text(
                json.dumps({"mods_folder": str(mods_dir)}), encoding="utf-8"
            )

            api = app_main.Sims4ModUpdaterAPI(base_dir=base_dir)
            api._save_daily_scan_cache(
                mods_dir,
                mods_list=[],
                summary={"total": 0, "update": 0, "conflict": 0, "latest": 0},
                mod_cache={},
                scan_subfolder="",
            )
            self.assertIsNotNone(api._load_daily_scan_cache(mods_dir))

            # 최상위 CC 폴더 하위에 WW 애니메이션 폴더가 새로 추가되면 지문이 변해 당일 캐시가 무효화되어야 함
            sub_anim_dir = cc_dir / "WW Animations"
            sub_anim_dir.mkdir(parents=True)
            (sub_anim_dir / "WW_Amra72_Animations.package").write_bytes(b"DBPF" + b"\x00" * 64)

            self.assertIsNone(api._load_daily_scan_cache(mods_dir))

    def test_empty_and_corrupt_manifest_self_heals_without_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods_dir = root / "Mods"
            mods_dir.mkdir(parents=True)
            manifest_path = root / "mods_manifest.json"
            updater = ModUpdater(mods_dir, manifest_path)

            # 1) 0바이트 빈 파일 -> 오류 없이 {"mods": []}로 자가 복구
            manifest_path.write_text("", encoding="utf-8")
            self.assertEqual(updater.load_manifest(), [])
            repaired = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(repaired, {"mods": []})

            # 2) 손상된 JSON -> .corrupt.*.bak 백업 후 {"mods": []}로 자가 복구
            manifest_path.write_text("{broken json", encoding="utf-8")
            self.assertEqual(updater.load_manifest(), [])
            repaired2 = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(repaired2, {"mods": []})
            backups = list(root.glob("mods_manifest.json.corrupt.*.bak"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken json")

    def test_manifest_concurrent_read_write_never_truncates_or_fails(self):
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods_dir = root / "Mods"
            mods_dir.mkdir(parents=True)
            manifest_path = root / "mods_manifest.json"
            updater = ModUpdater(mods_dir, manifest_path)
            updater.save_manifest([])

            errors: list[Exception] = []

            def _worker(i: int) -> None:
                try:
                    mod_obj = {"name": f"mod_{i}.package", "folder_name": "MOD"}
                    updater.pin_verified_url(
                        mod_obj,
                        f"https://www.patreon.com/posts/test-{i}",
                        latest_ver="1.0",
                        local_file_name=f"mod_{i}.package",
                    )
                    _ = updater.load_manifest()
                except Exception as exc:
                    errors.append(exc)

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(_worker, range(24)))

            self.assertEqual(errors, [])
            final_mods = updater.load_manifest()
            self.assertEqual(len(final_mods), 24)
            # 임시 .tmp 파일이 잔류하지 않아야 함
            self.assertEqual(list(root.glob("mods_manifest.json.*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
