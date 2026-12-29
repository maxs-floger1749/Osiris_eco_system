import argparse
import json
import time

from core.autonomous import run_cycle

parser = argparse.ArgumentParser()
parser.add_argument("--loop", action="store_true")
parser.add_argument("--interval", type=int, default=21600)
args = parser.parse_args()

if not args.loop:
    print(json.dumps(run_cycle(), ensure_ascii=False, indent=2))
else:
    interval = max(300, args.interval)
    print(f"Цикл включён. Интервал: {interval} секунд.")
    while True:
        print(json.dumps(run_cycle(), ensure_ascii=False, indent=2))
        time.sleep(interval)
