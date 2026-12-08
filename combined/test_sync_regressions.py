"""
同步与快速扫描回归测试：遍历异常、路径安全、碰撞、迁移、清理与终态
"""
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from conftest import DB_HEAVY_DEPS, stub_modules


@pytest.fixture
def db(tmp_path):
    from database import Database

    database = Database(str(tmp_path / "test.db"))
    yield database
    database.conn.close()


@pytest.fixture
def sg_module():
    with patch.dict("sys.modules", stub_modules(DB_HEAVY_DEPS)):
        import strm_generator as sg

        yield sg


@pytest.fixture
def gen(sg_module, db):
    sg_module.db = db
    generator = sg_module.StrmGenerator(MagicMock(), "http://127.0.0.1:3333")
    generator.set_config(rmt_mediaext="mp4,mkv")
    generator.set_use_rust(False)
    generator._fast_scan = False
    generator._resolve_pan_path = MagicMock(return_value=123)
    return generator


def _reset_db(db):
    db.conn.execute("DELETE FROM files")
    db.conn.execute("DELETE FROM sync_history")
    db.clear_all_empty_cleanup_pending()
    db.conn.commit()


def _record(pickcode, name, pan_path, local_path, sha1="sha1"):
    return {
        "pickcode": pickcode,
        "file_name": name,
        "file_size": 100,
        "file_type": Path(name).suffix,
        "pan_path": pan_path,
        "local_strm_path": str(local_path),
        "sha1": sha1,
        "parent_id": str(Path(pan_path).parent),
    }


def _attr(name, pickcode, path, sha1="sha1"):
    return {
        "name": name,
        "is_dir": False,
        "pickcode": pickcode,
        "path": path,
        "sha1": sha1,
        "size": 100,
    }


def _write_strm(path, pickcode):
    path.write_text(
        "http://127.0.0.1:3333/api/v1/plugin/P115StrmHelper/redirect_url"
        f"?pickcode={pickcode}",
        encoding="utf-8",
    )


def _mark_empty_confirmed(db, root="/media"):
    assert db.mark_empty_cleanup_pending(root, 0) is True


def _fake_iter(items):
    def _iter(*args, **kwargs):
        yield from items

    return _iter


@pytest.mark.parametrize("mode", ["error", "timeout"])
def test_full_sync_traversal_failure_does_not_cleanup(
    sg_module, gen, db, tmp_path, monkeypatch, mode
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "old.strm"
    sidecar_path = tmp_path / "old.nfo"
    old_path.write_text("keep", encoding="utf-8")
    sidecar_path.write_text("keep", encoding="utf-8")
    db.batch_add_files([
        _record("old", "old.mp4", "/media/old.mp4", old_path)
    ])
    release = threading.Event()

    if mode == "error":
        def source():
            raise RuntimeError("scan failed")
            yield
    else:
        def source():
            release.wait(timeout=2)
            yield _attr("never.mp4", "never", "/media/never.mp4")

    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        lambda *args, **kwargs: sg_module._iter_with_timeout(source(), 0.01),
    )
    try:
        result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])
    finally:
        release.set()

    assert result["failed"] == 1
    assert result["deleted"] == 0
    assert old_path.exists()
    assert sidecar_path.exists()
    assert db.get_file_by_pickcode("old") is not None


@pytest.mark.parametrize("state", [0, None])
def test_fast_scan_rejects_unsuccessful_state(sg_module, state):
    response = {"count": 0, "data": []}
    if state is not None:
        response["state"] = state
    wrapper = MagicMock()
    wrapper.scan_get_json.return_value = response

    with pytest.raises(sg_module.FastScanUnavailable):
        sg_module.iter_files_fast(wrapper, 100, root_pan_path="/Media")


def test_fast_scan_missing_pickcode_raises(sg_module):
    wrapper = MagicMock()
    wrapper.scan_get_json.side_effect = [
        {
            "state": True,
            "count": 2,
            "data": [
                {"cid": "200", "n": "ok.mkv", "s": "1", "pc": "ab12"},
                {"cid": "200", "n": "bad.mkv", "s": "1"},
            ],
        },
        {
            "state": True,
            "data": {
                "list": [{"fid": "200", "fn": "Movie", "pid": "100"}],
                "has_next_page": False,
            },
        },
    ]
    pickcode_mod = SimpleNamespace(
        get_stable_point=lambda pc: "0ab1",
        id_to_pickcode=lambda cid, sp, prefix: f"PC{prefix}{cid}",
    )
    with patch.dict("sys.modules", {"p115pickcode": pickcode_mod}):
        with pytest.raises(sg_module.FastScanUnavailable):
            sg_module.iter_files_fast(wrapper, 100, root_pan_path="/Media")


