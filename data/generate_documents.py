"""Generate Blofin's company documents with access labels (deterministic).

Run after generate_employees.py:  python data/generate_documents.py
Writes data/documents/<area>/<doc_id>.md

Each document starts with YAML front matter. `access` is a list of clauses:
a reader is allowed if they match ANY clause; inside a clause ALL conditions
must match. Conditions: all_staff, department, team, level_min, roles, users.

FICTIONAL DATA: all content is synthetic.
"""
import csv
import random
from collections import defaultdict
from pathlib import Path

import yaml

random.seed(7)
ROOT = Path(__file__).parent
DOCS = ROOT / "documents"
E = list(csv.DictReader(open(ROOT / "structured" / "employees.csv", encoding="utf-8")))
NOTICE = "> Fictional company data created for a portfolio project. Not real records.\n"


def who(title_prefix):
    e = next(x for x in E if x["title"].startswith(title_prefix))
    return f"{e['first_name']} {e['last_name']}"


def name(e):
    return f"{e['first_name']} {e['last_name']}"


OWNER, CEO, MD = who("Owner"), who("Chief Executive"), who("Managing Director")
CHAIR, HR_HEAD, HR_MGR = who("Chair"), who("Head of People"), who("HR Manager")
CTO, SALES_HEAD = who("Head of Technology"), who("Head of Sales")
TECH_TEAMS = ["Trading Platform", "Market Data & Infrastructure", "Security & Risk Engineering", "Data & AI"]
SALES_TEAMS = ["Institutional Sales", "Retail & Partnerships"]
mgr_of = {e["team"]: name(e) for e in E if e["role"] == "manager"}

ALL = [{"all_staff": True}]
EXEC_UP = [{"level_min": 5}]
BOARD_UP = [{"level_min": 4}]


def dept(d, level_min=None):
    c = {"department": d}
    if level_min:
        c["level_min"] = level_min
    return c


def write(area, doc_id, title, access, classification, owner, body, effective="2026-07-01", version="1.0"):
    meta = {"doc_id": doc_id, "title": title, "department": area.capitalize() if area != "hr" else "HR",
            "classification": classification, "owner": owner, "effective_date": effective,
            "version": version, "access": access}
    path = DOCS / area / f"{doc_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n\n" + f"# {title}\n\n" + NOTICE + "\n"
                    + body.strip() + "\n", encoding="utf-8")


def aud(x):
    return f"AUD {int(x):,}"


# =====================================================================
# COMPANY-WIDE
# =====================================================================
heads = {d: who(p) for d, p in [("HR", "Head of People"), ("Technical", "Head of Technology"), ("Sales", "Head of Sales")]}
write("company", "C-01", "Company Overview", ALL, "internal", CEO, f"""
## About Blofin
Blofin Pty Ltd is an Australian digital-asset and derivatives trading company founded in March 2014 by {OWNER}.
Headquarters: Level 18, Sydney CBD NSW 2000. Second office: Melbourne CBD VIC 3000.
Blofin holds an Australian Financial Services Licence (AFSL) and is registered with AUSTRAC as a
digital currency exchange provider. Financial year runs 1 July – 30 June.

## Leadership
| Role | Name |
|---|---|
| Owner & Founder | {OWNER} |
| Chief Executive Officer | {CEO} |
| Managing Director | {MD} |
| Chair of the Board | {CHAIR} |
| Head of People & Culture | {HR_HEAD} |
| Head of Technology (CTO) | {CTO} |
| Head of Sales | {SALES_HEAD} |

## Structure
- **People & Culture (HR):** 10 staff led by {HR_HEAD}; HR Manager {HR_MGR}.
- **Technology:** 45 staff in four teams: {', '.join(f"{t} (manager {mgr_of[t]})" for t in TECH_TEAMS)}.
- **Sales:** 43 staff in two teams: {', '.join(f"{t} (manager {mgr_of[t]})" for t in SALES_TEAMS)}.
- **Board of Directors:** 10 directors chaired by {CHAIR}.

## Values
Integrity first · Client outcomes over volume · Security by default · Own the result · Respect for every colleague.
""")

