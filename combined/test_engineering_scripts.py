"""
工程脚本测试：校验本地 wheel 哈希锁策略与中文文件名 SHA256 输出
"""
import hashlib
import importlib.util
import json
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT_PATH = SCRIPTS_DIR / "install_local_wheels.py"
SPEC = importlib.util.spec_from_file_location("install_local_wheels", SCRIPT_PATH)
assert SPEC and SPEC.loader
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)

CHECKSUM_SPEC = importlib.util.spec_from_file_location(
    "write_sha256", SCRIPTS_DIR / "write_sha256.py"
)
assert CHECKSUM_SPEC and CHECKSUM_SPEC.loader
write_sha256 = importlib.util.module_from_spec(CHECKSUM_SPEC)
CHECKSUM_SPEC.loader.exec_module(write_sha256)

COVERAGE_SPEC = importlib.util.spec_from_file_location(
    "check_coverage", SCRIPTS_DIR / "check_coverage.py"
)
assert COVERAGE_SPEC and COVERAGE_SPEC.loader
check_coverage = importlib.util.module_from_spec(COVERAGE_SPEC)
COVERAGE_SPEC.loader.exec_module(check_coverage)


def _coverage_file(tmp_path: Path, total: float, module_percent: float) -> Path:
    """写入最小 coverage JSON 夹具"""
    path = tmp_path / "coverage.json"
    payload = {
        "totals": {"percent_covered": total},
        "files": {
            name: {"summary": {"percent_covered": module_percent}}
            for name in check_coverage.THRESHOLDS
            if name != "TOTAL"
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_locked_wheel(tmp_path: Path, filename: str) -> Path:
    """写入带哈希锁与 SHA-256 清单的 wheel 夹具"""
    wheel = tmp_path / filename
    wheel.write_bytes(b"wheel")
    name, version, _build, _tags = installer.parse_wheel_filename(filename)
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    (tmp_path / "requirements.lock").write_text(
        f"{name}=={version} \\\n    --hash=sha256:{digest}\n",
        encoding="utf-8",
    )
    (tmp_path / "SHA256SUMS").write_text(
        f"{digest}  {filename}\n",
        encoding="utf-8",
    )
    return wheel


def test_incompatible_wheel_is_verified_and_skipped(tmp_path, monkeypatch, capsys):
    """跨平台 wheel 应先完成哈希校验再跳过安装"""
    _write_locked_wheel(tmp_path, "demo-1.0-py3-none-win_amd64.whl")
    supported = next(iter(installer.parse_wheel_filename("demo-1.0-py3-none-any.whl")[3]))
    monkeypatch.setattr(installer, "sys_tags", lambda: {supported})

    assert installer.verify_local_wheels(tmp_path, [tmp_path / "requirements.lock"]) == 1
    assert "SKIP platform: demo-1.0-py3-none-win_amd64.whl" in capsys.readouterr().out


def test_missing_manifest_aborts(tmp_path):
    """缺少 SHA-256 清单时应中止"""
    (tmp_path / "p115client-1.0-py3-none-any.whl").touch()

    assert installer.install_local_wheels(tmp_path) == 1


def test_manifest_hash_mismatch_aborts(tmp_path):
    """wheel 内容与清单哈希不符时应中止"""
    wheel = _write_locked_wheel(tmp_path, "p115client-1.0-py3-none-any.whl")
    (tmp_path / "SHA256SUMS").write_text(
        f"{'0' * 64}  {wheel.name}\n",
        encoding="utf-8",
    )

    assert installer.install_local_wheels(tmp_path) == 1


def test_locked_wheel_success_continues(tmp_path):
    """清单与哈希锁一致的 wheel 应通过校验"""
    _write_locked_wheel(tmp_path, "p115client-1.0-py3-none-any.whl")

    assert installer.verify_local_wheels(tmp_path, [tmp_path / "requirements.lock"]) == 1


def test_write_sha256_supports_chinese_filename(tmp_path):
    """中文 exe 文件名应能以 UTF-8 写入标准 SHA256 校验文件"""
    target = tmp_path / "115网盘STRM生成与302工具.exe"
    payload = b"frozen-binary"
    target.write_bytes(payload)
    checksum_path = write_sha256.write_sha256(target)
    assert checksum_path == target.with_name(target.name + ".sha256")
    assert checksum_path.read_text(encoding="utf-8") == (
        f"{hashlib.sha256(payload).hexdigest()}  {target.name}\n"
    )


def test_check_coverage_accepts_thresholds(tmp_path, monkeypatch):
    """达到全部阈值时覆盖率门禁应通过"""
    path = _coverage_file(tmp_path, 80.0, 100.0)
    monkeypatch.setattr(check_coverage.sys, "argv", ["check_coverage.py", str(path)])
    assert check_coverage.main() == 0


def test_check_coverage_rejects_below_threshold(tmp_path, monkeypatch):
    """任一关键模块低于阈值时覆盖率门禁应失败"""
    path = _coverage_file(tmp_path, 80.0, 10.0)
    monkeypatch.setattr(check_coverage.sys, "argv", ["check_coverage.py", str(path)])
    assert check_coverage.main() == 1
