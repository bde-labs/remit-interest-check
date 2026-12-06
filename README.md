# remit-interest-check

Recompute the monthly pass-through interest, Fannie Mae scheduled UPB and payoff-month interest on a made-up agency remittance worksheet and flag every stated figure that does not match.

[![Checks](https://github.com/bde-labs/remit-interest-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/remit-interest-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/remit-interest-check remit-interest-check worksheet.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/remit-interest-check
remit-interest-check worksheet.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/remit-interest-check.git && cd remit-interest-check
python3 -B -m remit_interest_check samples/curtail_error.json
python3 -B -m remit_interest_check samples/fannie_aa.json
bash check
```

Output of `python3 -B -m remit_interest_check samples/curtail_error.json` (exit code 1):

```text
samples/curtail_error.json monthly-interest info: curtailments of 2000.00 in the month do not change this month's interest
samples/curtail_error.json monthly-interest error: interest 1500.00 vs stated 1490.00 (it uses the post-curtailment balance; a curtailment changes next month, not this month)
samples/curtail_error.json monthly-interest info: principal 2200.00 vs stated 2200.00
files: 1, errors: 1, warnings: 0
```

An offline engineering checker for **made-up** agency mortgage remittance worksheets. It is not accounting, financial or legal advice. It redoes the monthly pass-through interest, the Fannie Mae scheduled UPB, the payoff-month interest of Fannie Mae, Freddie Mac and Ginnie Mae loans and the Freddie Mac Payoff Draft Date 18 compensating interest, and flags a stated number that does not match. The formulas are restated, not copied, from public agency sources: Fannie Mae Investor Reporting Manual (Apr 8, 2026) and Servicing Guide F-1-20 (03/11/2026); Freddie Mac Payoff Draft Date 18 FAQ (reviewed Nov 27, 2026) and Bulletins 2025-14 (Oct 8, 2025) and 2026-11 (Aug 12, 2026); Ginnie Mae MBS Guide Chapter 15 (reviewed Nov 27, 2026). The Freddie Mac Guide section text (8303) was not reachable. Python 3 standard library only, no network, no files written. All arithmetic uses exact fractions.

## Use

    python3 -B -m remit_interest_check WORKSHEET [WORKSHEET ...]
    bash check

Each file is one JSON worksheet (see `samples/`). Money is a decimal string with up to 2 decimals; rates are percent strings with up to 6 decimals (`"6.875"` is 6.875 percent). A float literal, an unknown key or a bad date exits 2. Output is one line per finding, `<file> <check-id> <severity>: <expected> vs <stated>`, then `files: N, errors: X, warnings: W`. Exit 0 with no `error`, 1 with at least one, 2 for bad input or usage. A stated value that is absent prints the computed value with `(not stated)`. Money is rounded half up to the cent.

## Checks

- `monthly-interest`: interest = prior UPB x pass-through rate / 12 x pct_interest. The prior UPB is the actual UPB, except Fannie scheduled_scheduled which uses the scheduled UPB. Fannie actual_actual with k prepaid installments multiplies by k. A curtailment dated in the month never changes this month's interest; a stated interest that equals the post-curtailment figure is an `error`. Principal is prior less ending actual UPB. Not rechecked in a payoff month or for scheduled_scheduled.
- `scheduled-upb` (Fannie scheduled_scheduled): forward step = UPB less (installment less the interest UPB x note rate / 12 rounded to cents). Reverse step = (UPB + installment) / (1 + note rate / 12 rounded to 9 decimals), rounded to cents. Due on the 1st: current 1 forward step, delinquent d gives d + 1, prepaid 1 gives none, prepaid p gives p - 1 reverse steps. Other due days: current none, delinquent d gives d, prepaid p gives p reverse steps.
- `payoff-interest`: Fannie actual_actual = delinquent full months x UPB x rate / 12 plus days from the LPI date (default the 1st) to the day before payoff x UPB x rate / 365; FHA and Section 184 loans use delinquent + 1 whole months. Scheduled_actual = UPB x rate / 24. Scheduled_scheduled = UPB x rate / 12, with the Business Day 1 payoff reported by Business Day 2 exception reported as `info` and switched on with `fannie_ss_exception` set to `apply` (actual days). Ginnie I and II = a full month on the prior RPB at the security rate.
- `freddie-pdd18`: rule 18 when `freddie_draft_rule` says so, else when the contract was accepted on or after 2026-07-01; otherwise rule 5. Rule 18: exception interest = UPB x rate / 365 x days from the 1st to the day before payoff; compensating = monthly less exception; drafted on the 18th of the next month, or the prior business day. A payoff on Business Day 1 or 2 reported by Business Day 2 is drafted on the 18th of the same month with no compensating interest. Rule 5: exception interest only, drafted on the 5th business day after payoff.

## Open facts and the choices made here

The /365 divisor in Freddie 8303.1, the 8303.5 late draft fee, whether the Fannie scheduled_scheduled exception needs Business Day 1 only, whether forward steps round interest to cents and Ginnie Chapter 17 cut-offs are not checked. Here forward step interest rounds to cents, a payoff dated on a non-business day has no business day number, and a month with no `next_business_days` list assumes weekdays. Fixtures carry the holidays. Out of scope: payoff statements, pool factors, escrow, modifications, transfer notices, guaranty fees, biweekly loans, HMBS and private-label caps.


## Contributing

Bug reports and rule corrections are welcome. Open an issue at https://github.com/bde-labs/remit-interest-check/issues, or start a
thread at https://github.com/bde-labs/remit-interest-check/discussions. Run `bash check` before you send a change; it must exit 0.
