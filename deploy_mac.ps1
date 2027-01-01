# Copy committed files to the collection Mac and run PQM's installer there.
#   .\deploy_mac.ps1 user@host pqm_chrome claude_chrome.py
param(
    [Parameter(Mandatory)][string]$Target,
    [Parameter(Mandatory, ValueFromRemainingArguments)][string[]]$Paths
)
$ErrorActionPreference = 'Stop'
$tar = New-TemporaryFile
try {
    # core.autocrlf would otherwise write CRLF into the archive.
    git -C $PSScriptRoot -c core.autocrlf=false archive --format=tar -o $tar.FullName HEAD -- $Paths
    if ($LASTEXITCODE) { throw 'git archive failed' }
    $data = [Convert]::ToBase64String([IO.File]::ReadAllBytes($tar.FullName))
} finally {
    Remove-Item $tar
}
$script = @'
set -e
export PQM_DATA_DIR="$HOME/.pqm-activity"
cd "$PQM_DATA_DIR/collector"
base64 -d <<'TAR' | tar -xvf -
__TAR__
TAR
"$PQM_DATA_DIR/unified/build-env/bin/python" install_mac_collector.py
'@ -replace "`r", ''
$script = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script.Replace('__TAR__', $data)))
$script | ssh -o BatchMode=yes $Target 'base64 -d | bash'
exit $LASTEXITCODE