def test_fast_scan_rejects_changing_page_total(sg_module):
    wrapper = MagicMock()
    wrapper.scan_get_json.side_effect = [
        {
            "state": True,
            "count": 4,
            "data": [
                {"cid": "200", "n": "a.mkv", "s": "1", "pc": "ab12"},
                {"cid": "200", "n": "b.mkv", "s": "1", "pc": "cd34"},
                {"cid": "200", "n": "c.mkv", "s": "1", "pc": "ef56"},
            ],
        },
        {
            "state": True,
            "count": 1,
            "data": [{"cid": "200", "n": "d.mkv", "s": "1", "pc": "gh78"}],
        },
    ]

    with pytest.raises(sg_module.FastScanUnavailable):
        sg_module.iter_files_fast(wrapper, 100, root_pan_path="/Media")


def test_fast_scan_unavailable_falls_back_to_dfs(sg_module, gen, monkeypatch):
    expected = _attr("a.mp4", "pc1", "/media/a.mp4")
    monkeypatch.setattr(gen, "_fast_scan", True)
    monkeypatch.setattr(
        sg_module,
        "iter_files_fast",
        MagicMock(side_effect=sg_module.FastScanUnavailable("state=0")),
    )
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([expected]))

    assert list(gen._iter_root_files(100, "/media")) == [expected]


@pytest.mark.parametrize(
    "pan_path",
    [
        "/media/../secret/file.mp4",
        "/media2/file.mp4",
        "media/file.mp4",
    ],
)
def test_to_local_path_rejects_unsafe_paths(gen, tmp_path, pan_path):
    assert gen._to_local_path(pan_path, "/media", str(tmp_path)) is None


def test_ensure_strm_rechecks_local_root_containment(gen, tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside" / "a.strm"
    gen._active_local_roots = [root]

    with pytest.raises(ValueError, match="越界"):
        gen._ensure_strm_file(outside, "pc1", force=True)
    assert not outside.exists()


@pytest.mark.parametrize(
    "names",
    [
        ("movie.mp4", "movie.mkv"),
        ("Movie.mp4", "movie.mkv"),
    ],
)
def test_full_sync_path_collision_skips_conflict(
    sg_module, gen, db, tmp_path, monkeypatch, names
):
    _reset_db(db)
    items = [
        _attr(names[0], "pc1", f"/media/{names[0]}", "sha1"),
        _attr(names[1], "pc2", f"/media/{names[1]}", "sha2"),
    ]
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter(items))

    result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["new"] == 1
    assert result["failed"] == 1
    assert db.count_active_files() == 1
    assert len(list(tmp_path.glob("*.strm"))) == 1


@pytest.mark.parametrize("overwrite_mode", ["never", "always"])
def test_migrate_target_conflict_preserves_source_and_target(
    gen, tmp_path, overwrite_mode
):
    source = tmp_path / "source.strm"
    target = tmp_path / "target.strm"
    source.write_text("source", encoding="utf-8")
    target.write_text("target", encoding="utf-8")
    gen._overwrite_mode = overwrite_mode

    assert gen._migrate_strm_file(
        {"local_strm_path": str(source), "pickcode": "pc1"}, target
    ) is False
    assert source.read_text(encoding="utf-8") == "source"
    assert target.read_text(encoding="utf-8") == "target"


def test_incremental_target_conflict_keeps_old_record(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    old_path = tmp_path / "old.strm"
    target_path = tmp_path / "new.strm"
    old_path.write_text("old", encoding="utf-8")
    target_path.write_text("target", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("new.mp4", "pc1", "/media/new.mp4")]),
    )

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["changed"] == 0
    assert result["failed"] == 1
    assert old_path.read_text(encoding="utf-8") == "old"
    assert target_path.read_text(encoding="utf-8") == "target"
    record = db.get_file_by_pickcode("pc1")
    assert record["local_strm_path"] == str(old_path)


