@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo 请先运行 01-Install.cmd 或建立 Python 环境。
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m unittest discover -s tests -q || goto fail
".venv\Scripts\python.exe" demo_full.py || goto fail
echo 离线验证结束；请在所选 A 端核对真实连接，模型调用需用户批准。
pause
exit /b 0
:fail
echo 验证失败，保留输出排查。
pause
exit /b 1
