# 从演示服务器同步"最新已修好的代码"回本地仓库
# 用法（在 Windows PowerShell 里）：
#   cd C:\Users\86150\Desktop\ICT-by-xzhzyyheb-main
#   powershell -ExecutionPolicy Bypass -File tools\sync-from-server.ps1

$ErrorActionPreference = "Stop"
$Server = "root@47.117.30.108"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# 每项：远端路径 , 本地目标目录
$items = @(
  @{ Remote = "/opt/zhixue-v3/server/zhixue-agent-server/app/api/agentarts_api.py";
     Local  = "src/server/zhixue-agent-server/app/api/" },
  @{ Remote = "/opt/zhixue-v3/server/zhixue-agent-server/web/index.html";
     Local  = "src/server/zhixue-agent-server/web/" },
  @{ Remote = "/opt/zhixue/app/services/grounded_exercises.py";
     Local  = "src/server/zhixue-agent-server/app/services/" },
  @{ Remote = "/opt/zhixue/zhixue_mcp/tools/write.py";
     Local  = "src/server/zhixue-agent-server/zhixue_mcp/tools/" },
  @{ Remote = "/opt/zhixue/zhixue_mcp/tools/read.py";
     Local  = "src/server/zhixue-agent-server/zhixue_mcp/tools/" },
  @{ Remote = "/opt/zhixue-v3/server/zhixue-agent-server/app/services/catalog.py";
     Local  = "src/server/zhixue-agent-server/app/services/" },
  @{ Remote = "/opt/zhixue-v3/server/zhixue-agent-server/app/services/knowledge_registry.py";
     Local  = "src/server/zhixue-agent-server/app/services/" },
  @{ Remote = "/opt/zhixue/app/services/study_import.py";
     Local  = "src/server/zhixue-agent-server/app/services/" }
)

foreach ($item in $items) {
  $target = Join-Path $Root $item.Local
  New-Item -ItemType Directory -Force -Path $target | Out-Null
  Write-Host ("→ " + $item.Remote) -ForegroundColor Cyan
  scp "$Server`:$($item.Remote)" $target
  if ($LASTEXITCODE -ne 0) { Write-Host "  ✗ 同步失败" -ForegroundColor Red; exit 1 }
}

Write-Host "`n== 语法检查 ==" -ForegroundColor Yellow
$check = @(
  "src/server/zhixue-agent-server/app/api/agentarts_api.py",
  "src/server/zhixue-agent-server/app/services/grounded_exercises.py",
  "src/server/zhixue-agent-server/app/services/catalog.py",
  "src/server/zhixue-agent-server/app/services/knowledge_registry.py",
  "src/server/zhixue-agent-server/app/services/study_import.py",
  "src/server/zhixue-agent-server/zhixue_mcp/tools/write.py",
  "src/server/zhixue-agent-server/zhixue_mcp/tools/read.py"
)
foreach ($f in $check) {
  python -m py_compile $f
  if ($LASTEXITCODE -eq 0) { Write-Host "  ✓ $f" -ForegroundColor Green }
  else { Write-Host "  ✗ $f" -ForegroundColor Red }
}

Write-Host "`n完成。接着：git add . && git commit" -ForegroundColor Yellow