def test_full_sync_empty_root_requires_two_confirmations(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "old.strm"
    _write_strm(old_path, "pc1")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    mappings = [{"from": "/media", "to": str(tmp_path)}]

    first = gen.full_sync(mappings)

    assert first["deleted"] == 0
    assert old_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert db.get_empty_cleanup_pending("/media") is not None
    assert any("待二次确认" in note for note in gen._sync_notes)

    second = gen.full_sync(mappings)

    assert second["deleted"] == 1
    assert not old_path.exists()
    assert db.get_file_by_pickcode("pc1") is None
    assert db.get_empty_cleanup_pending("/media") is None


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
def test_nonempty_root_clears_empty_pending(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "old.strm"
    _write_strm(old_path, "pc1")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("old.mp4", "pc1", "/media/old.mp4", "sha1")]),
    )
    mappings = [{"from": "/media", "to": str(tmp_path)}]

    if sync_type == "full":
        gen.full_sync(mappings)
    else:
        gen.incremental_sync(mappings)

    assert old_path.exists()
    assert db.get_empty_cleanup_pending("/media") is None


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
def test_failed_root_clears_empty_pending(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "old.strm"
    _write_strm(old_path, "pc1")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])
    _mark_empty_confirmed(db)

    def fail_scan(*args, **kwargs):
        raise RuntimeError("scan failed")

    monkeypatch.setattr(sg_module, "_iter_files_115", fail_scan)
    mappings = [{"from": "/media", "to": str(tmp_path)}]

    if sync_type == "full":
        result = gen.full_sync(mappings)
    else:
        result = gen.incremental_sync(mappings)

    assert result["failed"] == 1
    assert result["deleted"] == 0
    assert old_path.exists()
    assert db.get_empty_cleanup_pending("/media") is None


def test_cancel_clears_empty_pending(sg_module, gen, db, tmp_path, monkeypatch):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "old.strm"
    _write_strm(old_path, "pc1")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])
    _mark_empty_confirmed(db)

    def cancel_scan(*args, **kwargs):
        gen.cancel()
        return
        yield

    monkeypatch.setattr(sg_module, "_iter_files_115", cancel_scan)

    result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["cancelled"] is True
    assert old_path.exists()
    assert db.get_empty_cleanup_pending("/media") is None


def test_incremental_unlink_failure_keeps_active(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "old.strm"
    _write_strm(old_path, "pc1")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    original_unlink = Path.unlink

    def fail_target_unlink(path, *args, **kwargs):
        if path == old_path:
            raise PermissionError("denied")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_target_unlink)

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["deleted"] == 0
    assert result["failed"] == 1
    assert old_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert db.get_empty_cleanup_pending("/media") is not None


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
def test_cleanup_removes_strict_sidecars_and_preserves_shared(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "movie.strm"
    _write_strm(old_path, "pc1")
    sidecar_names = (
        "movie.nfo",
        "movie.mkv.nfo",
        "movie-thumb.jpg",
        "movie-poster.png",
        "movie.srt",
        "MOVIE.EN.FORCED.SRT",
    )
    shared_names = (
        "poster.jpg",
        "fanart.jpg",
        "tvshow.nfo",
        "season.nfo",
        "movie.2020.nfo",
        "movie.2020.srt",
        "notes.txt",
    )
    for name in sidecar_names + shared_names:
        (tmp_path / name).write_text(name, encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "movie.mkv", "/media/movie.mkv", old_path)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    mappings = [{"from": "/media", "to": str(tmp_path)}]

    if sync_type == "full":
        result = gen.full_sync(mappings)
    else:
        result = gen.incremental_sync(mappings)

    assert result["deleted"] == 1
    assert result["failed"] == 0
    assert not old_path.exists()
    for name in sidecar_names:
        assert not (tmp_path / name).exists()
    for name in shared_names:
        assert (tmp_path / name).exists()
    assert db.get_file_by_pickcode("pc1") is None


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
def test_cleanup_disabled_preserves_strm_and_sidecars(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type
):
    _reset_db(db)
    old_path = tmp_path / "movie.strm"
    sidecar_path = tmp_path / "movie.nfo"
    old_path.write_text("old", encoding="utf-8")
    sidecar_path.write_text("nfo", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "movie.mkv", "/media/movie.mkv", old_path)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    mappings = [{"from": "/media", "to": str(tmp_path)}]

    if sync_type == "full":
        result = gen.full_sync(mappings)
    else:
        result = gen.incremental_sync(mappings)

    assert result["deleted"] == 0
    assert old_path.exists()
    assert sidecar_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert db.get_empty_cleanup_pending("/media") is None


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
@pytest.mark.parametrize(
    "content",
    [
        "http://127.0.0.1:3333/redirect?pickcode=other",
        "not-a-strm-file",
    ],
)
def test_cleanup_preserves_strm_with_mismatched_pickcode(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type, content
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "movie.strm"
    sidecar_path = tmp_path / "movie.nfo"
    old_path.write_text(content, encoding="utf-8")
    sidecar_path.write_text("nfo", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "movie.mkv", "/media/movie.mkv", old_path)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    mappings = [{"from": "/media", "to": str(tmp_path)}]

    if sync_type == "full":
        result = gen.full_sync(mappings)
    else:
        result = gen.incremental_sync(mappings)

    assert result["deleted"] == 0
    assert result["failed"] == 1
    assert old_path.read_text(encoding="utf-8") == content
    assert sidecar_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert any("归属不符" in note for note in gen._sync_notes)


def test_cleanup_missing_strm_still_removes_sidecars(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "movie.strm"
    sidecar_path = tmp_path / "movie.nfo"
    sidecar_path.write_text("nfo", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "movie.mkv", "/media/movie.mkv", old_path)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["deleted"] == 1
    assert result["failed"] == 0
    assert not sidecar_path.exists()
    assert db.get_file_by_pickcode("pc1") is None


def test_sidecar_unlink_failure_keeps_media_record_active(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "movie.strm"
    sidecar_path = tmp_path / "movie.nfo"
    _write_strm(old_path, "pc1")
    sidecar_path.write_text("nfo", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "movie.mkv", "/media/movie.mkv", old_path)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    original_unlink = Path.unlink

    def fail_sidecar_unlink(path, *args, **kwargs):
        if path == sidecar_path:
            raise PermissionError("denied")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_sidecar_unlink)

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["deleted"] == 0
    assert result["failed"] == 1
    assert not old_path.exists()
    assert sidecar_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert db.get_empty_cleanup_pending("/media") is not None


def test_incremental_restores_strm_after_sidecar_failure(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "movie.strm"
    sidecar_path = tmp_path / "movie.nfo"
    _write_strm(old_path, "pc1")
    sidecar_path.write_text("nfo", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "movie.mkv", "/media/movie.mkv", old_path)
    ])
    _mark_empty_confirmed(db)
    original_unlink = Path.unlink

    def fail_sidecar_unlink(path, *args, **kwargs):
        if path == sidecar_path:
            raise PermissionError("denied")
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as cleanup_patch:
        cleanup_patch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
        cleanup_patch.setattr(Path, "unlink", fail_sidecar_unlink)
        first = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert first["deleted"] == 0
    assert first["failed"] == 1
    assert not old_path.exists()
    assert sidecar_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None

    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("movie.mkv", "pc1", "/media/movie.mkv", "sha1")]),
    )

    second = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert second["changed"] == 1
    assert second["failed"] == 0
    assert old_path.exists()
    assert sidecar_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None


