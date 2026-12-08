"""Generate Blofin's synthetic workforce (deterministic).

Run:  python data/generate_employees.py
Writes data/structured/employees.csv, org_structure.json, users.json

FICTIONAL DATA: every person, number and record here is synthetic.
Phone numbers use ACMA's reserved fictitious range (02/03 5550 xxxx).
Emails use the reserved .example domain.
"""
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(20261208)
OUT = Path(__file__).parent / "structured"
OUT.mkdir(parents=True, exist_ok=True)

SUPER_RATE = 0.12  # Superannuation Guarantee from 1 July 2025
FY = "FY2026-27"
TODAY = date(2026, 12, 8)

FIRST = """Olivia Liam Charlotte Noah Amelia Oliver Isla Jack Mia William Ava Henry Grace Leo Chloe Thomas
Zoe James Sophie Lucas Ella Ethan Ruby Mason Harper Lachlan Matilda Hamish Evie Cooper Sienna Archie
Priya Arjun Ananya Rohan Mei Wei Jun Hana Minh Linh Duc Thanh Fatima Omar Aisha Yusuf Layla Hassan
Sofia Marco Giulia Luca Elena Nikos Eleni Dimitri Maria Jose Camila Mateo Siobhan Declan Aroha Tane
Kiri Ngaio Jasmine Ryan Nathan Emily Daniel Hannah Sam Kate Ben Lucy Tom Jessica Josh Rebecca Chris""".split()
LAST = """Smith Jones Williams Brown Wilson Taylor Johnson White Martin Anderson Thompson Nguyen Tran Le
Pham Walker Harris Lee Ryan Robinson Kelly King Davis Wright Evans Roberts Green Hall Wood Jackson Clarke
Patel Singh Sharma Kumar Chen Wang Li Zhang Liu Huang Kim Park Ali Khan Hussein Ahmed Rossi Russo
Papadopoulos Georgiou Kowalski Novak Garcia Lopez Murphy OBrien Walsh Campbell Stewart Mitchell Hughes
Edwards Turner Collins Morgan Bailey Cooper Ward Morris Bennett Fraser Reid Henderson Ngata Paewai""".split()

SYD = [("Surry Hills", "2010"), ("Pyrmont", "2009"), ("Newtown", "2042"), ("Chatswood", "2067"),
       ("Parramatta", "2150"), ("Bondi", "2026"), ("Manly", "2095"), ("Strathfield", "2135"),
       ("Hurstville", "2220"), ("Ryde", "2112"), ("Marrickville", "2204"), ("Castle Hill", "2154")]
MEL = [("Fitzroy", "3065"), ("Richmond", "3121"), ("Brunswick", "3056"), ("St Kilda", "3182"),
       ("Box Hill", "3128"), ("Footscray", "3011"), ("Docklands", "3008"), ("Glen Waverley", "3150")]

OFFICES = {"Sydney": ("NSW", SYD, "02"), "Melbourne": ("VIC", MEL, "03")}

used_names: set[str] = set()


def person_name():
    while True:
        n = (random.choice(FIRST), random.choice(LAST))
        if n not in used_names:
            used_names.add(n)
            return n


def rand_date(start: date, end: date) -> date:
    return start + timedelta(days=random.randint(0, (end - start).days))


def phone(area: str) -> str:
    return f"({area}) 5550 {random.randint(0, 9999):04d}"  # ACMA fictitious range


def round_salary(x: float) -> int:
    return int(round(x / 500.0) * 500)


employees: list[dict] = []
counter = 0