write("company", "C-02", "IT Acceptable Use Policy", ALL, "internal", CTO, """
1. Company devices and accounts are for business use; limited personal use is allowed if it does not breach this policy.
2. Multi-factor authentication (MFA) is mandatory on all company systems. Passwords must be at least 14 characters and are never shared.
3. Client data, trading data and personal information must only be stored in approved systems (Google Workspace, the CRM, the trading platform). Personal cloud storage and USB drives are prohibited.
4. Generative AI: only the internal Blofin AI Assistant may be used with company information. Do not paste client, trading or personal data into public AI tools.
5. Report lost devices, phishing or suspected incidents to security@blofin.example within 30 minutes.
6. Monitoring: use of company systems is logged for security and compliance purposes, consistent with the Privacy Act 1988 and the Workplace Surveillance Act 2005 (NSW).
7. Breaches may lead to disciplinary action under the Code of Conduct (HR-02).
""")

write("company", "C-03", "Office Hours and Public Holidays FY2026-27", ALL, "internal", HR_MGR, """
## Office hours
Core hours 10:00–15:00 local time, Monday to Friday. Trading-floor and on-call roles follow published rosters.
The Sydney office is open 07:00–19:00; Melbourne 07:30–18:30.

## Public holidays observed (FY2026-27)
| Date | Holiday | Office |
|---|---|---|
| Mon 5 Oct 2026 | Labour Day | Sydney (NSW) |
| Tue 3 Nov 2026 | Melbourne Cup Day | Melbourne (VIC) |
| Fri 25 Dec 2026 | Christmas Day | Both |
| Mon 28 Dec 2026 | Boxing Day (substitute) | Both |
| Fri 1 Jan 2027 | New Year's Day | Both |
| Tue 26 Jan 2027 | Australia Day | Both |
| Mon 8 Mar 2027 | Labour Day | Melbourne (VIC) |
| Fri 26 Mar 2027 – Mon 29 Mar 2027 | Easter | Both |
| Sun 25 Apr 2027 | Anzac Day | Both |
| Mon 14 Jun 2027 | King's Birthday | Both |

The office closes from 24 Dec 2026 to 1 Jan 2027; staff use annual leave for the non-holiday days unless rostered on.
""")

rows = "\n".join(f"| {name(e)} | {e['title']} | {e['team']} | {e['office']} | {e['email']} | {e['work_phone']} |"
                 for e in E if e["department"] in ("HR", "Technical", "Sales", "Executive") and e["role"] != "owner")
write("company", "C-04", "Staff Directory", ALL, "internal", HR_MGR, f"""
Work contact details only. Personal details, pay and leave are held by People & Culture and are not part of this directory.

| Name | Title | Team | Office | Email | Phone |
|---|---|---|---|---|---|
{rows}
""")

# =====================================================================
# HR
# =====================================================================
write("hr", "HR-01", "Leave Policy", ALL, "internal", HR_HEAD, """
This policy applies to all permanent employees and meets or exceeds the National Employment Standards (NES) under the Fair Work Act 2009.

## Annual leave
- Full-time employees accrue **4 weeks (20 days)** of paid annual leave per year; part-time employees accrue pro rata.
- Blofin grants **1 additional "Blofin Day"** each year (total 21 days for full-time staff).
- Balances above **30 days** must be reduced through an agreed leave plan within 3 months.
- Annual leave loading of 17.5% is **not** paid; it is included in salaries.

## Personal / carer's leave
- **10 days** paid per year, accruing progressively and carrying over year to year.
- A medical certificate or statutory declaration is required for absences of **more than 2 consecutive days**.

## Compassionate leave
2 days paid per occasion (NES), extended to **5 days** by Blofin for an immediate family member.

## Family and domestic violence leave
**10 days** paid per 12 months, available in full from day one (NES). Requests are confidential and handled only by People & Culture.

## Long service leave
- NSW employees: 8.67 weeks after 10 years (Long Service Leave Act 1955 NSW).
- VIC employees: 1/60th of continuous service; may be taken after 7 years (Long Service Leave Act 2018 VIC).

## Community service and jury duty
Paid make-up pay for jury duty up to 10 days. Emergency services volunteers receive unpaid leave plus 5 paid days.

## How to apply
Submit leave in Employment Hero at least **2 weeks** in advance (4 weeks for leave longer than 10 days). Your manager approves; HR is notified automatically.
""")