def test_sidecar_cleanup_preserves_active_media_path(gen, db, tmp_path):
    strm_path = tmp_path / "movie.strm"
    sidecar_path = tmp_path / "movie.nfo"
    _write_strm(strm_path, "pc1")
    sidecar_path.write_text("nfo", encoding="utf-8")
    db.batch_add_files([
        _record("pc2", "other.nfo", "/media/other.nfo", sidecar_path)
    ])

    assert gen._delete_media_files(strm_path, "pc1", "movie.mkv") is True
    assert sidecar_path.exists()
    assert db.get_file_by_pickcode("pc2") is not None


def test_sidecar_cleanup_skips_links_and_directories(
    gen, tmp_path, monkeypatch
):
    strm_path = tmp_path / "movie.strm"
    linked_path = tmp_path / "movie.srt"
    directory_path = tmp_path / "movie.nfo"
    _write_strm(strm_path, "pc1")
    linked_path.write_text("sub", encoding="utf-8")
    directory_path.mkdir()
    original_is_symlink = Path.is_symlink

    def fake_is_symlink(path):
        if path == linked_path:
            return True
        return original_is_symlink(path)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)

    assert gen._delete_media_files(strm_path, "pc1", "movie.mkv") is True
    assert linked_path.exists()
    assert directory_path.is_dir()