def add(title, department, team, level, role, manager_id, salary_range, office=None,
        employment="Full-time", comp_type="Salary", bonus_pct=0.0, commission=False, min_age=24, max_age=60):
    global counter
    counter += 1
    first, last = person_name()
    office = office or ("Sydney" if random.random() < 0.7 else "Melbourne")
    state, suburbs, area = OFFICES[office]
    suburb, postcode = random.choice(suburbs)
    age = random.randint(min_age, max_age)
    dob = rand_date(date(TODAY.year - age, 1, 1), date(TODAY.year - age, 12, 28))
    latest_start = min(TODAY - timedelta(days=60), date(dob.year + 21, 1, 1) + timedelta(days=365 * (age - 21)))
    start = rand_date(max(date(2014, 3, 1), date(dob.year + 21, 1, 1)), latest_start)
    years = (TODAY - start).days / 365.25
    base = round_salary(random.uniform(*salary_range)) if salary_range else 0
    fte = 1.0
    if employment == "Part-time":
        fte = random.choice([0.6, 0.8])
    emp = {
        "employee_id": f"BF{counter:04d}",
        "first_name": first,
        "last_name": last,
        "preferred_name": first,
        "email": f"{first.lower()}.{last.lower()}@blofin.example",
        "work_phone": phone(area),
        "title": title,
        "department": department,
        "team": team,
        "role": role,  # owner | executive | board | head | manager | member
        "level": level,  # clearance level 1..6
        "manager_id": manager_id or "",
        "office": office,
        "home_suburb": suburb,
        "home_state": state,
        "home_postcode": postcode,
        "date_of_birth": dob.isoformat(),
        "start_date": start.isoformat(),
        "tenure_years": round(years, 1),
        "employment_type": employment,
        "fte": fte,
        "compensation_type": comp_type,
        "base_salary_aud": int(base * fte) if comp_type == "Salary" else 0,
        "director_fee_aud": base if comp_type == "Director fee" else 0,
        "super_rate": SUPER_RATE if comp_type == "Salary" else 0.0,
        "super_aud": round(base * fte * SUPER_RATE) if comp_type == "Salary" else 0,
        "bonus_target_pct": bonus_pct,
        "commission_eligible": commission,
        "pay_frequency": "Fortnightly" if comp_type == "Salary" else "Quarterly",
        "tfn_masked": f"XXX XXX {random.randint(100, 999)}",
        "annual_leave_balance_days": round(random.uniform(2, 28), 1) if comp_type == "Salary" else 0,
        "personal_leave_balance_days": round(random.uniform(0, 15), 1) if comp_type == "Salary" else 0,
        "long_service_leave_eligible": years >= 10 if comp_type == "Salary" else False,
        "performance_rating_fy26": random.choice([3, 3, 3, 4, 4, 2, 5]) if comp_type == "Salary" else "",
        "emergency_contact": f"{random.choice(FIRST)} {last} ({random.choice(['Partner', 'Parent', 'Sibling', 'Spouse'])})",
        "employment_status": "Active",
    }
    employees.append(emp)
    return emp["employee_id"]


# ---------- Ownership & governance ----------
owner = add("Owner & Founder", "Executive", "Executive Office", 6, "owner", None, None,
            office="Sydney", comp_type="Shareholder", min_age=48, max_age=60)
employees[-1]["start_date"] = "2014-03-03"  # founded the company
employees[-1]["tenure_years"] = round((TODAY - date(2014, 3, 3)).days / 365.25, 1)
ceo = add("Chief Executive Officer", "Executive", "Executive Office", 5, "executive", owner, (505000, 535000),
          office="Sydney", bonus_pct=60, min_age=45, max_age=58)
md = add("Managing Director", "Executive", "Executive Office", 5, "executive", ceo, (420000, 445000),
         office="Sydney", bonus_pct=45, min_age=42, max_age=57)
for i in range(10):
    title = "Chair of the Board" if i == 0 else "Non-Executive Director"
    add(title, "Board", "Board of Directors", 4, "board", owner,
        (175000, 185000) if i == 0 else (95000, 140000), comp_type="Director fee", min_age=45, max_age=68)

# ---------- HR (10) ----------
hr_head = add("Head of People & Culture", "HR", "People & Culture", 3, "head", ceo, (180000, 195000), bonus_pct=20)
hr_mgr = add("HR Manager", "HR", "People & Culture", 2, "manager", hr_head, (128000, 140000), bonus_pct=12)
hr_titles = ["HR Business Partner", "HR Business Partner", "Payroll Officer", "Payroll Officer",
             "Talent Acquisition Specialist", "Talent Acquisition Specialist", "HR Officer", "WHS & Wellbeing Officer"]
