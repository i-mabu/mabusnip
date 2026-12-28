# 📌 依存宣言とロックの一致検査（ずれ・空回りをCIで止める）
"""直接依存の固定と requirements.lock.txt の一致を検査する。

使い方:
    python scripts/check_dependencies.py              # 宣言とロックの一致
    python scripts/check_dependencies.py --installed  # 実体（導入済み）とも一致
"""

from __future__ import annotations

import argparse
import importlib.metadata
import pathlib
import re
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
# 💡 Windowsのコンソール文字コードでも日本語メッセージで落ちないようにする
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
LOCK = ROOT / "requirements.lock.txt"
# 💡 ロックが空・極端に少ない場合は空回りとして失敗させる
MIN_LOCK_ENTRIES = 8
# 💡 導入済み検査で対象外にする土台パッケージ（ビルド用setuptools含む）
INSTALLED_IGNORED = {"pip", "setuptools", "wheel"}


def normalize(name: str) -> str:
    """パッケージ名を比較用にそろえる。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_pinned(spec: str) -> tuple[str, str]:
    """== 固定の指定だけを受け付け、名前と版を返す。"""
    match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s;]+)(?:\s*;.*)?",
                         spec.strip())
    if not match:
        raise SystemExit(f"固定でない依存指定があります: {spec}")
    return normalize(match.group(1)), match.group(2)


def parse_lock(text: str) -> dict[str, str]:
    """ロックの各行が == 固定であることを確かめて辞書にする。"""
    entries: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, version = parse_pinned(line)
        entries[name] = version
    if len(entries) < MIN_LOCK_ENTRIES:
        raise SystemExit(
            f"ロックの件数が少なすぎます: {len(entries)}件"
            f"（最低{MIN_LOCK_ENTRIES}件）")
    return entries


def parse_declared() -> tuple[dict[str, str], set[str]]:
    """宣言（pyproject.toml / requirements*.txt）の直接依存を読む。"""
    declared: dict[str, str] = {}
    own_names: set[str] = set()
    pyproject = ROOT / "pyproject.toml"
    if pyproject.exists():
        data = tomllib.loads(pyproject.read_text("utf-8"))
        specs = list(data.get("build-system", {}).get("requires", []))
        project = data.get("project", {})
        if project.get("name"):
            own_names.add(normalize(project["name"]))
        specs += list(project.get("dependencies", []))
        for extra in project.get("optional-dependencies", {}).values():
            specs += list(extra)
        for spec in specs:
            name, version = parse_pinned(spec)
            if name in declared and declared[name] != version:
                raise SystemExit(f"直接依存の固定が食い違っています: {name}")
            declared[name] = version
    for filename in ("requirements.txt", "requirements-build.txt",
                       "requirements-ci.txt"):
        path = ROOT / filename
        if not path.exists():
            continue
        for line in path.read_text("utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, version = parse_pinned(line)
            if name in declared and declared[name] != version:
                raise SystemExit(f"直接依存の固定が食い違っています: {name}")
            declared[name] = version
    if not declared:
        raise SystemExit("依存宣言が読めません（空回り防止）")
    return declared, own_names


def check_installed(lock: dict[str, str], own_names: set[str]) -> None:
    """導入済みパッケージがロックどおりか確かめる。"""
    installed = {
        normalize(dist.metadata["Name"]): dist.version
        for dist in importlib.metadata.distributions()
        if dist.metadata["Name"]
    }
    for name, version in lock.items():
        # 💡 環境条件で入らないもの（win32専用等）は未導入を許す
        if name in installed and installed[name] != version:
            raise SystemExit(
                f"導入済みがロックと違います: {name} "
                f"{installed[name]} != {version}")
    extra = sorted(
        name for name in installed
        if name not in lock and name not in INSTALLED_IGNORED
        and name not in own_names)
    if extra:
        raise SystemExit(
            "ロックに無いパッケージが入っています: " + ", ".join(extra))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--installed", action="store_true",
        help="導入済みパッケージとも一致を検査する")
    args = parser.parse_args()
    lock = parse_lock(LOCK.read_text("utf-8"))
    declared, own_names = parse_declared()
    for name, version in declared.items():
        # 💡 ビルド依存（setuptools）はロック対象外
        if name == "setuptools":
            continue
        if lock.get(name) != version:
            raise SystemExit(
                f"宣言とロックがずれています: {name} "
                f"宣言{version} / ロック{lock.get(name)}")
    if args.installed:
        check_installed(lock, own_names)
    print(f"dependencies ok: lock {len(lock)}件, "
          f"declared {len(declared)}件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
