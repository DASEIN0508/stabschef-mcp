"""Install the new MCP beside the older relay. Only run when user explicitly approves."""
from __future__ import annotations
import argparse, datetime, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
from stabschef.util import atomic_write_text
ROOT=Path(__file__).resolve().parent
PREVIOUS_SKILL_HASHES={"cac9656f68b142c3b733f695ea2880b1305c5e5d56348bc5925c8d6cfd3cc430","e5866a3fc3e40699086d5f6f62520c4512df34275c205e6dad90c8321372e433","b37d49dac2b3d1318aacdb40f1d1e5e6812f2b1ad2bda19a32ee59f19e1b5ede","9e0025bd56a408f8873f56d3ca2b735323fe4145604c3dadf7be8eac4acfb0a3","683c0a724b7e1c8d845559def5ae1e6cd54ea2db6ef069bdab4fe9b1a4afe896","6c492151edccc8734a59a572523c6a5f833bdc8c8427e2900ccea4867d7b6559"}
def backup_bytes(path,content):
    stamp=datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup=path.with_name(path.name+".stabschef."+stamp+".bak")
    fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:f.write(content)
    return backup

def adaptive_timeouts(workspace,confirm=False):
    from stabschef.storage import checked_path,locked
    p=checked_path(workspace,workspace/".stabschef"/"providers.json")
    with locked(workspace):
        if not p.exists():return {}
        raw=p.read_bytes()
        data=json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data,dict):raise ValueError("providers.json 格式无效")
        old={k:data[k]["timeout_s"] for k in ("codex","claude-code","dsh") if isinstance(data.get(k),dict) and type(data[k].get("timeout_s")) is int}
        if old and confirm:
            backup_bytes(p,raw)
            for k in old:data[k]["timeout_s"]=None
            atomic_write_text(p,json.dumps(data,ensure_ascii=False,indent=2)+"\n")
        return old

def install(workspace,home,confirm=False):
    if not confirm:raise ValueError("没有安装确认，未写入 WorkBuddy 设置")
    wb=home/".workbuddy";cfg=wb/"mcp.json";skill=wb/"skills"/"stabschef-full"/"SKILL.md"
    for p in (wb,cfg,skill.parent,skill):
        if p.is_symlink():raise ValueError("拒绝修改符号链接路径")
    old=cfg.read_bytes() if cfg.exists() else None
    d=json.loads(old.decode("utf-8-sig")) if old is not None else {}
    if not isinstance(d,dict) or not isinstance(d.get("mcpServers",{}),dict):raise ValueError("现有 mcp.json 格式不兼容，未覆盖")
    d.setdefault("mcpServers",{})
    entry={"command":sys.executable,"args":["-m","stabschef.full_mcp","--workspace",str(workspace),"--host","workbuddy"]}
    content=(ROOT/"SKILL-FULL.md").read_text(encoding="utf-8")
    old_skill=skill.read_text(encoding="utf-8-sig") if skill.exists() else None
    known_previous=old_skill is not None and hashlib.sha256(old_skill.encode()).hexdigest() in PREVIOUS_SKILL_HASHES
    existing=d["mcpServers"].get("stabschef_full")
    if existing is not None and existing!=entry:
        # Explicit upgrade may change the installed interpreter location but only for the same
        # exact known B3/B4/B5/B6/B7/B8 service and workspace. Do not silently overwrite customized entries.
        if not (known_previous and isinstance(existing,dict) and set(existing)=={"command","args"} and existing.get("args")==entry["args"]):
            raise ValueError("同名服务已有不同配置；请核对后手动处理，未覆盖")
    if old_skill is not None and old_skill!=content and not known_previous:raise ValueError("同名技能已有自定义内容；请先备份并合并，未覆盖")
    if known_previous:backup_bytes(skill,skill.read_bytes())
    # Backup with restricted temp-file permissions and never erase other MCP entries.
    if old is not None:
        stamp=datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup=wb/("mcp.stabschef-full."+stamp+".bak")
        fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"wb") as f:f.write(old)
    d["mcpServers"]["stabschef_full"]=entry
    wb.mkdir(parents=True,exist_ok=True)
    skill.parent.mkdir(parents=True,exist_ok=True)
    try:
        atomic_write_text(cfg,json.dumps(d,ensure_ascii=False,indent=2)+"\n")
        atomic_write_text(skill,content)
    except Exception:
        if old is not None:
            cfg.write_bytes(old)
        elif cfg.exists():cfg.unlink()
        raise
    local=workspace/".stabschef";local.mkdir(parents=True,exist_ok=True)
    # Copy only template; no key or model credentials. Local provider config not overwritten.
    example=local/"providers.example.json"
    if not example.exists():shutil.copyfile(ROOT/"providers.example.json",example)
    print("已注册 stabschef_full。请完整退出并重新打开 WorkBuddy。")
    print("工作区：",workspace)
    print("不会改动旧 stabschef_dsh，也不会自动启动任何模型。")