def test_media_cleanup_rejects_path_outside_active_roots(gen, tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside" / "movie.strm"
    outside.parent.mkdir()
    outside.write_text("old", encoding="utf-8")
    gen._active_local_roots = [root]

    assert gen._delete_media_files(outside, "pc1", "movie.mkv") is False
    assert outside.exists()


def test_media_cleanup_allows_missing_sidecars(gen, tmp_path):
    strm_path = tmp_path / "movie.strm"
    _write_strm(strm_path, "pc1")

    assert gen._delete_media_files(strm_path, "pc1", "movie.mkv") is True
    assert not strm_path.exists()


def test_cancel_records_cancelled_terminal_state(sg_module, gen, db, tmp_path, monkeypatch):
    _reset_db(db)
    old_path = tmp_path / "old.strm"
    old_path.write_text("old", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])

    def cancel_during_iter(*args, **kwargs):
        gen.cancel()
        yield _attr("old.mp4", "pc1", "/media/old.mp4")

    monkeypatch.setattr(sg_module, "_iter_files_115", cancel_during_iter)

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["cancelled"] is True
    assert gen.get_progress()["phase"] == "cancelled"
    history = db.get_sync_history(1)
    assert history[0]["status"] == "cancelled"


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
def test_initialization_failure_sets_error_and_releases_lock(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type
):
    _reset_db(db)
    if sync_type == "full":
        monkeypatch.setattr(db, "add_sync_history", MagicMock(side_effect=RuntimeError("db down")))
        result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])
    else:
        monkeypatch.setattr(db, "count_active_files", MagicMock(side_effect=RuntimeError("db down")))
        result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert "error" in result
    assert gen.get_progress()["phase"] == "error"
    assert gen.is_syncing() is False


def test_sha_and_path_change_failure_preserves_old_strm(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    old_path = tmp_path / "old.strm"
    old_path.write_text("old", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path, "sha-old")
    ])
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("new.mp4", "pc1", "/media/new.mp4", "sha-new")]),
    )
    monkeypatch.setattr(
        Path,
        "replace",
        MagicMock(side_effect=OSError("replace failed")),
    )
    monkeypatch.setattr(
        gen,
        "_ensure_strm_file",
        MagicMock(side_effect=OSError("write failed")),
    )

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["changed"] == 0
    assert result["failed"] == 1
    assert old_path.read_text(encoding="utf-8") == "old"
    record = db.get_file_by_pickcode("pc1")
    assert record["local_strm_path"] == str(old_path)
    assert record["sha1"] == "sha-old"


def test_sha_and_directory_change_moves_sidecar(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    old_dir = tmp_path / "Show A"
    old_dir.mkdir()
    old_path = old_dir / "ep.strm"
    sidecar = old_dir / "ep.zh.srt"
    old_path.write_text("old", encoding="utf-8")
    sidecar.write_text("sub", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "ep.mkv", "/media/Show A/ep.mkv", old_path, "sha-old")
    ])
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([
            _attr("ep.mkv", "pc1", "/media/Show B/ep.mkv", "sha-new")
        ]),
    )

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["changed"] == 1
    new_dir = tmp_path / "Show B"
    assert (new_dir / "ep.strm").exists()
    assert (new_dir / "ep.zh.srt").read_text(encoding="utf-8") == "sub"
    assert not old_dir.exists()
    record = db.get_file_by_pickcode("pc1")
    assert record["local_strm_path"] == str(new_dir / "ep.strm")
    assert record["sha1"] == "sha-new"


def test_sha_directory_and_name_change_moves_sidecar(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    old_dir = tmp_path / "Show A"
    old_dir.mkdir()
    old_path = old_dir / "ep.strm"
    sidecar = old_dir / "ep.zh.srt"
    old_path.write_text("old", encoding="utf-8")
    sidecar.write_text("sub", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "ep.mkv", "/media/Show A/ep.mkv", old_path, "sha-old")
    ])
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([
            _attr("ep-renamed.mkv", "pc1", "/media/Show B/ep-renamed.mkv", "sha-new")
        ]),
    )

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["changed"] == 1
    new_dir = tmp_path / "Show B"
    assert (new_dir / "ep-renamed.strm").exists()
    assert (new_dir / "ep.zh.srt").read_text(encoding="utf-8") == "sub"
    assert not (new_dir / "ep.strm").exists()
    assert not old_dir.exists()


def test_iter_files_115_raises_when_client_closed(sg_module):
    wrapper = SimpleNamespace(client=None)

    with pytest.raises(sg_module.TraversalError):
        list(sg_module._iter_files_115(wrapper, 100))


