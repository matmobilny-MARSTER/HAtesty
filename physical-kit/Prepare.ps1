param([string]$Adb="C:\adb_customer\adb\adb.exe")
$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
$tools=Join-Path $PSScriptRoot "tools"
New-Item -ItemType Directory -Force $tools | Out-Null
if(-not [Environment]::Is64BitOperatingSystem){throw "Ten pakiet narzedzi przenosnych wymaga Windows x64."}
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
function Locate($name,$known){
 if(Test-Path $known){return (Resolve-Path $known).Path}
 $g=Get-Command $name -ErrorAction SilentlyContinue
 if($g){return $g.Source}
 return $null
}
function Fetch-Zip($url,$name){
 $zip=Join-Path $tools "$name.zip";$dest=Join-Path $tools $name
 if(-not (Test-Path $dest)){
  Write-Host "Pobieranie $name (internet potrzebny tylko teraz)..."
  Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile "$zip.part"
  Move-Item "$zip.part" $zip -Force
  Expand-Archive -Path $zip -DestinationPath $dest -Force
  Get-FileHash $zip -Algorithm SHA256 | Format-List | Out-File "$zip.sha256.txt"
 }
 return $dest
}
$python=Locate "python.exe" (Join-Path $tools "python\python.exe")
if($python -and $python -like '*WindowsApps*'){$python=$null}
if(-not $python){
 $d=Fetch-Zip "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip" "python"
 $python=Join-Path $d "python.exe"
}
$ffmpeg=Locate "ffmpeg.exe" (Join-Path $tools "ffmpeg.exe")
if(-not $ffmpeg){
 $d=Fetch-Zip "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" "ffmpeg"
 $ffmpeg=(Get-ChildItem $d -Filter ffmpeg.exe -Recurse | Select-Object -First 1).FullName
}
$mediamtx=Locate "mediamtx.exe" (Join-Path $tools "mediamtx\mediamtx.exe")
if(-not $mediamtx){
 $d=Fetch-Zip "https://github.com/bluenviron/mediamtx/releases/download/v1.11.3/mediamtx_v1.11.3_windows_amd64.zip" "mediamtx"
 $mediamtx=Join-Path $d "mediamtx.exe"
}
$adbpath=Locate "adb.exe" $Adb
if(-not $adbpath){
 $d=Fetch-Zip "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" "adb"
 $adbpath=Join-Path $d "platform-tools\adb.exe"
}
foreach($x in @($python,$ffmpeg,$mediamtx,$adbpath)){if(-not $x -or -not(Test-Path $x)){throw "Brak narzedzia: $x"}}
& $python --version
& $ffmpeg -version | Select-Object -First 1
& $mediamtx --version
& $adbpath version
@{python=$python;ffmpeg=$ffmpeg;mediamtx=$mediamtx;adb=$adbpath}|ConvertTo-Json|Set-Content -Encoding UTF8 (Join-Path $PSScriptRoot "tools.json")
Write-Host "GOTOWE. Testy beda dzialac bez internetu (tylko LAN)."
