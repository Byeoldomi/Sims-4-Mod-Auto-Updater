import datetime
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import main as app_main


class TestScanCacheSQLite(unittest.TestCase):
    def test_save_and_load_roundtrip_uses_sqlite_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods_dir = root / "Mods"
            mods_dir.mkdir(parents=True)
            (mods_dir / "ExampleMod.package").write_bytes(b"pkg-data")

            api = app_main.Sims4ModUpdaterAPI(base_dir=root)
            mods_list = [
                {
                    "id": "mod_2",
                    "name": "Second Mod",
                    "author": "CreatorB",
                    "folderName": "MOD B",
                    "statusType": "update",
                    "currentVersion": "1.0",
                    "latestVersion": "2.0",
                    "pageUrl": "https://www.patreon.com/posts/2",
                    "checked": True,
                },
                {
                    "id": "mod_1",
                    "name": "First Mod",
                    "author": "CreatorA",
                    "folderName": "MOD A",
                    "statusType": "latest",
                    "currentVersion": "3.1",
                    "latestVersion": "3.1",
                    "pageUrl": "https://www.patreon.com/posts/1",
                    "checked": False,
                },
            ]
            mod_cache = {
                "mod_2": {
                    "entry": mods_list[0],
                    "update_info": {
                        "page_url": "https://www.patreon.com/posts/2",
                        "download_url": "https://www.patreon.com/file?h=2",
                    },
                },
                "mod_1": {
                    "entry": mods_list[1],
                    "update_info": {
                        "page_url": "https://www.patreon.com/posts/1",
                    },
                },
            }
            summary = {"total": 2, "latest": 1, "update": 1}

            api._save_daily_scan_cache(mods_dir, mods_list, summary, mod_cache)

            db_path = root / "scan_cache.db"
            self.assertTrue(db_path.exists())
            self.assertFalse((root / "scan_cache.json").exists())

            # SQLite 내부 테이블과 순서 확인
            conn = sqlite3.connect(str(db_path))
            try:
                rows = conn.execute(
                    "SELECT mod_id, sort_order, author, status_type FROM scan_mods ORDER BY sort_order ASC"
                ).fetchall()
            finally:
                conn.close()
            self.assertEqual(
                rows,
                [
                    ("mod_2", 0, "CreatorB", "update"),
                    ("mod_1", 1, "CreatorA", "latest"),
                ],
            )

            # 다시 로드 시 순서와 mod_cache 복원 확인
            api._mod_cache.clear()
            loaded = api._load_daily_scan_cache(mods_dir)
            self.assertIsNotNone(loaded)
            self.assertEqual([m["id"] for m in loaded["mods"]], ["mod_2", "mod_1"])
            self.assertEqual(loaded["summary"], summary)
            with api._cache_lock:
                self.assertIn("mod_2", api._mod_cache)
                self.assertIn("mod_1", api._mod_cache)

    def test_invalidation_on_date_change_and_corrupted_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods_dir = root / "Mods"
            mods_dir.mkdir(parents=True)

            api = app_main.Sims4ModUpdaterAPI(base_dir=root)
            api._save_daily_scan_cache(mods_dir, [], {"total": 0}, {})
            db_path = root / "scan_cache.db"
            self.assertTrue(db_path.exists())

            # 날짜를 어제로 변경하면 만료 처리되어 삭제되고 None 반환
            yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("UPDATE scan_meta SET scan_date = ?", (yesterday,))
                conn.commit()
            finally:
                conn.close()

            self.assertIsNone(api._load_daily_scan_cache(mods_dir))
            self.assertFalse(db_path.exists())

            # 손상된 파일도 안전하게 정리 후 None 반환
            db_path.write_bytes(b"not a valid sqlite database file")
            self.assertIsNone(api._load_daily_scan_cache(mods_dir))
            self.assertFalse(db_path.exists())

    def test_legacy_json_cache_auto_migrates_to_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods_dir = root / "Mods"
            mods_dir.mkdir(parents=True)

            api = app_main.Sims4ModUpdaterAPI(base_dir=root)
            today_str = datetime.date.today().isoformat()
            legacy_path = root / "scan_cache.json"
            legacy_path.write_text(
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
                                "id": "legacy_1",
                                "name": "Legacy Mod",
                                "statusType": "latest",
                                "pageUrl": "https://www.patreon.com/posts/99",
                            }
                        ],
                        "summary": {"total": 1, "latest": 1},
                        "mod_cache": {
                            "legacy_1": {
                                "entry": {"id": "legacy_1", "name": "Legacy Mod"},
                            }
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            loaded = api._load_daily_scan_cache(mods_dir)
            self.assertIsNotNone(loaded)
            self.assertEqual([m["id"] for m in loaded["mods"]], ["legacy_1"])
            self.assertTrue((root / "scan_cache.db").exists())


if __name__ == "__main__":
    unittest.main()
