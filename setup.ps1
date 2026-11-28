# 看盤視窗：建立開發環境（Windows）
# 用法：powershell -ExecutionPolicy Bypass -File setup.ps1
# 會做：建立 .venv、安裝套件、從富邦官網下載 SDK 與測試環境說明包（測試憑證）
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$sdkVer = "2.5.0"
$sdkUrl = "https://www.fbs.com.tw/TradeAPI_SDK/fubon_binary/fubon_neo-$sdkVer-cp37-abi3-win_amd64.zip"
$testUrl = "https://www.fbs.com.tw/TradeAPI_SDK/sample_code/test_environment.zip"

if (-not (Test-Path .venv)) { python -m venv .venv }
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -q --upgrade pip
& $py -m pip install -q -r requirements.txt

New-Item -ItemType Directory -Force downloads\sdk, downloads\test_env | Out-Null
if (-not (Get-ChildItem downloads\sdk -Filter *.whl -Recurse -ErrorAction SilentlyContinue)) {
    Write-Host "下載富邦 SDK $sdkVer ..."
    Invoke-WebRequest $sdkUrl -OutFile downloads\sdk\sdk.zip
    Expand-Archive downloads\sdk\sdk.zip downloads\sdk -Force
}
$whl = Get-ChildItem downloads\sdk -Filter *.whl -Recurse | Select-Object -First 1
& $py -m pip install -q $whl.FullName

if (-not (Test-Path certs_test\*.pfx)) {
    Write-Host "下載富邦測試環境說明包 ..."
    Invoke-WebRequest $testUrl -OutFile downloads\test_env\test_environment.zip
    Expand-Archive downloads\test_env\test_environment.zip downloads\test_env -Force
    New-Item -ItemType Directory -Force certs_test | Out-Null
    Get-ChildItem downloads\test_env -Recurse -Include *.pfx, *.pdf | Copy-Item -Destination certs_test
}
if (-not (Test-Path config.json)) { Copy-Item config.example.json config.json }

& $py -c "import fubon_neo, flask; from importlib.metadata import version; print('fubon_neo', version('fubon_neo'), '/ flask OK')"
Write-Host "完成。執行： .venv\Scripts\python.exe app.py   打包： powershell -ExecutionPolicy Bypass -File build.ps1"
