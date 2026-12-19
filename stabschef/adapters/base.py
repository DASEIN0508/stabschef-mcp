from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any


def safe_output_rel(output: Any, tid: str) -> str:
    """Return a safe run-relative output path (default outputs/<tid>.md)."""
    default = f"outputs/{tid}.md"
    if not output:
        return default
    rel = str(output).replace("\\", "/").strip()
    if not rel or rel.startswith("/") or (len(rel) > 1 and rel[1] == ":") or ".." in PurePosixPath(rel).parts:
        return default
    if PurePosixPath(rel).is_absolute():
        return default
    return rel


def build_task_prompt(
    *,
    task: dict[str, Any],
    run_id: str,
    workspace: str,
    output_abs: str,
    context_paths: list[str] | None = None,
) -> str:
    """Minimal subagent prompt: task + files + acceptance criteria, no parent history."""
    lines: list[str] = []
    lines.append(f"# 子任务 {task.get('id')}: {task.get('title')}")
    lines.append("")
    lines.append("你是 Stabschef（幕僚长）派出的独立子任务执行者。只完成下面这一件事。")
    lines.append("")
    if task.get("detail"):
        lines.append("## 任务说明")
        lines.append(str(task["detail"]).strip())
        lines.append("")
    if task.get("acceptance"):
        lines.append("## 验收标准")
        lines.append(str(task["acceptance"]).strip())
        lines.append("")
    if task.get("depends_on"):
        lines.append("## 前置任务")
        lines.append(", ".join(str(x) for x in task["depends_on"]))
        lines.append("")
    if context_paths:
        lines.append("## 相关文件（只读需要的部分）")
        for p in context_paths:
            lines.append(f"- {p}")
        lines.append("")
    lines.append("## 产出（绝对路径）")
    lines.append(f"把最终结果写进这个文件：`{output_abs}`")
    lines.append("不要粘贴大段原文；完成后只回复一句结论 + 产出文件路径。")
    lines.append("")
    lines.append("## 约束")
    lines.append("- 不要读取或假设主对话的历史；这里的信息就是全部上下文。")
    lines.append("- 不要调用子代理，也不要再分派任务。")
    lines.append("- 没做完或做不了就直说，并写出原因。")
    return "\n".join(lines).strip() + "\n"
