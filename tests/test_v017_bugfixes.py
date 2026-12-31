import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import main as app_main
from src.backup import BackupManager
from src.finder import (
    _is_library_catalog_mismatch,
    _match_score_mod_name,
    _parse_tuning_and_module_clues,
    check_known_catalog,
    extract_date_from_filename,
    extract_mod_file_metadata,
    extract_version_from_filename,
    inspect_remote_mod_page,
    is_safe_remote_file_match,
    smart_tokenize,
)
from src.updater import ModUpdater
from src.utils import (
    DangerousFileExtensionError,
    ZipSlipSecurityError,
    _REMOTE_HASH_PROBE_CACHE,
    _can_supersede_renamed_mod_file,
    calculate_sha256,
    collapse_dotted_acronyms,
    probe_remote_mod_hashes,
    verify_downloaded_mod_file,
)


ROOT_DIR = Path(__file__).resolve().parent.parent


def _make_ts4script_bytes(inner_name: str = "mod_main.pyc", payload: bytes = b"py_bytecode_v1") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(inner_name, payload)
    return buf.getvalue()


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class _FakeHttpResponse:
    def __init__(self, *, status_code: int = 200, text: str = "", json_data=None, content: bytes = b"", url: str = ""):
        self.status_code = status_code
        self._text = text
        self._json_data = json_data
        self.content = content
        self.url = url
        self.headers = {"content-length": str(len(content))} if content else {}

    @property
    def text(self) -> str:
        return self._text

    def json(self):
        return self._json_data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 8192):
        for idx in range(0, len(self.content), chunk_size):
            yield self.content[idx : idx + chunk_size]

    def close(self) -> None:
        return None


class Bug1ToolMismappingTests(unittest.TestCase):
    """버그 1 ('T.O.O.L' / '부밖사이' -> Tmex-AllScenarios 오매칭·오변환) 회귀 방지 테스트."""

    def test_dotted_acronym_collapse_and_tokenize(self):
        self.assertEqual(collapse_dotted_acronyms("Tmex-T.O.O.L.ts4script"), "Tmex-TOOL.ts4script")
        self.assertEqual(collapse_dotted_acronyms("T.O.O.L v2.8.8"), "TOOL v2.8.8")
        # 버전 번호는 망가지지 않아야 함
        self.assertEqual(collapse_dotted_acronyms("Mod v1.2.3.package"), "Mod v1.2.3.package")

        toks = smart_tokenize("Tmex-T.O.O.L.ts4script")
        self.assertEqual(toks["creator"].lower(), "tmex")
        self.assertIn("tool", toks["keywords"])

    def test_catalog_separation_tool_vs_allscenarios(self):
        for q in ("Tmex-TOOL.ts4script", "부밖사이", "T.O.O.L", "Tmex-T.O.O.L"):
            hit = check_known_catalog(q)
            self.assertIsNotNone(hit, msg=f"카탈로그 미매칭: {q}")
            self.assertEqual(hit["matched_catalog"], "T.O.O.L")

        hit_as = check_known_catalog("Tmex-AllScenarios.ts4script")
        self.assertIsNotNone(hit_as)
        self.assertEqual(hit_as["matched_catalog"], "All Scenarios")

        self.assertTrue(_is_library_catalog_mismatch("T.O.O.L", "Tmex-AllScenarios.ts4script"))
        self.assertFalse(_is_library_catalog_mismatch("T.O.O.L", "Tmex-TOOL.ts4script"))

    def test_creator_prefix_only_cannot_score_or_pass_gate_or_supersede(self):
        # 제작자 접두어('tmex')만 겹치고 모드 본체명이 다르면 0점 이하
        self.assertLessEqual(_match_score_mod_name("Tmex-TOOL.ts4script", "Tmex-AllScenarios.ts4script"), 0)
        self.assertGreater(_match_score_mod_name("Tmex-TOOL.ts4script", "Tmex-T.O.O.L_v2.8.8.zip"), 25)

        safe, score, reason = is_safe_remote_file_match(
            target_name="부밖사이",
            folder_name="TwistedMexi",
            extracted_meta={
                "inferred_creator": "TwistedMexi",
                "inferred_mod": "TOOL",
                "urls": ["https://www.patreon.com/TwistedMexi"],
            },
            remote_info={
                "status": "free_direct",
                "file_name": "Tmex-AllScenarios.ts4script",
                "title": "All Scenarios v2.4",
                "page_url": "https://www.patreon.com/TwistedMexi/posts/all-scenarios-12345",
            },
            checked_url="https://www.patreon.com/TwistedMexi",
        )
        self.assertFalse(safe, msg=f"T.O.O.L이 AllScenarios를 통과함: score={score}, reason={reason}")
        self.assertFalse(_can_supersede_renamed_mod_file("Tmex-TOOL.ts4script", "Tmex-AllScenarios.ts4script"))
        self.assertTrue(_can_supersede_renamed_mod_file("Tmex-TOOL.ts4script", "Tmex-T.O.O.L_v2.8.8.ts4script"))

    def test_patreon_campaign_attachment_loop_does_not_pick_allscenarios(self):
        campaign_html = '<script>{"campaign_id": "999999"}</script>'
        api_json = {
            "data": [
                {
                    "type": "post",
                    "id": "111",
                    "attributes": {
                        "title": "All Scenarios v2.4 Public Release",
                        "current_user_can_view": True,
                        "url": "https://www.patreon.com/posts/all-scenarios-111",
                    },
                    "relationships": {
                        "attachments_media": {
                            "data": [{"id": "m1"}, {"id": "m2"}],
                        },
                        "media": {"data": []},
                        "attachments": {"data": []},
                    },
                }
            ],
            "included": [
                {
                    "type": "media",
                    "id": "m1",
                    "attributes": {
                        "file_name": "Tmex-AllScenarios.ts4script",
                        "download_url": "https://www.patreon.com/file?h=1&m=1",
                    },
                },
                {
                    "type": "media",
                    "id": "m2",
                    "attributes": {
                        "file_name": "Tmex-AllScenarios.package",
                        "download_url": "https://www.patreon.com/file?h=1&m=2",
                    },
                },
            ],
        }

        def _fake_get(url, **kwargs):
            if "/api/posts" in url:
                return _FakeHttpResponse(status_code=200, json_data=api_json, url=url)
            return _FakeHttpResponse(status_code=200, text=campaign_html, url=url)

        with patch("src.finder._cached_safe_https_get", side_effect=_fake_get):
            res = inspect_remote_mod_page(
                "https://www.patreon.com/TwistedMexi",
                target_mod_name="Tmex-TOOL.ts4script",
                timeout=5,
            )
        self.assertNotEqual(res.get("file_name"), "Tmex-AllScenarios.ts4script")
        self.assertNotEqual(res.get("status"), "free_direct")

    def test_verify_and_update_mod_block_cross_catalog_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods"
            mods_dir.mkdir(parents=True)
            tool_file = mods_dir / "Tmex-TOOL.ts4script"
            tool_bytes = _make_ts4script_bytes("tmex_tool.pyc", b"TOOL v2.8.8")
            tool_file.write_bytes(tool_bytes)

            wrong_dl = tmp_dir / "Tmex-AllScenarios.ts4script"
            wrong_dl.write_bytes(_make_ts4script_bytes("tmex_allscenarios.pyc", b"AllScenarios v2.4"))

            with self.assertRaises(ValueError):
                verify_downloaded_mod_file(wrong_dl, expected_target_name="부밖사이", target_dir=mods_dir)
            self.assertFalse(wrong_dl.exists())

            # ModUpdater.update_mod 도 오다운로드 시 로컬 Tmex-TOOL.ts4script 를 보존해야 함
            updater = ModUpdater(mods_dir, tmp_dir / "mods_manifest.json", BackupManager(tmp_dir / "backups"))

            def _fake_download(url, dest_path, **kwargs):
                Path(dest_path).write_bytes(_make_ts4script_bytes("tmex_allscenarios.pyc", b"AllScenarios v2.4"))
                return Path(dest_path)

            mod_obj = {
                "name": "부밖사이",
                "file_path": str(tool_file),
                "unit_files": [str(tool_file)],
                "catalog_id": "T.O.O.L",
                "homepage": "https://www.curseforge.com/sims4/mods/t-o-o-l",
            }
            upd_info = {
                "download_url": "https://edge.forgecdn.net/files/9999/0/Tmex-AllScenarios.ts4script",
                "asset_name": "Tmex-AllScenarios.ts4script",
                "page_url": "https://www.curseforge.com/sims4/mods/t-o-o-l",
                "latest_version": "v2.4",
            }
            with patch("src.updater.download_file", side_effect=_fake_download):
                with self.assertRaises(ValueError):
                    updater.update_mod(mod_obj, upd_info)

            self.assertTrue(tool_file.exists())
            self.assertEqual(tool_file.read_bytes(), tool_bytes)
            self.assertFalse((mods_dir / "Tmex-AllScenarios.ts4script").exists())


