import datetime
from fractions import Fraction
from typing import List, Optional

from .model import Finding, Worksheet
from .rules import (ZERO, cents, fmt, freddie, freddie_rule, monthly_interest, post_curtailment, scheduled_upb, step_count,
                    business_day_number)


def money_line(check: str, label: str, expected: Fraction, stated: Optional[Fraction], hint: str = "") -> Finding:
    if stated is None:
        return Finding(check, "info", "%s %s (not stated)" % (label, fmt(expected)))
    if cents(expected) == stated:
        return Finding(check, "info", "%s %s vs stated %s" % (label, fmt(expected), fmt(stated)))
    return Finding(check, "error", "%s %s vs stated %s%s" % (label, fmt(expected), fmt(stated), hint))


def date_line(check: str, label: str, expected: Optional[datetime.date], stated: Optional[datetime.date]) -> Finding:
    if expected is None:
        return Finding(check, "warn", "%s cannot be worked out: the business day lists are too short" % label)
    if stated is None:
        return Finding(check, "info", "%s %s (not stated)" % (label, expected.isoformat()))
    if stated == expected:
        return Finding(check, "info", "%s %s vs stated %s" % (label, expected.isoformat(), stated.isoformat()))
    return Finding(check, "error", "%s %s vs stated %s" % (label, expected.isoformat(), stated.isoformat()))


def is_ss(ws: Worksheet) -> bool:
    return ws.investor == "fannie" and ws.remit == "scheduled_scheduled"


def monthly(ws: Worksheet) -> List[Finding]:
    name = "monthly-interest"
    out: List[Finding] = []
    m, loan, st = ws.month, ws.loan, ws.stated
    if loan.pass_rate > loan.note_rate:
        out.append(Finding(name, "warn", "pass_through_rate is above note_rate"))
    base = m.prior_scheduled if is_ss(ws) and m.prior_scheduled is not None else m.prior_actual
    mult = max(1, m.prepaid) if ws.investor == "fannie" and ws.remit == "actual_actual" else 1
    if ws.payoff is None:
        expected = monthly_interest(base, loan.pass_rate, loan.pct, mult)
        hint = ""
        if m.curtailments:
            total = sum((c.amount for c in m.curtailments), ZERO)
            out.append(Finding(name, "info", "curtailments of %s in the month do not change this month's interest" % fmt(total)))
            alt = monthly_interest(post_curtailment(base, [c.amount for c in m.curtailments]), loan.pass_rate, loan.pct, mult)
            if st.interest is not None and st.interest == cents(alt) and cents(alt) != cents(expected):
                hint = " (it uses the post-curtailment balance; a curtailment changes next month, not this month)"
        out.append(money_line(name, "interest", expected, st.interest, hint))
    elif st.interest is not None:
        out.append(Finding(name, "info", "interest is not rechecked in a payoff month; see payoff-interest"))
    if st.principal is not None:
        if is_ss(ws):
            out.append(Finding(name, "info", "principal is not rechecked for scheduled_scheduled; see scheduled-upb"))
        else:
            out.append(money_line(name, "principal", m.prior_actual - m.ending_actual, st.principal))
    if ws.payoff is not None and m.ending_actual != 0:
        out.append(Finding(name, "warn", "ending_actual_upb is %s, not 0, in a payoff month" % fmt(m.ending_actual)))
    return out


def scheduled(ws: Worksheet) -> List[Finding]:
    name = "scheduled-upb"
    m, loan, st = ws.month, ws.loan, ws.stated
    if not is_ss(ws):
        if st.scheduled_upb is not None:
            return [Finding(name, "warn", "scheduled_upb is stated but the remittance type is not scheduled_scheduled")]
        return []
    if ws.payoff is not None:
        return [Finding(name, "info", "scheduled UPB is not checked in a payoff month")]
    assert m.prior_scheduled is not None
    steps = step_count(loan.due_day, m.delinquent, m.prepaid)
    value = scheduled_upb(m.prior_scheduled, loan, m.delinquent, m.prepaid)
    kind = "forward" if steps >= 0 else "reverse"
    return [money_line(name, "scheduled UPB", value, st.scheduled_upb, " (%d %s steps)" % (abs(steps), kind)),
            Finding(name, "info", "%d %s steps from %s, due day %d" % (abs(steps), kind, fmt(m.prior_scheduled), loan.due_day))]


