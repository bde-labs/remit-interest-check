import datetime
import json
import string
from fractions import Fraction
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

MAX_BYTES = 1000000
INVESTORS = ("fannie", "freddie", "ginnie_i", "ginnie_ii")
REMIT_TYPES = ("actual_actual", "scheduled_actual", "scheduled_scheduled")
LOAN_TYPES = ("conventional", "fha", "section_184")
DRAFT_RULES = ("5", "18")
SS_MODES = ("info", "apply")


class InputError(Exception):
    pass


class Finding(NamedTuple):
    check: str
    severity: str
    message: str

    def line(self, name: str) -> str:
        return "%s %s %s: %s" % (name, self.check, self.severity, self.message)


class Loan(NamedTuple):
    note_rate: Fraction
    pass_rate: Fraction
    installment: Fraction
    due_day: int
    pct: Fraction
    kind: str


class Curtailment(NamedTuple):
    date: datetime.date
    amount: Fraction


class Month(NamedTuple):
    year: int
    month: int
    prior_actual: Fraction
    prior_scheduled: Optional[Fraction]
    ending_actual: Fraction
    delinquent: int
    prepaid: int
    curtailments: List[Curtailment]


class Payoff(NamedTuple):
    date: datetime.date
    reported_bd: int
    accepted: Optional[datetime.date]
    rule: Optional[str]
    lpi: Optional[datetime.date]
    ss_mode: str


class Stated(NamedTuple):
    principal: Optional[Fraction]
    interest: Optional[Fraction]
    scheduled_upb: Optional[Fraction]
    payoff_interest: Optional[Fraction]
    exception_interest: Optional[Fraction]
    compensating_interest: Optional[Fraction]
    draft_date: Optional[datetime.date]


class Worksheet(NamedTuple):
    investor: str
    remit: Optional[str]
    loan: Loan
    month: Month
    payoff: Optional[Payoff]
    business_days: List[datetime.date]
    next_business_days: List[datetime.date]
    stated: Stated


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def _no_const(text: str) -> Any:
    raise InputError("invalid JSON constant " + text)


def show(text: str) -> str:
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in text)[:40]


def obj(x: Any, what: str, req: List[str], opt: List[str]) -> Dict[str, Any]:
    if not isinstance(x, dict):
        raise InputError("%s must be an object" % what)
    for k in x:
        if k not in req and k not in opt:
            raise InputError("%s: unknown key %s" % (what, show(str(k))))
    for k in req:
        if k not in x:
            raise InputError("%s: missing key %s" % (what, k))
    return x


def text(x: Any, what: str, allowed: Tuple[str, ...]) -> str:
    if not isinstance(x, str) or x not in allowed:
        raise InputError("%s must be one of %s" % (what, ", ".join(allowed)))
    return x


def whole(x: Any, what: str, low: int, high: int) -> int:
    if isinstance(x, bool) or not isinstance(x, int) or x < low or x > high:
        raise InputError("%s must be a whole number from %d to %d" % (what, low, high))
    return x


def decimal(x: Any, what: str, places: int, zero: bool, high: int) -> Fraction:
    if not isinstance(x, str):
        raise InputError("%s must be a decimal string" % what)
    parts = x.split(".")
    ok = 1 <= len(parts) <= 2 and all(p != "" and all(c in string.digits for c in p) for p in parts)
    if not ok or len(parts[0]) > 12 or (len(parts) == 2 and len(parts[1]) > places):
        raise InputError("%s must be a non-negative decimal string with at most %d decimals" % (what, places))
    value = Fraction(x)
    if value == 0 and not zero:
        raise InputError("%s must be greater than 0" % what)
    if value > high:
        raise InputError("%s must not be more than %d" % (what, high))
    return value


def money(x: Any, what: str, zero: bool = True) -> Fraction:
    return decimal(x, what, 2, zero, 10 ** 12)


def percent(x: Any, what: str) -> Fraction:
    return decimal(x, what, 6, False, 100)


def day(x: Any, what: str) -> datetime.date:
    ok = isinstance(x, str) and len(x) == 10 and x[4] == "-" and x[7] == "-"
    ok = ok and all(c in string.digits for c in x[:4] + x[5:7] + x[8:])
    if not ok:
        raise InputError("%s must be a date written YYYY-MM-DD" % what)
    try:
        return datetime.date(int(x[:4]), int(x[5:7]), int(x[8:]))
    except ValueError:
        raise InputError("%s is not a real date" % what)


def opt_money(o: Dict[str, Any], key: str) -> Optional[Fraction]:
    return money(o[key], "stated." + key) if key in o else None


def parse_loan(x: Any) -> Loan:
    o = obj(x, "loan", ["note_rate", "pass_through_rate", "installment", "due_day"], ["pct_interest", "loan_type"])
    pct = decimal(o.get("pct_interest", "1"), "loan.pct_interest", 6, False, 1)
    return Loan(percent(o["note_rate"], "loan.note_rate") / 100, percent(o["pass_through_rate"], "loan.pass_through_rate") / 100,
                money(o["installment"], "loan.installment", False), whole(o["due_day"], "loan.due_day", 1, 31), pct,
                text(o.get("loan_type", "conventional"), "loan.loan_type", LOAN_TYPES))


