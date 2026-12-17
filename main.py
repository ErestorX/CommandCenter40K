"""Start the Command Center 40K app:  python main.py   (command line tools: python -m command_center -h)
python main.py --bridge-only: the Servitor's bridge without windows (command_center.bridge.headless)."""
import multiprocessing
import sys

from command_center.ui.app import main

if __name__ == "__main__":
    multiprocessing.freeze_support()        # packaged app: a worker process of the Optimizer, not a second app
    if "--bridge-only" in sys.argv[1:]:
        from command_center.bridge.headless import main as bridge
        raise SystemExit(bridge())
    main()
