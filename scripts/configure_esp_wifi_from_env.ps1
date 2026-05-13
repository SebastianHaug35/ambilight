param(
    [string]$EnvPath = ".env",
    [string]$SdkconfigPath = "esp-coordinator-src\sdkconfig"
)

if (-not (Test-Path -LiteralPath $EnvPath)) {
    Write-Error "Missing $EnvPath. Create it from .env.example and fill ESP_WIFI_SSID / ESP_WIFI_PASSWORD."
    exit 1
}

if (-not (Test-Path -LiteralPath $SdkconfigPath)) {
    Write-Error "Missing $SdkconfigPath."
    exit 1
}

$values = @{}
Get-Content -LiteralPath $EnvPath | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) {
        return
    }

    $parts = $line.Split("=", 2)
    if ($parts.Count -ne 2) {
        return
    }

    $key = $parts[0].Trim()
    $value = $parts[1].Trim()
    if (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'"))) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    $values[$key] = $value
}

if (-not $values.ContainsKey("ESP_WIFI_SSID") -or -not $values["ESP_WIFI_SSID"]) {
    Write-Error "ESP_WIFI_SSID is missing in $EnvPath."
    exit 1
}

if (-not $values.ContainsKey("ESP_WIFI_PASSWORD")) {
    Write-Error "ESP_WIFI_PASSWORD is missing in $EnvPath."
    exit 1
}

if (-not $values.ContainsKey("ESP_TCP_PORT") -or -not $values["ESP_TCP_PORT"]) {
    $values["ESP_TCP_PORT"] = "6638"
}

function Convert-ToKconfigString([string]$Value) {
    return '"' + ($Value -replace '\\', '\\' -replace '"', '\"') + '"'
}

$content = Get-Content -LiteralPath $SdkconfigPath -Raw

$replacements = @{
    "CONFIG_NCP_BUS_MODE_UART=y" = "# CONFIG_NCP_BUS_MODE_UART is not set"
    "CONFIG_NCP_BUS_MODE=0" = "CONFIG_NCP_BUS_MODE=2"
    "# CONFIG_NCP_BUS_MODE_TCP is not set" = "CONFIG_NCP_BUS_MODE_TCP=y"
}

foreach ($item in $replacements.GetEnumerator()) {
    $content = $content.Replace($item.Key, $item.Value)
}

if ($content -notmatch "CONFIG_NCP_BUS_MODE_TCP=y") {
    $content = $content -replace "(# CONFIG_NCP_BUS_MODE_USB is not set\r?\n)", "`$1CONFIG_NCP_BUS_MODE_TCP=y`r`n"
}

$settings = @{
    "CONFIG_NCP_TCP_WIFI_SSID" = Convert-ToKconfigString $values["ESP_WIFI_SSID"]
    "CONFIG_NCP_TCP_WIFI_PASSWORD" = Convert-ToKconfigString $values["ESP_WIFI_PASSWORD"]
    "CONFIG_NCP_TCP_PORT" = $values["ESP_TCP_PORT"]
}

foreach ($setting in $settings.GetEnumerator()) {
    $pattern = "(?m)^$($setting.Key)=.*$"
    $line = "$($setting.Key)=$($setting.Value)"
    if ($content -match $pattern) {
        $content = $content -replace $pattern, $line
    } else {
        $content += "`r`n$line"
    }
}

Set-Content -LiteralPath $SdkconfigPath -Value $content -NoNewline
Write-Host "Configured ESP WiFi SSID '$($values["ESP_WIFI_SSID"])' and TCP port $($values["ESP_TCP_PORT"]) in $SdkconfigPath."