write("hr", "HR-02", "Code of Conduct", ALL, "internal", HR_HEAD, """
## Standards
All employees, directors and contractors must act honestly, avoid conflicts of interest, protect confidential information and treat colleagues with respect.

## Personal trading
Employees must not trade digital assets or derivatives on any platform using non-public information. All personal trading accounts must be declared to Compliance within 10 business days of joining, and a **30-day minimum holding period** applies.

## Gifts and entertainment
Gifts above **AUD 150** must be declared in the gifts register. Gifts above **AUD 500** require approval from the Head of department.

## Anti-discrimination and harassment
Blofin has zero tolerance for discrimination, bullying, sexual harassment and victimisation, consistent with the Sex Discrimination Act 1984 (Cth) and the positive duty under the Respect@Work amendments.

## Speaking up
Concerns can be raised with your manager, People & Culture, or confidentially under the Whistleblower Policy (HR-07).

## Consequences
Breaches may result in counselling, a formal warning, or termination of employment, following the process in HR-07.
""")

bands = [("HR Officer / Payroll / Talent", "L1", 78000, 98000), ("HR Manager", "L2", 128000, 140000),
         ("Head of People & Culture", "L3", 180000, 195000), ("Graduate Software Engineer", "L1", 85000, 92000),
         ("Software / QA / DevOps Engineer", "L1", 105000, 160000), ("Senior Software Engineer", "L1", 155000, 185000),
         ("Staff Engineer", "L1", 190000, 210000), ("Engineering Manager", "L2", 195000, 222000),
         ("Head of Technology (CTO)", "L3", 285000, 315000), ("Sales Development Representative", "L1", 72000, 82000),
         ("Account Executive", "L1", 85000, 100000), ("Senior Account Executive", "L1", 110000, 125000),
         ("Sales Manager", "L2", 160000, 182000), ("Head of Sales", "L3", 240000, 270000)]
band_rows = "\n".join(f"| {r} | {l} | {aud(a)} | {aud(b)} |" for r, l, a, b in bands)
write("hr", "HR-03", "Remuneration Policy and Salary Bands FY2026-27",
      [dept("HR"), {"level_min": 2}], "confidential", HR_HEAD, f"""
## Principles
Blofin targets the **60th percentile** of the Australian financial-services technology market. Pay is reviewed annually on **1 September**, effective 1 July, based on performance (HR-04) and market data.

## Superannuation
Superannuation Guarantee of **12%** of ordinary time earnings is paid on top of base salary to the employee's chosen fund (or the default fund, AustralianSuper). Salary sacrifice is available.

## Salary bands (base salary, excluding super)
| Role | Level | Minimum | Maximum |
|---|---|---|---|
{band_rows}

## Variable pay
- Annual bonus targets range from 5% (L1 HR) to 60% (CEO) of base salary, paid in September.
- Sales commission is governed by the Commission Plan (S-02).

## Approvals
Offers within band: Head of department. Offers above band maximum: CEO. Executive pay: Owner (see E-03).
""")

write("hr", "HR-04", "Performance Review Process", ALL, "internal", HR_MGR, """
## Cycle
- **Goal setting:** July (start of financial year), 3–5 goals agreed with your manager in Employment Hero.
- **Mid-year check-in:** January.
- **Annual review:** August; ratings calibrated by department heads; outcomes communicated by 1 September.

## Rating scale
5 Outstanding · 4 Exceeds expectations · 3 Fully meets · 2 Partially meets · 1 Does not meet.

## Outcomes
Ratings inform salary review and bonus. A rating of 1 or 2 triggers a **Performance Improvement Plan (PIP)** of 6–12 weeks with documented support.

## Confidentiality
Individual ratings are visible only to the employee, their manager chain and People & Culture.
""")

