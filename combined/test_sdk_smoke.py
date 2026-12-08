"""
冻结 exe SDK 冒烟测试：校验版本、依赖导入与客户端封装生命周期
"""
import sys
from types import ModuleType

import pytest

import main


def test_sdk_smoke_checks_versions_imports_and_wrapper(monkeypatch) -> None:
    """
    SDK 冒烟应校验精确版本、导入必需模块并关闭客户端封装
    """
    versions = {"p115client": "0.0.9.8", "full-strm-sync": "0.1.6"}
    imports = []
    instances = []

    class FakeWrapper:
        def __init__(self, cookie):
            self.cookie = cookie
            self.closed = False
            instances.append(self)

        def is_ready(self):
            return True

        def close(self):
            self.closed = True

    wrapper_module = ModuleType("p115_client_wrapper")
    wrapper_module.P115ClientWrapper = FakeWrapper
    monkeypatch.setitem(sys.modules, "p115_client_wrapper", wrapper_module)
    monkeypatch.setattr(main, "distribution_version", versions.get)
    monkeypatch.setattr(
        main,
        "import_module",
        lambda name: imports.append(name) or ModuleType(name),
    )

    main._run_sdk_smoke()

    assert imports == ["p115client", "full_strm_sync", "magnet2torrent", "aiohttp"]
    assert len(instances) == 1
    assert instances[0].cookie == "UID=1;CID=1;SEID=1"
    assert instances[0].closed is True


@pytest.mark.parametrize(
    ("package_name", "actual"),
    [("p115client", "0.0.9.7"), ("full-strm-sync", "0.1.5")],
)
def test_sdk_smoke_rejects_version_mismatch(monkeypatch, package_name, actual) -> None:
    """
    SDK 或 Rust 版本不符时应在导入与实例化前失败
    """
    versions = {"p115client": "0.0.9.8", "full-strm-sync": "0.1.6"}
    versions[package_name] = actual
    imports = []
    monkeypatch.setattr(main, "distribution_version", versions.get)
    monkeypatch.setattr(
        main,
        "import_module",
        lambda name: imports.append(name) or ModuleType(name),
    )

    with pytest.raises(RuntimeError, match="版本不符"):
        main._run_sdk_smoke()

    assert imports == []


def test_sdk_smoke_closes_wrapper_when_not_ready(monkeypatch) -> None:
    """
    客户端封装未就绪时应报错并执行清理
    """
    versions = {"p115client": "0.0.9.8", "full-strm-sync": "0.1.6"}
    instances = []

    class FakeWrapper:
        def __init__(self, _cookie):
            self.closed = False
            instances.append(self)

        def is_ready(self):
            return False

        def close(self):
            self.closed = True

    wrapper_module = ModuleType("p115_client_wrapper")
    wrapper_module.P115ClientWrapper = FakeWrapper
    monkeypatch.setitem(sys.modules, "p115_client_wrapper", wrapper_module)
    monkeypatch.setattr(main, "distribution_version", versions.get)
    monkeypatch.setattr(main, "import_module", lambda _name: ModuleType("module"))

    with pytest.raises(RuntimeError, match="未能初始化真实 SDK"):
        main._run_sdk_smoke()

    assert len(instances) == 1
    assert instances[0].closed is True


def test_sdk_smoke_flag_exits_before_starting_services(monkeypatch) -> None:
    """
    --sdk-smoke 应执行契约冒烟后直接退出
    """
    calls = []
    monkeypatch.setattr(sys, "argv", ["main.py", "--sdk-smoke"])
    monkeypatch.setattr(main, "_run_sdk_smoke", lambda: calls.append("sdk"))

    main.main()

    assert calls == ["sdk"]
