"""Ask the assistant from the command line, as any employee.

  python -m rag.ask --list                       show demo personas
  python -m rag.ask --as BF0001 "What dividend was paid for FY26?"
  python -m rag.ask --persona engineer "What is the CEO's salary?"
"""
import argparse
import sys

from rag.assistant import Assistant

PERSONAS = {  # handy shortcuts: (role, department/team)
    "owner": dict(role="owner"), "ceo": dict(role="executive"), "director": dict(role="board"),
    "hr_head": dict(role="head", department="HR"), "hr_manager": dict(role="manager", department="HR"),
    "hr_officer": dict(role="member", department="HR"), "cto": dict(role="head", department="Technical"),
    "eng_manager": dict(role="manager", team="Trading Platform"), "engineer": dict(role="member", team="Trading Platform"),
    "sales_head": dict(role="head", department="Sales"), "sales_manager": dict(role="manager", team="Institutional Sales"),
    "sales_rep": dict(role="member", team="Retail & Partnerships"),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--as", dest="user_id")
    ap.add_argument("--persona", choices=PERSONAS)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    bot = Assistant()
    if a.list:
        for k, sel in PERSONAS.items():
            u = next(u for u in bot.engine.people.values() if all(getattr(u, f) == v for f, v in sel.items()))
            print(f"{k:14} {u.user_id}  level {u.level}  {u.role:9} {u.team}")
        return
    if not a.question:
        sys.exit("Ask a question, e.g. python -m rag.ask --persona engineer \"How much annual leave do I get?\"")
    if a.persona:
        sel = PERSONAS[a.persona]
        user = next(u for u in bot.engine.people.values() if all(getattr(u, f) == v for f, v in sel.items()))
    else:
        user = bot.user(a.user_id)
    print(f"Asking as {user.user_id} ({user.role}, {user.team}) using {bot.llm.name}\n")
    res, it = bot.stream(user, a.question)
    answer = ""
    for tok in it:
        answer += tok
        print(tok, end="", flush=True)
    print(f"\n\n[{res.status} | route={res.route} | request={res.request_id} | {res.timings_ms}]")
    for s in bot.cited(answer, res.sources):
        print(f"  [{s.id}] {s.ref}")


if __name__ == "__main__":
    main()
