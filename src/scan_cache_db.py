"""일일 모드 스캔 캐시(scan_cache.db) SQLite 저장소 모듈.

config.json과 mods_manifest.json은 기존 JSON 형식을 유지하고,
대용량으로 누적되는 일일 스캔 캐시만 단일 SQLite 파일(scan_cache.db)로 관리합니다.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional


class ScanCacheDB:
    """일일 모드 스캔 결과를 SQLite 데이터베이스 파일로 저장·조회·초기화합니다."""

    _CREATE_META_SQL = """
    CREATE TABLE IF NOT EXISTS scan_meta (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        schema_version INTEGER NOT NULL,
        scan_date TEXT NOT NULL,
        scanned_at TEXT NOT NULL,
        mods_folder TEXT NOT NULL,
        scan_subfolder TEXT NOT NULL,
        local_fingerprint TEXT NOT NULL,
        rpo_channel TEXT NOT NULL,
        ww_channel TEXT NOT NULL,
        pep_channel TEXT NOT NULL,
        summary_json TEXT NOT NULL
    )
    """

    _CREATE_MODS_SQL = """
    CREATE TABLE IF NOT EXISTS scan_mods (
        mod_id TEXT PRIMARY KEY,
        sort_order INTEGER NOT NULL,
        is_listed INTEGER NOT NULL DEFAULT 1,
        name TEXT NOT NULL,
        author TEXT NOT NULL,
        folder_name TEXT NOT NULL,
        status_type TEXT NOT NULL,
        current_version TEXT NOT NULL,
        latest_version TEXT NOT NULL,
        page_url TEXT NOT NULL,
        entry_json TEXT NOT NULL,
        cache_bundle_json TEXT
    )
    """

    _CREATE_INDEXES_SQL = (
        "CREATE INDEX IF NOT EXISTS idx_scan_mods_order ON scan_mods(is_listed, sort_order)",
        "CREATE INDEX IF NOT EXISTS idx_scan_mods_status ON scan_mods(status_type)",
        "CREATE INDEX IF NOT EXISTS idx_scan_mods_author ON scan_mods(author)",
        "CREATE INDEX IF NOT EXISTS idx_scan_mods_folder ON scan_mods(folder_name)",
    )

    def __init__(self, db_path: Path, timeout: float = 5.0) -> None:
        self.db_path = Path(db_path).resolve()
        self.timeout = float(timeout)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=self.timeout)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            return conn
        except Exception:
            conn.close()
            raise

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute(self._CREATE_META_SQL)
        conn.execute(self._CREATE_MODS_SQL)
        for idx_sql in self._CREATE_INDEXES_SQL:
            conn.execute(idx_sql)

    def save(self, payload: Dict[str, Any]) -> None:
        """일일 스캔 캐시 전체 페이로드를 단일 트랜잭션으로 원자적 저장합니다."""
        mods_list = payload.get("mods") or []
        mod_cache = payload.get("mod_cache") or {}
        summary = payload.get("summary") or {}

        rows = []
        seen_ids = set()
        for idx, entry in enumerate(mods_list):
            if not isinstance(entry, dict):
                continue
            mod_id = str(entry.get("id") or f"__row_{idx}")
            seen_ids.add(mod_id)
            bundle = mod_cache.get(mod_id)
            rows.append(
                (
                    mod_id,
                    idx,
                    1,
                    str(entry.get("name") or ""),
                    str(entry.get("author") or ""),
                    str(entry.get("folderName") or ""),
                    str(entry.get("statusType") or ""),
                    str(entry.get("currentVersion") or ""),
                    str(entry.get("latestVersion") or ""),
                    str(entry.get("pageUrl") or ""),
                    json.dumps(entry, ensure_ascii=False),
                    json.dumps(bundle, ensure_ascii=False) if bundle is not None else None,
                )
            )

        extra_idx = len(rows)
        if isinstance(mod_cache, dict):
            for mod_id_raw, bundle in mod_cache.items():
                mod_id = str(mod_id_raw)
                if mod_id in seen_ids:
                    continue
                entry = bundle.get("entry") if isinstance(bundle, dict) and isinstance(bundle.get("entry"), dict) else {}
                rows.append(
                    (
                        mod_id,
                        extra_idx,
                        0,
                        str(entry.get("name") or ""),
                        str(entry.get("author") or ""),
                        str(entry.get("folderName") or ""),
                        str(entry.get("statusType") or ""),
                        str(entry.get("currentVersion") or ""),
                        str(entry.get("latestVersion") or ""),
                        str(entry.get("pageUrl") or ""),
                        json.dumps(entry, ensure_ascii=False),
                        json.dumps(bundle, ensure_ascii=False) if bundle is not None else None,
                    )
                )
                extra_idx += 1

        with closing(self._connect()) as conn:
            self._ensure_schema(conn)
            with conn:
                conn.execute("DELETE FROM scan_meta")
                conn.execute(
                    """
                    INSERT INTO scan_meta (
                        id, schema_version, scan_date, scanned_at,
                        mods_folder, scan_subfolder, local_fingerprint,
                        rpo_channel, ww_channel, pep_channel, summary_json
                    ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(payload.get("schema_version") or 0),
                        str(payload.get("scan_date") or ""),
                        str(payload.get("scanned_at") or ""),
                        str(payload.get("mods_folder") or ""),
                        str(payload.get("scan_subfolder") or ""),
                        str(payload.get("local_fingerprint") or ""),
                        str(payload.get("rpo_channel") or "free"),
                        str(payload.get("ww_channel") or "free"),
                        str(payload.get("pep_channel") or "free"),
                        json.dumps(summary, ensure_ascii=False),
                    ),
                )
                conn.execute("DELETE FROM scan_mods")
                if rows:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO scan_mods (
                            mod_id, sort_order, is_listed, name, author,
                            folder_name, status_type, current_version,
                            latest_version, page_url, entry_json, cache_bundle_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        rows,
                    )

    def load_meta(self) -> Optional[Dict[str, Any]]:
        """메타데이터 행만 빠르게 조회합니다. DB가 없거나 손상되면 None을 반환합니다."""
        if not self.db_path.exists():
            return None
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT schema_version, scan_date, scanned_at,
                       mods_folder, scan_subfolder, local_fingerprint,
                       rpo_channel, ww_channel, pep_channel, summary_json
                FROM scan_meta
                WHERE id = 1
                """
            ).fetchone()
            if row is None:
                return None
            summary = json.loads(row["summary_json"]) if row["summary_json"] else {}
            return {
                "schema_version": row["schema_version"],
                "scan_date": row["scan_date"],
                "scanned_at": row["scanned_at"],
                "mods_folder": row["mods_folder"],
                "scan_subfolder": row["scan_subfolder"],
                "local_fingerprint": row["local_fingerprint"],
                "rpo_channel": row["rpo_channel"],
                "ww_channel": row["ww_channel"],
                "pep_channel": row["pep_channel"],
                "summary": summary if isinstance(summary, dict) else {},
            }

    def load_all(self) -> Optional[Dict[str, Any]]:
        """메타데이터, 모드 목록, 모드 캐시 딕셔너리 전체를 조회합니다."""
        if not self.db_path.exists():
            return None
        with closing(self._connect()) as conn:
            meta_row = conn.execute(
                """
                SELECT schema_version, scan_date, scanned_at,
                       mods_folder, scan_subfolder, local_fingerprint,
                       rpo_channel, ww_channel, pep_channel, summary_json
                FROM scan_meta
                WHERE id = 1
                """
            ).fetchone()
            if meta_row is None:
                return None

            summary = json.loads(meta_row["summary_json"]) if meta_row["summary_json"] else {}
            mods_list: List[Dict[str, Any]] = []
            mod_cache: Dict[str, Any] = {}

            mod_rows = conn.execute(
                """
                SELECT mod_id, is_listed, entry_json, cache_bundle_json
                FROM scan_mods
                ORDER BY sort_order ASC
                """
            ).fetchall()

            for m_row in mod_rows:
                mod_id = str(m_row["mod_id"])
                if m_row["is_listed"]:
                    entry_obj = json.loads(m_row["entry_json"])
                    if isinstance(entry_obj, dict):
                        mods_list.append(entry_obj)
                if m_row["cache_bundle_json"] is not None:
                    bundle_obj = json.loads(m_row["cache_bundle_json"])
                    if isinstance(bundle_obj, dict):
                        mod_cache[mod_id] = bundle_obj

            return {
                "schema_version": meta_row["schema_version"],
                "scan_date": meta_row["scan_date"],
                "scanned_at": meta_row["scanned_at"],
                "mods_folder": meta_row["mods_folder"],
                "scan_subfolder": meta_row["scan_subfolder"],
                "local_fingerprint": meta_row["local_fingerprint"],
                "rpo_channel": meta_row["rpo_channel"],
                "ww_channel": meta_row["ww_channel"],
                "pep_channel": meta_row["pep_channel"],
                "summary": summary if isinstance(summary, dict) else {},
                "mods": mods_list,
                "mod_cache": mod_cache,
            }

    def clear(self) -> None:
        """SQLite 캐시 파일과 WAL/SHM 보조 파일을 안전하게 제거합니다."""
        candidates = (
            self.db_path,
            Path(f"{self.db_path}-wal"),
            Path(f"{self.db_path}-shm"),
            Path(f"{self.db_path}-journal"),
        )
        unlink_failed = False
        for target in candidates:
            try:
                if target.exists():
                    target.unlink()
            except Exception:
                unlink_failed = True

        # Windows에서 파일 핸들이 남아 삭제에 실패한 경우 테이블 내용만이라도 비움
        if unlink_failed and self.db_path.exists():
            try:
                with closing(self._connect()) as conn:
                    with conn:
                        conn.execute("DELETE FROM scan_meta")
                        conn.execute("DELETE FROM scan_mods")
            except Exception:
                pass
