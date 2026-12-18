$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "sing-box.exe") -or -not (Test-Path "wintun.dll")) {
  throw "sing-box.exe and wintun.dll must be present in pc\ folder before building Portable."
}

New-Item -ItemType Directory -Force -Path "portable_payload" | Out-Null
Copy-Item "sing-box.exe" -Destination "portable_payload\" -Force
Copy-Item "wintun.dll" -Destination "portable_payload\" -Force
foreach ($opt in @("wireguard.exe", "tunnel.dll", "wireguard.dll")) {
  if (Test-Path $opt) { Copy-Item $opt -Destination "portable_payload\" -Force }
}
Get-ChildItem -Filter "*.srs" -ErrorAction SilentlyContinue | Copy-Item -Destination "portable_payload\" -Force

python -c "import time, re; from pathlib import Path; p=Path('main.py'); t=p.read_text('utf-8'); t=re.sub(r'BUILD_EPOCH\s*=\s*\d+', f'BUILD_EPOCH = {int(time.time())}', t, count=1); t,n=re.subn(r'PORTABLE_BUILD\s*=\s*False', 'PORTABLE_BUILD = True', t, count=1); assert n==1; p.write_text(t, 'utf-8')"
try {
  pyinstaller --noconfirm --clean --onefile --noupx --windowed --uac-admin --name "EcholicenseVPN-Portable" --icon "assets\icon.ico" --add-data "ui;ui" --add-data "assets;assets" --add-data "portable_payload;portable_payload" main.py
} finally {
  python -c "import re; from pathlib import Path; p=Path('main.py'); p.write_text(re.sub(r'PORTABLE_BUILD\s*=\s*True', 'PORTABLE_BUILD = False', p.read_text('utf-8'), count=1), 'utf-8')"
}
Write-Host "Portable build ready: dist\EcholicenseVPN-Portable.exe"
