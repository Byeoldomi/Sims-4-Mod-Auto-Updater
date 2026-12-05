import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main as app_main
from src.backup import BackupManager
from src.finder import _sanitize_catalog_item
from src.updater import ModUpdater
from src.utils import (
    InsecureUrlSecurityError,
    SafeHttpsSession,
    download_file,
    is_allowed_download_url,
    is_valid_https_url,
    validate_https_url,
)


class UrlDomainValidationTests(unittest.TestCase):
    """modsfire 도메인 및 비정상 URL 차단 검증 유틸리티 단위 테스트."""

    def test_blocks_modsfire_domain_and_subdomains_case_insensitively(self) -> None:
        blocked_urls = [
            "https://modsfire.com/abc",
            "http://modsfire.com/abc",
            "https://www.modsfire.com/abc",
            "http://www.modsfire.com/abc",
            "https://cdn.modsfire.com/d/abc",
            "https://dl1.sub.modsfire.com/file.zip",
            "https://MODSFIRE.COM/abc",
            "https://Cdn.ModsFire.Com:443/abc",
            "https://modsfire.com./abc",
            "https://modsfire-mirror.org/file.zip",
            "https://my-modsfire.net/a",
        ]
        for url in blocked_urls:
            with self.subTest(url=url):
                self.assertFalse(is_allowed_download_url(url))

    def test_blocks_empty_and_malformed_urls(self) -> None:
        invalid_inputs = [
            "",
            "   ",
            None,
            123,
            "not-a-url",
            "https://",
            "://invalid",
            "https://[::1",
            "https://example.com:99999/a",
            "ftp://example.com/a",
            "javascript:alert(1)",
            "https://example.com/has space",
        ]
        for url in invalid_inputs:
            with self.subTest(url=url):
                self.assertFalse(is_allowed_download_url(url))  # type: ignore[arg-type]

    def test_allows_valid_non_blocked_urls(self) -> None:
        allowed_urls = [
            "https://www.patreon.com/posts/12345678",
            "https://simfileshare.net/download/123456/",
            "https://www.curseforge.com/sims4/mods/example",
            "https://wicked.cc/animations/test",
            "https://www.loverslab.com/files/file/1234/",
            "https://deaderpool-mccc.com/downloads.html",
            "http://example.com/mod.zip",
        ]
        for url in allowed_urls:
            with self.subTest(url=url):
                self.assertTrue(is_allowed_download_url(url))

    def test_validate_https_url_and_is_valid_https_url_integration(self) -> None:
        self.assertFalse(is_valid_https_url("https://modsfire.com/abc"))
        self.assertFalse(is_valid_https_url("https://cdn.modsfire.com/d/abc"))
        self.assertFalse(is_valid_https_url("https://modsfire-mirror.org/file.zip"))

        with self.assertRaises(InsecureUrlSecurityError):
            validate_https_url("https://modsfire.com/abc", log_violation=False)

        validated = validate_https_url("https://wicked.cc/file.zip", log_violation=False)
        self.assertEqual(validated, "https://wicked.cc/file.zip")

    def test_catalog_loading_sanitizes_and_excludes_modsfire_items(self) -> None:
        modsfire_only_item = {
            "name": "Blocked Mod",
            "keywords": ["blocked_mod"],
            "links": [("ModsFire", "Blocked", "https://modsfire.com/abc123")],
        }
        mixed_item = {
            "name": "Mixed Mod",
            "keywords": ["mixed_mod"],
            "links": [
                ("Wicked.cc", "Official", "https://wicked.cc/animations/mixed"),
                ("ModsFire", "Mirror", "https://cdn.modsfire.com/xyz789"),
            ],
            "post_install_overlays": [
                {"label": "Patch", "url": "https://modsfire.com/patch1"},
                {"label": "SafePatch", "url": "https://wicked.cc/patch2"},
            ],
        }

        with patch("src.finder.log_security_warning") as mock_warn:
            self.assertIsNone(_sanitize_catalog_item(modsfire_only_item))
            sanitized_mixed = _sanitize_catalog_item(mixed_item)
            self.assertIsNotNone(sanitized_mixed)
            self.assertEqual(len(sanitized_mixed["links"]), 1)
            self.assertEqual(sanitized_mixed["links"][0][2], "https://wicked.cc/animations/mixed")
            self.assertEqual(len(sanitized_mixed["post_install_overlays"]), 1)
            self.assertEqual(sanitized_mixed["post_install_overlays"][0]["url"], "https://wicked.cc/patch2")
            self.assertGreaterEqual(mock_warn.call_count, 3)

    def test_manifest_and_scan_cache_loading_exclude_modsfire_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods_dir = root / "Mods"
            mods_dir.mkdir(parents=True)
            manifest_path = root / "mods_manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "mods": [
                            {
                                "name": "BlockedMod.package",
                                "page_url": "https://modsfire.com/Bky46TOd7C9vc8L",
                            },
                            {
                                "name": "SafeMod.package",
                                "page_url": "https://wicked.cc/animations/safe",
                            },
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            updater = ModUpdater(
                mods_folder=mods_dir,
                manifest_path=manifest_path,
                backup_manager=BackupManager(root / "backups"),
            )
            with patch("src.updater.log_security_warning") as mock_manifest_warn:
                loaded_manifest = updater.load_manifest()
            self.assertEqual([m["name"] for m in loaded_manifest], ["SafeMod.package"])
            mock_manifest_warn.assert_called_once()

            api = app_main.Sims4ModUpdaterAPI(base_dir=root)
            today_str = datetime.date.today().isoformat()
            scan_cache_path = root / "scan_cache.json"
            scan_cache_path.write_text(
                json.dumps(
                    {
                        "schema_version": api.SCAN_CACHE_SCHEMA_VERSION,
                        "scan_date": today_str,
                        "scanned_at": today_str,
                        "mods_folder": str(mods_dir.resolve()),
                        "scan_subfolder": "",
                        "rpo_channel": api.config_manager.rpo_channel,
                        "ww_channel": api.config_manager.ww_channel,
                        "pep_channel": api.config_manager.pep_channel,
                        "mods": [
                            {
                                "id": "mod_blocked",
                                "name": "Blocked Cached Mod",
                                "pageUrl": "https://modsfire.com/S4eaS0B7TRa37dP",
                                "statusType": "latest",
                                "checked": False,
                            },
                            {
                                "id": "mod_safe",
                                "name": "Safe Cached Mod",
                                "pageUrl": "https://wicked.cc/animations/safe",
                                "statusType": "update",
                                "checked": True,
                            },
                        ],
                        "mod_cache": {
                            "mod_blocked": {
                                "entry": {"id": "mod_blocked", "name": "Blocked Cached Mod"},
                                "update_info": {
                                    "download_url": "https://modsfire.com/S4eaS0B7TRa37dP",
                                    "page_url": "https://modsfire.com/S4eaS0B7TRa37dP",
                                },
                            },
                            "mod_safe": {
                                "entry": {"id": "mod_safe", "name": "Safe Cached Mod"},
                                "update_info": {
                                    "download_url": "https://files.wicked.cc/safe.zip",
                                    "page_url": "https://wicked.cc/animations/safe",
                                    "candidate_links": [
                                        ["Wicked.cc", "Safe", "https://wicked.cc/animations/safe"],
                                        ["ModsFire", "Blocked Mirror", "https://cdn.modsfire.com/safe.zip"],
                                    ],
                                    "post_install_overlays": [
                                        {"label": "Bad", "url": "https://modsfire.com/bad"},
                                    ],
                                    "all_files": [
                                        ["safe.zip", "https://files.wicked.cc/safe.zip"],
                                        ["mirror.zip", "https://modsfire.com/mirror.zip"],
                                    ],
                                },
                            },
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            with patch("main.log_security_warning") as mock_cache_warn:
                cached_result = api._load_daily_scan_cache(mods_dir)

            self.assertIsNotNone(cached_result)
            self.assertEqual([m["id"] for m in cached_result["mods"]], ["mod_safe"])
            with api._cache_lock:
                self.assertNotIn("mod_blocked", api._mod_cache)
                safe_info = api._mod_cache["mod_safe"]["update_info"]
                self.assertEqual(
                    [c[2] for c in safe_info["candidate_links"]],
                    ["https://wicked.cc/animations/safe"],
                )
                self.assertEqual(safe_info["post_install_overlays"], [])
                self.assertEqual(
                    [f[1] for f in safe_info["all_files"]],
                    ["https://files.wicked.cc/safe.zip"],
                )
            self.assertGreaterEqual(mock_cache_warn.call_count, 4)

    def test_download_file_blocks_direct_and_redirected_modsfire_urls_without_saving(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            direct_dest = root / "blocked_direct.zip"
            with self.assertRaises(InsecureUrlSecurityError):
                download_file("https://modsfire.com/abc", direct_dest)
            self.assertFalse(direct_dest.exists())

            # 1) SafeHttpsSession 리다이렉트 홉(302 Location -> modsfire) 차단 검증
            class _FakeRedirectResp:
                def __init__(self) -> None:
                    self.status_code = 302
                    self.url = "https://short.example.com/go"
                    self.headers = {"Location": "https://cdn.modsfire.com/d/xyz"}
                    self.history = []

                def close(self) -> None:
                    pass

            with SafeHttpsSession() as sess:
                with patch("requests.Session.request", return_value=_FakeRedirectResp()):
                    with self.assertRaises(InsecureUrlSecurityError):
                        sess.get("https://short.example.com/go", stream=True)

            # 2) download_file 응답 최종 URL(response.url)이 modsfire인 경우 파일 저장 전 중단 검증
            class _FakeFinalModsfireResp:
                def __init__(self) -> None:
                    self.status_code = 200
                    self.url = "https://cdn.modsfire.com/files/mod.zip"
                    self.headers = {"content-length": "128"}
                    self.history = []
                    self.closed = False

                def raise_for_status(self) -> None:
                    pass

                def iter_content(self, chunk_size: int = 8192):
                    yield b"SHOULD_NOT_BE_WRITTEN"

                def close(self) -> None:
                    self.closed = True

            fake_resp = _FakeFinalModsfireResp()
            redirect_dest = root / "blocked_redirect.zip"
            with patch("src.utils.safe_https_get", return_value=fake_resp):
                with self.assertRaises(InsecureUrlSecurityError):
                    download_file("https://short.example.com/go", redirect_dest)

            self.assertTrue(fake_resp.closed)
            self.assertFalse(redirect_dest.exists())


if __name__ == "__main__":
    unittest.main()
