# Run by the Windows scheduled task "pqm ai time". Keeps the timesheets on their own branch, ai-time.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
function git_ { git @args; if ($LASTEXITCODE) { throw "git $args failed" } }
git_ fetch -q origin
git_ checkout -q ai-time
git_ merge -q --no-edit origin/ai-time
git_ merge -q --no-edit origin/main
python ai_time.py --out ai-time
if ($LASTEXITCODE) { throw "ai_time.py failed" }
git_ add ai-time
git diff --cached --quiet
if ($LASTEXITCODE) { git_ commit -q -m "AI time"; }
git_ push -q origin ai-time
