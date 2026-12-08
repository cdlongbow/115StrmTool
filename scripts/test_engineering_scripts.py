"""
Renovate 工程配置回归测试
"""

import hashlib
import importlib.util
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "renovate.json"
WHEELS_DIR = ROOT / "combined" / "wheels"
REQUIREMENTS_INPUTS = [
    "combined/requirements.txt",
    "combined/requirements-dev.in",
]
LOCK_FILES = [
    "combined/requirements.lock",
    "combined/requirements-dev.lock",
]
WORKFLOW_FILES = [
    ".github/workflows/ci.yml",
    ".github/workflows/release.yml",
]


def _load_script(name: str):
    script_path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(Path(name).stem, script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_config() -> Dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _normalize_package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _wheel_package_names() -> List[str]:
    names = set()
    for wheel in WHEELS_DIR.glob("*.whl"):
        names.add(_normalize_package_name(wheel.name.split("-", 1)[0]))
    return sorted(names)


def _pattern_matches(pattern: str, package_name: str) -> bool:
    normalized_name = _normalize_package_name(package_name)
    if pattern.startswith("/") and pattern.endswith("/"):
        return re.search(pattern[1:-1], normalized_name) is not None
    return _normalize_package_name(pattern) == normalized_name


def test_renovate_uses_recommended_baseline_and_weekly_schedule() -> None:
    """
    验证 Renovate 使用官方推荐基线并按周调度
    """
    config = _load_config()

    assert config["$schema"] == "https://docs.renovatebot.com/renovate-schema.json"
    assert "config:recommended" in config["extends"]
    assert set(config["enabledManagers"]) == {"pip_requirements", "github-actions"}
    assert config["schedule"] == ["before 6am on monday"]
    assert config["timezone"] == "Asia/Shanghai"


def test_renovate_manager_covers_requirements_inputs_and_excludes_locks() -> None:
    """
    验证 requirements 输入管理器覆盖 txt 与 in 并排除锁文件
    """
    config = _load_config()
    patterns = config["pip_requirements"]["managerFilePatterns"]
    compiled = [re.compile(pattern[1:-1]) for pattern in patterns]

    for package_file in REQUIREMENTS_INPUTS:
        assert any(regex.search(package_file) for regex in compiled), package_file
    for lock_file in LOCK_FILES:
        assert not any(regex.search(lock_file) for regex in compiled), lock_file
        assert lock_file in config["ignorePaths"]


def test_renovate_groups_pypi_and_github_actions_updates() -> None:
    """
    验证 PyPI 与 GitHub Actions 更新分别分组
    """
    rules = _load_config()["packageRules"]

    assert any(
        rule.get("matchManagers") == ["pip_requirements"]
        and rule.get("matchDatasources") == ["pypi"]
        and rule.get("groupName") == "Python dependencies"
        and rule.get("groupSlug") == "python"
        for rule in rules
    )
    assert any(
        rule.get("matchManagers") == ["github-actions"]
        and rule.get("groupName") == "GitHub Actions"
        and rule.get("groupSlug") == "github-actions"
        for rule in rules
    )


def test_renovate_disables_all_vendored_wheel_packages() -> None:
    """
    验证仓库 wheels 中的全部 SDK 包均禁止自动升级
    """
    rules = _load_config()["packageRules"]
    disabled_patterns = [
        pattern for rule in rules if rule.get("enabled") is False for pattern in rule.get("matchPackageNames", [])
    ]
    wheel_packages = _wheel_package_names()

    assert wheel_packages
    missing = [
        package
        for package in wheel_packages
        if not any(_pattern_matches(pattern, package) for pattern in disabled_patterns)
    ]
    assert not missing, f"vendored wheel packages are not disabled: {missing}"

    required_packages = {
        "p115client",
        "p115cipher",
        "p115pickcode",
        "python-httpfile",
        "python-http-request",
        "python-dictattr",
        "python-concurrenttools",
        "call-sleep",
        "full-strm-sync",
    }
    assert required_packages.issubset(set(wheel_packages))

    for package in (
        "fastapi",
        "pydantic",
        "uvicorn",
        "httpx",
        "websockets",
        "qrcode",
        "pillow",
        "pytest",
        "pytest-asyncio",
        "pytest-cov",
        "ruff",
        "pyinstaller",
    ):
        assert not any(_pattern_matches(pattern, package) for pattern in disabled_patterns)


def test_renovate_regenerates_locks_with_uv_after_requirements_updates() -> None:
    """
    验证 requirements 输入更新后通过 uv 重生成两把锁文件
    """
    config = _load_config()
    task_rules = [rule for rule in config["packageRules"] if "postUpgradeTasks" in rule]

    assert len(task_rules) == 1
    rule = task_rules[0]
    assert rule["matchManagers"] == ["pip_requirements"]
    assert set(rule["matchFileNames"]) == set(REQUIREMENTS_INPUTS)

    tasks = rule["postUpgradeTasks"]
    assert tasks["executionMode"] == "branch"
    assert tasks["installTools"] == {"uv": {}}
    assert set(tasks["fileFilters"]) == set(LOCK_FILES)
    assert len(tasks["commands"]) == 2

    for source_file, lock_file in zip(REQUIREMENTS_INPUTS, LOCK_FILES):
        command = next(command for command in tasks["commands"] if f" {source_file} " in command)
        assert command.startswith("uv pip compile ")
        assert f"--output-file {lock_file}" in command
        for flag in (
            "--universal",
            "--python-version 3.12",
            "--generate-hashes",
            "--find-links combined/wheels",
        ):
            assert flag in command
        assert "--upgrade" not in command


def test_engineering_workflows_run_root_config_tests() -> None:
    """
    验证 CI 与发布流程均运行根目录工程配置测试
    """
    command = "run: python -m pytest scripts/test_engineering_scripts.py -q"

    for workflow_file in WORKFLOW_FILES:
        assert command in (ROOT / workflow_file).read_text(encoding="utf-8"), workflow_file


def test_windows_tray_dependency_is_locked_and_checked() -> None:
    """
    Windows 托盘依赖应进入运行时声明、锁文件与发布前检查
    """
    requirements = (ROOT / "combined/requirements.txt").read_text(encoding="utf-8")
    assert 'pystray>=0.19,<0.20; sys_platform == "win32"' in requirements
    for lock_file in LOCK_FILES:
        locked = (ROOT / lock_file).read_text(encoding="utf-8")
        assert "pystray==0.19.5 ; sys_platform == 'win32'" in locked
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "import importlib.metadata, pystray; print(importlib.metadata.version('pystray'))" in release


def test_frozen_smoke_checks_web_api_health_and_version(monkeypatch) -> None:
    """
    冻结 exe 冒烟应覆盖 Web、API、健康检查与版本号
    """
    script_path = ROOT / "scripts" / "smoke_frozen_exe.py"
    spec = importlib.util.spec_from_file_location("smoke_frozen_exe", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    requests = []

    class FakeResponse:
        def __init__(self, payload: Any) -> None:
            self.payload = payload
            self.status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")

    def fake_request(url: str, token: str = ""):
        requests.append((url, token))
        if url.endswith("/"):
            return FakeResponse({"html": "115网盘STRM生成与302工具"})
        if url.endswith("/admin/api/status"):
            return FakeResponse({"version": "20261127"})
        if url.endswith("/health/live"):
            return FakeResponse({"status": "ok"})
        if url.endswith("/health/ready"):
            return FakeResponse({"status": "ready"})
        raise AssertionError(url)

    monkeypatch.setattr(module, "_request", fake_request)

    module._check_endpoints("http://127.0.0.1:8100", "admin-token", "20261127", 1.0)

    assert [url for url, _token in requests] == [
        "http://127.0.0.1:8100/",
        "http://127.0.0.1:8100/admin/api/status",
        "http://127.0.0.1:8100/health/live",
        "http://127.0.0.1:8100/health/ready",
    ]
    assert requests[1][1] == "admin-token"
    assert requests[2][1] == ""
    assert requests[3][1] == ""


def test_inline_js_check_uses_temp_file_and_timeout(tmp_path, monkeypatch) -> None:
    """
    内联 JS 检查应通过临时文件调用 node 并设置超时
    """
    script_path = ROOT / "scripts" / "check_inline_js.py"
    spec = importlib.util.spec_from_file_location("check_inline_js", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    html_path = tmp_path / "index.html"
    html_path.write_text("<script>const value = 1;</script>", encoding="utf-8")
    observed = {}

    def fake_run(command, **_kwargs):
        observed["command"] = command
        observed["timeout"] = _kwargs["timeout"]
        observed["source"] = Path(command[-1]).read_text(encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.check_inline_js(html_path) == 0
    assert observed["command"][:2] == ["node", "--check"]
    assert observed["timeout"] == 30
    assert observed["source"] == "const value = 1;"


def test_inline_js_check_times_out_cleanly(tmp_path, monkeypatch) -> None:
    """
    node 语法检查超时时返回失败而不是挂起
    """
    script_path = ROOT / "scripts" / "check_inline_js.py"
    spec = importlib.util.spec_from_file_location("check_inline_js", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    html_path = tmp_path / "index.html"
    html_path.write_text("<script>const value = 1;</script>", encoding="utf-8")

    def fake_run(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("node", 30)

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.check_inline_js(html_path) == 1


def test_vendored_wheels_match_manifest_and_hash_locks() -> None:
    """
    活跃 wheel 应全部登记 SHA-256 且哈希存在于锁文件
    """
    module = _load_script("install_local_wheels.py")
    wheels = list(WHEELS_DIR.glob("*.whl"))

    assert wheels
    assert module.verify_local_wheels(WHEELS_DIR) == len(wheels)


def test_active_wheels_use_locked_versions_and_exclude_unlocked_packages() -> None:
    """
    活跃 wheel 应使用锁定版本并排除未锁定包
    """
    names = {wheel.name for wheel in WHEELS_DIR.glob("*.whl")}

    assert "python_concurrenttools-0.1.9.2-py3-none-any.whl" in names
    assert "python_concurrenttools-0.1.9-py3-none-any.whl" not in names
    assert not any(name.startswith("qrcode_terminal-") for name in names)


def test_rust_wheels_use_independent_hash_lock() -> None:
    """
    Rust wheel 应仅由独立哈希锁覆盖
    """
    rust_lock = (ROOT / "combined/requirements-rust.lock").read_text(encoding="utf-8")
    rust_wheels = list(WHEELS_DIR.glob("full_strm_sync-*.whl"))
    locked_packages = set(re.findall(r"(?m)^([A-Za-z0-9_.-]+)==", rust_lock))

    assert rust_wheels
    assert locked_packages == {"full-strm-sync"}
    for wheel in rust_wheels:
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        assert f"--hash=sha256:{digest}" in rust_lock
    for lock_file in LOCK_FILES:
        locked = (ROOT / lock_file).read_text(encoding="utf-8")
        assert not re.search(r"(?m)^full[-_]strm[-_]sync==", locked)


def test_wheel_verifier_rejects_manifest_hash_mismatch(tmp_path) -> None:
    """
    wheel 内容与 SHA-256 清单不符时应失败
    """
    module = _load_script("install_local_wheels.py")
    wheel = tmp_path / "demo-1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    lock = tmp_path / "requirements.lock"
    lock.write_text(f"demo==1.0 \\\n    --hash=sha256:{digest}\n", encoding="utf-8")
    (tmp_path / "SHA256SUMS").write_text(f"{'0' * 64}  {wheel.name}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="SHA-256 校验失败"):
        module.verify_local_wheels(tmp_path, [lock])


def test_wheel_verifier_rejects_unlisted_wheel(tmp_path) -> None:
    """
    未登记 SHA-256 的活跃 wheel 应失败
    """
    module = _load_script("install_local_wheels.py")
    wheel = tmp_path / "demo-1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    lock = tmp_path / "requirements.lock"
    lock.write_text(f"demo==1.0 \\\n    --hash=sha256:{digest}\n", encoding="utf-8")
    (tmp_path / "SHA256SUMS").write_text(f"{digest}  {wheel.name}\n", encoding="utf-8")
    (tmp_path / "other-1.0-py3-none-any.whl").write_bytes(b"other")

    with pytest.raises(ValueError, match="未登记 SHA-256"):
        module.verify_local_wheels(tmp_path, [lock])


def test_wheel_verifier_rejects_missing_wheel(tmp_path) -> None:
    """
    哈希清单指向不存在的 wheel 时应失败
    """
    module = _load_script("install_local_wheels.py")
    lock = tmp_path / "requirements.lock"
    lock.write_text("demo==1.0\n", encoding="utf-8")
    (tmp_path / "SHA256SUMS").write_text(f"{'0' * 64}  demo-1.0-py3-none-any.whl\n", encoding="utf-8")

    with pytest.raises(ValueError, match="指向不存在的 wheel"):
        module.verify_local_wheels(tmp_path, [lock])


def test_wheel_verifier_rejects_hash_missing_from_lock(tmp_path) -> None:
    """
    wheel 哈希未进入锁文件时应失败
    """
    module = _load_script("install_local_wheels.py")
    wheel = tmp_path / "demo-1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    lock = tmp_path / "requirements.lock"
    lock.write_text(f"demo==1.0 \\\n    --hash=sha256:{'0' * 64}\n", encoding="utf-8")
    (tmp_path / "SHA256SUMS").write_text(f"{digest}  {wheel.name}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="未进入哈希锁"):
        module.verify_local_wheels(tmp_path, [lock])


def test_workflows_install_only_from_hash_locks() -> None:
    """
    CI 与发布流程应校验 wheel 后按哈希锁安装全部运行时包
    """
    for workflow_file in WORKFLOW_FILES:
        workflow = (ROOT / workflow_file).read_text(encoding="utf-8")
        assert "python scripts/install_local_wheels.py combined/wheels" in workflow
        assert "-r combined/requirements-dev.lock" in workflow
        assert "-r combined/requirements-rust.lock" in workflow
        assert workflow.count("--require-hashes") >= 2
        assert "pip install -U pip" not in workflow
        assert "full_strm_sync==0.1.6" not in workflow
        assert "continue-on-error" not in workflow


def test_setup_py314_requires_real_sdk_and_rust_contract() -> None:
    """
    Python 3.14 环境脚本应安装 Rust 哈希锁并无条件执行真实契约冒烟
    """
    setup = (ROOT / "scripts/setup_py314.sh").read_text(encoding="utf-8")

    assert "python3 scripts/install_local_wheels.py combined/wheels" in setup
    assert "-r combined/requirements-rust.lock" in setup
    assert '"full_strm_sync==0.1.6"' not in setup
    assert '"$VENV_DIR/bin/python" "$REPO_ROOT/scripts/smoke_sdk_contract.py"' in setup
    assert "|| true" not in setup


def test_frozen_sdk_smoke_uses_sdk_flag_and_timeout(tmp_path, monkeypatch) -> None:
    """
    冻结 exe 冒烟应强制执行 --sdk-smoke
    """
    module = _load_script("smoke_frozen_exe.py")
    observed = {}

    class FakeProcess:
        pid = 1234
        returncode = 0

        def wait(self, timeout):
            observed["timeout"] = timeout
            return self.returncode

    def fake_popen(command, **kwargs):
        observed["command"] = command
        observed["env"] = kwargs["env"]
        kwargs["stdout"].write("SDK smoke OK")
        kwargs["stdout"].flush()
        return FakeProcess()

    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)
    exe = tmp_path / "app.exe"

    module._check_sdk_smoke(exe)

    assert observed["command"] == [str(exe), "--sdk-smoke"]
    assert observed["timeout"] == 120.0
    assert observed["env"]["PYTHONIOENCODING"] == "utf-8"
    assert observed["env"]["PYTHONUTF8"] == "1"


def test_frozen_sdk_smoke_failure_is_fatal(tmp_path, monkeypatch) -> None:
    """
    冻结 exe SDK 冒烟非零退出应失败
    """
    module = _load_script("smoke_frozen_exe.py")

    class FakeProcess:
        pid = 1234
        returncode = 1

        def wait(self, timeout):
            return self.returncode

    def fake_popen(_command, **kwargs):
        kwargs["stderr"].write("broken")
        kwargs["stderr"].flush()
        return FakeProcess()

    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)

    with pytest.raises(RuntimeError, match="SDK 冻结 exe 冒烟失败"):
        module._check_sdk_smoke(tmp_path / "app.exe")


def test_frozen_sdk_smoke_timeout_includes_output(tmp_path, monkeypatch) -> None:
    """
    冻结 exe SDK 冒烟超时应清理进程并保留阶段输出
    """
    module = _load_script("smoke_frozen_exe.py")
    killed = []

    class TimeoutProcess:
        pid = 1234
        returncode = None

        def __init__(self) -> None:
            self.wait_calls = 0

        def wait(self, timeout):
            self.wait_calls += 1
            if self.wait_calls == 1:
                raise subprocess.TimeoutExpired("app.exe", timeout)
            self.returncode = 1
            return self.returncode

    def fake_popen(_command, **kwargs):
        kwargs["stdout"].write("SDK smoke: importing dependencies")
        kwargs["stdout"].flush()
        return TimeoutProcess()

    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(module, "_kill_process_tree", killed.append)

    with pytest.raises(TimeoutError, match="SDK smoke: importing dependencies"):
        module._check_sdk_smoke(tmp_path / "app.exe")

    assert len(killed) == 1


def test_frozen_smoke_runs_sdk_and_rust_before_service(tmp_path, monkeypatch) -> None:
    """
    冻结 exe 应在启动服务前依次执行 SDK 与 Rust 冒烟
    """
    module = _load_script("smoke_frozen_exe.py")
    calls = []
    monkeypatch.setattr(module, "_check_sdk_smoke", lambda _path: calls.append("sdk"))
    monkeypatch.setattr(module, "_check_rust_smoke", lambda _path: calls.append("rust"))
    monkeypatch.setattr(
        module.subprocess,
        "Popen",
        lambda *_args, **_kwargs: calls.append("server") or object(),
    )
    monkeypatch.setattr(
        module,
        "_wait_for_config",
        lambda _path, _timeout: calls.append("config")
        or {"admin_host": "127.0.0.1", "admin_port": 8100, "admin_token": "token"},
    )
    monkeypatch.setattr(module, "_check_endpoints", lambda *_args: calls.append("endpoints"))
    monkeypatch.setattr(module, "_stop_process", lambda _process: calls.append("stop"))

    module.smoke_frozen_exe(tmp_path / "app.exe", tmp_path / "data", "20261208", 1.0)

    assert calls == ["sdk", "rust", "server", "config", "endpoints", "stop"]


def test_release_requires_completed_successful_ci_for_same_commit() -> None:
    """
    发布流程应阻止 CI 未完成或失败的提交发版
    """
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")

    assert "actions: read" in release
    assert "Require successful CI for this commit" in release
    assert "gh run list --workflow ci.yml --commit $env:GITHUB_SHA" in release
    assert "ConvertFrom-Json" in release
    assert '$_.status -eq "completed"' in release
    assert '$_.conclusion -eq "success"' in release
    assert '$_.headSha -eq $env:GITHUB_SHA' in release


def test_release_diagnostics_exclude_executable_and_expire_quickly() -> None:
    """
    发布诊断包应排除可执行文件并在短期后自动过期
    """
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    diagnostics = release.split("- name: Upload release diagnostics", 1)[1]

    assert "if: failure()" in diagnostics
    assert "\n            combined/dist/\n" not in diagnostics
    assert "combined/dist/dependencies.txt" in diagnostics
    assert "retention-days: 3" in diagnostics


def test_workflow_actions_are_pinned_to_full_commit_sha() -> None:
    """
    第三方 Action 应固定完整 commit SHA
    """
    for workflow_file in WORKFLOW_FILES:
        workflow = (ROOT / workflow_file).read_text(encoding="utf-8")
        action_refs = re.findall(r"uses:\s*([^\s]+)", workflow)
        assert action_refs
        for action_ref in action_refs:
            assert re.fullmatch(r"[^@\s]+@[0-9a-f]{40}", action_ref), action_ref


def test_release_dependency_manifest_uses_locked_metadata_only() -> None:
    """
    发布依赖清单应使用 importlib.metadata 且仅输出锁定包
    """
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")

    assert "from importlib.metadata import distributions" in release
    assert "dist.metadata['Name'] + '==' + dist.version" in release
    assert "combined/requirements-rust.lock" in release
    assert "subprocess.check_output" not in release
    assert "pip', 'freeze" not in release
    assert "direct_url" not in release


def test_build_includes_sdk_smoke_imports_and_metadata() -> None:
    """
    冻结构建应包含 SDK 冒烟所需导入与发行包元数据
    """
    build = (ROOT / "combined/build_exe.py").read_text(encoding="utf-8")

    assert '"aiohttp"' in build
    assert '"magnet2torrent"' in build
    assert '"--collect-submodules", "p115client"' in build
    assert '"--add-data", f"{p115client_dir}:p115client"' in build
    assert '"--copy-metadata", "p115client"' in build
    assert '"--copy-metadata", "full_strm_sync"' in build


def test_sdk_contract_checks_exact_versions_and_required_imports() -> None:
    """
    真实 SDK 契约应校验精确版本并导入 magnet2torrent 与 aiohttp
    """
    smoke = (ROOT / "scripts/smoke_sdk_contract.py").read_text(encoding="utf-8")

    assert '_distribution_version("p115client", "0.0.9.8")' in smoke
    assert '_distribution_version("full-strm-sync", "0.1.6")' in smoke
    assert '_real_module("magnet2torrent")' in smoke
    assert '_real_module("aiohttp")' in smoke
