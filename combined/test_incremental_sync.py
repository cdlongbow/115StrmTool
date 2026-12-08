"""
增量同步模拟测试：覆盖所有逻辑分支
"""
import json
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from conftest import DB_HEAVY_DEPS, stub_modules

tmp_dir = Path(tempfile.mkdtemp())


def _build_fake_iter_files(items):
    """构建 _iter_files_115 替换函数"""
    def _fake(*a, **kw):
        for item in items:
            yield item
    return _fake


@pytest.fixture
def db():
    with patch.dict("sys.modules", stub_modules(DB_HEAVY_DEPS)):
        from database import Database
        _db = Database(str(tmp_dir / "test.db"))
        yield _db
        _db.conn.close()


@pytest.fixture
def gen(db):
    with patch.dict("sys.modules", {
        **stub_modules(DB_HEAVY_DEPS),
        "database": MagicMock(),
    }):
        import strm_generator as sg
        sg.db = db
        _gen = sg.StrmGenerator(MagicMock(), "http://127.0.0.1:8100")
        _gen.set_config(rmt_mediaext="mp4,mkv")
        _gen.set_use_rust(False)
        _gen._resolve_pan_path = MagicMock(return_value=123)
        yield _gen


def _reset_db(db):
    db.conn.execute("DELETE FROM files")
    db.conn.execute("DELETE FROM sync_history")
    db.clear_all_empty_cleanup_pending()
    db.conn.commit()


def _write_strm(path, pickcode):
    path.write_text(
        "http://127.0.0.1:8100/api/v1/plugin/P115StrmHelper/redirect_url"
        f"?pickcode={pickcode}",
        encoding="utf-8",
    )