def payoff(ws: Worksheet) -> List[Finding]:
    name = "payoff-interest"
    p = ws.payoff
    if p is None or ws.investor == "freddie":
        return []
    m, loan, st = ws.month, ws.loan, ws.stated
    rate, pct = loan.pass_rate, loan.pct
    out: List[Finding] = []
    bd = business_day_number(p.date, ws.business_days)
    if bd is not None and p.reported_bd < bd:
        out.append(Finding(name, "warn", "payoff is on business day %d but is reported by business day %d" % (bd, p.reported_bd)))
    if ws.investor == "fannie" and ws.remit == "actual_actual":
        if loan.kind != "conventional":
            months = m.delinquent + 1
            amount = monthly_interest(m.prior_actual, rate, pct, months)
            out.append(Finding(name, "info", "%s loan: %d whole months at the pass-through rate" % (loan.kind, months)))
        else:
            start = p.lpi if p.lpi is not None else datetime.date(p.date.year, p.date.month, 1)
            days = (p.date - start).days
            amount = monthly_interest(m.prior_actual, rate, pct, m.delinquent) + m.prior_actual * rate / 365 * pct * days
            out.append(Finding(name, "info", "%d full delinquent months and %d days from %s to the day before payoff" % (m.delinquent, days, start.isoformat())))
    elif ws.investor == "fannie" and ws.remit == "scheduled_actual":
        amount = m.prior_actual * rate / 24 * pct
        out.append(Finding(name, "info", "half a month on the prior UPB"))
    elif ws.investor == "fannie":
        assert m.prior_scheduled is not None
        amount = monthly_interest(m.prior_scheduled, rate, pct)
        if bd == 1 and p.reported_bd <= 2:
            if p.ss_mode == "apply":
                amount = m.prior_scheduled * rate / 365 * pct * (p.date.day - 1)
                out.append(Finding(name, "info", "Business Day 1 exception applied: actual days from the 1st to the day before payoff"))
            else:
                out.append(Finding(name, "info", "Business Day 1 payoff reported by Business Day 2: the Guide wording is unclear; full month used, set fannie_ss_exception to apply for actual days"))
    else:
        amount = monthly_interest(m.prior_actual, rate, pct)
        out.append(Finding(name, "info", "full month on the prior RPB at the security rate"))
    out.append(money_line(name, "payoff interest", amount, st.payoff_interest))
    return out


def pdd18(ws: Worksheet) -> List[Finding]:
    name = "freddie-pdd18"
    p, st = ws.payoff, ws.stated
    if ws.investor != "freddie":
        if st.exception_interest is not None or st.compensating_interest is not None or st.draft_date is not None:
            return [Finding(name, "warn", "exception_interest, compensating_interest and draft_date are used for freddie only")]
        return []
    if p is None:
        return []
    out: List[Finding] = []
    if st.payoff_interest is not None:
        out.append(Finding(name, "warn", "payoff_interest is not used for freddie; use exception_interest and compensating_interest"))
    rule = freddie_rule(p.accepted, p.rule)
    bd = business_day_number(p.date, ws.business_days)
    r = freddie(ws.month.prior_actual, ws.loan.pass_rate, ws.loan.pct, rule, p.date, bd, p.reported_bd, ws.business_days, ws.next_business_days)
    out.append(Finding(name, "info", "rule %s, payoff on day %d, business day %s, reported by business day %d" % (rule, p.date.day, "none" if bd is None else str(bd), p.reported_bd)))
    out.append(money_line(name, "exception interest", r.exception, st.exception_interest))
    if rule == "18":
        if r.exception_case:
            out.append(Finding(name, "info", "payoff on Business Day 1 or 2 and reported by Business Day 2: drafted on the 18th of the same month, no compensating interest"))
        out.append(money_line(name, "compensating interest", r.compensating, st.compensating_interest))
        if r.assumed_weekdays:
            out.append(Finding(name, "info", "next_business_days not supplied; weekdays assumed for the 18th"))
    elif st.compensating_interest is not None:
        out.append(money_line(name, "compensating interest", ZERO, st.compensating_interest, " (rule 5 has none)"))
    out.append(date_line(name, "draft date", r.draft, st.draft_date))
    return out


def evaluate(ws: Worksheet) -> List[Finding]:
    return monthly(ws) + scheduled(ws) + payoff(ws) + pdd18(ws)