write("hr", "HR-05", "Parental Leave Policy", ALL, "internal", HR_HEAD, """
- Employees with 12 months' service may take up to **12 months unpaid parental leave** and request a further 12 months (NES).
- **Blofin paid parental leave:** 16 weeks at full pay for the primary carer and 4 weeks for the secondary carer, after 6 months' service.
- This is in addition to the Australian Government **Paid Parental Leave** scheme (up to 24 weeks at the national minimum wage from 1 July 2026), paid by Blofin on behalf of Services Australia.
- Superannuation continues to be paid on both Blofin and government parental leave pay.
- Return-to-work: flexible arrangements available for 12 months after returning.
""")

write("hr", "HR-06", "Work Health and Safety Policy", ALL, "internal", who("WHS"), """
Blofin complies with the Work Health and Safety Act 2011 (NSW) and the Occupational Health and Safety Act 2004 (VIC).

- **Hazard and incident reporting:** report within 24 hours via the WHS form; serious incidents immediately to the WHS & Wellbeing Officer.
- **Psychosocial safety:** workload, on-call fatigue and trading-hours stress are managed as psychosocial hazards. Maximum of 2 consecutive weeks on call.
- **Ergonomics:** every employee receives a workstation assessment and AUD 600 home-office allowance.
- **Employee Assistance Program (EAP):** free, confidential counselling via Converge, 24/7 on 1300 687 327.
- **First aid and fire wardens** are listed on each office floor.
""")

write("hr", "HR-07", "Grievance, Disciplinary and Whistleblower Policy", ALL, "internal", HR_HEAD, """
## Grievances
Raise informally with your manager first. If unresolved within 10 business days, lodge a formal grievance with People & Culture.

## Disciplinary process
Procedural fairness applies: allegation in writing, opportunity to respond with a support person, decision, right of review. Outcomes: counselling, first warning, final warning, termination. Serious misconduct (fraud, insider trading, violence) may result in summary dismissal.

## Whistleblowing
Protected disclosures under Part 9.4AAA of the Corporations Act 2001 may be made to the Whistleblower Protection Officer ({hr}), the Chair of the Board ({chair}), or anonymously via the external hotline. Retaliation is a serious breach.
""".format(hr=HR_HEAD, chair=CHAIR))

write("hr", "HR-08", "Recruitment and Headcount Plan FY2026-27",
      [dept("HR"), {"level_min": 3}], "confidential", HR_HEAD, f"""
## Approved headcount
| Department | Current | Approved FY27 | Net new roles |
|---|---|---|---|
| People & Culture | 10 | 11 | +1 Learning & Development Partner |
| Technology | 45 | 50 | +3 Data & AI engineers, +2 SRE |
| Sales | 43 | 46 | +3 Account Executives (Institutional) |

## Budget
Total recruitment budget: **AUD 420,000** (agency fees capped at 15%). Graduate intake: 4 engineers starting February 2027.

## Open requisitions
- REQ-2701 Senior ML Engineer, Data & AI, AUD 175,000–190,000 (hiring manager {mgr_of['Data & AI']})
- REQ-2702 Site Reliability Engineer x2, Market Data & Infrastructure (hiring manager {mgr_of['Market Data & Infrastructure']})
- REQ-2703 Account Executive x3, Institutional Sales (hiring manager {mgr_of['Institutional Sales']})
""")