class TestIncrementalSync:

    def test_reset_db_clears_empty_cleanup_pending(self, gen, db):
        assert db.mark_empty_cleanup_pending("/test", 1) is True

        _reset_db(db)

        assert db.get_empty_cleanup_pending("/test") is None

    def test_first_run_fallback(self, gen, db):
        _reset_db(db)
        gen.full_sync = MagicMock(return_value={"total": 10, "new": 10, "deleted": 0, "failed": 0, "cancelled": False})
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        gen.full_sync.assert_called_once()
        assert r["total"] == 10

    def test_new(self, gen, db):
        _reset_db(db)
        db.batch_add_files([{
            "pickcode": "old001", "file_name": "old.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/old.mp4",
            "local_strm_path": str(tmp_dir / "old.strm"),
            "sha1": "sha_old", "parent_id": "/test",
        }])
        _write_strm(tmp_dir / "old.strm", "old001")
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "old.mp4", "is_dir": False, "pickcode": "old001",
             "pick_code": "old001", "sha1": "sha_old", "id": 1, "parent_id": 0, "size": 100,
             "path": "/test/old.mp4"},
            {"name": "new.mkv", "is_dir": False, "pickcode": "new001",
             "pick_code": "new001", "sha1": "sha_new", "id": 2, "parent_id": 0, "size": 200,
             "path": "/test/new.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["new"] == 1, f"r={r}"
        assert r["unchanged"] == 1
        assert r["changed"] == 0
        assert r["deleted"] == 0
        assert (tmp_dir / "new.strm").exists()

    def test_changed(self, gen, db):
        _reset_db(db)
        sp = tmp_dir / "movie.strm"
        sp.write_text("old_content", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "pc001", "file_name": "movie.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/movie.mkv",
            "local_strm_path": str(sp), "sha1": "v1", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "movie.mkv", "is_dir": False, "pickcode": "pc001",
             "pick_code": "pc001", "sha1": "v2", "id": 1, "parent_id": 0, "size": 100,
             "path": "/test/movie.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1, f"r={r}"
        assert r["new"] == 0
        assert sp.read_text(encoding="utf-8") != "old_content"

    def test_changed_and_moved(self, gen, db):
        _reset_db(db)
        old_sp = tmp_dir / "cm_old" / "movie.strm"
        old_sp.parent.mkdir(parents=True, exist_ok=True)
        old_sp.write_text("old_content", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "cm001", "file_name": "movie.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/cm_old/movie.mp4",
            "local_strm_path": str(old_sp), "sha1": "v1", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "movie.mp4", "is_dir": False, "pickcode": "cm001",
             "pick_code": "cm001", "sha1": "v2", "id": 1, "parent_id": 0, "size": 100,
             "path": "/test/cm_new/movie.mp4"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1, f"r={r}"
        assert not old_sp.exists(), "内容变化且路径变化时旧 STRM 应被删除"
        new_sp = tmp_dir / "cm_new" / "movie.strm"
        assert new_sp.exists(), f"新 STRM 应存在: {new_sp}"
        rec = db.get_file_by_pickcode("cm001")
        assert rec["pan_path"] == "/test/cm_new/movie.mp4"
        assert rec["sha1"] == "v2"
        assert rec["local_strm_path"] == str(new_sp)

    def test_unchanged(self, gen, db):
        _reset_db(db)
        sp = tmp_dir / "keep.strm"
        _write_strm(sp, "pc002")
        db.batch_add_files([{
            "pickcode": "pc002", "file_name": "keep.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/keep.mp4",
            "local_strm_path": str(sp), "sha1": "sha_keep", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "keep.mp4", "is_dir": False, "pickcode": "pc002",
             "pick_code": "pc002", "sha1": "sha_keep", "id": 1, "parent_id": 0, "size": 100,
             "path": "/test/keep.mp4"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["unchanged"] == 1, f"r={r}"
        assert "pickcode=pc002" in sp.read_text(encoding="utf-8")

    def test_moved_rename(self, gen, db):
        _reset_db(db)
        old_sp = tmp_dir / "old.strm"
        old_sp.write_text("http://127.0.0.1:8100/redirect?pickcode=move001", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "move001", "file_name": "movie.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/old/movie.mp4",
            "local_strm_path": str(old_sp), "sha1": "sha_same", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "movie.mp4", "is_dir": False, "pickcode": "move001",
             "pick_code": "move001", "sha1": "sha_same", "id": 1, "parent_id": 0, "size": 100,
             "path": "/test/newdir/movie.mp4"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1, f"r={r}"
        assert r["unchanged"] == 0
        assert not old_sp.exists(), "旧 STRM 应被迁移移除"
        new_sp = tmp_dir / "newdir" / "movie.strm"
        assert new_sp.exists(), f"新 STRM 应存在: {new_sp}"
        assert new_sp.read_text(encoding="utf-8") == "http://127.0.0.1:8100/redirect?pickcode=move001"
        rec = db.get_file_by_pickcode("move001")
        assert rec is not None
        assert rec["pan_path"] == "/test/newdir/movie.mp4"
        assert rec["local_strm_path"] == str(new_sp)

    def test_renamed_file(self, gen, db):
        _reset_db(db)
        old_sp = tmp_dir / "oldname.strm"
        old_sp.write_text("http://127.0.0.1:8100/redirect?pickcode=ren001", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "ren001", "file_name": "oldname.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/oldname.mp4",
            "local_strm_path": str(old_sp), "sha1": "sha_ren", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "newname.mp4", "is_dir": False, "pickcode": "ren001",
             "pick_code": "ren001", "sha1": "sha_ren", "id": 1, "parent_id": 0, "size": 100,
             "path": "/test/newname.mp4"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1, f"r={r}"
        assert not old_sp.exists(), "旧 STRM 应被迁移移除"
        new_sp = tmp_dir / "newname.strm"
        assert new_sp.exists(), f"新 STRM 应存在: {new_sp}"
        rec = db.get_file_by_pickcode("ren001")
        assert rec["file_name"] == "newname.mp4"
        assert rec["local_strm_path"] == str(new_sp)

    def test_deleted(self, gen, db):
        _reset_db(db)
        gen._cleanup_deleted = True
        sp = tmp_dir / "dead.strm"
        _write_strm(sp, "dead001")
        db.batch_add_files([{
            "pickcode": "dead001", "file_name": "dead.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/dead.mp4",
            "local_strm_path": str(sp), "sha1": "sha_dead", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([])
        mappings = [{"from": "/test", "to": str(tmp_dir)}]

        first = gen.incremental_sync(mappings)
        assert first["deleted"] == 0, f"r={first}"
        assert sp.exists()
        assert db.get_empty_cleanup_pending("/test") is not None

        second = gen.incremental_sync(mappings)
        assert second["deleted"] == 1, f"r={second}"
        assert not sp.exists()
        assert db.get_file_by_pickcode("dead001") is None
        assert db.get_empty_cleanup_pending("/test") is None

    def test_deleted_requires_cleanup_flag(self, gen, db):
        """未开启残留清理时增量只提示不删除"""
        _reset_db(db)
        sp = tmp_dir / "keeporphan.strm"
        sp.write_text("keep", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "keeporphan001", "file_name": "keeporphan.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/keeporphan.mp4",
            "local_strm_path": str(sp), "sha1": "sha_keeporphan", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["deleted"] == 0, f"r={r}"
        assert sp.exists(), "未开启清理时残留 STRM 应保留"
        rec = db.get_file_by_pickcode("keeporphan001")
        assert rec is not None and rec["status"] == "active"
        assert any("未开启" in n for n in gen._sync_notes), f"notes={gen._sync_notes}"

    def test_dir_rename_moves_sidecars_and_prunes_empty_dirs(self, gen, db):
        """目录级改名应整目录搬移侧车文件并清掉旧空目录"""
        _reset_db(db)
        old_dir = tmp_dir / "c1_move" / "Show A" / "Season 1"
        old_dir.mkdir(parents=True, exist_ok=True)
        old_strm = old_dir / "ep1.strm"
        old_strm.write_text("http://x/redirect?pickcode=mov001", encoding="utf-8")
        (old_dir / "ep1.zh.srt").write_text("sub", encoding="utf-8")
        (old_dir / "ep1.nfo").write_text("nfo", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "mov001", "file_name": "ep1.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/c1_move/Show A/Season 1/ep1.mkv",
            "local_strm_path": str(old_strm), "sha1": "sha_mov", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "ep1.mkv", "is_dir": False, "pickcode": "mov001",
             "pick_code": "mov001", "sha1": "sha_mov", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/c1_move/Show B/Season 1/ep1.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1, f"r={r}"
        new_dir = tmp_dir / "c1_move" / "Show B" / "Season 1"
        assert (new_dir / "ep1.strm").exists()
        assert (new_dir / "ep1.zh.srt").read_text(encoding="utf-8") == "sub"
        assert (new_dir / "ep1.nfo").exists()
        assert not (tmp_dir / "c1_move" / "Show A").exists(), "旧目录应随整目录迁移消失"
        rec = db.get_file_by_pickcode("mov001")
        assert rec["local_strm_path"] == str(new_dir / "ep1.strm")

    def test_dir_rename_falls_back_when_target_exists(self, gen, db):
        """目标目录已存在时不整目录搬移，仅迁移 STRM"""
        _reset_db(db)
        old_dir = tmp_dir / "c1_conflict" / "Old" / "Season 1"
        new_dir = tmp_dir / "c1_conflict" / "New" / "Season 1"
        old_dir.mkdir(parents=True, exist_ok=True)
        new_dir.mkdir(parents=True, exist_ok=True)
        (new_dir / "keep.txt").write_text("keep", encoding="utf-8")
        old_strm = old_dir / "ep2.strm"
        old_strm.write_text("http://x/redirect?pickcode=mov002", encoding="utf-8")
        (old_dir / "ep2.zh.srt").write_text("sub2", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "mov002", "file_name": "ep2.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/c1_conflict/Old/Season 1/ep2.mkv",
            "local_strm_path": str(old_strm), "sha1": "sha_mov2", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "ep2.mkv", "is_dir": False, "pickcode": "mov002",
             "pick_code": "mov002", "sha1": "sha_mov2", "id": 2, "parent_id": 0,
             "size": 100, "path": "/test/c1_conflict/New/Season 1/ep2.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1, f"r={r}"
        assert (new_dir / "ep2.strm").exists()
        assert (old_dir / "ep2.zh.srt").exists(), "目标已存在时侧车保留在旧目录"
        assert not (new_dir / "ep2.zh.srt").exists()

    def test_partial_directory_rename_does_not_move_whole_dir(self, gen, db):
        """目录内仍有未改名文件时不整目录搬移"""
        _reset_db(db)
        old_dir = tmp_dir / "c1_partial" / "Old" / "Season 1"
        old_dir.mkdir(parents=True, exist_ok=True)
        p1 = old_dir / "ep1.strm"
        p2 = old_dir / "ep2.strm"
        _write_strm(p1, "part001")
        _write_strm(p2, "part002")
        db.batch_add_files([
            {"pickcode": "part001", "file_name": "ep1.mkv", "file_size": 100,
             "file_type": ".mkv", "pan_path": "/test/c1_partial/Old/Season 1/ep1.mkv",
             "local_strm_path": str(p1), "sha1": "sha_p1", "parent_id": "/test"},
            {"pickcode": "part002", "file_name": "ep2.mkv", "file_size": 100,
             "file_type": ".mkv", "pan_path": "/test/c1_partial/Old/Season 1/ep2.mkv",
             "local_strm_path": str(p2), "sha1": "sha_p2", "parent_id": "/test"},
        ])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "ep1.mkv", "is_dir": False, "pickcode": "part001",
             "pick_code": "part001", "sha1": "sha_p1", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/c1_partial/New/Season 1/ep1.mkv"},
            {"name": "ep2.mkv", "is_dir": False, "pickcode": "part002",
             "pick_code": "part002", "sha1": "sha_p2", "id": 2, "parent_id": 0,
             "size": 100, "path": "/test/c1_partial/Old/Season 1/ep2.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1 and r["unchanged"] == 1, f"r={r}"
        assert (tmp_dir / "c1_partial" / "New" / "Season 1" / "ep1.strm").exists()
        assert p2.exists(), "未改名文件应留在旧目录"
        assert not p1.exists(), "改名文件应从旧目录移走"

    def test_dir_and_file_rename_removes_stale_strm(self, gen, db):
        """目录与文件名同时变化时不留下旧文件名的 STRM"""
        _reset_db(db)
        old_dir = tmp_dir / "c1_both" / "Old" / "Season 1"
        old_dir.mkdir(parents=True, exist_ok=True)
        old_strm = old_dir / "ep3.strm"
        old_strm.write_text("http://x/redirect?pickcode=both001", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "both001", "file_name": "ep3.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/c1_both/Old/Season 1/ep3.mkv",
            "local_strm_path": str(old_strm), "sha1": "sha_both", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "ep3-renamed.mkv", "is_dir": False, "pickcode": "both001",
             "pick_code": "both001", "sha1": "sha_both", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/c1_both/New/Season 1/ep3-renamed.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1, f"r={r}"
        new_dir = tmp_dir / "c1_both" / "New" / "Season 1"
        assert (new_dir / "ep3-renamed.strm").exists()
        assert not (new_dir / "ep3.strm").exists(), "旧文件名 STRM 不应残留"

    def test_new_file_in_renamed_dir_skips_whole_dir_move(self, gen, db):
        """旧目录同轮出现新增文件时不整目录搬移，避免新文件数据库路径失效"""
        _reset_db(db)
        old_dir = tmp_dir / "c1_newfile" / "A"
        old_dir.mkdir(parents=True, exist_ok=True)
        x = old_dir / "x.strm"
        x.write_text("http://x/redirect?pickcode=newr001", encoding="utf-8")
        sidecar = old_dir / "x.zh.srt"
        sidecar.write_text("sub", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "newr001", "file_name": "x.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/c1_newfile/A/x.mkv",
            "local_strm_path": str(x), "sha1": "sha_newr", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "x.mkv", "is_dir": False, "pickcode": "newr001",
             "pick_code": "newr001", "sha1": "sha_newr", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/c1_newfile/B/x.mkv"},
            {"name": "y.mkv", "is_dir": False, "pickcode": "newr002",
             "pick_code": "newr002", "sha1": "sha_newr2", "id": 2, "parent_id": 0,
             "size": 100, "path": "/test/c1_newfile/A/y.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 1 and r["new"] == 1, f"r={r}"
        new_dir = tmp_dir / "c1_newfile" / "B"
        assert (new_dir / "x.strm").exists()
        assert (old_dir / "y.strm").exists(), "同轮新增文件应留在旧目录"
        assert sidecar.exists(), "含新增文件时不应整目录搬移"
        rec_x = db.get_file_by_pickcode("newr001")
        rec_y = db.get_file_by_pickcode("newr002")
        assert Path(rec_x["local_strm_path"]).exists()
        assert Path(rec_y["local_strm_path"]).exists()

    def test_failed_root_rename_moves_file_only(self, gen, db):
        """扫描失败的根仍逐文件迁移已确认改名，但不整目录搬移"""
        _reset_db(db)
        old_dir = tmp_dir / "c1_fail" / "A"
        old_dir.mkdir(parents=True, exist_ok=True)
        x = old_dir / "x.strm"
        x.write_text("http://x/redirect?pickcode=fail001", encoding="utf-8")
        sidecar = old_dir / "x.zh.srt"
        sidecar.write_text("sub", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "fail001", "file_name": "x.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/c1_fail/A/x.mkv",
            "local_strm_path": str(x), "sha1": "sha_fail", "parent_id": "/test",
        }])
        import strm_generator as sg

        def _partial_then_fail(*a, **kw):
            yield {
                "name": "x.mkv", "is_dir": False, "pickcode": "fail001",
                "pick_code": "fail001", "sha1": "sha_fail", "id": 1,
                "parent_id": 0, "size": 100,
                "path": "/test/c1_fail/B/x.mkv",
            }
            raise RuntimeError("scan failed")

        sg._iter_files_115 = _partial_then_fail
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["failed"] == 1, f"r={r}"
        assert (tmp_dir / "c1_fail" / "B" / "x.strm").exists()
        assert sidecar.exists(), "扫描失败的根不应做整目录搬移"
        rec = db.get_file_by_pickcode("fail001")
        assert Path(rec["local_strm_path"]).exists()

    def test_inconsistent_nested_rename_falls_back(self, gen, db):
        """父子目录改名目标不一致时放弃父目录整搬，子目录仍可整体搬移"""
        _reset_db(db)
        parent = tmp_dir / "c1_nested" / "P"
        child = parent / "Child"
        child.mkdir(parents=True, exist_ok=True)
        c = parent / "c.strm"
        a = child / "a.strm"
        sidecar = child / "a.zh.srt"
        c.write_text("http://x/redirect?pickcode=nest001", encoding="utf-8")
        a.write_text("http://x/redirect?pickcode=nest002", encoding="utf-8")
        sidecar.write_text("sub", encoding="utf-8")
        db.batch_add_files([
            {"pickcode": "nest001", "file_name": "c.mkv", "file_size": 100,
             "file_type": ".mkv", "pan_path": "/test/c1_nested/P/c.mkv",
             "local_strm_path": str(c), "sha1": "sha_n1", "parent_id": "/test"},
            {"pickcode": "nest002", "file_name": "a.mkv", "file_size": 100,
             "file_type": ".mkv",
             "pan_path": "/test/c1_nested/P/Child/a.mkv",
             "local_strm_path": str(a), "sha1": "sha_n2", "parent_id": "/test"},
        ])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "c.mkv", "is_dir": False, "pickcode": "nest001",
             "pick_code": "nest001", "sha1": "sha_n1", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/c1_nested/Q/c.mkv"},
            {"name": "a.mkv", "is_dir": False, "pickcode": "nest002",
             "pick_code": "nest002", "sha1": "sha_n2", "id": 2, "parent_id": 0,
             "size": 100, "path": "/test/c1_nested/Q/Child2/a.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["changed"] == 2, f"r={r}"
        new_child = tmp_dir / "c1_nested" / "Q" / "Child2"
        assert (tmp_dir / "c1_nested" / "Q" / "c.strm").exists()
        assert (new_child / "a.strm").exists()
        assert (new_child / "a.zh.srt").exists(), "子目录侧车应随子目录搬移"
        rec_c = db.get_file_by_pickcode("nest001")
        rec_a = db.get_file_by_pickcode("nest002")
        assert Path(rec_c["local_strm_path"]).exists()
        assert Path(rec_a["local_strm_path"]).exists()

    def test_cancel(self, gen, db):
        _reset_db(db)
        db.batch_add_files([{
            "pickcode": "pc003", "file_name": "a.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/a.mp4",
            "local_strm_path": str(tmp_dir / "a.strm"),
            "sha1": "sha_a", "parent_id": "/test",
        }])
        import strm_generator as sg
        def cancel_during_iter(*a, **kw):
            gen.cancel()
            yield {"name": "a.mp4", "is_dir": False, "pickcode": "pc003",
                   "pick_code": "pc003", "sha1": "sha_a", "id": 1, "parent_id": 0, "size": 100,
                   "path": "/test/a.mp4"}
        sg._iter_files_115 = cancel_during_iter
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["cancelled"] is True

    def test_disabled(self, gen, db):
        _reset_db(db)
        db.batch_add_files([{
            "pickcode": "pc004", "file_name": "b.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/b.mp4",
            "local_strm_path": str(tmp_dir / "b.strm"),
            "sha1": "sha_b", "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir), "enabled": False}])
        assert r["total"] == 0
        assert r["deleted"] == 0

    def test_mixed(self, gen, db):
        _reset_db(db)
        gen._cleanup_deleted = True
        entries = [
            ("keep", "sha1", "keep.mp4"),
            ("change", "old_sha", "change.mkv"),
            ("delete", "sha_del", "delete.mp4"),
        ]
        for pc, sha, name in entries:
            p = tmp_dir / f"{pc}.strm"
            _write_strm(p, pc)
            db.batch_add_files([{
                "pickcode": pc, "file_name": name, "file_size": 100,
                "file_type": Path(name).suffix, "pan_path": f"/test/{name}",
                "local_strm_path": str(p), "sha1": sha, "parent_id": "/test",
            }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "keep.mp4", "is_dir": False, "pickcode": "keep",
             "pick_code": "keep", "sha1": "sha1", "id": 1, "parent_id": 0, "size": 100,
             "path": "/test/keep.mp4"},
            {"name": "change.mkv", "is_dir": False, "pickcode": "change",
             "pick_code": "change", "sha1": "new_sha", "id": 2, "parent_id": 0, "size": 100,
             "path": "/test/change.mkv"},
            {"name": "newfile.mp4", "is_dir": False, "pickcode": "new001",
             "pick_code": "new001", "sha1": "sha_new", "id": 3, "parent_id": 0, "size": 100,
             "path": "/test/newfile.mp4"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["new"] == 1, f"r={r}"
        assert r["changed"] == 1
        assert r["unchanged"] == 1
        assert r["deleted"] == 1
        assert r["total"] == 4
        assert not (tmp_dir / "delete.strm").exists()

    def test_overlapping_prefix_no_false_deletion(self, gen, db):
        """重叠前缀映射防护：第二个映射的文件不被第一个映射误判删除"""
        _reset_db(db)
        gen._cleanup_deleted = True
        sub_dir = tmp_dir / "sub_output"
        sub_dir.mkdir(exist_ok=True)
        sub_strm = sub_dir / "file.strm"
        sub_strm.write_text("http://127.0.0.1:8100/redirect?pickcode=sub001", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "sub001", "file_name": "file.mp4", "file_size": 200,
            "file_type": ".mp4", "pan_path": "/media/sub/file.mp4",
            "local_strm_path": str(sub_strm), "sha1": "sha_sub", "parent_id": "/media/sub",
        }])
        import strm_generator as sg
        call_count = [0]
        def _fake_iter_with_sequence(*a, **kw):
            call_count[0] += 1
            if call_count[0] == 1:
                return iter([])
            else:
                return iter([
                    {"name": "file.mp4", "is_dir": False, "pickcode": "sub001",
                     "pick_code": "sub001", "sha1": "sha_sub", "id": 1, "parent_id": 0, "size": 200,
                     "path": "/media/sub/file.mp4"}
                ])
        sg._iter_files_115 = _fake_iter_with_sequence
        r = gen.incremental_sync([
            {"from": "/media", "to": str(tmp_dir)},
            {"from": "/media/sub", "to": str(sub_dir)},
        ])
        assert r["deleted"] == 0, f"第二个映射的文件不应在第一个映射扫描时被误删: r={r}"
        assert sub_strm.exists(), "兄弟映射的 STRM 文件应保留"
        rec = db.get_file_by_pickcode("sub001")
        assert rec is not None and rec["status"] == "active"

    def test_scan_failure_no_false_deletion(self, gen, db):
        """根扫描失败防护：异常根目录的存量不应被当作已删除清掉"""
        _reset_db(db)
        gen._cleanup_deleted = True
        sp = tmp_dir / "guard.strm"
        sp.write_text("guard", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "guard001", "file_name": "guard.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/test/guard.mp4",
            "local_strm_path": str(sp), "sha1": "sha_guard", "parent_id": "/test",
        }])
        import strm_generator as sg

        def _boom(*a, **kw):
            raise RuntimeError("scan failed")

        sg._iter_files_115 = _boom
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["failed"] == 1, f"r={r}"
        assert r["deleted"] == 0, f"扫描失败的根不应触发删除: r={r}"
        assert sp.exists(), "扫描失败时残留 STRM 应保留"
        rec = db.get_file_by_pickcode("guard001")
        assert rec is not None and rec["status"] == "active"
        assert any("扫描失败" in n for n in gen._sync_notes), f"notes={gen._sync_notes}"

    def test_full_sync_scan_failure_no_false_deletion(self, gen, db):
        """全量同步根扫描失败防护：成功根的清理不应波及失败根"""
        _reset_db(db)
        gen._cleanup_deleted = True
        sp = tmp_dir / "fsguard.strm"
        sp.write_text("x", encoding="utf-8")
        db.batch_add_files([{
            "pickcode": "fsg001", "file_name": "fsguard.mp4", "file_size": 100,
            "file_type": ".mp4", "pan_path": "/broot/fsguard.mp4",
            "local_strm_path": str(sp), "sha1": "sha_fsg", "parent_id": "/broot",
        }])
        import strm_generator as sg
        calls = {"n": 0}

        def _seq(*a, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                return iter([
                    {"name": "ok.mp4", "is_dir": False, "pickcode": "ok001",
                     "pick_code": "ok001", "sha1": "sha_ok", "id": 1, "parent_id": 0,
                     "size": 100, "path": "/aroot/ok.mp4"},
                ])
            raise RuntimeError("root scan failed")

        sg._iter_files_115 = _seq
        r = gen.full_sync([
            {"from": "/aroot", "to": str(tmp_dir)},
            {"from": "/broot", "to": str(tmp_dir)},
        ])
        assert r["failed"] == 1, f"r={r}"
        assert r["deleted"] == 0, f"扫描失败的根不应误删: r={r}"
        assert sp.exists(), "失败根的残留 STRM 应保留"
        rec = db.get_file_by_pickcode("fsg001")
        assert rec is not None and rec["status"] == "active"
        assert any("扫描失败" in n for n in gen._sync_notes), f"notes={gen._sync_notes}"


class TestSyncLockAndSingleton:

    @pytest.fixture
    def sg_module(self):
        with patch.dict(
            "sys.modules",
            {**stub_modules(DB_HEAVY_DEPS), "database": MagicMock()},
        ):
            import strm_generator as sg
            sg.strm_generator = None
            yield sg
            sg.strm_generator = None

    def test_is_syncing_detects_running_sync(self, sg_module):
        sg = sg_module
        _gen = sg.StrmGenerator(MagicMock(), "http://x")
        assert not _gen.is_syncing()
        barrier = threading.Event()
        done = threading.Event()

        def _hold_lock():
            _gen._sync_lock.acquire()
            barrier.set()
            done.wait(timeout=5)
            _gen._sync_lock.release()

        t = threading.Thread(target=_hold_lock)
        t.start()
        barrier.wait(timeout=5)
        assert _gen.is_syncing()
        done.set()
        t.join(timeout=5)
        assert not _gen.is_syncing()

    def test_get_strm_generator_refreshes_refs(self, sg_module):
        sg = sg_module
        client_a = MagicMock(name="client_a")
        g1 = sg.get_strm_generator(client_a, "http://a/")
        assert g1._client is client_a
        assert g1._url_prefix == "http://a"
        client_b = MagicMock(name="client_b")
        g2 = sg.get_strm_generator(client_b, "http://b/")
        assert g2 is g1, "应返回同一单例"
        assert g2._client is client_b, "客户端引用应刷新为最新"
        assert g2._url_prefix == "http://b", "URL 前缀应刷新为最新"

    def test_get_strm_generator_keeps_refs_on_empty(self, sg_module):
        sg = sg_module
        client_a = MagicMock(name="client_a")
        g1 = sg.get_strm_generator(client_a, "http://a/")
        g2 = sg.get_strm_generator(None, "")
        assert g2 is g1
        assert g2._client is client_a, "传入 None 客户端时保留现有引用"
        assert g2._url_prefix == "http://a", "传入空前缀时保留现有前缀"


class _FakeStrmInfo:
    def __init__(self, path, pickcode):
        self.path_in_pan = path
        self.pickcode = pickcode
        self.original_file_name = Path(path).name


class _FakeDownloadInfo:
    def __init__(self, path, pickcode):
        self.path_in_pan = path
        self.pickcode = pickcode
        self.sha1 = "sha"


class _FakeSkipInfo:
    def __init__(self, path, reason="mock skip"):
        self.path_in_pan = path
        self.reason = reason


class _FakeFailInfo:
    def __init__(self, path, reason="mock fail"):
        self.path_in_pan = path
        self.reason = reason


class _FakeRustResults:
    def __init__(self, strm=None, downloads=None, skips=None, failures=None):
        self.strm_results = strm or []
        self.download_results = downloads or []
        self.skip_results = skips or []
        self.fail_results = failures or []


class TestRustAccelerated:

    def _mock_processor(self, gen, processor):
        gen._use_rust = True
        gen._get_rust_processor = MagicMock(return_value=processor)

    def test_set_config_use_rust(self, gen):
        gen.set_config(use_rust=True)
        assert gen._use_rust is True
        gen.set_config(rmt_mediaext="mp4")
        assert gen._use_rust is True, "未显式传 use_rust 时保留原值"
        gen.set_config(use_rust=False)
        assert gen._use_rust is False

    def test_get_rust_processor_uses_full_config_and_rebuilds(self, gen, monkeypatch):
        created = []

        class FakeProcessor:
            def __init__(self, config_json):
                created.append(json.loads(config_json))

        monkeypatch.setitem(
            sys.modules,
            "full_strm_sync",
            SimpleNamespace(Processor=FakeProcessor, __version__="0.1.6"),
        )
        gen._use_rust = True
        first = gen._get_rust_processor()
        assert set(created[0]) == {
            "pan_transfer_enabled",
            "pan_transfer_paths",
            "auto_download_mediainfo",
            "rmt_mediaext_set",
            "download_mediaext_set",
            "strm_generate_blacklist",
            "mediainfo_download_whitelist",
            "mediainfo_download_blacklist",
            "full_sync_min_file_size",
            "pan_media_dir",
        }
        assert gen._get_rust_processor() is first
        gen.set_config(download_mediaext="ass")
        second = gen._get_rust_processor()
        assert second is not first
        assert created[1]["download_mediaext_set"] == [".ass"]

    def test_build_rust_item_normalizes_size(self, gen):
        item = gen._build_rust_item("x.mkv", "/p/x.mkv", "12.9", "a" * 17, "sha")
        assert item["size"] == 12
        assert gen._build_rust_item("x.mkv", "/p/x.mkv", -1, "a" * 17, "sha")["size"] is None
        assert gen._build_rust_item("x.mkv", "/p/x.mkv", "bad", "a" * 17, "sha")["size"] is None

    def test_process_rust_batch_backfills_when_processor_missing(self, gen):
        sp = tmp_dir / "rust_a" / "x.strm"
        gen._use_rust = True
        gen._get_rust_processor = MagicMock(return_value=None)
        failed = gen._process_rust_batch(
            [{"path": "/p/x.mp4", "pickcode": "a" * 17}],
            {"/p/x.mp4": (sp, "a" * 17, False)},
        )
        assert failed == set()
        assert sp.exists(), "处理器不可用时应由 Python 回填 STRM"
        assert "pickcode=" + "a" * 17 in sp.read_text(encoding="utf-8")

    def test_process_rust_batch_backfills_on_exception(self, gen):
        sp = tmp_dir / "rust_b" / "y.strm"
        fake = MagicMock()
        fake.process_batch.side_effect = RuntimeError("boom")
        self._mock_processor(gen, fake)
        failed = gen._process_rust_batch(
            [{"path": "/p/y.mp4", "pickcode": "b" * 17}],
            {"/p/y.mp4": (sp, "b" * 17, False)},
        )
        assert failed == set()
        assert sp.exists(), "批处理异常时应由 Python 回填全部 STRM"

    def test_process_rust_batch_writes_success_results(self, gen):
        sp = tmp_dir / "rust_c" / "ok.strm"
        fake = MagicMock()
        fake.process_batch.return_value = _FakeRustResults(
            strm=[_FakeStrmInfo("/p/ok.mp4", "c" * 17)]
        )
        self._mock_processor(gen, fake)
        failed = gen._process_rust_batch(
            [{"path": "/p/ok.mp4", "pickcode": "c" * 17}],
            {"/p/ok.mp4": (sp, "c" * 17, False)},
        )
        assert failed == set()
        assert sp.exists(), "Rust 成功结果应由 Python 写入 STRM"

    def test_process_rust_batch_partial_fail_backfills_only_failed(self, gen):
        ok_sp = tmp_dir / "rust_d" / "ok.strm"
        fail_sp = tmp_dir / "rust_d" / "fail.strm"
        fake = MagicMock()
        fake.process_batch.return_value = _FakeRustResults(
            strm=[_FakeStrmInfo("/p/ok.mp4", "d" * 17)],
            failures=[_FakeFailInfo("/p/fail.mp4")],
        )
        self._mock_processor(gen, fake)
        failed = gen._process_rust_batch(
            [
                {"path": "/p/ok.mp4", "pickcode": "d" * 17},
                {"path": "/p/fail.mp4", "pickcode": "e" * 17},
            ],
            {
                "/p/ok.mp4": (ok_sp, "d" * 17, False),
                "/p/fail.mp4": (fail_sp, "e" * 17, False),
            },
        )
        assert failed == set()
        assert ok_sp.exists()
        assert fail_sp.exists(), "Rust 报失败的文件应由 Python 回填"

    def test_process_rust_batch_skip_backfills(self, gen):
        sp = tmp_dir / "rust_e" / "skip.strm"
        fake = MagicMock()
        fake.process_batch.return_value = _FakeRustResults(
            skips=[_FakeSkipInfo("/p/skip.mp4")]
        )
        self._mock_processor(gen, fake)
        failed = gen._process_rust_batch(
            [{"path": "/p/skip.mp4", "pickcode": "f" * 17}],
            {"/p/skip.mp4": (sp, "f" * 17, False)},
        )
        assert failed == set()
        assert sp.exists()

    def test_full_sync_rust_writes_strm_and_database(self, gen, db):
        _reset_db(db)
        fake = MagicMock()
        fake.process_batch.return_value = _FakeRustResults(
            strm=[_FakeStrmInfo("/test/rust.mp4", "rst001aaaaaaaaaaaa")]
        )
        self._mock_processor(gen, fake)
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "rust.mp4", "is_dir": False, "pickcode": "rst001aaaaaaaaaaaa",
             "pick_code": "rst001aaaaaaaaaaaa", "sha1": "sha_r1", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/rust.mp4"},
        ])
        r = gen.full_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["new"] == 1, f"r={r}"
        fake.process_batch.assert_called_once()
        assert (tmp_dir / "rust.strm").exists()
        assert db.get_file_by_pickcode("rst001aaaaaaaaaaaa") is not None

    def test_full_sync_rust_write_failure_skips_database(self, gen, db, monkeypatch):
        _reset_db(db)
        fake = MagicMock()
        fake.process_batch.return_value = _FakeRustResults(
            strm=[_FakeStrmInfo("/test/fail.mp4", "fail001aaaaaaaaa")]
        )
        self._mock_processor(gen, fake)
        monkeypatch.setattr(gen, "_ensure_strm_file", MagicMock(return_value=False))
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "fail.mp4", "is_dir": False, "pickcode": "fail001aaaaaaaaa",
             "pick_code": "fail001aaaaaaaaa", "sha1": "sha_f1", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/fail.mp4"},
        ])
        r = gen.full_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["new"] == 0
        assert r["failed"] == 1
        assert db.get_file_by_pickcode("fail001aaaaaaaaa") is None

    def test_full_sync_rust_exception_backfills(self, gen, db):
        _reset_db(db)
        fake = MagicMock()
        fake.process_batch.side_effect = RuntimeError("boom")
        self._mock_processor(gen, fake)
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "fall.mp4", "is_dir": False, "pickcode": "fbk001aaaaaaaaaaa",
             "pick_code": "fbk001aaaaaaaaaaa", "sha1": "sha_f1", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/fall.mp4"},
        ])
        gen.full_sync([{"from": "/test", "to": str(tmp_dir)}])
        sp = tmp_dir / "fall.strm"
        assert sp.exists(), "Rust 批处理失败时应回填全部 STRM，防止 DB 与磁盘不一致"
        assert "pickcode=fbk001aaaaaaaaaaa" in sp.read_text(encoding="utf-8")

    def test_incremental_sync_rust_exception_backfills(self, gen, db):
        _reset_db(db)
        seed_path = tmp_dir / "inc_seed.strm"
        _write_strm(seed_path, "incseedaaaaaaaaaaa")
        db.batch_add_files([{
            "pickcode": "incseedaaaaaaaaaaa", "file_name": "seed.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/inc_seed.mkv",
            "local_strm_path": str(seed_path), "sha1": "sha_seed", "parent_id": "/test",
        }])
        fake = MagicMock()
        fake.process_batch.side_effect = RuntimeError("boom")
        self._mock_processor(gen, fake)
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "inc_new.mkv", "is_dir": False, "pickcode": "inc001aaaaaaaaaaa",
             "pick_code": "inc001aaaaaaaaaaa", "sha1": "sha_i1", "id": 2, "parent_id": 0,
             "size": 200, "path": "/test/inc_new.mkv"},
        ])
        r = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert r["new"] == 1, f"r={r}"
        assert (tmp_dir / "inc_new.strm").exists(), "增量同步 Rust 失败时应回填 STRM"
        assert db.get_sync_history(1)[0]["sync_type"] == "incremental"

    def test_incremental_rust_cancel_still_writes_scanned_candidate(self, gen, db):
        _reset_db(db)
        seed_path = tmp_dir / "cancel_seed.strm"
        _write_strm(seed_path, "cancelseedaaaaaaaa")
        db.batch_add_files([{
            "pickcode": "cancelseedaaaaaaaa", "file_name": "seed.mkv", "file_size": 100,
            "file_type": ".mkv", "pan_path": "/test/cancel_seed.mkv",
            "local_strm_path": str(seed_path), "sha1": "sha_seed", "parent_id": "/test",
        }])
        pickcode = "d" * 17
        fake = MagicMock()
        fake.process_batch.return_value = _FakeRustResults(
            strm=[_FakeStrmInfo("/test/cancel.mkv", pickcode)]
        )
        self._mock_processor(gen, fake)
        import strm_generator as sg

        def cancel_after_item(*args, **kwargs):
            yield {"name": "cancel.mkv", "is_dir": False, "pickcode": pickcode,
                   "pick_code": pickcode, "sha1": "sha_cancel", "id": 1, "parent_id": 0,
                   "size": 100, "path": "/test/cancel.mkv"}
            gen.cancel()

        sg._iter_files_115 = cancel_after_item
        result = gen.incremental_sync([{"from": "/test", "to": str(tmp_dir)}])
        assert result["cancelled"] is True
        assert result["new"] == 1
        assert (tmp_dir / "cancel.strm").exists()
        assert db.get_file_by_pickcode(pickcode) is not None
        assert db.get_sync_history(1)[0]["sync_type"] == "incremental"

    @pytest.mark.parametrize("sync_type", ["full", "incremental"])
    def test_rust_overlapping_mappings_keep_each_candidate(self, gen, db, sync_type):
        _reset_db(db)
        if sync_type == "incremental":
            seed_path = tmp_dir / "rust_overlap_seed.strm"
            _write_strm(seed_path, "rustoverseedaaaaaa")
            db.batch_add_files([{
                "pickcode": "rustoverseedaaaaaa", "file_name": "seed.mkv", "file_size": 100,
                "file_type": ".mkv", "pan_path": "/test/rust_overlap_seed.mkv",
                "local_strm_path": str(seed_path), "sha1": "sha_seed", "parent_id": "/test",
            }])
        pickcode = "rustoverlapaaaaaaaa"
        first_root = tmp_dir / "rust_overlap_first"
        second_root = tmp_dir / "rust_overlap_second"
        fake = MagicMock()
        fake.process_batch.return_value = _FakeRustResults(strm=[
            _FakeStrmInfo("/test/rust_overlap.mp4", pickcode),
            _FakeStrmInfo("/test/rust_overlap.mp4", pickcode),
        ])
        self._mock_processor(gen, fake)
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "rust_overlap.mp4", "is_dir": False, "pickcode": pickcode,
             "pick_code": pickcode, "sha1": "sha_overlap", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/rust_overlap.mp4"},
        ])
        mappings = [
            {"from": "/test", "to": str(first_root)},
            {"from": "/test", "to": str(second_root)},
        ]

        result = (
            gen.full_sync(mappings)
            if sync_type == "full"
            else gen.incremental_sync(mappings)
        )

        assert result["new"] == 1
        assert result["failed"] == 0
        assert (first_root / "rust_overlap.strm").exists()
        assert (second_root / "rust_overlap.strm").exists()
        assert db.get_file_by_pickcode(pickcode) is not None
        assert db.get_sync_history(1)[0]["sync_type"] == sync_type

    def test_real_rust_processor_full_sync(self, gen, db):
        pytest.importorskip("full_strm_sync")
        _reset_db(db)
        gen._use_rust = True
        gen._rust_processor = None
        root = tmp_dir / "real_rust_full"
        pickcode = "a" * 17
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "real.mkv", "is_dir": False, "pickcode": pickcode,
             "pick_code": pickcode, "sha1": "sha_real", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/real.mkv"},
        ])
        result = gen.full_sync([{"from": "/test", "to": str(root)}])
        assert result["new"] == 1
        assert (root / "real.strm").exists()
        assert db.get_file_by_pickcode(pickcode) is not None

    def test_real_rust_processor_incremental_sync(self, gen, db):
        pytest.importorskip("full_strm_sync")
        _reset_db(db)
        gen._use_rust = True
        gen._rust_processor = None
        root = tmp_dir / "real_rust_incremental"
        root.mkdir(parents=True, exist_ok=True)
        old_pickcode = "b" * 17
        new_pickcode = "c" * 17
        old_path = root / "old.strm"
        _write_strm(old_path, old_pickcode)
        db.batch_add_files([{
            "pickcode": old_pickcode,
            "file_name": "old.mkv",
            "file_size": 100,
            "file_type": ".mkv",
            "pan_path": "/test/old.mkv",
            "local_strm_path": str(old_path),
            "sha1": "sha_old",
            "parent_id": "/test",
        }])
        import strm_generator as sg
        sg._iter_files_115 = _build_fake_iter_files([
            {"name": "old.mkv", "is_dir": False, "pickcode": old_pickcode,
             "pick_code": old_pickcode, "sha1": "sha_old", "id": 1, "parent_id": 0,
             "size": 100, "path": "/test/old.mkv"},
            {"name": "new.mkv", "is_dir": False, "pickcode": new_pickcode,
             "pick_code": new_pickcode, "sha1": "sha_new", "id": 2, "parent_id": 0,
             "size": 200, "path": "/test/new.mkv"},
        ])
        result = gen.incremental_sync([{"from": "/test", "to": str(root)}])
        assert result["new"] == 1
        assert result["unchanged"] == 1
        assert (root / "new.strm").exists()
        assert db.get_file_by_pickcode(new_pickcode) is not None
        assert db.get_sync_history(1)[0]["sync_type"] == "incremental"
