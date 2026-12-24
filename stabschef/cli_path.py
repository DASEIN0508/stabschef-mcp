"""Read-only CLI discovery and user-confirmed stale-path migration.

Do not switch a pinned provider executable automatically: PATH may resolve to
a different version, profile, or model provider. A confirmed migration uses the
stable command name and preserves every other setting.
"""
from __future__ import annotations
import json, ntpath, os, re, shutil
from pathlib import Path
from uuid import uuid4
from .relay import provider_cfg,resolve_command
from .storage import checked_path,locked
from .util import atomic_write_text

CLI_NAMES={"codex":"codex","claude-code":"claude","dsh":"dsh"}

def diagnose(workspace,provider):
    if provider not in CLI_NAMES:raise ValueError("只支持本地 CLI 路径诊断")
    cfg=provider_cfg(workspace,provider)
    spec=cfg.get("command")
    name=CLI_NAMES[provider]
    candidate=shutil.which(name)
    try:resolved=resolve_command(provider,cfg)
    except ValueError:resolved=None
    stale=(isinstance(spec,str) and (os.path.isabs(spec) or ntpath.isabs(spec))
           and ntpath.basename(spec).lower() in (name,name+".exe",name+".cmd",name+".bat",name+".ps1") and resolved is None)
    if resolved:
        state="ready";note="找到配置的 CLI；仅确认路径存在，不代表登录、模型、实际供应商或额度可用。"
    elif stale and candidate:
        state="stale_pin";note="原固定路径失效，但 PATH 存在可用候选。先展示新旧路径并由用户确认改为稳定命令名；不自动切换。"
    elif stale:
        state="stale_no_candidate";note="原固定路径失效，PATH 没有找到候选。请安装/配置正确 CLI 或明确选择新路径。"
    elif spec is None or spec==name:
        state="not_found";note="PATH 未找到 CLI；可安装原生 CLI、添加到 PATH 或配置明确有效的本机路径。"
    else:
        state="invalid_or_missing";note="已配置 CLI 不存在或命令格式错误；请核对本机配置，不自动修改自定义命令。"
    return {"provider":provider,"state":state,"configured_command":spec,"resolved_command":resolved,
            "path_candidate":candidate,"repair_available":bool(stale and candidate),
            "stable_command":name,"config_file":str(workspace/".stabschef"/"providers.json"),"note":note,
            "route_note":"实际模型、供应商和账号由该 CLI 的本机配置决定；路径修复不登录、不切换模型，不代表官方订阅。"}

def repair(workspace,provider,confirmed=False,expected_command=None,expected_candidate=None):
    if confirmed is not True:return diagnose(workspace,provider)
    if not isinstance(expected_command,str) or not isinstance(expected_candidate,str):
        raise ValueError("需要用户已看到的新旧路径，才能确认修复")
    with locked(workspace):
        report=diagnose(workspace,provider)
        if not report["repair_available"] or report["configured_command"]!=expected_command or report["path_candidate"]!=expected_candidate:
            raise ValueError("CLI 路径或配置已变化，请重新诊断并确认；未修改")
        p=checked_path(workspace,workspace/".stabschef"/"providers.json")
        raw=p.read_bytes()
        data=json.loads(raw.decode("utf-8-sig"))
        if data.get(provider,{}).get("command")!=expected_command:raise ValueError("配置变化，未修复")
        backup=checked_path(workspace,p.with_name(p.name+".cli-path-"+uuid4().hex+".bak"))
        fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"wb") as f:f.write(raw)
        data[provider]["command"]=report["stable_command"]
        atomic_write_text(p,json.dumps(data,ensure_ascii=False,indent=2)+"\n")
        after=diagnose(workspace,provider)
        return {**after,"repaired":True,"backup_path":str(backup),"note":"仅更新该 CLI 的 command；已备份，不变更模型、账号、权限、时间或其他设置。需重新生成并批准计划。"}
