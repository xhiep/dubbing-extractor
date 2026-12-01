"""Project-local runtime environment helpers."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.parent


def get_runtime_dirs() -> dict[str, Path]:
    cache_root = PROJECT_ROOT / ".cache"
    tmp_root = PROJECT_ROOT / ".tmp"
    return {
        "project": PROJECT_ROOT,
        "cache_root": cache_root,
        "tmp_root": tmp_root,
        "torch": cache_root / "torch",
        "pip": cache_root / "pip",
        "preview": PROJECT_ROOT / "output" / "_preview_cache",
    }


def ensure_local_runtime_env() -> dict[str, Path]:
    dirs = get_runtime_dirs()
    for path in dirs.values():
        if isinstance(path, Path) and path.suffix == "":
            path.mkdir(parents=True, exist_ok=True)

    os.environ.setdefault("XDG_CACHE_HOME", str(dirs["cache_root"]))
    os.environ.setdefault("TORCH_HOME", str(dirs["torch"]))
    os.environ.setdefault("PIP_CACHE_DIR", str(dirs["pip"]))
    os.environ.setdefault("TEMP", str(dirs["tmp_root"]))
    os.environ.setdefault("TMP", str(dirs["tmp_root"]))
    os.environ.setdefault("TMPDIR", str(dirs["tmp_root"]))
    return dirs