members = [e for e in E if e["role"] == "member"]
c1, c2 = random.sample(members, 2)
write("hr", "HR-09", "Employee Relations Case Register (Restricted)",
      [{"department": "HR", "level_min": 2}, {"level_min": 5}], "restricted", HR_HEAD, f"""
Access is limited to the Head of People & Culture, the HR Manager, the CEO, the Managing Director and the Owner.

| Case | Employee | Team | Matter | Status |
|---|---|---|---|---|
| ER-2026-014 | {name(c1)} | {c1['team']} | Performance Improvement Plan (rating 2, FY26) | Open, review 30 Jan 2027 |
| ER-2026-019 | {name(c2)} | {c2['team']} | Formal grievance about workload allocation | Mediation scheduled |
| ER-2026-021 | Withheld | Sales | Gifts register breach (undeclared AUD 900 gift) | First written warning issued |
""")

# =====================================================================
# SALES
# =====================================================================
SALES = [dept("Sales"), {"level_min": 4}]
write("sales", "S-01", "Sales Playbook", SALES, "internal", SALES_HEAD, """
## Segments
- **Institutional Sales:** hedge funds, family offices, proprietary trading firms and corporates. Minimum relationship size AUD 5m annual volume.
- **Retail & Partnerships:** high-net-worth retail clients, introducing brokers and fintech partners.

## Sales stages (CRM: HubSpot)
Lead → Qualified → Discovery → Proposal → KYC/Onboarding → Funded → Active.
A deal may not move to **Funded** until Compliance signs off KYC (S-03).

## Rules of engagement
- Never give personal financial advice; Blofin provides general advice only under its AFSL. Include the General Advice Warning in every client proposal.
- Do not promise returns, guaranteed spreads or fee waivers outside the Fee Schedule (S-04).
- Log every client interaction in HubSpot within 24 hours.
- Client ownership disputes are decided by the Head of Sales.
""")

write("sales", "S-02", "Sales Commission Plan FY2026-27", SALES, "confidential", SALES_HEAD, """
## Eligibility
All Sales staff with `commission_eligible = true`. Commission is paid **quarterly**, one month after quarter end, and is subject to PAYG withholding and superannuation.

## Rates (on net trading revenue from accounts you own)
| Role | Rate up to target | Rate above target (accelerator) |
|---|---|---|
| Sales Development Representative | AUD 400 per qualified meeting | AUD 600 per meeting |
| Account Executive | 6% | 9% |
| Senior Account Executive | 7% | 10% |
| Sales Manager | 1.5% of team revenue | 2.5% of team revenue |

## Caps and clawback
Commission is capped at **150% of base salary** per year. Revenue from accounts closed within 90 days due to KYC failure is clawed back.

## Individual targets
Individual quarterly targets and payouts are confidential to the employee, their manager and the Head of Sales.
""")

write("sales", "S-03", "Client Onboarding, KYC and AML/CTF Procedure", [dept("Sales"), dept("Technical", 2), {"level_min": 4}],
      "internal", SALES_HEAD, """
Blofin is a reporting entity under the Anti-Money Laundering and Counter-Terrorism Financing Act 2006 (Cth).

1. **Identify:** collect full name, date of birth and residential address; verify with two Category A documents or electronic verification (greenID).
2. **Corporate clients:** verify ABN/ACN via ASIC, identify beneficial owners holding 25% or more.
3. **Screening:** PEP and sanctions screening (DFAT Consolidated List) before funding.
4. **Risk rating:** Low / Medium / High. High-risk clients require Enhanced Due Diligence and approval by the AML/CTF Compliance Officer.
5. **Reporting:** suspicious matters are reported to AUSTRAC within 3 business days (24 hours for terrorism financing); threshold transactions of AUD 10,000 or more in cash are reported within 10 business days.
6. **Tipping off is a criminal offence:** never tell a client that a report has been made.
""")

write("sales", "S-04", "Pricing and Fee Schedule", ALL, "internal", SALES_HEAD, """
| Product | Retail fee | Institutional fee |
|---|---|---|
| Spot trading (maker / taker) | 0.10% / 0.20% | 0.02% / 0.05% |
| Perpetual futures (maker / taker) | 0.02% / 0.06% | 0.00% / 0.03% |
| AUD deposits (PayID, bank transfer) | Free | Free |
| AUD withdrawals | AUD 2.50 | Free |
| OTC desk (orders over AUD 100,000) | n/a | Spread from 0.15% |

Fee discounts beyond these rates require written approval from the Head of Sales; discounts over 50% require CEO approval.
""")

