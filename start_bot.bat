@echo off
title 论文速读器 Bot
cd /d "F:\期末\ai_智能体构建\论文速读器"

echo ========================================
echo   论文速读器 - 飞书长连接 Bot
echo ========================================
echo.

echo [检查] Python 环境...
python --version 2>&1
if errorlevel 1 (
    echo ❌ Python 未安装或不在 PATH 中
    pause
    exit /b 1
)

echo [检查] bot_processor.py...
if not exist "bot_processor.py" (
    echo ❌ 找不到 bot_processor.py，请确认文件存在
    pause
    exit /b 1
)

echo ✅ 环境就绪
echo 正在连接飞书 WebSocket...
echo 按 Ctrl+C 安全退出
echo ========================================
echo.

python bot_processor.py 2>crash_log.txt

echo.
echo ========================================
if exist crash_log.txt (
    for %%A in (crash_log.txt) do if %%~zA gtr 0 (
        echo ❌ 启动失败！以下是错误日志：
        type crash_log.txt
    )
)
echo Bot 已退出。
pause