def main():
    p=argparse.ArgumentParser();p.add_argument("--workspace");p.add_argument("--host",choices=["workbuddy","dsh","opencode"]);p.add_argument("--yes",action="store_true");a=p.parse_args()
    w=Path(a.workspace or input("请输入希望工作的项目目录（绝对路径）：").strip().strip('"')).expanduser().resolve()
    if not w.is_dir():raise SystemExit("目录不存在，未安装")
    host=a.host
    if not host:
        raw="1" if a.yes else input("选择 A 端宿主：1 WorkBuddy / 2 DSH / 3 OpenCode（回车默认1）：").strip() or "1"
        host={"1":"workbuddy","2":"dsh","3":"opencode"}.get(raw)
        if not host:raise SystemExit("无效宿主选择")
    print("将为 "+host+" 注册或生成本地 MCP 和 Skill；B 端仅 Codex/Claude Code；保留原配置、备份，不发送任何模型请求。")
    ok=a.yes or input("确认安装？输入 Y：").strip().lower()=="y"
    if ok:
        if host=="workbuddy":install(w,Path.home(),True)
        else:
            from install_a_host import setup_a
            print(json.dumps(setup_a(w,host,True),ensure_ascii=False,indent=2))
        old=adaptive_timeouts(w)
        if old:
            print("本地配置仍有固定等待秒数：",old)
            print("建议升级为统一的 6 小时兜底等待时间（提前完成立即反馈）。这不是费用上限。")
            if not a.yes and input("备份原 providers.json，仅更新这些 timeout_s 为 null？输入 Y：").strip().lower()=="y":
                adaptive_timeouts(w,confirm=True)
                print("已更新统一等待机制，保留其他配置。")
            else:print("保留原固定等待时间；长任务仍可能提前超时。")
        from stabschef.cli_path import diagnose,repair
        for provider in ("codex","claude-code"):
            try:diag=diagnose(w,provider)
            except ValueError:
                print(provider+" 配置需手动核对；未修改");continue
            print(provider+" CLI："+diag["note"])
            if diag["repair_available"]:
                print("旧路径：",diag["configured_command"])
                print("PATH 新候选：",diag["path_candidate"])
                print(diag["route_note"])
                if not a.yes and input("确认备份原配置并仅改为稳定命令名 "+diag["stable_command"]+"？输入 Y：").strip().lower()=="y":
                    fixed=repair(w,provider,True,diag["configured_command"],diag["path_candidate"])
                    print("修复结果：",fixed["state"])
                else:print("保留原路径，未自动切换。")
        if host=="workbuddy":
            print("\n重要：安装成功不等于 WorkBuddy 已启用连接器。")
            print("重启 WorkBuddy → 左侧专家·技能·连接器 → 自定义连接器 → stabschef_full。")
            print("首次出现信任提示，确认来源后亲自点击信任；如开关为灰色请打开至绿色。")
            print("然后在任务输入框左下角 + → 连接器 确认 stabschef_full 已开启。")
        elif host=="dsh":
            print("DSH A 端：使用本项目生成的 dsh-mcp-config.json 在 DSH 连接器添加本地 stdio MCP；或在项目目录运行 dsh --profile tui --patch .stabschef/dsh-a.patch.yml。")
        else:print("OpenCode A 端：重开同一项目，用 /mcps 或 opencode mcp list 核对 stabschef_full；现有 JSONC 或不同版本配置先合并生成片段。")
        print("在对话输入：只调用 stabschef_full 的 stabschef_status 检查连接，不启动任何工作模型。")
        print("详细步骤见包内 03-连接器开启说明.md；不能自动绕过宿主信任。")
    else:print("已取消")
if __name__=="__main__":main()
