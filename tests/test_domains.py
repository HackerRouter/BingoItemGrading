"""目录结构自检：`tests/` 必须按领域分目录，根目录只放元测试与共享夹具。

领域目录名即 marker 名，由 `conftest.pytest_collection_modifyitems` 自动打标。
这里只守三件事：没有游离的测试文件、没有空领域目录、marker 已在
`pyproject.toml` 注册。
"""

from __future__ import annotations

from pathlib import Path

from .conftest import DOMAIN_DIRS

TESTS = Path(__file__).resolve().parent

# 根目录允许的测试文件：只放「检查测试本身」的元测试。
ROOT_META_TESTS = {"test_domains.py"}


def _root_test_files() -> set[str]:
    return {path.name for path in TESTS.glob("test_*.py")}


def test_no_stray_tests_in_the_root() -> None:
    """新测试要放进领域目录，不能留在根目录。"""
    stray = sorted(_root_test_files() - ROOT_META_TESTS)
    assert not stray, f"根目录有未归类测试：{stray}（放进 tests/<domain>/）"


def test_every_domain_directory_exists_and_has_tests() -> None:
    for domain in DOMAIN_DIRS:
        directory = TESTS / domain
        assert directory.is_dir(), f"缺少领域目录：{domain}"
        assert list(directory.glob("test_*.py")), f"领域目录是空的：{domain}"


def test_no_unregistered_domain_directories() -> None:
    """`tests/` 下除 `__pycache__` 外的子目录都必须是已登记的领域。"""
    actual = {
        path.name
        for path in TESTS.iterdir()
        if path.is_dir() and path.name != "__pycache__"
    }
    unknown = sorted(actual - set(DOMAIN_DIRS))
    assert not unknown, f"未登记的领域目录：{unknown}（加进 conftest.DOMAIN_DIRS）"


def test_domain_markers_are_registered_in_pyproject() -> None:
    """marker 必须在 `pyproject.toml` 里声明，否则 `--strict-markers` 会失败。"""
    text = (TESTS.parent / "pyproject.toml").read_text(encoding="utf-8")
    missing = sorted(domain for domain in DOMAIN_DIRS if f'"{domain}:' not in text)
    assert not missing, f"pyproject 未注册 marker：{missing}"


def test_tests_do_not_depend_on_real_data() -> None:
    """`tests/` 只能放 hermetic 测试：不得读 `data/stats` / `data/upstream` / `build/`。

    依赖这些产物的检查在顶层 `checks/`（见 `checks/README.md`）。这里用文本
    扫描当防线：有人不小心把真实数据用例加回 `tests/` 时当场失败。

    `infra/` 豁免：那组用例正好测 `paths` 常量本身与临时目录上的同步/校验，
    使用的都是 `tmp_path`。其余文件里出现真实数据文件特征（`data/stats`、
    `data/upstream`、`CaseContext.load(`、`actionsets.read(`）都算击穿。
    """
    patterns = (
        "data/stats",
        "data/upstream",
        "CaseContext.load(",
        "default_path(",
    )
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("test_*.py")):
        if path == Path(__file__).resolve():
            continue
        relative = path.relative_to(TESTS)
        if relative.parts[0] == "infra":
            continue
        text = path.read_text(encoding="utf-8")
        hits = [pattern for pattern in patterns if pattern in text]
        if hits:
            offenders.append(f"{relative.as_posix()}: {hits}")
    assert not offenders, "tests/ 里出现真实数据依赖（应迁到 checks/）：\n" + "\n".join(
        offenders
    )