def test_full_sync_closed_client_does_not_cleanup(
    sg_module, gen, db, tmp_path
):
    _reset_db(db)
    gen._cleanup_deleted = True
    gen._client = SimpleNamespace(client=None)
    gen._resolve_pan_path = MagicMock(return_value=100)
    old_path = tmp_path / "old.strm"
    old_path.write_text("keep", encoding="utf-8")
    db.batch_add_files([
        _record("old", "old.mp4", "/media/old.mp4", old_path)
    ])
    result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["failed"] == 1
    assert result["deleted"] == 0
    assert old_path.exists()
    assert db.get_file_by_pickcode("old") is not None


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
def test_pickcode_replacement_conflict_preserves_old_record(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "movie.strm"
    old_path.write_text("pickcode=old-pc", encoding="utf-8")
    db.batch_add_files([
        _record("old-pc", "movie.mp4", "/media/movie.mp4", old_path)
    ])
    items = [
        _attr("movie.mkv", "new-pc", "/media/movie.mkv", "sha-new"),
        _attr("other.mp4", "other-pc", "/media/other.mp4", "sha-other"),
    ]
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter(items))

    if sync_type == "full":
        result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])
    else:
        result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["failed"] == 1
    assert result["deleted"] == 0
    assert old_path.read_text(encoding="utf-8") == "pickcode=old-pc"
    assert db.get_file_by_pickcode("old-pc") is not None
    assert db.get_file_by_pickcode("new-pc") is None


def test_cancel_after_full_sync_write_still_commits(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    original_ensure = gen._ensure_strm_file

    def write_then_cancel(*args, **kwargs):
        written = original_ensure(*args, **kwargs)
        gen.cancel()
        return written

    monkeypatch.setattr(gen, "_ensure_strm_file", write_then_cancel)
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("a.mp4", "pc1", "/media/a.mp4")]),
    )

    result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["cancelled"] is True
    assert (tmp_path / "a.strm").exists()
    assert db.get_file_by_pickcode("pc1") is not None


def test_cancel_after_incremental_rename_still_commits(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    old_path = tmp_path / "old.strm"
    old_path.write_text("pickcode=pc1", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "old.mp4", "/media/old.mp4", old_path)
    ])
    original_migrate = gen._migrate_strm_file

    def migrate_then_cancel(*args, **kwargs):
        migrated = original_migrate(*args, **kwargs)
        gen.cancel()
        return migrated

    monkeypatch.setattr(gen, "_migrate_strm_file", migrate_then_cancel)
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("new.mp4", "pc1", "/media/new.mp4")]),
    )

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["cancelled"] is True
    assert result["changed"] == 1
    assert not old_path.exists()
    assert (tmp_path / "new.strm").exists()
    record = db.get_file_by_pickcode("pc1")
    assert record["local_strm_path"] == str(tmp_path / "new.strm")


def test_never_mode_orphan_strm_is_not_registered(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._overwrite_mode = "never"
    orphan = tmp_path / "movie.strm"
    orphan.write_text("http://old/redirect?pickcode=old-pc", encoding="utf-8")
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("movie.mp4", "new-pc", "/media/movie.mp4")]),
    )

    result = gen.full_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["new"] == 0
    assert result["failed"] == 1
    assert orphan.read_text(encoding="utf-8").endswith("pickcode=old-pc")
    assert db.get_file_by_pickcode("new-pc") is None


def test_fast_scan_root_numeric_zero_parent_is_skipped(sg_module):
    wrapper = MagicMock()
    wrapper.scan_get_json.side_effect = [
        {
            "state": True,
            "count": 1,
            "data": [{"cid": "100", "n": "top.mkv", "s": "1", "pc": "ab12"}],
        },
        {
            "state": True,
            "data": {
                "list": [{"fid": "100", "fn": "Media", "pid": 0}],
                "has_next_page": False,
            },
        },
    ]
    pickcode_mod = SimpleNamespace(
        get_stable_point=lambda pc: "0ab1",
        id_to_pickcode=lambda cid, sp, prefix: f"PC{prefix}{cid}",
    )
    with patch.dict("sys.modules", {"p115pickcode": pickcode_mod}):
        results = sg_module.iter_files_fast(wrapper, 100, root_pan_path="/Media")

    assert results[0]["path"] == "/Media/top.mkv"


def test_mapping_to_change_triggers_strm_migration(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    old_root = tmp_path / "old-root"
    new_root = tmp_path / "new-root"
    old_root.mkdir()
    old_path = old_root / "keep.strm"
    old_path.write_text("keep", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "keep.mp4", "/media/keep.mp4", old_path)
    ])
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("keep.mp4", "pc1", "/media/keep.mp4")]),
    )

    result = gen.incremental_sync([{"from": "/media", "to": str(new_root)}])

    assert result["changed"] == 1
    assert result["unchanged"] == 0
    assert not old_path.exists()
    assert (new_root / "keep.strm").exists()
    record = db.get_file_by_pickcode("pc1")
    assert record["local_strm_path"] == str(new_root / "keep.strm")


