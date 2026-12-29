param(
 [Parameter(Mandatory=$true)][string]$HostIP,
 [string]$Adb="adb.exe",
 [Parameter(Mandatory=$true)][string]$Serial,
 [Parameter(Mandatory=$true)][string]$ApkDir,
 [ValidateSet("platform","vlc","ffmpeg")][string[]]$Engines=@("platform","vlc","ffmpeg"),
 [ValidateRange(1,100)][int]$Cycles=100,
 [ValidateRange(3,3600)][int]$MeasureSeconds=5,
 [ValidateRange(5,25)][int]$FPS=15,
 [int]$HttpPort=8766,[int]$RtspPort=8554,
 [string]$OutDir=("physical-"+(Get-Date -Format "yyyyMMdd-HHmmss"))
)
$ErrorActionPreference="Stop"
function A { & $Adb -s $Serial @args }
function Save-Adb($file,[string[]]$cmd){ A @cmd | Out-File -Encoding utf8 $file }
function PidRows($pkg){
 $ps=A shell ps
 foreach($line in $ps){$v=$line.Trim() -split '\s+';if($v.Length -gt 2 -and $v[1] -match '^\d+$' -and ($v[-1] -eq $pkg -or $v[-1] -like "${pkg}:*" -or $v[-1] -eq "mediaserver")){[PSCustomObject]@{pid=$v[1];name=$v[-1]}}}
}
$null=New-Item -ItemType Directory -Force $OutDir
$OutDir=(Resolve-Path $OutDir).Path
$sdk=(A shell getprop ro.build.version.sdk | Out-String).Trim()
$abi=(A shell getprop ro.product.cpu.abi | Out-String).Trim()
$prod=(A shell getprop ro.product.device | Out-String).Trim()
if($sdk -ne "19" -or $abi -notmatch 'armeabi-v7a' -or $prod -notmatch 'rpa184'){throw "Refusing unexpected device: SDK=$sdk ABI=$abi device=$prod"}
$origin="http://${HostIP}:$HttpPort"
$stream="rtsp://${HostIP}:$RtspPort/{cam}"
$null=Invoke-WebRequest -UseBasicParsing "$origin/cam1.jpg" -TimeoutSec 5
$status=Invoke-RestMethod "$origin/status" -TimeoutSec 5
if($status.total -ne 0){throw "RTSP readers already present; isolate test source"}
Save-Adb "$OutDir/device.txt" @("shell","getprop")
Save-Adb "$OutDir/cpuinfo.txt" @("shell","cat","/proc/cpuinfo")
Save-Adb "$OutDir/codec-list.txt" @("shell","cat","/system/etc/media_codecs.xml")
@{kind="PHYSICAL_ARMV7";sdk=$sdk;abi=$abi;device=$prod;cycles=$Cycles;fps=$FPS;measure_s=$MeasureSeconds;note="TextureView FPS proxy; startup is not glass-to-glass latency"}|ConvertTo-Json|Set-Content "$OutDir/run.json"
foreach($engine in $Engines){
 $pkg="test.halab.physical.$engine"
 $apk=Join-Path $ApkDir "app-$engine-debug.apk"
 if(!(Test-Path $apk)){Write-Warning "Missing $apk";continue}
 $dir=Join-Path $OutDir $engine;New-Item -ItemType Directory -Force $dir|Out-Null
 $install=A install -r $apk | Out-String;$install|Set-Content "$dir/install.txt";if($install -notmatch 'Success'){Write-Warning "$engine install failed";continue}
 Get-FileHash $apk -Algorithm SHA256|ConvertTo-Json|Set-Content "$dir/apk-sha256.json"
 A shell am force-stop $pkg | Out-Null
 # Separate logger; never clear global logs or publish physical reports automatically.
 $logger=Start-Process -FilePath $Adb -ArgumentList @("-s",$Serial,"logcat","-v","threadtime") -RedirectStandardOutput "$dir/logcat.txt" -RedirectStandardError "$dir/logcat-error.txt" -PassThru -NoNewWindow
 $marker="MAT_HOST_RUN_"+[guid]::NewGuid().ToString("N")
 try{
  Start-Sleep -Seconds 1
  A shell log -t MATVID $marker | Out-Null
  Start-Sleep -Seconds 1
  if(!(Select-String -Path "$dir/logcat.txt" -SimpleMatch $marker -Quiet)){throw "Logcat marker not captured; inspect logcat-error.txt"}
  A shell am start -W -n "$pkg/test.halab.physical.MainActivity" --es http $origin --es rtsp $stream --ei cycles $Cycles --ei measure_ms ($MeasureSeconds*1000) --ei fps $FPS | Set-Content "$dir/start.txt"
  $limit=(Get-Date).AddSeconds(90+$Cycles*($MeasureSeconds+23)+[math]::Ceiling($Cycles/10)*20)
  $samples=0; $last=@{}
  while((Get-Date) -lt $limit){
   $now=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
   $st=A shell cat /proc/stat | Select-Object -First 1
   $ticks=($st.Trim() -split '\s+' | Select-Object -Skip 1 -First 8 | ForEach-Object {[long]$_} | Measure-Object -Sum).Sum
   $rows=@(PidRows $pkg)
   $allLog=@(Get-Content "$dir/logcat.txt" -ErrorAction SilentlyContinue)
   $markerIndex=-1;for($i=$allLog.Count-1;$i -ge 0;$i--){if($allLog[$i].Contains($marker)){$markerIndex=$i;break}}
   $liveLog=@($allLog | Select-Object -Skip ($markerIndex+1) | Select-Object -Last 400)
   $phase=($liveLog | Select-String 'MATVID.*"event":"(opening|first_frame|closing|result|jpeg_round|done|fatal)"' | Select-Object -Last 1).Line
   $readers=$null;try{$readers=Invoke-RestMethod "$origin/status" -TimeoutSec 3}catch{}
   foreach($row in $rows){
    $pidText=$row.pid; $name=$row.name
    $raw=A shell cat "/proc/$pidText/stat" | Out-String
    if($raw -notmatch '\)\s+(.*)'){continue};$v=$Matches[1].Trim() -split '\s+';if($v.Length -lt 20){continue}
    $pt=[long]$v[11]+[long]$v[12];$key="$pidText-$($v[19])";$cpu=$null
    if($last.ContainsKey($key) -and $ticks -gt $last[$key].total){$cpu=100.0*($pt-$last[$key].proc)/($ticks-$last[$key].total)}
    $last[$key]=@{proc=$pt;total=$ticks}
    $mem=A shell dumpsys meminfo $pidText | Out-String
    $pss=$null;if($mem -match '(?m)^\s*TOTAL\s+(\d+)'){$pss=[int]$Matches[1]}
    [PSCustomObject]@{host_utc_ms=$now;pid=$pidText;process=$name;cpu_pct_total_capacity=$cpu;pss_kib=$pss;phase=$phase;readers=$readers.total}|Export-Csv "$dir/samples.csv" -NoTypeInformation -Append
   }
   if($samples%5 -eq 0){Save-Adb "$dir/media-player-$samples.txt" @("shell","dumpsys","media.player");Save-Adb "$dir/mem-$samples.txt" @("shell","cat","/proc/meminfo")}
   $samples++
   if($liveLog -match 'MATVID.*"event":"(done|fatal|invalid_arguments)"'){break}
   Start-Sleep -Seconds 2
  }
 }finally{
  # Stop only the lab APK; production package and autostart untouched.
  A shell am force-stop $pkg | Out-Null
  Start-Sleep -Seconds 2
  if(!$logger.HasExited){Stop-Process -Id $logger.Id}
 }
 $allLog=@(Get-Content "$dir/logcat.txt");$markerIndex=-1;for($i=$allLog.Count-1;$i -ge 0;$i--){if($allLog[$i].Contains($marker)){$markerIndex=$i;break}}
 $events=@($allLog | Select-Object -Skip ($markerIndex+1) | ForEach-Object {if($_ -match 'MATVID.*(\{.*\})'){try{$Matches[1]|ConvertFrom-Json}catch{}}})
 $events|ConvertTo-Json -Depth 6|Set-Content "$dir/events.json"
 $results=@($events|Where-Object {$_.event -eq "result"})
 $results|Export-Csv "$dir/cycles.csv" -NoTypeInformation
 Get-Content "$dir/logcat.txt"|Select-String -Pattern 'OMX\.|Rockchip|rkvpu|MediaCodec|mediacodec|VPU|avcodec'|Out-File -Encoding utf8 "$dir/codec-evidence.txt"
 $pass=@($results|Where-Object {$_.screen_pass -eq $true -and $_.release_ms -le 3000}).Count
 $readerSamples=@();if(Test-Path "$dir/samples.csv"){$readerSamples=@(Import-Csv "$dir/samples.csv" | Where-Object {$_.readers -match '^\d+
 [PSCustomObject]@{engine=$engine;attempted=$results.Count;requested=$Cycles;screen_pass=$pass;reader_samples=$readerSamples.Count;peak_readers=$peakReaders;hardware="REVIEW_REQUIRED";end_to_end_latency="NOT_MEASURED";complete=($results.Count -eq $Cycles -and @($events|Where-Object {$_.event -eq "done"}).Count -gt 0)}|ConvertTo-Json|Set-Content "$dir/summary.json"
}
Write-Host "Physical results: $OutDir (local only)"
})}
 $peakReaders=$null;if($readerSamples.Count){$peakReaders=($readerSamples|ForEach-Object {[int]$_.readers}|Measure-Object -Maximum).Maximum}
 [PSCustomObject]@{engine=$engine;attempted=$results.Count;requested=$Cycles;screen_pass=$pass;hardware="REVIEW_REQUIRED";end_to_end_latency="NOT_MEASURED";complete=($results.Count -eq $Cycles -and @($events|Where-Object {$_.event -eq "done"}).Count -gt 0)}|ConvertTo-Json|Set-Content "$dir/summary.json"
}
Write-Host "Physical results: $OutDir (local only)"
