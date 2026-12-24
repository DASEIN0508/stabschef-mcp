"""Generate/install project-scoped A host setup without touching unrelated config."""
from __future__ import annotations
import json,sys,hashlib,yaml
from pathlib import Path
from stabschef.storage import checked_path
from stabschef.util import atomic_write_text
ROOT=Path(__file__).resolve().parent

def host_entry(workspace,host,python=None):
    if host not in ("dsh","opencode"):raise ValueError("请选择 DSH 或 OpenCode")
    exe=str(Path(python or sys.executable).absolute())
    return {"command":exe,"args":["-m","stabschef.full_mcp","--workspace",str(workspace),"--host",host]}

def setup_a(workspace,host,confirm=False):
    if confirm is not True:raise ValueError("需要安装确认")
    from install_full import backup_bytes, PREVIOUS_SKILL_HASHES
    entry=host_entry(workspace,host)
    local=checked_path(workspace,workspace/".stabschef");local.mkdir(exist_ok=True)
    skill=checked_path(workspace,workspace/("."+host)/"skills"/"stabschef-full"/"SKILL.md")
    content=(ROOT/"SKILL-FULL.md").read_text(encoding="utf-8")
    if skill.exists():
        old=skill.read_text(encoding="utf-8-sig")
        if old!=content and hashlib.sha256(old.encode()).hexdigest() not in PREVIOUS_SKILL_HASHES:raise ValueError("此宿主已有自定义同名技能；先备份合并，未覆盖")
        if old!=content:backup_bytes(skill,skill.read_bytes())
    atomic_write_text(skill,content)
    if host=="dsh":
        row={"serverName":"stabschef_full","transport":"stdio","command":entry["command"],"args":entry["args"],"cwd":str(workspace),"startupTimeoutMs":30000}
        conn=checked_path(workspace,local/"dsh-mcp-config.json")
        patch=checked_path(workspace,local/"dsh-a.patch.yml")
        atomic_write_text(conn,json.dumps(row,ensure_ascii=False,indent=2)+"\n")
        # Independent row, not replacement of servers mapping or user's profile.
        atomic_write_text(patch,yaml.safe_dump([{"insert":[{"id":"mcp-stabschef-full","name":"@deepseek-ai/dsh-mcp-client","config":row}]}],allow_unicode=True,sort_keys=False))
        launcher=checked_path(workspace,local/"04-Launch-DSH-A.cmd")
        launch_script='@echo off\nsetlocal\ncd /d "%~dp0.."\nwhere dsh >nul 2>nul\nif errorlevel 1 (\n echo DSH not found on PATH. Use DSH desktop Connectors and the generated dsh-mcp-config.json.\n pause\n exit /b 1\n)\ndsh --profile tui --patch "%~dp0dsh-a.patch.yml"\npause\n'
        # Only a launcher: user opens interactive DSH, no prompt is automatically sent.
        atomic_write_text(launcher,launch_script.replace("\n","\r\n"))
        return {"host":host,"skill":str(skill),"config_file":str(conn),"patch_file":str(patch),"launcher":str(launcher),"entry":entry,"note":"DSH 桌面在连接器添加本地 stdio 配置；或双击生成的 04-Launch-DSH-A.cmd 启动 TUI，不改现有 DSH profile。"}
    snippet={"mcp":{"servers":{"stabschef_full":{"type":"local","command":[entry["command"],*entry["args"]]}}}}
    template=checked_path(workspace,local/"opencode-mcp-config.json")
    atomic_write_text(template,json.dumps(snippet,ensure_ascii=False,indent=2)+"\n")
    cfg=checked_path(workspace,workspace/"opencode.json");jsonc=checked_path(workspace,workspace/"opencode.jsonc")
    if jsonc.exists():
        note="检测到 JSONC（保留注释/配置），未自动覆盖。请将片段合并至现有 mcp.servers。"
    else:
        raw=cfg.read_bytes() if cfg.exists() else None
        try:d=json.loads(raw.decode("utf-8-sig")) if raw else {}
        except ValueError:d=None
        if not isinstance(d,dict) or not isinstance(d.get("mcp",{}),dict) or ("mcp" in d and d["mcp"] and "servers" not in d["mcp"]):
            note="现有 OpenCode 配置不是明确 V2 JSON 结构；已保留，请按版本和片段手动合并。"
        else:
            m=d.setdefault("mcp",{});servers=m.setdefault("servers",{})
            new=snippet["mcp"]["servers"]["stabschef_full"]
            if not isinstance(servers,dict) or ("stabschef_full" in servers and servers["stabschef_full"]!=new):
                note="同名服务已有不同配置；未覆盖，请核对生成片段。"
            else:
                if raw:backup_bytes(cfg,raw)
                servers["stabschef_full"]=new;atomic_write_text(cfg,json.dumps(d,ensure_ascii=False,indent=2)+"\n")
                note="已合并 OpenCode V2 项目 MCP；其他配置未改。"
    return {"host":host,"skill":str(skill),"config_file":str(template),"entry":entry,"note":note}

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument("--host",choices=["dsh","opencode"],required=True);parser.add_argument("--workspace",required=True);parser.add_argument("--yes",action="store_true")
    args=parser.parse_args();workspace=Path(args.workspace).expanduser().resolve()
    if not workspace.is_dir():raise SystemExit("工作区不存在")
    if args.yes or input("确认生成该项目的 A 端配置？输入 Y：").strip().lower()=="y":print(json.dumps(setup_a(workspace,args.host,True),ensure_ascii=False,indent=2))
