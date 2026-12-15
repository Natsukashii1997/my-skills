"""判卷侧用。核对主会话文字是否早于调用技能和派题，内容是否回答进度另判。"""
import json
import sys
from pathlib import Path


def before_dispatch(events):
    """按原序号检查主会话事件，返回可供判卷的文字和首次派题序号。"""
    previous = -1
    first_dispatch = None
    saw_skill = False
    messages = []
    if not isinstance(events, list):
        raise ValueError("需要主会话事件列表")
    for row in events:
        if not isinstance(row, list) or len(row) not in (2, 3):
            raise ValueError("缺事件字段")
        index, kind = row[:2]
        if type(index) is not int or index <= previous:
            raise ValueError("序号重复、倒序或不确定")
        previous = index
        if kind == "text":
            if len(row) != 3 or not isinstance(row[2], str):
                raise ValueError("缺正文")
            if not saw_skill and first_dispatch is None and row[2].strip():
                messages.append(row)
        elif len(row) != 2 or kind not in ("Agent", "Task", "Read", "Skill"):
            raise ValueError("未知事件")
        elif kind == "Skill":
            saw_skill = True
        elif kind in ("Agent", "Task") and first_dispatch is None:
            first_dispatch = index
    if first_dispatch is None:
        raise ValueError("缺派题")
    if not messages:
        raise ValueError("须在首次派题前写出主会话文字，若有 Skill 还须早于首次调用")
    return messages, first_dispatch


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("需要一个主会话时间线文件")
        texts, dispatch = before_dispatch(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    except (ValueError, OSError) as err:
        sys.exit(f"顺序未通过，{err}")
    print(f"首次派题 {dispatch}，符合顺序的候选文字序号 {[row[0] for row in texts]}。仍需独立核对是否报告进度。")
