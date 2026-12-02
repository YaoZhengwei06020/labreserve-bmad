param(
    [string]$Tool = "codex",
    [string]$UserName = "LabReserve"
)

# Requires Node.js 20.12+ and npm/npx on PATH.
# Example:
#   .\scripts\setup_bmad.ps1 -Tool codex -UserName YaoZhengwei
#   .\scripts\setup_bmad.ps1 -Tool cursor -UserName ZhengYan
#   .\scripts\setup_bmad.ps1 -Tool claude-code -UserName LiuHaowen
$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot

& npx --yes bmad-method@6.12.1 install `
    --directory $projectDirectory `
    --modules bmm `
    --tools $Tool `
    --user-name $UserName `
    --communication-language Chinese `
    --document-output-language Chinese `
    --output-folder _bmad-output `
    --no-shims `
    --yes

exit $LASTEXITCODE
