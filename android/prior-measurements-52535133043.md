# Analysis of run 52535133043, artifact 18150352961
PSS KiB, main process only (not app aggregate):
| CPU cap | JPEG | Video | Post |
|---|---:|---:|---:|
| 200% | 80990 | 80846 | 120406 |
| 100% | 77708 | 76362 | 74906 |

The 200% case grew by 39416 KiB after close relative to JPEG; the 100% case declined by 2802 KiB. No repeated-cycle evidence; cannot diagnose a leak. Separate tab/GPU/media processes were omitted by the old dumpsys meminfo package command, so total app PSS unknown. Several dumpsys cpuinfo reports have identical historical time windows and cannot compare phases. Whole emulator cgroup usage deltas were 27119260 and 12445900 usec (200% and 100% respectively); these include bootstrapping, JPEG, playback and post-playback, not just Gecko or the decoder. New sampler records PID-specific PSS and process CPU ticks with phase and monotonic host time. Previous PNGs were empty due to adb exec-out failure; no visual inspection claimed.