for t in hr_titles:
    add(t, "HR", "People & Culture", 1, "member", hr_mgr, (78000, 98000),
        employment="Part-time" if random.random() < 0.15 else "Full-time", bonus_pct=5)

# ---------- Technical (45) ----------
tech_head = add("Head of Technology (CTO)", "Technical", "Technology Leadership", 3, "head", ceo, (285000, 315000), bonus_pct=30)
TECH_TEAMS = ["Trading Platform", "Market Data & Infrastructure", "Security & Risk Engineering", "Data & AI"]
eng_titles = [("Graduate Software Engineer", (85000, 92000)), ("Software Engineer", (115000, 140000)),
              ("Software Engineer", (115000, 140000)), ("Software Engineer", (120000, 145000)),
              ("Senior Software Engineer", (155000, 180000)), ("Senior Software Engineer", (160000, 185000)),
              ("Senior Software Engineer", (160000, 185000)), ("DevOps Engineer", (135000, 160000)),
              ("QA Engineer", (105000, 125000)), ("Staff Engineer", (190000, 210000))]
for team in TECH_TEAMS:
    mgr = add(f"Engineering Manager, {team}", "Technical", team, 2, "manager", tech_head, (195000, 222000), bonus_pct=15)
    for t, rng in eng_titles:
        add(t, "Technical", team, 1, "member", mgr, rng, bonus_pct=10,
            min_age=22 if "Graduate" in t else 26, max_age=26 if "Graduate" in t else 55)

# ---------- Sales (43) ----------
sales_head = add("Head of Sales", "Sales", "Sales Leadership", 3, "head", ceo, (240000, 270000), bonus_pct=40, commission=True)
SALES_TEAMS = ["Institutional Sales", "Retail & Partnerships"]
for team in SALES_TEAMS:
    mgr = add(f"Sales Manager, {team}", "Sales", team, 2, "manager", sales_head, (160000, 182000),
              bonus_pct=25, commission=True)
    for k in range(20):
        if k < 4:
            t, rng = "Senior Account Executive", (110000, 125000)
        elif k < 14:
            t, rng = "Account Executive", (85000, 100000)
        else:
            t, rng = "Sales Development Representative", (72000, 82000)
        add(t, "Sales", team, 1, "member", mgr, rng, commission=True, min_age=22, max_age=50)

# ---------- write ----------
with open(OUT / "employees.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(employees[0].keys()))
    w.writeheader()
    w.writerows(employees)

by_id = {e["employee_id"]: e for e in employees}
org = {
    "company": "Blofin (fictional)",
    "financial_year": FY,
    "headcount": len(employees),
    "departments": {},
}
for e in employees:
    d = org["departments"].setdefault(e["department"], {"teams": {}})
    d["teams"].setdefault(e["team"], []).append(e["employee_id"])
with open(OUT / "org_structure.json", "w", encoding="utf-8") as f:
    json.dump(org, f, indent=2)

# Identity attributes the policy engine will read (what the JWT will carry)
users = [
    {"user_id": e["employee_id"], "name": f"{e['first_name']} {e['last_name']}", "email": e["email"],
     "role": e["role"], "level": e["level"], "department": e["department"], "team": e["team"],
     "manager_id": e["manager_id"], "title": e["title"]}
    for e in employees
]
with open(OUT / "users.json", "w", encoding="utf-8") as f:
    json.dump(users, f, indent=2)

from collections import Counter

print(f"Wrote {len(employees)} people")
print(Counter((e["department"], e["role"]) for e in employees))
payroll = sum(e["base_salary_aud"] for e in employees)
print(f"Total base payroll: AUD {payroll:,}  | super: AUD {sum(e['super_aud'] for e in employees):,}")