@pytest.mark.parametrize("mapping_kind", ["duplicate", "overlap"])
def test_empty_root_confirmation_not_bypassed_by_repeated_mappings(
    sg_module, gen, db, tmp_path, monkeypatch, mapping_kind
):
    _reset_db(db)
    gen._cleanup_deleted = True
    old_path = tmp_path / "old.strm"
    if mapping_kind == "overlap":
        old_path = tmp_path / "sub" / "old.strm"
        old_path.parent.mkdir()
        pan_path = "/media/sub/old.mp4"
        mappings = [
            {"from": "/media", "to": str(tmp_path)},
            {"from": "/media/sub", "to": str(tmp_path / "sub")},
        ]
        pending_root = "/media/sub"
    else:
        pan_path = "/media/old.mp4"
        mappings = [
            {"from": "/media", "to": str(tmp_path)},
            {"from": "/media", "to": str(tmp_path)},
        ]
        pending_root = "/media"
    _write_strm(old_path, "pc1")
    db.batch_add_files([_record("pc1", "old.mp4", pan_path, old_path)])
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))

    first = gen.full_sync(mappings)

    assert first["deleted"] == 0
    assert old_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert db.get_empty_cleanup_pending(pending_root) is not None

    second = gen.full_sync(mappings)

    assert second["deleted"] == 1
    assert not old_path.exists()
    assert db.get_empty_cleanup_pending(pending_root) is None


@pytest.mark.parametrize("sync_type", ["full", "incremental"])
def test_failed_descendant_root_breaks_ancestor_confirmation_chain(
    sg_module, gen, db, tmp_path, monkeypatch, sync_type
):
    _reset_db(db)
    gen._cleanup_deleted = True
    parent_path = tmp_path / "parent.strm"
    child_path = tmp_path / "sub" / "child.strm"
    child_path.parent.mkdir()
    _write_strm(parent_path, "parent-pc")
    _write_strm(child_path, "child-pc")
    db.batch_add_files([
        _record("parent-pc", "parent.mp4", "/media/parent.mp4", parent_path),
        _record("child-pc", "child.mp4", "/media/sub/child.mp4", child_path),
    ])
    _mark_empty_confirmed(db, "/media")
    _mark_empty_confirmed(db, "/media/sub")
    gen._resolve_pan_path = MagicMock(side_effect=lambda path: 1 if path == "/media" else 2)

    def scan_by_root(client, cid):
        if cid == 2:
            raise RuntimeError("child scan failed")
        return iter(())

    monkeypatch.setattr(sg_module, "_iter_files_115", scan_by_root)
    mappings = [
        {"from": "/media", "to": str(tmp_path)},
        {"from": "/media/sub", "to": str(tmp_path / "sub")},
    ]

    result = (
        gen.full_sync(mappings)
        if sync_type == "full"
        else gen.incremental_sync(mappings)
    )

    assert result["failed"] == 1
    assert result["deleted"] == 0
    assert parent_path.exists()
    assert child_path.exists()
    assert db.get_file_by_pickcode("parent-pc") is not None
    assert db.get_file_by_pickcode("child-pc") is not None
    assert db.get_empty_cleanup_pending("/media") is None
    assert db.get_empty_cleanup_pending("/media/sub") is None


