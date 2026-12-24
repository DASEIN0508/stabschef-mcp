"""Optional Claude Code statusline script. Only stores official rate-limit fields locally."""
import sys,json
from pathlib import Path
from stabschef.forecast import claude_windows,record_snapshot
try:
    raw=json.load(sys.stdin)
    windows=claude_windows(raw)
    if not windows:print("Claude | 额度数据尚无")
    else:
        workspace=Path(sys.argv[1]).resolve(); label=sys.argv[2] if len(sys.argv)>2 else "default"
        older=__import__("stabschef.forecast",fromlist=["latest"]).latest(workspace,"claude-code",label)
        # Repeated status lines should not fill the ledger.
        if not older or older["windows"]!=windows or older["stale"]:
            record_snapshot(workspace,"claude-code",label,windows,"claude-statusline")
        print("Claude | "+" ".join(f"{w['minutes']}min: 剩 {100-w['used']:.1f}%" for w in windows.values()))
except Exception:
    print("Claude | 额度暂不可读")
