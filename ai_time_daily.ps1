# Run by the Windows scheduled task "pqm ai time" on each of his computers. Keeps the timesheets on their own branch, ai-time.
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
# the other computer may have pushed since the fetch: its files have other names, so merging is always clean
foreach ($try in 1..3) {
    git push -q origin ai-time
    if (-not $LASTEXITCODE) { exit 0 }
    git_ fetch -q origin
    git_ merge -q --no-edit origin/ai-time
}
throw "couldn't push ai-time"