def parse_month(x: Any) -> Month:
    o = obj(x, "month", ["period", "prior_actual_upb", "ending_actual_upb", "delinquent_installments", "prepaid_installments", "curtailments"], ["prior_scheduled_upb"])
    p = o["period"]
    ok = isinstance(p, str) and len(p) == 7 and p[4] == "-" and all(c in string.digits for c in p[:4] + p[5:])
    if not ok or not 1 <= int(p[5:]) <= 12 or int(p[:4]) < 2000:
        raise InputError("month.period must be written YYYY-MM")
    year, mon = int(p[:4]), int(p[5:])
    delinquent = whole(o["delinquent_installments"], "month.delinquent_installments", 0, 24)
    prepaid = whole(o["prepaid_installments"], "month.prepaid_installments", 0, 24)
    if delinquent and prepaid:
        raise InputError("month: delinquent_installments and prepaid_installments cannot both be above 0")
    raw = o["curtailments"]
    if not isinstance(raw, list) or len(raw) > 31:
        raise InputError("month.curtailments must be a list of at most 31 entries")
    cur: List[Curtailment] = []
    for i, c in enumerate(raw):
        co = obj(c, "curtailments[%d]" % i, ["date", "amount"], [])
        d = day(co["date"], "curtailments[%d].date" % i)
        if (d.year, d.month) != (year, mon):
            raise InputError("curtailments[%d].date is outside month.period" % i)
        cur.append(Curtailment(d, money(co["amount"], "curtailments[%d].amount" % i, False)))
    sched = money(o["prior_scheduled_upb"], "month.prior_scheduled_upb", False) if "prior_scheduled_upb" in o else None
    return Month(year, mon, money(o["prior_actual_upb"], "month.prior_actual_upb", False), sched,
                 money(o["ending_actual_upb"], "month.ending_actual_upb"), delinquent, prepaid, cur)


def parse_payoff(x: Any, m: Month) -> Payoff:
    o = obj(x, "payoff", ["date", "reported_business_day"], ["contract_accepted_date", "freddie_draft_rule", "lpi_date", "fannie_ss_exception"])
    d = day(o["date"], "payoff.date")
    if (d.year, d.month) != (m.year, m.month):
        raise InputError("payoff.date is outside month.period")
    lpi = day(o["lpi_date"], "payoff.lpi_date") if "lpi_date" in o else None
    if lpi is not None and lpi >= d:
        raise InputError("payoff.lpi_date must be before payoff.date")
    acc = day(o["contract_accepted_date"], "payoff.contract_accepted_date") if "contract_accepted_date" in o else None
    rule = text(o["freddie_draft_rule"], "payoff.freddie_draft_rule", DRAFT_RULES) if "freddie_draft_rule" in o else None
    return Payoff(d, whole(o["reported_business_day"], "payoff.reported_business_day", 1, 31), acc, rule, lpi,
                  text(o.get("fannie_ss_exception", "info"), "payoff.fannie_ss_exception", SS_MODES))


def parse_days(x: Any, what: str, year: int, mon: int) -> List[datetime.date]:
    if not isinstance(x, list) or len(x) > 31:
        raise InputError("%s must be a list of at most 31 dates" % what)
    out = [day(d, "%s entry" % what) for d in x]
    if any((d.year, d.month) != (year, mon) for d in out):
        raise InputError("%s has a date outside the month it covers" % what)
    if any(a >= b for a, b in zip(out, out[1:])):
        raise InputError("%s must be in ascending order without repeats" % what)
    return out


def parse_stated(x: Any) -> Stated:
    o = obj(x, "stated", [], ["principal", "interest", "scheduled_upb", "payoff_interest", "exception_interest", "compensating_interest", "draft_date"])
    draft = day(o["draft_date"], "stated.draft_date") if "draft_date" in o else None
    return Stated(opt_money(o, "principal"), opt_money(o, "interest"), opt_money(o, "scheduled_upb"), opt_money(o, "payoff_interest"),
                  opt_money(o, "exception_interest"), opt_money(o, "compensating_interest"), draft)


def load_worksheet(data: bytes) -> Worksheet:
    if len(data) > MAX_BYTES:
        raise InputError("file is larger than %d bytes" % MAX_BYTES)
    try:
        raw = json.loads(data.decode("utf-8"), parse_float=_no_float, parse_constant=_no_const)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise InputError("not valid UTF-8 JSON")
    o = obj(raw, "worksheet", ["investor", "loan", "month", "business_days", "stated"], ["remittance_type", "payoff", "next_business_days"])
    investor = text(o["investor"], "investor", INVESTORS)
    remit = text(o["remittance_type"], "remittance_type", REMIT_TYPES) if "remittance_type" in o else None
    if investor == "fannie" and remit is None:
        raise InputError("remittance_type is required for fannie")
    loan = parse_loan(o["loan"])
    month = parse_month(o["month"])
    if investor == "fannie" and remit == "scheduled_scheduled" and month.prior_scheduled is None:
        raise InputError("month.prior_scheduled_upb is required for scheduled_scheduled")
    payoff = parse_payoff(o["payoff"], month) if "payoff" in o else None
    ny, nm = (month.year + 1, 1) if month.month == 12 else (month.year, month.month + 1)
    days = parse_days(o["business_days"], "business_days", month.year, month.month)
    nxt = parse_days(o.get("next_business_days", []), "next_business_days", ny, nm)
    if payoff is not None and investor == "freddie" and payoff.rule is None and payoff.accepted is None:
        raise InputError("payoff: contract_accepted_date or freddie_draft_rule is required for freddie")
    return Worksheet(investor, remit, loan, month, payoff, days, nxt, parse_stated(o["stated"]))
