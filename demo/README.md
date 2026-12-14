# Demo artefacts

| file | what it is |
|---|---|
| `baseline.csv` | real trace: `safety_loop` with the hazards enabled (overwrite pulse, `fprintf` per tick, mutex without priority inheritance, 20 ms logger hold) |
| `fixed.csv` | real trace: the same binary with the hazards corrected |
| `baseline.html`, `fixed.html` | `pulseguard report --html` output for those traces |
| `scan-raspberry-qnx.html` | `pulseguard scan --html` over a public QNX 8 BSP (680 files) |
| `pulseguard-demo.mp4` | 2:11 walkthrough, built from the outputs above |
| `make_video.py` | regenerates the video: captures live command output, renders frames, encodes with ffmpeg |
| `video_assets/` | the captured command output the video replays |

The traces are measurements from the machine that built this submission (4 vCPU, no
`CAP_SYS_NICE`), which is why `--profile host` is used: its thresholds sit above that runner's
own noise floor. `--profile qnx` is the design target for a 1 kHz loop on a QNX target.

Regenerate everything:

```bash
make                 # build the loop
make demo            # both traces + HTML reports
python3 demo/make_video.py
```
