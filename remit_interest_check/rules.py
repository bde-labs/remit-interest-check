"""Remittance arithmetic restated from public agency pages, with exact fractions.

Sources (restated, not quoted): Fannie Mae Investor Reporting Manual (Apr 8, 2026) "Calculating Scheduled UPB";
Fannie Mae Servicing Guide F-1-20 (03/11/2026); Freddie Mac Payoff Draft Date 18 FAQ and Bulletins 2025-14 and 2026-11;
Ginnie Mae MBS Guide Chapter 15. The Freddie Guide text (8303) was not reachable; rules are dated by source.
"""
import datetime
from fractions import Fraction
from typing import List, NamedTuple, Optional

from .model import Loan

ZERO = Fraction(0)
HALF = Fraction(1, 2)
PDD18_START = datetime.date(2026, 7, 1)


def round_to(x: Fraction, places: int) -> Fraction:
    unit = Fraction(10) ** places
    return Fraction((x * unit + HALF).__floor__(), 1) / unit


def cents(x: Fraction) -> Fraction:
    return round_to(x, 2)


def fmt(x: Fraction) -> str:
    n = int(cents(x) * 100)
    sign = "-" if n < 0 else ""
    return "%s%d.%02d" % (sign, abs(n) // 100, abs(n) % 100)


def monthly_interest(base: Fraction, rate: Fraction, pct: Fraction, months: int = 1) -> Fraction:
    return base * rate / 12 * pct * months


def post_curtailment(base: Fraction, amounts: List[Fraction]) -> Fraction:
    return base - sum(amounts, ZERO)


def forward_step(upb: Fraction, note: Fraction, installment: Fraction) -> Fraction:
    interest = cents(upb * note / 12)
    return upb - (installment - interest)


def reverse_factor(note: Fraction) -> Fraction:
    return 1 + round_to(note / 12, 9)


def reverse_step(upb: Fraction, note: Fraction, installment: Fraction) -> Fraction:
    return cents((upb + installment) / reverse_factor(note))


def step_count(due_day: int, delinquent: int, prepaid: int) -> int:
    """Positive: forward steps. Negative: reverse steps."""
    if due_day == 1:
        if prepaid:
            return 0 if prepaid == 1 else -(prepaid - 1)
        return delinquent + 1
    return -prepaid if prepaid else delinquent


def scheduled_upb(start: Fraction, loan: Loan, delinquent: int, prepaid: int) -> Fraction:
    n = step_count(loan.due_day, delinquent, prepaid)
    upb = start
    for _ in range(abs(n)):
        upb = forward_step(upb, loan.note_rate, loan.installment) if n > 0 else reverse_step(upb, loan.note_rate, loan.installment)
    return upb


def business_day_number(d: datetime.date, days: List[datetime.date]) -> Optional[int]:
    return days.index(d) + 1 if d in days else None


def prior_business_day(d: datetime.date, days: List[datetime.date]) -> datetime.date:
    """The date itself when it is a business date, else the latest earlier one (weekdays when no list is given)."""
    if not days:
        while d.weekday() >= 5:
            d = d - datetime.timedelta(days=1)
        return d
    if d in days:
        return d
    earlier = [x for x in days if x < d]
    return earlier[-1] if earlier else d


def eighteenth(year: int, month: int, days: List[datetime.date]) -> datetime.date:
    return prior_business_day(datetime.date(year, month, 18), days)


def next_month(year: int, month: int) -> List[int]:
    return [year + 1, 1] if month == 12 else [year, month + 1]


def nth_business_day_after(d: datetime.date, n: int, days: List[datetime.date], later: List[datetime.date]) -> Optional[datetime.date]:
    after = [x for x in days + later if x > d]
    return after[n - 1] if len(after) >= n else None


class Pdd(NamedTuple):
    rule: str
    monthly: Fraction
    exception: Fraction
    compensating: Fraction
    exception_case: bool
    draft: Optional[datetime.date]
    assumed_weekdays: bool


def freddie_rule(accepted: Optional[datetime.date], forced: Optional[str]) -> str:
    if forced is not None:
        return forced
    return "18" if accepted is not None and accepted >= PDD18_START else "5"


def freddie(upb: Fraction, rate: Fraction, pct: Fraction, rule: str, pay: datetime.date, bd: Optional[int], reported: int,
            days: List[datetime.date], later: List[datetime.date]) -> Pdd:
    monthly = cents(upb * rate / 12 * pct)
    exception = cents(upb * rate / 365 * pct * (pay.day - 1))
    if rule == "5":
        return Pdd(rule, monthly, exception, ZERO, False, nth_business_day_after(pay, 5, days, later), False)
    early = bd is not None and bd <= 2 and reported <= 2
    if early:
        return Pdd(rule, monthly, exception, ZERO, True, eighteenth(pay.year, pay.month, days), False)
    y, m = next_month(pay.year, pay.month)
    return Pdd(rule, monthly, exception, monthly - exception, False, eighteenth(y, m, later), not later)
