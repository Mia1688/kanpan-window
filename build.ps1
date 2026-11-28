# 打包「看盤視窗」為單一 exe 執行檔（Windows x64）
# 用法：在 看盤視窗 資料夾執行  powershell -ExecutionPolicy Bypass -File build.ps1
#       若 dist\看盤視窗.exe 正在執行，會改輸出到 dist_next\（關閉舊程式後再把 exe 複製過去即可）
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"

$out = "dist"
$running = Get-Process | Where-Object { $_.Path -eq (Join-Path $PSScriptRoot "dist\看盤視窗.exe") }
if ($running) {
    $out = "dist_next"
    Write-Host "dist\看盤視窗.exe 正在執行中，改輸出到 dist_next\" -ForegroundColor Yellow
}

Remove-Item -Recurse -Force build, $out -ErrorAction SilentlyContinue
if (-not (Test-Path icon.ico)) { & $py make_icon.py }
& $py make_version.py
& $py -m PyInstaller --noconfirm --clean --onefile --console --name "看盤視窗" --icon icon.ico `
    --version-file version_info.txt --distpath $out `
    --add-data "templates;templates" --add-data "static;static" --add-data "certs_test;certs_test" `
    --collect-all fubon_neo `
    app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失敗" }

Copy-Item "使用說明.txt" "$out\"
if (Test-Path config.json) { Copy-Item config.json "$out\" }   # 帶上設定（含券商分公司代號對照）
Get-ChildItem $out | Select-Object Name, @{n='MB'; e={[math]::Round($_.Length / 1MB, 1)}}