for t in SALES_TEAMS:
    pass
targets = {"Institutional Sales": (14_500_000, 11_900_000), "Retail & Partnerships": (6_200_000, 5_480_000)}
write("sales", "S-05", "Sales Targets and Pipeline Q2 FY2026-27",
      [{"department": "Sales", "level_min": 2}, {"level_min": 4}], "confidential", SALES_HEAD, "\n".join(
          ["| Team | Manager | Q2 revenue target | Revenue to date (30 Nov) | Weighted pipeline |", "|---|---|---|---|---|"] +
          [f"| {t} | {mgr_of[t]} | {aud(a)} | {aud(b)} | {aud(a * 0.62)} |" for t, (a, b) in targets.items()]) + """

Company Q2 revenue target: AUD 20,700,000. Forecast attainment: 96%.
Top risk: two institutional clients delaying funding pending enhanced due diligence.
""")

ACCOUNTS = {
    "Institutional Sales": [("Harbourline Capital (fictional)", "Hedge fund", 3_200_000, "Low"),
                            ("Southern Cross Prop Trading (fictional)", "Prop trading", 2_750_000, "Medium"),
                            ("Kestrel Family Office (fictional)", "Family office", 1_900_000, "High"),
                            ("Redgum Treasury Services (fictional)", "Corporate", 1_150_000, "Low")],
    "Retail & Partnerships": [("CoinNest Introducing Broker (fictional)", "Introducing broker", 980_000, "Medium"),
                              ("PayWave Fintech Partnership (fictional)", "Fintech partner", 760_000, "Low"),
                              ("Top 50 HNW retail cohort", "Retail HNW", 1_340_000, "Medium")],
}
for i, (t, accts) in enumerate(ACCOUNTS.items(), start=6):
    owners = [e for e in E if e["team"] == t and e["role"] == "member"]
    rows = "\n".join(f"| {a} | {seg} | {aud(rev)} | {risk} | {name(random.choice(owners))} |" for a, seg, rev, risk in accts)
    write("sales", f"S-0{i}", f"Key Accounts: {t}",
          [{"team": t}, {"department": "Sales", "level_min": 3}, {"level_min": 4}], "confidential", mgr_of[t], f"""
Key accounts managed by the {t} team (manager: {mgr_of[t]}). Client details are confidential to this team.

| Account | Segment | FY27 YTD revenue | AML risk rating | Account owner |
|---|---|---|---|---|
{rows}
""")

# =====================================================================
# TECHNICAL
# =====================================================================
TECH = [dept("Technical"), {"level_min": 4}]
write("technical", "T-01", "Engineering Handbook", TECH, "internal", CTO, """
## Stack
Python 3.12 and Go for services, TypeScript/React for web, PostgreSQL, Redis, Kafka, deployed on AWS (ap-southeast-2, Sydney) with ECS Fargate and Terraform.

## Ways of working
- Trunk-based development; pull requests need **2 approvals**, one from a code owner.
- All code must pass unit tests, SAST (Semgrep) and dependency scanning before merge.
- Production deploys: Tuesday–Thursday, 10:00–15:00 AEST/AEDT only. **No deploys during the change freeze 18 Dec 2026 – 5 Jan 2027.**
- Every service has an owner team, a runbook and SLOs.

## Teams
Trading Platform · Market Data & Infrastructure · Security & Risk Engineering · Data & AI.
""")

