"""Before the program opens its data: the folder has to be there and complete.

Loaded before anything that reads or creates files in it.
"""

from __future__ import annotations

import time
from pathlib import Path

import moving
from app_paths import DATA_ROOT, DEFAULT_PORT, usual_root
from desktop_common import ask_to_retry, ask_yes_or_no, running_version, start_afresh


DISK_PATIENCE = 90.0  # seconds; right after sign-in a disk may still be missing


def missing_text() -> str:
    return (
        f"你的消息和设置存在：\n{DATA_ROOT}\n\n"
        "现在找不到这个文件夹。如果它在移动硬盘或网络位置上，请接好以后点“重试”。"
    )


def begin_text() -> str:
    return (
        f"要先改用原来的位置吗？\n{usual_root()}\n\n"
        "那里没有之前的消息。等硬盘接上，可以在“设置 → 程序 → 保存位置”再选回去，内容都还在。\n\n"
        "选“否”会直接退出，什么都不改。"
    )


def back_text(folder: Path) -> str:
    return (
        f"之前找不到的保存位置又能用了：\n{folder}\n\n要用回那里吗？\n\n"
        "这段时间收到的新消息会留在现在的位置，换回去以后可以一起带过去。"
    )


def go_on(port: int | None, *, start_hidden: bool) -> bool:
    """False if this process ends here, because the user quits or a new one goes on in another folder."""
    if running_version(f"http://127.0.0.1:{port or DEFAULT_PORT}/") is not None:
        return True  # it uses the folder already; the window of that copy is shown
    arguments = [*(["--port", str(port)] if port else []), *(["--minimized"] if start_hidden else [])]
    until = time.monotonic() + (DISK_PATIENCE if start_hidden else 0)
    while moving.is_missing():
        if time.monotonic() < until:
            time.sleep(3)
        elif not ask_to_retry(missing_text()):
            if ask_yes_or_no(begin_text()):
                moving.do_without()
                start_afresh(*arguments)
            return False
    if not start_hidden and (folder := moving.is_back()):
        if ask_yes_or_no(back_text(folder)):
            moving.use(folder)
            start_afresh(*arguments)
            return False
        moving.remember(away=None)
    if moving.settle():
        start_afresh(*arguments)
        return False
    return True