class Bug2SorterSha256Tests(unittest.TestCase):
    """버그 2 ('Sorter' 동일 SHA-256 구버전 오인 및 중복 다운로드) 회귀 방지 테스트."""

    def setUp(self):
        _REMOTE_HASH_PROBE_CACHE.clear()

    def test_sorter_catalog_strict_and_naver_date_isolation(self):
        self.assertEqual(check_known_catalog("Sorter.package")["matched_catalog"], "파이 메뉴 정렬 모드")
        self.assertEqual(check_known_catalog("SorterV21.package")["matched_catalog"], "파이 메뉴 정렬 모드")
        # 타 모드의 '*Sorter.package' 파일명이 바람별 카탈로그에 오매칭되지 않아야 함
        self.assertIsNone(check_known_catalog("InventorySorter.package"))

        naver_html = (
            '<html><head><meta property="og:title" content="[바람별] 파이 메뉴 정렬 모드 / 호불호 수정 모드 (업데이트 2026.06.05)"></head>'
            '<body>'
            '<a href="https://download.blog.naver.com/open/abc/Sorter.package">Sorter.package</a>'
            '<a href="https://download.blog.naver.com/open/def/PersonalityTurnons.package">PersonalityTurnons.package</a>'
            '</body></html>'
        )
        with patch("src.finder._cached_safe_https_get", return_value=_FakeHttpResponse(status_code=200, text=naver_html)):
            res = inspect_remote_mod_page(
                "https://blog.naver.com/wwwindystar/222905723480",
                target_mod_name="Sorter.package",
                timeout=5,
            )
        self.assertEqual(res["file_name"], "Sorter.package")
        self.assertNotEqual(res["version"], "2026.06.05")

    def test_sha256_priority_prevents_false_outdated_and_duplicate_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods"
            mods_dir.mkdir(parents=True)
            manifest_path = tmp_dir / "mods_manifest.json"
            backup_mgr = BackupManager(tmp_dir / "backups")

            sorter_bytes = b"DBPF" + b"sorter_exact_v21_binary_content"
            sorter_sha = hashlib.sha256(sorter_bytes).hexdigest().lower()
            sorter_path = mods_dir / "Sorter.package"
            sorter_path.write_bytes(sorter_bytes)

            def _fake_dl(url, dest_path, **kwargs):
                Path(dest_path).write_bytes(sorter_bytes)
                return Path(dest_path)

            updater = ModUpdater(mods_dir, manifest_path, backup_mgr)
            mod_cfg = {
                "name": "Sorter.package",
                "file_path": str(sorter_path),
                "unit_files": [str(sorter_path)],
                "source_type": "generic_web",
                "homepage": "https://blog.naver.com/wwwindystar/222905723480",
                "catalog_id": "파이 메뉴 정렬 모드",
            }
            remote_res = {
                "status": "free_direct",
                "title": "V21 파이 메뉴 정렬 모드 | 바람별",
                "version": "V21",
                "file_name": "Sorter.package",
                "download_url": "https://download.blog.naver.com/open/1/Sorter.package",
                "page_url": "https://blog.naver.com/wwwindystar/222905723480",
            }

            with patch("src.finder.inspect_remote_mod_page", return_value=remote_res), patch(
                "src.finder.is_safe_remote_file_match", return_value=(True, 100, "공식 카탈로그 검증됨")
            ), patch("src.utils.download_file", side_effect=_fake_dl):
                upd_check = updater.check_mod_update(mod_cfg)

            self.assertTrue(upd_check["sha256_verified_latest"])
            self.assertFalse(upd_check["has_update"])
            self.assertEqual(upd_check["remote_sha256"], sorter_sha)

            # _build_mod_entry에서도 has_update가 강제 True여도 SHA-256 우선 비교로 최신버전 판정 확인
            api = app_main.Sims4ModUpdaterAPI(tmp_dir)
            manifest_stale_map = {
                "sorter.package": {
                    "version": "2026.06.05",
                    "size": len(sorter_bytes),
                    "mtime": 12345,
                    "asset_name": "Sorter.package",
                    "sha256": "",
                    "remote_sha256": "",
                }
            }
            fake_check_payload = {
                "latest_version": "네이버 블로그 (V21.1)",
                "has_update": True,
                "direct_file_detected": True,
                "requires_browser": False,
                "download_url": "https://download.blog.naver.com/open/2/Sorter.package",
                "asset_name": "Sorter.package",
                "page_url": "https://blog.naver.com/wwwindystar/222905723480",
                "matched_creator": "바람별",
                "finder_diagnostics": {"match_stage": "known_catalog", "catalog_name": "파이 메뉴 정렬 모드"},
                "extracted_meta": {},
            }
            unit = {
                "name": "Sorter.package",
                "display_name": "파이 메뉴 정렬 모드",
                "folder_name": "Mods",
                "file_path": str(sorter_path),
                "unit_files": [str(sorter_path)],
                "conflict_paths": [],
                "is_ww_animation": False,
            }
            with patch.object(ModUpdater, "check_mod_update", return_value=fake_check_payload), patch(
                "src.utils.download_file", side_effect=_fake_dl
            ):
                _, bundle = api._build_mod_entry(
                    idx=1,
                    unit=unit,
                    updater=updater,
                    duplicate_map={},
                    check_remote=True,
                    manifest_ver_map=manifest_stale_map,
                )
            entry = bundle["entry"]

            self.assertEqual(entry["statusType"], "latest")
            self.assertEqual(entry["statusText"], "최신버전")
            self.assertFalse(entry["checked"])

            # mods_manifest.json에 local_file_sha256 기록 + mtime 드리프트(1시간) 발생해도 최신 유지 확인
            saved_manifest = json.loads(manifest_path.read_text(encoding="utf-8")).get("mods", [])
            self.assertTrue(any(m.get("local_file_sha256") == sorter_sha for m in saved_manifest))
            old_ts = int(sorter_path.stat().st_mtime) - 3600
            os.utime(sorter_path, (old_ts, old_ts))
            ver_map = api._build_manifest_version_map(updater)
            self.assertEqual(ver_map["sorter.package"]["sha256"], sorter_sha)

            # update_mod 호출 시 동일 해시면 download_file조차 호출하지 않고 스킵해야 함
            with patch("src.updater.download_file") as mock_dl_skip:
                installed = updater.update_mod(
                    mod_cfg,
                    {
                        "download_url": "https://download.blog.naver.com/open/2/Sorter.package",
                        "asset_name": "Sorter.package",
                        "page_url": "https://blog.naver.com/wwwindystar/222905723480",
                        "latest_version": "V21",
                        "remote_sha256": sorter_sha,
                    },
                )
            mock_dl_skip.assert_not_called()
            self.assertEqual(installed, ["Sorter.package"])

            # remote_sha256 없이 update_mod가 직접 실행되어도 다운로드 후 동일 해시면 덮어쓰기/백업 생략
            orig_mtime_ns = sorter_path.stat().st_mtime_ns
            with patch("src.updater.download_file", side_effect=_fake_dl):
                installed2 = updater.update_mod(
                    mod_cfg,
                    {
                        "download_url": "https://download.blog.naver.com/open/3/Sorter.package",
                        "asset_name": "Sorter.package",
                        "page_url": "https://blog.naver.com/wwwindystar/222905723480",
                        "latest_version": "V21",
                    },
                )
            self.assertEqual(installed2, ["Sorter.package"])
            self.assertEqual(sorter_path.stat().st_mtime_ns, orig_mtime_ns)

    def test_zip_member_sha256_probe_and_real_update_when_hash_differs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods"
            mods_dir.mkdir(parents=True)
            manifest_path = tmp_dir / "mods_manifest.json"
            updater = ModUpdater(mods_dir, manifest_path, BackupManager(tmp_dir / "backups"))

            old_bytes = b"DBPF" + b"sorter_old_v20"
            new_bytes = b"DBPF" + b"sorter_new_v21_updated"
            sorter_path = mods_dir / "Sorter.package"
            sorter_path.write_bytes(old_bytes)

            same_zip = _make_zip_bytes({"Sorter.package": old_bytes, "README.txt": b"ignore"})
            with patch("src.utils.download_file", side_effect=lambda u, d, **k: Path(d).write_bytes(same_zip) and Path(d) or Path(d)):
                probe = probe_remote_mod_hashes(
                    "https://example.com/Sorter_V21.zip",
                    expected_file_name="Sorter.package",
                    force_refresh=True,
                )
            self.assertEqual(probe["status"], "ok")
            self.assertEqual(probe["file_sha256"], calculate_sha256(sorter_path))

            # 실제로 원격 해시가 다른 신버전이면 정상 업데이트 목록에 뜨고 파일이 갱신되어야 함
            _REMOTE_HASH_PROBE_CACHE.clear()
            api = app_main.Sims4ModUpdaterAPI(tmp_dir)
            unit = {
                "name": "Sorter.package",
                "display_name": "파이 메뉴 정렬 모드",
                "folder_name": "Mods",
                "file_path": str(sorter_path),
                "unit_files": [str(sorter_path)],
                "conflict_paths": [],
                "is_ww_animation": False,
            }
            with patch.object(
                ModUpdater,
                "check_mod_update",
                return_value={
                    "latest_version": "네이버 블로그 (V22)",
                    "has_update": True,
                    "direct_file_detected": True,
                    "requires_browser": False,
                    "download_url": "https://download.blog.naver.com/open/4/Sorter.package",
                    "asset_name": "Sorter.package",
                    "page_url": "https://blog.naver.com/wwwindystar/222905723480",
                    "matched_creator": "바람별",
                    "finder_diagnostics": {"match_stage": "known_catalog", "catalog_name": "파이 메뉴 정렬 모드"},
                    "extracted_meta": {},
                },
            ), patch("src.utils.download_file", side_effect=lambda u, d, **k: Path(d).write_bytes(new_bytes) and Path(d) or Path(d)):
                _, bundle = api._build_mod_entry(
                    idx=1,
                    unit=unit,
                    updater=updater,
                    duplicate_map={},
                    check_remote=True,
                    manifest_ver_map={},
                )
            entry = bundle["entry"]

            self.assertEqual(entry["statusType"], "update")
            self.assertEqual(entry["statusText"], "업데이트 가능")
            self.assertTrue(entry["checked"])

            with patch("src.updater.download_file", side_effect=lambda u, d, **k: Path(d).write_bytes(new_bytes) and Path(d) or Path(d)):
                updater.update_mod(
                    {"name": "Sorter.package", "file_path": str(sorter_path), "unit_files": [str(sorter_path)]},
                    {
                        "download_url": "https://download.blog.naver.com/open/4/Sorter.package",
                        "asset_name": "Sorter.package",
                        "page_url": "https://blog.naver.com/wwwindystar/222905723480",
                        "latest_version": "V21",
                    },
                )
            self.assertEqual(sorter_path.read_bytes(), new_bytes)

    def test_sorter_v21_1_dual_file_zip_latest_and_outdated(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods"
            sorter_dir = mods_dir / "Sorter"
            sorter_dir.mkdir(parents=True)
            manifest_path = tmp_dir / "mods_manifest.json"
            updater = ModUpdater(mods_dir, manifest_path, BackupManager(tmp_dir / "backups"))

            script_bytes = _make_ts4script_bytes("sorter.pyc", b"sorter_v21_1")
            pkg_bytes = b"DBPF" + b"sorter_pkg_v21_1"
            script_path = sorter_dir / "Sorter.ts4script"
            pkg_path = sorter_dir / "Sorter.package"
            script_path.write_bytes(script_bytes)
            pkg_path.write_bytes(pkg_bytes)

            zip_bytes = _make_zip_bytes({"Sorter.ts4script": script_bytes, "Sorter.package": pkg_bytes})
            remote_res = {
                "status": "free_direct",
                "title": "V21.1 파이 메뉴 정렬 모드 + 소형 모드",
                "version": "21.1",
                "file_name": "SorterV21.1.zip",
                "download_url": "https://download.blog.naver.com/open/211/SorterV21.1.zip",
                "page_url": "https://blog.naver.com/wwwindystar/222905723480",
            }
            unit = {
                "name": "Sorter.ts4script",
                "display_name": "파이 메뉴 정렬 모드",
                "folder_name": "Sorter",
                "file_path": str(script_path),
                "unit_files": [str(script_path), str(pkg_path)],
                "conflict_paths": [],
                "is_ww_animation": False,
            }

            api = app_main.Sims4ModUpdaterAPI(tmp_dir)
            with patch("src.finder.inspect_remote_mod_page", return_value=remote_res), patch(
                "src.finder.is_safe_remote_file_match", return_value=(True, 100, "공식 카탈로그 검증됨")
            ), patch("src.utils.download_file", side_effect=lambda u, d, **k: Path(d).write_bytes(zip_bytes) and Path(d) or Path(d)):
                _, bundle = api._build_mod_entry(
                    idx=1,
                    unit=unit,
                    updater=updater,
                    duplicate_map={},
                    check_remote=True,
                    manifest_ver_map={},
                )
            entry = bundle["entry"]
            self.assertEqual(entry["statusType"], "latest")
            self.assertEqual(entry["statusText"], "최신버전")
            self.assertFalse(entry["checked"])
            self.assertIn("21.1", entry["currentVersion"])

            saved_mods = json.loads(manifest_path.read_text(encoding="utf-8")).get("mods", [])
            saved_by_file = {m.get("local_file"): m.get("local_file_sha256") for m in saved_mods}
            self.assertEqual(saved_by_file.get("Sorter.ts4script"), calculate_sha256(script_path))
            self.assertEqual(saved_by_file.get("Sorter.package"), calculate_sha256(pkg_path))

            # 둘 중 하나의 파일이라도 구버전이면 정상적으로 업데이트 가능으로 판정되어야 함
            _REMOTE_HASH_PROBE_CACHE.clear()
            pkg_path.write_bytes(b"DBPF" + b"sorter_pkg_old_v20")
            with patch("src.finder.inspect_remote_mod_page", return_value=remote_res), patch(
                "src.finder.is_safe_remote_file_match", return_value=(True, 100, "공식 카탈로그 검증됨")
            ), patch("src.utils.download_file", side_effect=lambda u, d, **k: Path(d).write_bytes(zip_bytes) and Path(d) or Path(d)):
                _, bundle_old = api._build_mod_entry(
                    idx=1,
                    unit=unit,
                    updater=updater,
                    duplicate_map={},
                    check_remote=True,
                    manifest_ver_map={},
                )
            self.assertEqual(bundle_old["entry"]["statusType"], "update")
            self.assertTrue(bundle_old["entry"]["checked"])


class SecurityAndVersionTests(unittest.TestCase):
    """기존 보안 검증 유지 및 v0.1.7 버전 반영 확인 테스트."""

    def test_security_guards_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            pe_fake = tmp_dir / "evil.package"
            pe_fake.write_bytes(b"MZ\x90\x00fake_pe_binary")
            with self.assertRaises(DangerousFileExtensionError):
                verify_downloaded_mod_file(pe_fake)

            zip_slip = tmp_dir / "slip.zip"
            with zipfile.ZipFile(zip_slip, "w") as zf:
                zf.writestr("../../outside.package", b"DBPFtest")
            with self.assertRaises(ZipSlipSecurityError):
                verify_downloaded_mod_file(zip_slip)

    def test_version_updated_to_0_1_8(self):
        self.assertGreaterEqual(app_main.Sims4ModUpdaterAPI.SCAN_CACHE_SCHEMA_VERSION, 39)
        self.assertIn("v0.1.8", (ROOT_DIR / "main.py").read_text(encoding="utf-8"))
        self.assertIn("Sims4ModUpdater_v0.1.8", (ROOT_DIR / "build.py").read_text(encoding="utf-8"))
        self.assertIn("Sims4ModAutoUpdater/0.1.8", (ROOT_DIR / "src" / "updater.py").read_text(encoding="utf-8"))
        self.assertIn("v0.1.8", (ROOT_DIR / "ui" / "index.html").read_text(encoding="utf-8"))
        self.assertIn("v0.1.8", (ROOT_DIR / "ui" / "app.js").read_text(encoding="utf-8"))
        self.assertIn("v0.1.8", (ROOT_DIR / "ui" / "styles.css").read_text(encoding="utf-8"))
        self.assertIn("v0.1.8", (ROOT_DIR / "README.md").read_text(encoding="utf-8"))
        self.assertIn("v0.1.8", (ROOT_DIR / "generate_release_hash.py").read_text(encoding="utf-8"))
        spec_v018 = ROOT_DIR / "Sims4ModUpdater_v0.1.8.spec"
        if spec_v018.exists():
            self.assertIn("Sims4ModUpdater_v0.1.8", spec_v018.read_text(encoding="utf-8"))

    def test_pep_dual_channel_free_and_paid(self):
        free_hit = check_known_catalog("Skarrd_Perverted_Expansion_Pack_v3.0.1.package", pep_channel="free")
        self.assertIsNotNone(free_hit)
        self.assertEqual(free_hit["version"], "3.0.1")
        self.assertFalse(free_hit["is_paid"])
        self.assertEqual(free_hit["option_modal_mode"], "pep_channel")

        paid_hit = check_known_catalog("Skarrd_Perverted_Expansion_Pack_v3.0.1.package", pep_channel="paid")
        self.assertIsNotNone(paid_hit)
        self.assertEqual(paid_hit["version"], "4.9.0")
        self.assertTrue(paid_hit["is_paid"])
        self.assertTrue(paid_hit["is_early_access"])

    def test_barambyul_korean_translation_variants_ff_and_non_ff(self):
        cases = [
            ("!WAMTIK-V98a-FF.package", "v98a", "!WAMTIK-V98a-FF", "V98a"),
            ("!WAMTIK-V98a.package", "v98a", "!WAMTIK-V98a", "V98a"),
            ("!WAMTIK-V98Rb-FF.package", "V98Rb", "!WAMTIK-V98Rb-FF", "V98Rb"),
            ("!WAMTIK-V98Rb.package", "V98Rb", "!WAMTIK-V98Rb", "V98Rb"),
            ("!WAMTIK-V98R-alpha-FF.package", "V98R-alpha", "!WAMTIK-V99B1-FF", "V99B1"),
            ("!WAMTIK-V98R-alpha.package", "V98R-alpha", "!WAMTIK-V99B1", "V99B1"),
            ("!WAMTIK-V99B1-FF.package", "V99B1", "!WAMTIK-V99B1-FF", "V99B1"),
            ("!WAMTIK-V99B1.package", "V99B1", "!WAMTIK-V99B1", "V99B1"),
            ("!WAMTIK-V99B2-FF.package", "V99B2", "!WAMTIK-V99B2-FF", "V99B2"),
            ("!WAMTIK-V99B2.package", "V99B2", "!WAMTIK-V99B2", "V99B2"),
            ("_WAMTIK-V98-alpha-FF.package", "V98-alpha", "_WAMTIK-V99P1-FF", "V99P1"),
            ("_WAMTIK-V98-alpha.package", "V98-alpha", "_WAMTIK-V99P1", "V99P1"),
            ("_WAMTIK-V99P1-FF.package", "V99P1", "_WAMTIK-V99P1-FF", "V99P1"),
            ("_WAMTIK-V99P1.package", "V99P1", "_WAMTIK-V99P1", "V99P1"),
            ("_WAMTIK-V99P2-FF.package", "V99P2", "_WAMTIK-V99P2-FF", "V99P2"),
            ("_WAMTIK-V99P2.package", "V99P2", "_WAMTIK-V99P2", "V99P2"),
            ("!WAMTIK-V99G0a-FF.package", "V99G0a", "!WAMTIK-V99G1-FF", "V99G1"),
            ("!WAMTIK-V99G0a.package", "V99G0a", "!WAMTIK-V99G1", "V99G1"),
            ("!WAMTIK-V99G1-FF.package", "V99G1", "!WAMTIK-V99G1-FF", "V99G1"),
            ("!WAMTIK-V99G1.package", "V99G1", "!WAMTIK-V99G1", "V99G1"),
            ("!WAMTIK-V99G2-FF.package", "V99G2", "!WAMTIK-V99G2-FF", "V99G2"),
            ("!WAMTIK-V99G2.package", "V99G2", "!WAMTIK-V99G2", "V99G2"),
        ]
        for filename, expected_fn_ver, expected_cat_name, expected_cat_ver in cases:
            self.assertEqual(extract_version_from_filename(filename), expected_fn_ver, msg=filename)
            cat_hit = check_known_catalog(filename)
            self.assertIsNotNone(cat_hit, msg=filename)
            self.assertEqual(cat_hit["matched_catalog"], expected_cat_name)
            self.assertEqual(cat_hit["version"], expected_cat_ver)

    def test_barambyul_public_red_release_uses_its_patreon_post(self):
        patreon_post = "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-58263282"
        updater = ModUpdater(ROOT_DIR, ROOT_DIR / "mods_manifest.json")
        for filename in ("!WAMTIK-V98Rb.package", "!WAMTIK-V98Rb-FF.package"):
            with self.subTest(filename=filename):
                with patch("src.finder.inspect_remote_mod_page", return_value=None) as inspect_page:
                    result = updater.check_barambyul_update("v98Rb", filename)
                inspect_page.assert_called_once_with(patreon_post, target_mod_name=filename)
                self.assertEqual(result["latest_version"], "V98Rb")
                self.assertEqual(result["page_url"], patreon_post)
                self.assertTrue(result["requires_browser"])
                self.assertFalse(result["is_early_access"])
                self.assertFalse(result["has_update"])

                remote = {"status": "free_direct", "download_url": "https://example.org/translation.zip"}
                with patch("src.finder.inspect_remote_mod_page", return_value=remote):
                    result = updater.check_barambyul_update("V97.9R", filename)
                self.assertEqual(result["page_url"], patreon_post)
                self.assertEqual(result["download_url"], remote["download_url"])
                self.assertTrue(result["has_update"])
                self.assertFalse(result["requires_browser"])

    def test_barambyul_public_standard_release_uses_its_naver_post(self):
        naver_post = "https://blog.naver.com/wwwindystar/220460594769"
        updater = ModUpdater(ROOT_DIR, ROOT_DIR / "mods_manifest.json")
        for suffix in ("", "-FF"):
            with self.subTest(suffix=suffix):
                latest_filename = f"!WAMTIK-V98b{suffix}.package"
                self.assertEqual(check_known_catalog(latest_filename)["version"], "V98b")
                with patch("src.finder.inspect_remote_mod_page", return_value=None) as inspect_page:
                    result = updater.check_barambyul_update("v98a", f"!WAMTIK-V98a{suffix}.package")
                    self.assertTrue(result["has_update"])
                    self.assertEqual(result["latest_version"], "V98b")
                    self.assertEqual(result["page_url"], naver_post)
                    self.assertTrue(result["requires_browser"])
                    current = updater.check_barambyul_update("v98b", latest_filename)
                    self.assertFalse(current["has_update"])
                inspect_page.assert_called_with(naver_post, target_mod_name=latest_filename)

    def test_barambyul_early_access_uses_link_for_reported_version(self):
        updater = ModUpdater(ROOT_DIR, ROOT_DIR / "mods_manifest.json")
        releases = (
            ("G", "!", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-6934708"),
            ("B", "!", "https://www.patreon.com/wwindystarZIMS/posts/tonghabhangeulhw-69805432"),
            ("P", "_", "https://www.postype.com/@wwwindystar/post/9789832"),
        )
        for channel, prefix, registered_page in releases:
            with self.subTest(channel=channel):
                old_version = f"V99{channel}1"
                registered_version = f"V99{channel}2"
                new_version = f"V99{channel}3"
                installed_filename = f"{prefix}WAMTIK-{registered_version}.package"
                old_listing = _FakeHttpResponse(text=f'<a href="/@wwwindystar/post/1">통합한글화모음 {old_version}</a>')
                with patch("src.finder._cached_safe_https_get", return_value=old_listing):
                    update = updater.check_barambyul_update(old_version, f"{prefix}WAMTIK-{old_version}-FF.package")
                    self.assertTrue(update["has_update"])
                    self.assertTrue(update["requires_browser"])
                    self.assertEqual(update["latest_version"], registered_version)
                    self.assertEqual(update["asset_name"], f"{prefix}WAMTIK-{registered_version}-FF.package")
                    self.assertEqual(update["page_url"], registered_page)
                    self.assertEqual(update["download_url"], registered_page)
                    installed = updater.check_barambyul_update(registered_version.lower(), installed_filename)
                    self.assertFalse(installed["has_update"])

                new_listing = _FakeHttpResponse(text=f'<a href="/@wwwindystar/post/2">통합한글화모음 {new_version}</a>')
                with patch("src.finder._cached_safe_https_get", return_value=new_listing):
                    update = updater.check_barambyul_update(registered_version, installed_filename)
                    self.assertEqual(update["latest_version"], new_version)
                    self.assertEqual(update["page_url"], "https://www.postype.com/@wwwindystar/post/2")

    def test_barambyul_pure_release_display_name(self):
        for name in ("_WAMTIK-V99P1.package", "_WAMTIK-V99P2.package", "한글화 모드 정식버전 순한맛"):
            with self.subTest(name=name):
                self.assertEqual(check_known_catalog(name)["mod_title"], "바람별 한글화 모드 순결버전")

    def test_twister_optional_addons_selective_download(self):
        cat_hit = check_known_catalog("[UTOPYA] Twister Mod 0.2.3.package")
        self.assertIsNotNone(cat_hit)
        self.assertEqual(cat_hit["matched_catalog"], "Twister Game Mod")
        self.assertTrue(cat_hit.get("requires_option_modal"))
        preset_names = [p["file_name"] for p in (cat_hit.get("option_presets") or [])]
        self.assertIn("[UTOPYA] Twister Mod 0.2.3.package", preset_names)
        addon_names = [a["file_name"] for a in (cat_hit.get("optional_addons") or [])]
        self.assertEqual(
            addon_names,
            ["[UTOPYA] Twister Mat 0.2.1.package", "[UTOPYA] Twister Box.package"],
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods"
            mods_dir.mkdir(parents=True)
            main_pkg = mods_dir / "[UTOPYA] Twister Mod 0.2.3.package"
            main_pkg.write_bytes(b"DBPF\x02\x00\x00\x00old_main")
            box_pkg = mods_dir / "[UTOPYA] Twister Box.package"
            box_pkg.write_bytes(b"DBPF\x02\x00\x00\x00old_box")

            updater = ModUpdater(mods_dir, tmp_dir / "mods_manifest.json", BackupManager(tmp_dir / "backups"))
            downloaded_urls = []

            def _fake_download(url, dest_path, **kwargs):
                downloaded_urls.append(url)
                Path(dest_path).write_bytes(b"DBPF\x02\x00\x00\x00new_" + Path(dest_path).name.encode("utf-8"))
                return Path(dest_path)

            mod_obj = {
                "name": "Twister Game Mod",
                "file_path": str(main_pkg),
                "unit_files": [str(main_pkg), str(box_pkg)],
                "catalog_id": "Twister Game Mod",
                "homepage": "https://www.patreon.com/UTOPYA_cc/posts/twister-mod-158968693",
            }
            upd_info = {
                "download_url": "https://www.patreon.com/file?h=twister&m=main",
                "asset_name": "[UTOPYA] Twister Mod 0.2.3.package",
                "page_url": "https://www.patreon.com/UTOPYA_cc/posts/twister-mod-158968693",
                "latest_version": "0.2.3",
                "is_multi_file_bundle": True,
                "requires_option_modal": True,
                "optional_addons": cat_hit["optional_addons"],
                "selected_addons": ["[UTOPYA] Twister Mat 0.2.1.package"],
                "all_remote_files": [
                    ("[UTOPYA] Twister Mod 0.2.3.package", "https://www.patreon.com/file?h=twister&m=main"),
                    ("[UTOPYA] Twister Box.package", "https://www.patreon.com/file?h=twister&m=box"),
                    ("[UTOPYA] Twister Mat 0.2.1.package", "https://www.patreon.com/file?h=twister&m=mat"),
                ],
            }
            with patch("src.updater.download_file", side_effect=_fake_download):
                updater.update_mod(mod_obj, upd_info, overwrite_mode="all")

            self.assertIn("https://www.patreon.com/file?h=twister&m=main", downloaded_urls)
            self.assertIn("https://www.patreon.com/file?h=twister&m=mat", downloaded_urls)
            self.assertNotIn("https://www.patreon.com/file?h=twister&m=box", downloaded_urls)
            self.assertTrue((mods_dir / "[UTOPYA] Twister Mod 0.2.3.package").exists())
            self.assertTrue((mods_dir / "[UTOPYA] Twister Mat 0.2.1.package").exists())
            self.assertFalse((mods_dir / "[UTOPYA] Twister Box.package").exists())

    def test_ww_0nizu_multifile_sha256_and_awsome_hyphen_date(self):
        self.assertEqual(
            extract_date_from_filename("AWSOMEanimation try ag.......2026-12-1"),
            "2026.12.01",
        )
        self.assertEqual(extract_date_from_filename("MCCC 2026.1.1"), "")
        awsome_cat = check_known_catalog("WW_AWSOMEanimation_Animations.package", is_ww_animation_hint=True)
        self.assertIsNotNone(awsome_cat)
        self.assertEqual(awsome_cat["matched_catalog"], "WW Animation - AWSOME")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mods_dir = tmp_dir / "Mods"
            anim_dir = mods_dir / "POSE" / "WW Animation" / "0nizu 261011"
            anim_dir.mkdir(parents=True)
            files_data = {
                "WW_0nizu_Animations.package": b"DBPF\x02\x00\x00\x000nizu_main_261127",
                "WW_0nizu_Group_Animations.package": b"DBPF\x02\x00\x00\x000nizu_group_261127",
                "WW_0nizu_SpecialGift_Animations.package": b"DBPF\x02\x00\x00\x000nizu_gift_261127",
            }
            for fn, raw in files_data.items():
                (anim_dir / fn).write_bytes(raw)
            remote_hashes = {fn: calculate_sha256(anim_dir / fn) for fn in files_data}
            url_map = {
                "https://files.wicked.cc/file/wickedcc/WW_0nizu_Animations.package": "WW_0nizu_Animations.package",
                "https://files.wicked.cc/file/wickedcc/p3X2qKrIn0lU1Trq/WW_0nizu_Group_Animations.package": "WW_0nizu_Group_Animations.package",
                "https://files.wicked.cc/file/wickedcc/WW_0nizu_SpecialGift_Animations.package": "WW_0nizu_SpecialGift_Animations.package",
            }

            manifest_path = tmp_dir / "mods_manifest.json"
            updater = ModUpdater(mods_dir, manifest_path, BackupManager(tmp_dir / "backups"))
            api = app_main.Sims4ModUpdaterAPI()
            unit = {
                "name": "0nizu 261011",
                "folder_name": "0nizu 261011",
                "primary_file_path": str(anim_dir / "WW_0nizu_Animations.package"),
                "primary_file_name": "WW_0nizu_Animations.package",
                "unit_files": [str(anim_dir / fn) for fn in files_data],
                "is_ww_animation": True,
            }
            fake_upd = {
                "has_update": True,
                "latest_version": "Wicked.cc (2026.11.27)",
                "asset_name": "WW_0nizu_Animations.package",
                "download_url": "https://files.wicked.cc/file/wickedcc/WW_0nizu_Animations.package",
                "page_url": "https://wicked.cc/animations/0nizu/0nizu-animations-for-wickedwhims/",
                "is_multi_file_bundle": True,
                "all_remote_files": [(fn, url) for url, fn in url_map.items()],
                "matched_catalog": "WW Animation - 0nizu",
                "matched_creator": "0nizu",
            }

            def _fake_probe(dl_url, **kwargs):
                fn = url_map[dl_url]
                sha = remote_hashes[fn]
                return {
                    "status": "ok",
                    "file_sha256": sha,
                    "archive_sha256": sha,
                    "member_hashes": {fn.lower(): sha},
                    "file_size": len(files_data[fn]),
                    "file_name": fn,
                    "error": "",
                }

            with patch.object(updater, "check_mod_update", return_value=dict(fake_upd)), patch(
                "main.probe_remote_mod_hashes", side_effect=_fake_probe
            ):
                _, built = api._build_mod_entry(
                    1, unit, updater, {}, check_remote=True, manifest_ver_map={}
                )

            self.assertEqual(built["entry"]["statusType"], "latest")
            self.assertEqual(built["entry"]["currentVersion"], "2026.11.27")
            self.assertEqual(built["entry"]["latestVersion"], "2026.11.27")
            saved_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            saved_by_name = {m["local_file"]: m for m in saved_manifest.get("mods", [])}
            for fn, sha in remote_hashes.items():
                self.assertIn(fn, saved_by_name)
                self.assertEqual(saved_by_name[fn].get("local_file_sha256"), sha)

            # 3개 중 1개 파일만 구버전(해시 불일치)인 경우 여전히 업데이트 필요 상태로 유지되어야 함
            (anim_dir / "WW_0nizu_SpecialGift_Animations.package").write_bytes(b"DBPF\x02\x00\x00\x00old_gift")
            with patch.object(updater, "check_mod_update", return_value=dict(fake_upd)), patch(
                "main.probe_remote_mod_hashes", side_effect=_fake_probe
            ):
                _, built_partial = api._build_mod_entry(
                    1, unit, updater, {}, check_remote=True, manifest_ver_map={}
                )
            self.assertEqual(built_partial["entry"]["statusType"], "update")

    def test_modguard_catalog_matches_patreon_not_discord(self):
        entry = check_known_catalog("Tmex-ModGuard.ts4script")
        self.assertTrue(entry["found"])
        self.assertEqual(entry["matched_catalog"], "ModGuard")
        self.assertEqual(entry["creator"], "TwistedMexi")
        self.assertEqual(entry["version"], "1.5")
        self.assertEqual(
            entry["primary_url"],
            "https://www.patreon.com/TwistedMexi/posts/modguard-mod-v1-98126153",
        )
        for _, _, url in entry["candidate_links"]:
            self.assertNotIn("discord", url.lower())

    def test_tmex_creator_normalized_to_twistedmexi(self):
        inf_creator, _ = _parse_tuning_and_module_clues([], ["assertions", "tmex-ModGuard", "tmex_mg_hook"])
        self.assertEqual(inf_creator, "TwistedMexi")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            modguard_path = tmp_dir / "Tmex-ModGuard.ts4script"
            modguard_path.write_bytes(_make_ts4script_bytes("tmex_mg_hook.pyc", b"modguard"))
            custom_path = tmp_dir / "Tmex-CustomTool.ts4script"
            custom_path.write_bytes(_make_ts4script_bytes("tmex_custom_hook.pyc", b"custom"))

            mg_meta = extract_mod_file_metadata(str(modguard_path))
            self.assertEqual(mg_meta.get("inferred_creator"), "TwistedMexi")

            custom_meta = extract_mod_file_metadata(str(custom_path))
            self.assertEqual(custom_meta.get("inferred_creator"), "TwistedMexi")

            api = app_main.Sims4ModUpdaterAPI()
            updater = ModUpdater(tmp_dir, tmp_dir / "mods_manifest.json")
            unit = {
                "name": "MOD › Tmex-ModGuard.ts4script",
                "folder_name": "MOD",
                "install_folder": "MOD",
                "primary_file": "Tmex-ModGuard.ts4script",
                "primary_file_name": "Tmex-ModGuard.ts4script",
                "file_path": str(modguard_path),
                "primary_file_path": str(modguard_path),
                "unit_files": [str(modguard_path)],
                "group_key": "stem:tmex-modguard",
            }

            _, built_phase1 = api._build_mod_entry(
                1, unit, updater, {}, check_remote=False, manifest_ver_map={}
            )
            self.assertEqual(built_phase1["entry"]["name"], "ModGuard")
            self.assertEqual(built_phase1["entry"]["author"], "TwistedMexi")

            with patch.object(
                updater,
                "check_mod_update",
                return_value={
                    "latest_version": "v1.5",
                    "has_update": False,
                    "status_label": "최신버전",
                    "matched_creator": "tmex",
                    "download_url": "https://www.patreon.com/TwistedMexi/posts/modguard-mod-v1-98126153",
                    "page_url": "https://www.patreon.com/TwistedMexi/posts/modguard-mod-v1-98126153",
                },
            ):
                _, built_phase2 = api._build_mod_entry(
                    1, unit, updater, {}, check_remote=True, manifest_ver_map={}
                )
            self.assertEqual(built_phase2["entry"]["name"], "ModGuard")
            self.assertEqual(built_phase2["entry"]["author"], "TwistedMexi")


if __name__ == "__main__":
    unittest.main()
