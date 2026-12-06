import contextlib
import copy
import datetime
import io
import json
import os
import unittest
from fractions import Fraction
from typing import Any, Dict, List, Optional

from remit_interest_check.checks import evaluate
from remit_interest_check.cli import main
from remit_interest_check.model import InputError, Worksheet, load_worksheet
from remit_interest_check.rules import fmt, reverse_factor, reverse_step, scheduled_upb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def weekdays(year: int, month: int) -> List[str]:
    d = datetime.date(year, month, 1)
    out: List[str] = []
    while d.month == month:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += datetime.timedelta(days=1)
    return out


def sample(name: str) -> Dict[str, Any]:
    with open(os.path.join(ROOT, "samples", name + ".json"), "rb") as fh:
        data: Dict[str, Any] = json.loads(fh.read().decode("utf-8"))
    return data


def build(o: Dict[str, Any]) -> Worksheet:
    return load_worksheet(json.dumps(o).encode("utf-8"))


def lines(o: Dict[str, Any]) -> List[str]:
    return [f.line("x") for f in evaluate(build(o))]


def has(out: List[str], text: str) -> bool:
    return any(text in x for x in out)


def make(investor: str, remit: Optional[str], period: str = "2026-09", prior: str = "300000.00", **more: Any) -> Dict[str, Any]:
    year, mon = int(period[:4]), int(period[5:])
    o: Dict[str, Any] = {
        "investor": investor,
        "loan": {"note_rate": "6.875", "pass_through_rate": "6", "installment": "1970.79", "due_day": 1},
        "month": {"period": period, "prior_actual_upb": prior, "ending_actual_upb": "0.00", "delinquent_installments": 0,
                  "prepaid_installments": 0, "curtailments": []},
        "business_days": weekdays(year, mon),
        "stated": {},
    }
    if remit is not None:
        o["remittance_type"] = remit
    o.update(more)
    return o


def pay(o: Dict[str, Any], date: str, reported: int, **more: Any) -> Dict[str, Any]:
    o["payoff"] = dict({"date": date, "reported_business_day": reported}, **more)
    return o


def run(args: List[str]) -> List[Any]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
    return [code, out.getvalue(), err.getvalue()]


