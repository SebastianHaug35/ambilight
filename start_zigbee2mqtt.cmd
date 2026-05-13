@echo off
setlocal

for /f %%P in ('powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess"') do set Z2M_PID=%%P

if defined Z2M_PID (
	echo Port 8080 is already in use by PID %Z2M_PID%. Zigbee2MQTT was not started again.
	exit /b 0
)

cd /d "%~dp0zigbee2mqtt"
pnpm.cmd start
