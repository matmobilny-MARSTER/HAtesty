# Read-only diagnostic. No root, no device changes, no firmware flash.
param([string]$Adb = ".\adb.exe")
$ErrorActionPreference = 'Stop'
& $Adb devices
& $Adb shell 'getprop ro.build.version.sdk; getprop ro.product.cpu.abi; getprop ro.board.platform; uname -r; id'
& $Adb shell 'ls -l /dev/vpu_service /dev/vpu-service /dev/vcodec_service /dev/mpp_service /dev/ion 2>/dev/null'
& $Adb shell 'ls -l /system/lib/libvpu* /system/lib/libOMX* /system/lib/libstagefright* 2>/dev/null'
Write-Host 'Read-only inventory. Presence or shell access is NOT proof an ordinary app can use the VPU.'