class RemitInterestTests(unittest.TestCase):
    def test_monthly_interest(self) -> None:
        self.assertTrue(has(lines(sample("fannie_aa")), "interest 1500.00 vs stated 1500.00"))
        o = make("fannie", "scheduled_scheduled")
        o["month"]["prior_scheduled_upb"] = "290000.00"
        self.assertTrue(has(lines(o), "interest 1450.00 (not stated)"))
        o = make("fannie", "actual_actual")
        o["month"]["prepaid_installments"] = 3
        self.assertTrue(has(lines(o), "interest 4500.00 (not stated)"))
        o = make("fannie", "scheduled_actual", prior="250000.00")
        o["loan"]["pass_through_rate"] = "5.5"
        o["loan"]["pct_interest"] = "0.5"
        self.assertTrue(has(lines(o), "interest 572.92 (not stated)"))
        o = make("freddie", None)
        o["stated"] = {"interest": "1499.99", "principal": "10.00"}
        out = lines(o)
        self.assertTrue(has(out, "error: interest 1500.00 vs stated 1499.99"))
        self.assertTrue(has(out, "error: principal 300000.00 vs stated 10.00"))
        o["loan"]["pass_through_rate"] = "7"
        self.assertTrue(has(lines(o), "warn: pass_through_rate is above note_rate"))
        with self.assertRaises(InputError):
            build(make("fannie", None))
        with self.assertRaises(InputError):
            build(make("fannie", "scheduled_scheduled"))

    def test_curtailment_same_month(self) -> None:
        out = lines(sample("curtail_error"))
        self.assertTrue(has(out, "error: interest 1500.00 vs stated 1490.00 (it uses the post-curtailment balance"))
        self.assertTrue(has(out, "curtailments of 2000.00 in the month do not change this month's interest"))
        o = sample("curtail_error")
        o["stated"]["interest"] = "1234.56"
        out = lines(o)
        self.assertTrue(has(out, "error: interest 1500.00 vs stated 1234.56"))
        self.assertFalse(has(out, "post-curtailment"))
        o["month"]["curtailments"][0]["date"] = "2026-07-31"
        with self.assertRaises(InputError):
            build(o)

    def test_scheduled_upb_due_first(self) -> None:
        o = make("fannie", "scheduled_scheduled")
        o["month"]["prior_scheduled_upb"] = "300000.00"
        want = {(0, 0): "299747.96", (2, 0): "299239.54", (0, 1): "300000.00", (0, 2): "300250.60"}
        for (delq, pre), text in want.items():
            o["month"]["delinquent_installments"] = delq
            o["month"]["prepaid_installments"] = pre
            self.assertTrue(has(lines(o), "scheduled UPB %s (not stated)" % text), text)
            ws = build(o)
            self.assertEqual(fmt(scheduled_upb(ws.month.prior_scheduled or Fraction(0), ws.loan, delq, pre)), text)
        o["month"]["delinquent_installments"] = 0
        o["month"]["prepaid_installments"] = 0
        o["stated"]["scheduled_upb"] = "300000.00"
        self.assertTrue(has(lines(o), "error: scheduled UPB 299747.96 vs stated 300000.00 (1 forward steps)"))
        self.assertTrue(has(lines(sample("fannie_ss_upb")), "scheduled UPB 299747.96 vs stated 299747.96"))

    def test_scheduled_upb_other_due_day(self) -> None:
        o = make("fannie", "scheduled_scheduled")
        o["loan"]["due_day"] = 15
        o["month"]["prior_scheduled_upb"] = "300000.00"
        want = {(0, 0): "300000.00", (2, 0): "299494.48", (0, 1): "300250.60", (0, 2): "300499.78"}
        for (delq, pre), text in want.items():
            o["month"]["delinquent_installments"] = delq
            o["month"]["prepaid_installments"] = pre
            self.assertTrue(has(lines(o), "scheduled UPB %s (not stated)" % text), text)
        o["stated"]["scheduled_upb"] = "300000.00"
        o["month"]["delinquent_installments"] = 1
        o["month"]["prepaid_installments"] = 0
        self.assertTrue(has(lines(o), "error: scheduled UPB 299747.96 vs stated 300000.00 (1 forward steps)"))
        o = make("freddie", None)
        o["stated"]["scheduled_upb"] = "1.00"
        self.assertTrue(has(lines(o), "warn: scheduled_upb is stated but"))
        o = make("fannie", "scheduled_scheduled")
        o["month"]["prior_scheduled_upb"] = "300000.00"
        o["month"]["delinquent_installments"] = 1
        o["month"]["prepaid_installments"] = 1
        with self.assertRaises(InputError):
            build(o)

    def test_reverse_factor_9dp(self) -> None:
        note = Fraction(6875, 100000)
        self.assertEqual(reverse_factor(note), Fraction(1005729167, 1000000000))
        self.assertNotEqual(reverse_factor(note), 1 + note / 12)
        self.assertEqual(fmt(reverse_step(Fraction(300000), note, Fraction("1970.79"))), "300250.60")
        self.assertEqual(fmt(Fraction(1, 200)), "0.01")
        self.assertEqual(fmt(Fraction(1, 300)), "0.00")
        self.assertEqual(fmt(Fraction(-5, 2)), "-2.50")

    def test_payoff_by_type(self) -> None:
        o = pay(make("fannie", "actual_actual"), "2026-09-17", 14)
        self.assertTrue(has(lines(o), "payoff interest 789.04 (not stated)"))
        o["month"]["delinquent_installments"] = 2
        self.assertTrue(has(lines(o), "payoff interest 3789.04 (not stated)"))
        o["payoff"]["lpi_date"] = "2026-09-10"
        self.assertTrue(has(lines(o), "payoff interest 3345.21 (not stated)"))
        o = pay(make("fannie", "actual_actual"), "2026-09-17", 14)
        o["loan"]["loan_type"] = "fha"
        self.assertTrue(has(lines(o), "payoff interest 1500.00 (not stated)"))
        o = pay(make("fannie", "scheduled_actual"), "2026-09-17", 14)
        self.assertTrue(has(lines(o), "payoff interest 750.00 (not stated)"))
        o = pay(make("fannie", "scheduled_scheduled"), "2026-09-17", 14)
        o["month"]["prior_scheduled_upb"] = "300000.00"
        o["stated"]["payoff_interest"] = "1500.00"
        self.assertTrue(has(lines(o), "payoff interest 1500.00 vs stated 1500.00"))
        o = pay(make("fannie", "scheduled_scheduled"), "2026-09-01", 2)
        o["month"]["prior_scheduled_upb"] = "300000.00"
        out = lines(o)
        self.assertTrue(has(out, "payoff interest 1500.00 (not stated)"))
        self.assertTrue(has(out, "Business Day 1 payoff reported by Business Day 2"))
        o["payoff"]["fannie_ss_exception"] = "apply"
        out = lines(o)
        self.assertTrue(has(out, "payoff interest 0.00 (not stated)"))
        self.assertTrue(has(out, "Business Day 1 exception applied"))
        o = pay(make("fannie", "actual_actual"), "2026-09-17", 3)
        self.assertTrue(has(lines(o), "warn: payoff is on business day 13 but is reported by business day 3"))
        self.assertTrue(has(lines(sample("fannie_payoff_aa")), "payoff interest 789.04 vs stated 789.04"))

    def test_freddie_pdd18(self) -> None:
        out = lines(sample("freddie_pdd18"))
        self.assertTrue(has(out, "exception interest 789.04 vs stated 789.04"))
        self.assertTrue(has(out, "compensating interest 710.96 vs stated 710.96"))
        self.assertTrue(has(out, "draft date 2026-10-16 vs stated 2026-10-16"))
        cases = [("2027-02-28", "168.49"), ("2028-02-29", "119.18"), ("2026-10-31", "20.55")]
        for date, text in cases:
            o = pay(make("freddie", None, period=date[:7]), date, 25, contract_accepted_date="2026-07-01")
            self.assertTrue(has(lines(o), "compensating interest %s (not stated)" % text), date)
        o = pay(make("freddie", None), "2026-09-17", 14, contract_accepted_date="2026-06-30")
        out = lines(o)
        self.assertTrue(has(out, "rule 5, payoff on day 17"))
        self.assertTrue(has(out, "draft date 2026-09-24 (not stated)"))
        self.assertFalse(has(out, "compensating interest"))
        o["stated"]["compensating_interest"] = "710.96"
        self.assertTrue(has(lines(o), "error: compensating interest 0.00 vs stated 710.96 (rule 5 has none)"))
        o = pay(make("freddie", None), "2026-09-17", 14, contract_accepted_date="2026-06-30", freddie_draft_rule="18")
        self.assertTrue(has(lines(o), "compensating interest 710.96 (not stated)"))
        o["stated"] = {"compensating_interest": "700.00", "draft_date": "2026-10-19"}
        out = lines(o)
        self.assertTrue(has(out, "error: compensating interest 710.96 vs stated 700.00"))
        self.assertTrue(has(out, "error: draft date 2026-10-16 vs stated 2026-10-19"))
        self.assertTrue(has(out, "weekdays assumed"))
        with self.assertRaises(InputError):
            build(pay(make("freddie", None), "2026-09-17", 14))

    def test_freddie_bd1_bd2_exception(self) -> None:
        o = pay(make("freddie", None), "2026-09-01", 2, freddie_draft_rule="18")
        out = lines(o)
        self.assertTrue(has(out, "drafted on the 18th of the same month, no compensating interest"))
        self.assertTrue(has(out, "compensating interest 0.00 (not stated)"))
        self.assertTrue(has(out, "draft date 2026-09-18 (not stated)"))
        o = pay(make("freddie", None), "2026-09-02", 2, freddie_draft_rule="18")
        self.assertTrue(has(lines(o), "compensating interest 0.00 (not stated)"))
        o = pay(make("freddie", None), "2026-09-02", 3, freddie_draft_rule="18")
        out = lines(o)
        self.assertTrue(has(out, "exception interest 49.32 (not stated)"))
        self.assertTrue(has(out, "compensating interest 1450.68 (not stated)"))
        self.assertTrue(has(out, "draft date 2026-10-16 (not stated)"))
        o = pay(make("freddie", None, period="2026-08"), "2026-08-01", 2, freddie_draft_rule="18")
        out = lines(o)
        self.assertTrue(has(out, "payoff on day 1, business day none"))
        self.assertTrue(has(out, "compensating interest 1500.00 (not stated)"))
        self.assertTrue(has(out, "draft date 2026-09-18 (not stated)"))
        o = pay(make("freddie", None, period="2026-08"), "2026-08-03", 2, freddie_draft_rule="18")
        out = lines(o)
        self.assertTrue(has(out, "payoff on day 3, business day 1"))
        self.assertTrue(has(out, "compensating interest 0.00 (not stated)"))
        o = pay(make("freddie", None, period="2026-12"), "2026-12-17", 14, freddie_draft_rule="18")
        o["next_business_days"] = weekdays(2027, 1)
        self.assertTrue(has(lines(o), "draft date 2027-01-18 (not stated)"))
        o["next_business_days"] = weekdays(2026, 12)
        with self.assertRaises(InputError):
            build(o)
        self.assertTrue(has(lines(sample("freddie_bd1")), "draft date 2026-09-18 vs stated 2026-09-18"))

    def test_ginnie_full_month(self) -> None:
        for inv in ("ginnie_i", "ginnie_ii"):
            o = pay(make(inv, "scheduled_scheduled", prior="250000.00"), "2026-09-10", 8)
            o["loan"]["pass_through_rate"] = "5.5"
            self.assertTrue(has(lines(o), "payoff interest 1145.83 (not stated)"), inv)
        self.assertTrue(has(lines(sample("ginnie_full_month")), "payoff interest 1145.83 vs stated 1145.83"))
        o = pay(make("ginnie_ii", None, prior="250000.00"), "2026-09-10", 8)
        o["loan"]["pass_through_rate"] = "5.5"
        o["stated"]["payoff_interest"] = "729.17"
        self.assertTrue(has(lines(o), "error: payoff interest 1145.83 vs stated 729.17"))
        o["stated"] = {"draft_date": "2026-10-16"}
        self.assertTrue(has(lines(o), "warn: exception_interest, compensating_interest and draft_date are used for freddie only"))

    def test_cli_exit_codes(self) -> None:
        def path(n: str) -> str:
            return os.path.join(ROOT, "samples", n + ".json")

        code, out, err = run([path("fannie_aa")])
        self.assertEqual((code, err), (0, ""))
        want = path("fannie_aa") + " monthly-interest info: interest 1500.00 vs stated 1500.00" + chr(10)
        self.assertIn(want, out)
        self.assertTrue(out.endswith("files: 1, errors: 0, warnings: 0" + chr(10)))
        code, out, err = run([path("curtail_error"), path("fannie_aa")])
        self.assertEqual(code, 1)
        self.assertTrue(out.endswith("files: 2, errors: 1, warnings: 0" + chr(10)))
        self.assertTrue(out.startswith(path("curtail_error") + " monthly-interest info:"))
        code, out, err = run([path("float")])
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("error: ") and "a float literal is not allowed" in err)
        for args in ([], [""], ["--bogus"], [path("fannie_aa"), "--x"]):
            code, out, err = run(args)
            self.assertEqual((code, out, err), (2, "", "error: expected one or more worksheet files" + chr(10)))
        code, out, err = run([path("missing")])
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.endswith("cannot read file" + chr(10)))
        bad: List[Any] = [
            {"investor": "fannie"},
            dict(sample("fannie_aa"), extra=1),
            dict(sample("fannie_aa"), investor="other"),
            dict(sample("fannie_aa"), business_days=["2026-08-31", "2026-08-01"]),
            dict(sample("fannie_aa"), business_days=["2026-09-01"]),
            dict(sample("fannie_aa"), business_days=["2026-08-xx"]),
        ]
        o = copy.deepcopy(sample("fannie_aa"))
        o["loan"]["installment"] = 1896.2
        bad.append(o)
        o = copy.deepcopy(sample("fannie_aa"))
        o["loan"]["note_rate"] = "100.5"
        bad.append(o)
        o = copy.deepcopy(sample("fannie_aa"))
        o["month"]["period"] = "2026-13"
        bad.append(o)
        for b in bad:
            with self.assertRaises(InputError):
                build(b)
        for data in (b"", b"[]", b"{", b"NaN", bytes([255]), b" " * 1000001):
            with self.assertRaises(InputError):
                load_worksheet(data)
