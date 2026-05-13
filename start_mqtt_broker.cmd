@echo off
setlocal

for /f %%P in ('powershell -NoProfile -Command "$listener = Get-NetTCPConnection -LocalPort 1883 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if ($listener) { Write-Output $listener.OwningProcess }"') do set BROKER_PID=%%P

if defined BROKER_PID (
	echo MQTT port 1883 is already in use by PID %BROKER_PID%.
	exit /b 0
)

cd /d "%~dp0mqtt-broker"
node server.js
