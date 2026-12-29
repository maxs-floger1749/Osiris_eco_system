import argparse
from core.memory import init
from core.learning import report, record_feedback, recommendations

def main():
    parser = argparse.ArgumentParser(description="AUTO MONEY AI learning")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("report")
    sub.add_parser("suggest")

    p = sub.add_parser("outcome")
    p.add_argument("decision_id", type=int)
    p.add_argument("result", choices=["success", "failure", "skipped"])
    p.add_argument("--amount", type=float, default=None)

    args = parser.parse_args()
    init()

    if args.cmd == "report":
        report()
    elif args.cmd == "suggest":
        recommendations()
    elif args.cmd == "outcome":
        record_feedback(args.decision_id, args.result, args.amount)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
