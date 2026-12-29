import argparse
from core.memory import init, remember, recall, record_outcome
from core.brain import think
from core.planner import build_plan
from core.safety import check_action

def main():
    parser = argparse.ArgumentParser(description="AUTO MONEY AI v4 core")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("status")
    p = sub.add_parser("think")
    p.add_argument("--local", action="store_true")
    p.add_argument("--question", default=
        "Проанализируй возможности и предложи лучший следующий шаг.")

    p = sub.add_parser("remember")
    p.add_argument("text")

    p = sub.add_parser("memory")
    p.add_argument("--limit", type=int, default=15)

    p = sub.add_parser("plan")
    p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser("check")
    p.add_argument("action")

    p = sub.add_parser("outcome")
    p.add_argument("id", type=int)
    p.add_argument("result")
    p.add_argument("--amount", type=float, default=None)

    args = parser.parse_args()
    init()

    if args.cmd == "status":
        import os
        print("AUTO MONEY AI v4 core: READY")
        print("Database: data/money.db")
        print("Gemini SDK:", end=" ")
        try:
            import google.genai
            print("available")
        except Exception:
            print("not installed")
        print("Cloud key:", "configured" if (
            os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        ) else "not configured")
        print("Mode: hybrid with local fallback")

    elif args.cmd == "think":
        result = think(args.question, use_cloud=not args.local)
        print("\nMODE:", result["mode"])
        print("\n", result["answer"])
        if result.get("cloud_status"):
            print("\nCloud status:", result["cloud_status"])
        print("\nCandidates:", result["candidates"])

    elif args.cmd == "remember":
        remember(args.text)
        print("Memory saved.")

    elif args.cmd == "memory":
        for item in recall(args.limit):
            print(f"[{item['created']}] {item['kind']}: {item['content']}")

    elif args.cmd == "plan":
        for i, item in enumerate(build_plan(args.limit), 1):
            print(
                f"{i}. [{item['adjusted_score']}] {item['title']}\n"
                f"   Decision ID: {item['decision_id']}\n"
                f"   {item['url']}\n"
                f"   {item['next_step']}\n"
            )

    elif args.cmd == "check":
        print(check_action(args.action))

    elif args.cmd == "outcome":
        record_outcome(args.id, args.result, args.amount)
        print("Outcome recorded.")

    else:
        parser.print_help()

if __name__ == "__main__":
    main()