def test_cleanup_cancel_after_unlink_preserves_remaining_records(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._cleanup_deleted = True
    first_path = tmp_path / "first.strm"
    second_path = tmp_path / "second.strm"
    _write_strm(first_path, "pc1")
    _write_strm(second_path, "pc2")
    db.batch_add_files([
        _record("pc1", "first.mp4", "/media/first.mp4", first_path),
        _record("pc2", "second.mp4", "/media/second.mp4", second_path),
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    original_unlink = Path.unlink

    def unlink_then_cancel(path, *args, **kwargs):
        result = original_unlink(path, *args, **kwargs)
        if path == first_path:
            gen.cancel()
        return result

    monkeypatch.setattr(Path, "unlink", unlink_then_cancel)

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["cancelled"] is True
    assert result["deleted"] == 0
    assert result["failed"] == 0
    assert not first_path.exists()
    assert second_path.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert db.get_file_by_pickcode("pc2") is not None
    assert db.get_empty_cleanup_pending("/media") is not None


def test_atomic_strm_replace_failure_preserves_target_and_cleans_temp(
    gen, tmp_path, monkeypatch
):
    target = tmp_path / "movie.strm"
    target.write_text("old-content", encoding="utf-8")
    monkeypatch.setattr(
        Path, "replace", MagicMock(side_effect=OSError("replace failed"))
    )

    with pytest.raises(OSError, match="replace failed"):
        gen._ensure_strm_file(target, "pc1", force=True)

    assert target.read_text(encoding="utf-8") == "old-content"
    assert list(tmp_path.glob(f".{target.name}.*.tmp")) == []


def test_invalid_strm_prefix_preserves_existing_target(gen, tmp_path):
    target = tmp_path / "movie.strm"
    target.write_text("old-content", encoding="utf-8")
    gen._url_prefix = "file:///redirect"

    with pytest.raises(ValueError, match="http/https"):
        gen._ensure_strm_file(target, "pc1", force=True)

    assert target.read_text(encoding="utf-8") == "old-content"
    assert list(tmp_path.glob(f".{target.name}.*.tmp")) == []


@pytest.mark.parametrize("overwrite_mode", ["never", "always"])
def test_incremental_unchanged_rechecks_strm_ownership(
    sg_module, gen, db, tmp_path, monkeypatch, overwrite_mode
):
    _reset_db(db)
    gen._overwrite_mode = overwrite_mode
    target = tmp_path / "movie.strm"
    _write_strm(target, "other-pc")
    db.batch_add_files([
        _record("pc1", "movie.mp4", "/media/movie.mp4", target)
    ])
    monkeypatch.setattr(
        sg_module,
        "_iter_files_115",
        _fake_iter([_attr("movie.mp4", "pc1", "/media/movie.mp4")]),
    )

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["unchanged"] == 0
    if overwrite_mode == "always":
        assert result["changed"] == 1
        assert result["failed"] == 0
        assert "pickcode=pc1" in target.read_text(encoding="utf-8")
    else:
        assert result["changed"] == 0
        assert result["failed"] == 1
        assert "pickcode=other-pc" in target.read_text(encoding="utf-8")
    assert db.get_file_by_pickcode("pc1") is not None


def test_sidecar_enumeration_failure_preserves_record_and_pending(
    sg_module, gen, db, tmp_path, monkeypatch
):
    _reset_db(db)
    gen._cleanup_deleted = True
    target = tmp_path / "movie.strm"
    sidecar = tmp_path / "movie.nfo"
    _write_strm(target, "pc1")
    sidecar.write_text("nfo", encoding="utf-8")
    db.batch_add_files([
        _record("pc1", "movie.mp4", "/media/movie.mp4", target)
    ])
    _mark_empty_confirmed(db)
    monkeypatch.setattr(sg_module, "_iter_files_115", _fake_iter([]))
    original_iterdir = Path.iterdir

    def fail_target_iterdir(path):
        if path == tmp_path:
            raise PermissionError("denied")
        return original_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", fail_target_iterdir)

    result = gen.incremental_sync([{"from": "/media", "to": str(tmp_path)}])

    assert result["deleted"] == 0
    assert result["failed"] == 1
    assert target.exists()
    assert sidecar.exists()
    assert db.get_file_by_pickcode("pc1") is not None
    assert db.get_empty_cleanup_pending("/media") is not None


@pytest.mark.parametrize(
    "content",
    [
        "ftp://127.0.0.1:3333/api/v1/plugin/P115StrmHelper/redirect_url?pickcode=pc1",
        "file:///api/v1/plugin/P115StrmHelper/redirect_url?pickcode=pc1",
        "http:///api/v1/plugin/P115StrmHelper/redirect_url?pickcode=pc1",
        "/api/v1/plugin/P115StrmHelper/redirect_url?pickcode=pc1",
    ],
)
def test_strm_ownership_requires_http_url_with_host(sg_module, tmp_path, content):
    target = tmp_path / "movie.strm"
    target.write_text(content, encoding="utf-8")

    assert sg_module._strm_has_pickcode(target, "pc1") is False


def test_strm_ownership_checks_configured_host_and_path(sg_module, gen, tmp_path):
    target = tmp_path / "movie.strm"
    prefix = "http://127.0.0.1:3333"
    valid_path = "/api/v1/plugin/P115StrmHelper/redirect_url?pickcode=pc1"
    target.write_text(prefix + valid_path, encoding="utf-8")
    assert sg_module._strm_has_pickcode(target, "pc1", prefix) is True

    target.write_text("http://other-host:3333" + valid_path, encoding="utf-8")
    assert sg_module._strm_has_pickcode(target, "pc1", prefix) is False

    target.write_text(prefix + "/redirect?pickcode=pc1", encoding="utf-8")
    assert sg_module._strm_has_pickcode(target, "pc1", prefix) is False