write("technical", "T-02", "Incident Response Runbook", TECH, "internal", mgr_of["Security & Risk Engineering"], """
## Severity
| Sev | Definition | Response | Update cadence |
|---|---|---|---|
| SEV1 | Trading halted, funds at risk, or data breach | 15 min, 24/7 | Every 30 min |
| SEV2 | Major degradation (latency over 500 ms p99, partial outage) | 30 min | Hourly |
| SEV3 | Minor issue, workaround exists | Next business day | Daily |

## Steps
1. Page the on-call engineer via PagerDuty; declare an incident in #inc-<date>.
2. Assign Incident Commander, Communications Lead and Scribe.
3. Stabilise first (roll back, fail over, halt matching engine if funds are at risk).
4. SEV1 data breaches: notify the CTO immediately. Under the Notifiable Data Breaches scheme (Privacy Act 1988), assess within **30 days** and notify the OAIC and affected individuals if serious harm is likely.
5. Blameless post-incident review within 5 business days.
""")

write("technical", "T-03", "Information Security Policy", ALL, "internal", CTO, """
- Aligned to the **ASD Essential Eight** (Maturity Level 2 target) and ISO/IEC 27001.
- Least-privilege access; access reviews every quarter; leavers' access revoked within 1 hour of termination.
- Production access only through SSO with hardware security keys and just-in-time elevation (max 4 hours).
- Customer data is encrypted at rest (AWS KMS) and in transit (TLS 1.2+). Data stays in Australian AWS regions.
- Secrets live in AWS Secrets Manager; never in code, tickets or chat.
- Report suspected incidents to security@blofin.example.
""")

write("technical", "T-04", "Trading Platform Architecture Overview", TECH, "internal", mgr_of["Trading Platform"], """
- **Matching engine:** Go, in-memory order book, single-writer per market; p99 match latency target 2 ms.
- **Order gateway:** REST and WebSocket APIs behind AWS ALB; rate limited per API key.
- **Market data:** Kafka topics per market, normalised by the Market Data team; 99.95% availability SLO.
- **Wallet & custody:** cold storage via a qualified custodian; hot-wallet limit AUD 2,000,000.
- **Risk engine:** real-time margin and liquidation checks owned by Security & Risk Engineering.
- **Data platform:** Snowflake + dbt for reporting; the Data & AI team owns ML models (fraud detection, churn).
- **DR:** warm standby in ap-southeast-4 (Melbourne); RPO 5 minutes, RTO 1 hour.
""")

write("technical", "T-05", "On-call Policy and Allowances", TECH, "internal", CTO, """
- Each team runs a weekly primary/secondary on-call rotation; no one is on call more than **2 consecutive weeks** (see HR-06).
- On-call allowance: **AUD 350 per week** (primary) and **AUD 175 per week** (secondary), plus **AUD 120 per hour** for call-outs outside 08:00–20:00, with a minimum of 1 hour.
- After a call-out past midnight, the engineer may start at 11:00 the next day.
- Allowances are paid through payroll in the following fortnight and attract superannuation.
""")

write("technical", "T-06", "Technology Roadmap and Budget FY2026-27",
      [{"department": "Technical", "level_min": 2}, {"level_min": 4}], "confidential", CTO, f"""
## Budget
Total technology budget FY27: **AUD 9,850,000** (people AUD 7,420,000; AWS AUD 1,380,000; licences and tools AUD 650,000; security programme AUD 400,000).

## Roadmap
| Quarter | Initiative | Owner team |
|---|---|---|
| Q1 | Migrate matching engine to new order-book design | Trading Platform ({mgr_of['Trading Platform']}) |
| Q2 | Essential Eight ML2 certification, hardware keys for all staff | Security & Risk Engineering ({mgr_of['Security & Risk Engineering']}) |
| Q3 | Real-time fraud model v2, internal AI assistant | Data & AI ({mgr_of['Data & AI']}) |
| Q4 | Melbourne DR failover test, Kafka upgrade | Market Data & Infrastructure ({mgr_of['Market Data & Infrastructure']}) |
""")

