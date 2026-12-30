# MAT Panel HA – Rockchip MPP feasibility (experimental)
Target: Philips 10BDL3051T, RK3188 ARMv7, Android 4.4.4/API 19, known kernel 3.0.36+. Current MPP source advertises partial RK31xx support and includes VDPU1/H264D and the legacy vpu_service backend; upstream guide describes kernels 3.10+ so the Philips kernel is outside the documented range. A newer userspace library is not a newer kernel driver.
- Restricted public GitHub-hosted CI; no Oracle, no paid runner, no production or dashboard changes.
- Pinned upstream, Android NDK r25c, ARMv7 API19, H264-capable RK3188 build, official decoder test binary and ELF inspection. If build fails, preserve exact log, do not claim compatibility.
- CI cannot exercise the Rockchip VPU. An x86 emulator cannot replicate the real ioctl protocol, ION allocator or access permissions. No physical performance claim.
- Inspect-Philips.ps1: read-only ADB diagnostic, no root, no system file replacement. A device path and shell permissions are insufficient for ordinary app access.
- If compilation succeeds and physical preflight permits, run the official test in a disposable /data/local/tmp directory as a separate task, with a bounded time and known 150-frame synthetic H.264 sample. Verify decoded frames, no errors and release, compare with MediaCodec; then test normal app UID and output to Surface before integration. No chmod of device nodes, no SELinux change, no root.
- Main plan unchanged: Canvas + Android Views, five JPEGs every 15s, single selected live stream; FFmpeg Sized + MediaCodec VPU with independent FFmpeg CPU fallback.
Sources: https://github.com/rockchip-linux/mpp/tree/9b56348cc61393c84662e6d6dd78feae67773a36 and upstream inc/rk_mpi.h, mpp/soc.cmake, osal/driver/vcodec_service.c, doc/Rockchip_Developer_Guide_MPP_EN.md.
