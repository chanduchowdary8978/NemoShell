# NemoShell 0.7.2

Second Windows run of 0.7.1: 135 passed, 1 skipped, 1 failed (`test_single_instance_forwards_message`).

- Single-instance forwarding: the running instance now acknowledges each message and the sender waits for that acknowledgement before closing, so a second launch (`run_nemoshell.py --bar` / `--show`) is not dropped on Windows named pipes.
- That test previously ran sender and receiver on one thread, which is not how a second launch behaves; it now sends from a separate thread.
- Still unverified on Windows: real second-launch forwarding between two processes (manual check: start `run_nemoshell.py --background`, then run `run_nemoshell.py --bar`; the bar should appear and the second process should exit).
