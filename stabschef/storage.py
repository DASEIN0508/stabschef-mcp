"""One writer per workspace, including independent stdio processes."""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from functools import wraps
from pathlib import Path


def checked_path(root: Path, path: Path) -> Path:
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError(f"本地状态路径必须在工作区内且不能重定向: {path.name}")
    return path


@contextmanager
def locked(root):
    folder = checked_path(root, root / ".stabschef")
    folder.mkdir(exist_ok=True, parents=True)
    for name in ("local.yaml", "state.json", "router.yaml", "runs", "plans"):
        checked_path(root, folder / name)
    with checked_path(root, folder / ".lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            if f.tell() == 0:
                f.write(b"0")
                f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def serialized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with locked(self.workspace):
            return method(self, *args, **kwargs)
    return call


def check_id(value: str):
    if (not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", value)
            or re.fullmatch(r"(?i)CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", value)):
        raise ValueError(f"无效编号 {value!r}，请使用字母、数字、下划线或连字符")
