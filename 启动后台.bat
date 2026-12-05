@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 主页后台

where python >/dev/null 2>nul
if errorlevel 1 (
  echo 找不到 python。请先安装 Python 并把它加入 PATH。
  pause
  exit /b 1
)

echo 正在启动主页后台，浏览器会自动打开……
echo 关闭本窗口或按 Ctrl+C 即可停止。
echo.
python app.py --open

if errorlevel 1 (
  echo.
  echo 启动失败。如果提示端口被占用，先执行：
  echo     netstat -ano ^| findstr :5000
  echo     taskkill /PID ^^<上面看到的 PID^^> /F
)
pause
