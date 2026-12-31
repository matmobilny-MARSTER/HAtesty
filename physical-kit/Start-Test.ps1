param(
 [string]$IP="",
 [string]$Serial="",
 [ValidateSet("preflight","hybrid","normal","cpu","fault_hw","recover","fault_cpu","fault_process","ffmpeg_surface","ffmpeg_sized")][string]$Mode="normal",
 [ValidateSet("360","720","1080")][string]$Profile="360",
 [ValidateRange(1,100)][int]$Cycles=2,
 [ValidateRange(3,3600)][int]$Hold=5,
 [ValidateSet("texture","surface","isolated")][string]$Renderer="texture"
)
$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
if(-not(Test-Path "tools.json")){throw "Najpierw uruchom Prepare.ps1 (jednorazowo, przy internecie)"}
$t=Get-Content "tools.json" -Raw|ConvertFrom-Json
foreach($x in @($t.python,$t.ffmpeg,$t.mediamtx,$t.adb)){if(-not(Test-Path $x)){throw "Brak $x; ponow Prepare.ps1"}}
if(-not $IP){
 Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -match '^(192\.168\.|10\.|172\.)'} | Format-Table InterfaceAlias,IPAddress
 $IP=Read-Host "Wpisz adres IPv4 laptopa w tej samej sieci co Philips (nie adres Philipsa)"
}
if(-not $Serial){
 & $t.adb devices
 $Serial=Read-Host "Wpisz numer seryjny USB z listy"
}
& $t.python (Join-Path $PSScriptRoot "run_tests.py") --adb $t.adb --serial $Serial --ip $IP --ffmpeg $t.ffmpeg --mediamtx $t.mediamtx --profile $Profile --mode $Mode --cycles $Cycles --hold $Hold --renderer $Renderer
if($LASTEXITCODE -ne 0){Write-Warning "Test niezaliczony lub przerwany. Zachowaj results, nie powtarzaj bez analizy."}
exit $LASTEXITCODE
