# 论文速读器 Bot 启动脚本 (PowerShell)
$ErrorActionPreference = "Stop"
Set-Location "F:\期末\ai_智能体构建\论文速读器"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  论文速读器 - 飞书长连接 Bot" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "正在连接飞书 WebSocket..."
Write-Host "按 Ctrl+C 安全退出"
Write-Host "========================================"
Write-Host ""

python bot_processor.py

Write-Host ""
Write-Host "Bot 已退出。" -ForegroundColor Yellow
Read-Host "按 Enter 关闭窗口"