write("technical", "T-07", "Security Vulnerability Register (Restricted)",
      [{"team": "Security & Risk Engineering"}, {"department": "Technical", "level_min": 3}, {"level_min": 5}],
      "restricted", mgr_of["Security & Risk Engineering"], """
| ID | Finding | Severity | Status | Due |
|---|---|---|---|---|
| VULN-118 | Order-gateway WebSocket endpoint lacks per-connection message rate limit | High | Fix in progress | 15 Dec 2026 |
| VULN-121 | Legacy admin console still accepts SMS MFA | Medium | Scheduled | 31 Jan 2027 |
| VULN-124 | Outdated OpenSSL in market-data replay tool (not internet-facing) | Low | Accepted risk | 30 Jun 2027 |
""")

# =====================================================================
# EXECUTIVE / BOARD
# =====================================================================
write("executive", "E-01", "Board Meeting Minutes: 18 November 2026", BOARD_UP, "confidential", CHAIR, f"""
**Present:** {CHAIR} (Chair), all directors, {CEO} (CEO), {MD} (MD). **Apologies:** none.

1. **FY26 audited results** approved (see E-05).
2. **Strategy:** Board endorsed the plan to apply for a New Zealand FSP registration in FY28.
3. **Risk:** VULN-118 noted as the highest open technology risk; CTO to report closure at the February meeting.
4. **AML/CTF:** independent review found no material deficiencies; two recommendations to close by March 2027.
5. **People:** Board approved FY27 headcount growth of 9 roles (HR-08).
6. **Next meeting:** 17 February 2027.
""")

write("executive", "E-02", "Strategic Plan FY2027-2029", BOARD_UP, "confidential", CEO, """
## Goals by FY2029
- Net revenue **AUD 120m** (FY26: AUD 78.4m).
- Institutional share of revenue from 58% to **70%**.
- Enter New Zealand (FY28) and Singapore (FY29, subject to MAS licensing).
- Maintain zero material regulatory findings.

## Pillars
1. Institutional-grade execution and OTC desk expansion.
2. Security and compliance as a differentiator.
3. AI-enabled operations (fraud detection, internal AI assistant).
4. Talent: keep regretted attrition below 8%.
""")

exec_rows = "\n".join(
    f"| {name(e)} | {e['title']} | {aud(e['base_salary_aud'] or e['director_fee_aud'])} | {e['bonus_target_pct']}% |"
    for e in E if e["role"] in ("executive", "board"))
write("executive", "E-03", "Executive and Board Remuneration FY2026-27", [{"roles": ["owner", "executive"]}],
      "restricted", OWNER, f"""
Approved by the Owner on 30 June 2026. Board director fees are paid quarterly; executive salaries fortnightly plus 12% superannuation.

| Name | Position | Base salary / director fee | Bonus target |
|---|---|---|---|
{exec_rows}
""")

write("executive", "E-04", "Owner Matters: Dividends and Shareholding (Owner Only)", [{"roles": ["owner"]}],
      "restricted", OWNER, f"""
- Shareholding: {OWNER} holds 100% of ordinary shares in Blofin Pty Ltd.
- FY26 fully franked dividend declared: **AUD 6,500,000**, paid 30 September 2026.
- Succession: in-principle discussions about a 10% employee share plan; no decision made.
- Personal guarantee on the AUD 15,000,000 banking facility remains in place until June 2027.
""")

write("executive", "E-05", "FY2025-26 Financial Results Summary", BOARD_UP, "confidential", MD, """
| Metric | FY26 | FY25 |
|---|---|---|
| Net revenue | AUD 78.4m | AUD 64.1m |
| Operating expenses | AUD 49.6m | AUD 44.0m |
| EBITDA | AUD 28.8m | AUD 20.1m |
| Net profit after tax | AUD 18.9m | AUD 12.7m |
| Registered clients | 214,000 | 171,000 |
| Institutional clients | 312 | 245 |

Auditor: independent Big Four firm; unqualified opinion issued 22 September 2026.
""")

count = defaultdict(int)
for p in DOCS.rglob("*.md"):
    count[p.parent.name] += 1
print(dict(count), "total", sum(count.values()))
