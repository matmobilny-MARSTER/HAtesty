param(
 [string]$Adb="adb.exe",[Parameter(Mandatory=$true)][string]$Serial,
 [string]$FFmpeg="ffmpeg.exe",[string]$Tesseract="tesseract.exe",
 [ValidateRange(1,30)][int]$Samples=10,
 [string]$OutDir=("latency-"+(Get-Date -Format "yyyyMMdd-HHmmss"))
)
$ErrorActionPreference="Stop"
$null=New-Item -ItemType Directory -Force $OutDir
$OutDir=(Resolve-Path $OutDir).Path
$sdk=(& $Adb -s $Serial shell getprop ro.build.version.sdk|Out-String).Trim()
$abi=(& $Adb -s $Serial shell getprop ro.product.cpu.abi|Out-String).Trim()
if($sdk -ne "19" -or $abi -notmatch 'armeabi-v7a'){throw "Expected physical API19 ARMv7"}
# Run separately from CPU/RAM/FPS tests. Source generator --clock must run on this laptop.
for($i=1;$i -le $Samples;$i++){
 $remote="/data/local/tmp/mat-latency-$([guid]::NewGuid().ToString('N')).png"
 $local=Join-Path $OutDir "sample-$i.png"
 $crop=Join-Path $OutDir "crop-$i.png"
 $pre=[DateTimeOffset]::UtcNow
 & $Adb -s $Serial shell screencap -p $remote | Out-Null
 $post=[DateTimeOffset]::UtcNow
 & $Adb -s $Serial pull $remote $local | Out-Null
 & $Adb -s $Serial shell rm $remote | Out-Null
 if(!(Test-Path $local)){Write-Warning "No screenshot $i";continue}
 & $FFmpeg -hide_banner -loglevel error -y -i $local -vf "crop=iw/2:ih/4:0:0,scale=iw*2:ih*2,format=gray" -frames:v 1 $crop
 $ocr=(& $Tesseract $crop stdout --psm 7 -c "tessedit_char_whitelist=0123456789." 2>$null|Out-String).Trim()
 $low=$null;$high=$null;$valid=$false;$source=""
 if($ocr -match '^([0-2]\d)([0-5]\d)([0-5]\d)\.(\d{3})$'){
  try{
   $utc=[datetime]::SpecifyKind($pre.UtcDateTime.Date.AddHours([int]$Matches[1]).AddMinutes([int]$Matches[2]).AddSeconds([int]$Matches[3]).AddMilliseconds([int]$Matches[4]),[DateTimeKind]::Utc)
   if($utc -gt $post.UtcDateTime){$utc=$utc.AddDays(-1)}
   $source=$utc.ToString("o")
   $low=($pre.UtcDateTime-$utc).TotalMilliseconds;$high=($post.UtcDateTime-$utc).TotalMilliseconds
   $valid=$high -ge 0 -and $low -lt 10000 -and $high -lt 15000
  }catch{}
 }
 [PSCustomObject]@{sample=$i;kind="ENCODER_CLOCK_TO_FRAMEBUFFER_BOUND_NOT_GLASS_TO_GLASS";ocr=$ocr;source_utc=$source;host_before=$pre.ToString("o");host_after=$post.ToString("o");lower_ms=$low;upper_ms=$high;valid=$valid;screenshot=$local}|Export-Csv "$OutDir/latency.csv" -NoTypeInformation -Append
 Start-Sleep -Seconds 1
}
Write-Host "Review each crop/OCR against raw screenshot; invalid samples are not a latency result. $OutDir"
