#!/usr/bin/env bash
set -euo pipefail
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
test "${GITHUB_REPOSITORY:-}" = matmobilny-MARSTER/HAtesty
test "${GITHUB_ACTIONS:-}" = true && test "$(uname -m)" = x86_64 || exit 99
mkdir -p results .lab-tools
(free -m; nproc; df -h .) | tee results/host.txt
if ! command -v ffmpeg >/dev/null; then sudo apt-get update -qq; sudo apt-get install -y --no-install-recommends ffmpeg; fi
ln -sf "$(command -v ffmpeg)" .lab-tools/ffmpeg
ln -sf "$(command -v ffprobe)" .lab-tools/ffprobe
curl -fsSL --retry 2 --max-time 120 https://github.com/AlexxIT/go2rtc/releases/download/v1.11.0/go2rtc_linux_amd64 -o .lab-tools/go2rtc
chmod +x .lab-tools/go2rtc
curl -fsSL --retry 2 --max-time 120 https://github.com/bluenviron/mediamtx/releases/download/v1.11.3/mediamtx_v1.11.3_linux_amd64.tar.gz -o .lab-tools/mediamtx.tar.gz
tar -xzf .lab-tools/mediamtx.tar.gz -C .lab-tools mediamtx
sha256sum .lab-tools/go2rtc .lab-tools/mediamtx | tee results/tools-sha256.txt
if ! command -v google-chrome >/dev/null && ! command -v google-chrome-stable >/dev/null; then
  curl -fsSL --retry 2 --max-time 180 https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -o /tmp/lab-chrome.deb
  sudo apt-get install -y /tmp/lab-chrome.deb
fi
export LAB_CHROME=$(command -v google-chrome || command -v google-chrome-stable)
"$LAB_CHROME" --version | tee results/chrome.txt
python3 -m venv .venv
.venv/bin/pip install playwright==1.56.0 psutil==7.0.0
sudo tc -j qdisc show dev lo >results/initial-qdisc.json
.venv/bin/python -m py_compile profiles.py
.venv/bin/python profiles.py "$1"
