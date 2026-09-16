"""E9 -- the worked instance, run rather than described.

The paper opens with one order: authorised, captured in two parts, partly
refunded, and the fee the reference charges for it. Those figures are
arithmetic over the reference implementation's own fee rate and rounding rule,
and every one of them was typed into the paragraph. The rounding rule is the
paper's own example of where a reimplementation drifts, so getting its
arithmetic from memory rather than from the code would be a poor joke.

This runs the sequence through the reference and through the candidate that
overwrites captures instead of accumulating them, and writes out what each
ends up with.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import OverwritingCapture
from shadowmig.service import (AUTHORIZE, CAPTURE, FEE_BP, REFUND,
                               LegacyLedger, fee_on)
from shadowmig.model import Command

AUTHORIZED = 49900
PART = 24950
REFUND_AMOUNT = 5000
KEY = "worked-instance"


def sequence() -> list[Command]:
    return [
        Command(seq=1, at=0, kind=AUTHORIZE, key=KEY,
                payload={"amount": AUTHORIZED}),
        Command(seq=2, at=10, kind=CAPTURE, key=KEY, payload={"amount": PART}),
        Command(seq=3, at=20, kind=CAPTURE, key=KEY, payload={"amount": PART}),
        Command(seq=4, at=30, kind=REFUND, key=KEY,
                payload={"amount": REFUND_AMOUNT}),
    ]


def run(cls) -> tuple[dict, list[dict]]:
    """Final observable, and the state after every command.

    The intermediate states matter as much as the last one: the difference the
    paragraph describes appears at the second capture and the two
    implementations disagree about the status from there on.
    """
    impl = cls()
    trace = []
    for c in sequence():
        impl.apply(c)
        row = impl.observable().values[KEY]
        trace.append({"after": c.kind, **{k: row[k] for k in sorted(row)}})
    row = impl.observable().values[KEY]
    return {k: row[k] for k in sorted(row)}, trace


def main() -> None:
    reference, reference_trace = run(LegacyLedger)
    overwriting, overwriting_trace = run(OverwritingCapture)
    differing = sorted(k for k in reference
                       if reference[k] != overwriting.get(k))

    write("e9_worked_instance.json", {
        "config": {"authorized": AUTHORIZED, "part": PART, "refund": REFUND_AMOUNT,
                   "captures": 2},
        "reference": reference,
        "reference_trace": reference_trace,
        "overwriting_capture": overwriting,
        "overwriting_trace": overwriting_trace,
        "headline": {
            "authorized_dollars": AUTHORIZED / 100,
            "part_dollars": PART / 100,
            "reference_captured_dollars": reference["captured"] / 100,
            "candidate_captured_dollars": overwriting["captured"] / 100,
            "reference_fee_dollars": reference["fees"] / 100,
            "candidate_fee_dollars": overwriting["fees"] / 100,
            # The unrounded fee on one part-capture, which is the figure the
            # paper quotes to show where the rounding rule bites.
            "fee_basis_points": FEE_BP,
            "unrounded_fee_on_a_part": PART * FEE_BP / 10_000 / 100,
            "fee_on_a_part_dollars": fee_on(PART) / 100,
            "reference_status": reference["status"],
            "candidate_status": overwriting["status"],
            "fields_that_differ": differing,
            # The fee is charged per capture, not on the total. Computing it
            # on the total gives 14.47 and the reference charges 14.48, which
            # is the drift the paper warns about, in the paper's own example.
            "fee_if_charged_on_the_total": round(
                AUTHORIZED * FEE_BP / 10_000) / 100,
        },
    })


if __name__ == "__main__":
    main()
