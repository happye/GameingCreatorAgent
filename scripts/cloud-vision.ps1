param(
    [ValidateSet('qwen4-max', 'deepseek-flash')]
    [string]$Model = 'qwen4-max',
    [string]$Project,
    [string]$SearchId,
    [ValidateRange(1,3)][int]$Rank = 1,
    [switch]$Dense,
    [switch]$Send,
    [switch]$Configure
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Join-Path $PSScriptRoot '..')
$originalKey = $env:DASHSCOPE_API_KEY
$secureKey = $null
try {
    . ./scripts/env.ps1
    $vault = Join-Path $projectEnvironmentRoot '.cache/workspace/cloud-visual-reviews'
    $keyFile = Join-Path $vault 'beijing.dpapi'
    if ($Configure) {
        if ($Model -ne 'qwen4-max' -or $Project -or $SearchId -or $Dense -or $Send) {
            throw '配置密钥时只能查询北京区模型列表。'
        }
        Write-Host '只验证北京区模型列表。验证通过后由当前 Windows 用户加密保存。'
        $secureKey = Read-Host '粘贴百炼 API Key 后按回车，输入内容会隐藏' -AsSecureString
        if (!$secureKey.Length) { throw '未输入 API Key，已取消。' }
    } elseif ($Model -eq 'qwen4-max' -and (!$Project -or $Send) -and !$originalKey -and (Test-Path -LiteralPath $keyFile)) {
        $secureKey = ConvertTo-SecureString -String (Get-Content -LiteralPath $keyFile -Raw).Trim()
    }
    if ($null -ne $secureKey) {
        $env:DASHSCOPE_API_KEY = [System.Net.NetworkCredential]::new('', $secureKey).Password
    }
    $options = @('--model', $Model, '--rank', $Rank)
    if ($Project) { $options += @('--project', $Project) }
    if ($SearchId) { $options += @('--search', $SearchId) }
    if ($Dense) { $options += '--dense' }
    if ($Send) { $options += '--send' }
    python -B scripts/cloud_vision.py @options
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($Configure) {
        New-Item -ItemType Directory -Path $vault -Force | Out-Null
        ConvertFrom-SecureString -SecureString $secureKey | Set-Content -Encoding Ascii -LiteralPath $keyFile
        Write-Host '连接成功，已加密保存。现在可以关闭窗口。'
    }
} finally {
    $env:DASHSCOPE_API_KEY = $originalKey
    if ($null -ne $secureKey) { $secureKey.Dispose() }
    Pop-Location
}
