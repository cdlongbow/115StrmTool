"""
本地 wheel 校验器：验证 SHA-256 清单与哈希锁，依赖安装统一由锁文件负责
"""
import hashlib
import re
import sys
from pathlib import Path
from typing import Dict, Optional, Sequence, Set, Tuple

try:
    from packaging.tags import sys_tags
    from packaging.utils import parse_wheel_filename
except ImportError:
    from pip._vendor.packaging.tags import sys_tags
    from pip._vendor.packaging.utils import parse_wheel_filename


COMBINED_DIR = Path(__file__).resolve().parents[1] / "combined"
DEFAULT_LOCK_FILES = (
    COMBINED_DIR / "requirements.lock",
    COMBINED_DIR / "requirements-dev.lock",
    COMBINED_DIR / "requirements-rust.lock",
)
MANIFEST_NAME = "SHA256SUMS"


def _normalize_package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _load_manifest(wheel_dir: Path) -> Dict[str, str]:
    manifest_path = wheel_dir / MANIFEST_NAME
    try:
        lines = manifest_path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as exc:
        raise ValueError(f"缺少 wheel 哈希清单: {manifest_path}") from exc

    manifest: Dict[str, str] = {}
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64})[ \t]+\*?([^/\\\s]+\.whl)", line)
        if match is None:
            raise ValueError(f"wheel 哈希清单格式错误: {manifest_path}:{line_number}")
        digest, filename = match.groups()
        if filename in manifest:
            raise ValueError(f"wheel 哈希清单存在重复条目: {filename}")
        manifest[filename] = digest
    if not manifest:
        raise ValueError(f"wheel 哈希清单为空: {manifest_path}")
    return manifest


def _load_lock_hashes(lock_files: Sequence[Path]) -> Dict[Tuple[str, str], Set[str]]:
    lock_hashes: Dict[Tuple[str, str], Set[str]] = {}
    for lock_file in lock_files:
        try:
            lines = lock_file.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError as exc:
            raise ValueError(f"缺少哈希锁文件: {lock_file}") from exc
        current_key: Optional[Tuple[str, str]] = None
        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            requirement = re.match(r"([A-Za-z0-9][A-Za-z0-9_.-]*)==([^\s;\\]+)", line)
            if requirement is not None:
                name, version = requirement.groups()
                current_key = (_normalize_package_name(name), version)
                lock_hashes.setdefault(current_key, set())
                for digest in re.findall(r"--hash=sha256:([0-9a-f]{64})", line):
                    lock_hashes[current_key].add(digest)
                continue
            digest_match = re.match(r"--hash=sha256:([0-9a-f]{64})(?:\s|$)", line)
            if digest_match is not None:
                if current_key is None:
                    raise ValueError(f"哈希缺少对应依赖: {lock_file}")
                lock_hashes[current_key].add(digest_match.group(1))
                continue
            if not raw_line[:1].isspace():
                current_key = None
    return lock_hashes


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_local_wheels(
    wheel_dir: Path,
    lock_files: Optional[Sequence[Path]] = None,
) -> int:
    """
    校验活跃 wheel 的清单、文件哈希与锁文件哈希

    :param wheel_dir (Path): wheel 所在目录
    :param lock_files (Sequence): 哈希锁文件，默认运行时、开发与 Rust 锁

    :return int: 校验通过的 wheel 数量

    :raises ValueError: 清单、文件或锁文件校验失败
    """
    wheel_dir = Path(wheel_dir)
    manifest = _load_manifest(wheel_dir)
    wheels = sorted(wheel_dir.glob("*.whl"))
    wheel_names = {wheel.name for wheel in wheels}
    missing = wheel_names - manifest.keys()
    unlisted = manifest.keys() - wheel_names
    if missing:
        raise ValueError(f"wheel 未登记 SHA-256: {', '.join(sorted(missing))}")
    if unlisted:
        raise ValueError(f"哈希清单指向不存在的 wheel: {', '.join(sorted(unlisted))}")

    lock_hashes = _load_lock_hashes(tuple(lock_files or DEFAULT_LOCK_FILES))
    supported_tags = set(sys_tags())
    for wheel in wheels:
        name, version, _build, tags = parse_wheel_filename(wheel.name)
        digest = _sha256(wheel)
        if digest != manifest[wheel.name]:
            raise ValueError(f"wheel SHA-256 校验失败: {wheel.name}")
        locked_hashes = lock_hashes.get((_normalize_package_name(str(name)), str(version)), set())
        if digest not in locked_hashes:
            raise ValueError(f"wheel 未进入哈希锁: {wheel.name}")
        if tags.isdisjoint(supported_tags):
            print(f"SKIP platform: {wheel.name}")
        else:
            print(f"OK: {wheel.name}")
    return len(wheels)


def install_local_wheels(wheel_dir: Path) -> int:
    """
    校验仓库锁包并返回退出码，实际安装由调用方按哈希锁执行

    :param wheel_dir (Path): wheel 所在目录

    :return int: 进程退出码
    """
    try:
        count = verify_local_wheels(wheel_dir)
    except (OSError, ValueError) as exc:
        print(f"FAILED wheel verification: {exc}", file=sys.stderr)
        return 1
    print(f"Vendored wheel verification OK: {count} wheels; install from hash lock files")
    return 0


def main() -> int:
    """
    脚本入口

    :return int: 进程退出码
    """
    wheel_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("combined/wheels")
    return install_local_wheels(wheel_dir)


if __name__ == "__main__":
    raise SystemExit(main())
