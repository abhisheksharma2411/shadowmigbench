"""The dual store, and the divergence check written as SQL.

A shadow rollout puts the candidate's state in its own tables beside the
legacy's. The comparison is then a query, and writing it as one is worth doing
for two reasons: it is how an operator would actually run this, and stating the
contract twice -- once in Python, once in SQL -- gives something to check the
implementation against.

The two schemas are deliberately not alike. ``legacy_accounts`` stores integer
minor units under the names the old system used; ``candidate_accounts`` stores
the same facts under different names, because a migration that did not change
the schema would not need a shadow rollout. The abstraction is expressed as a
pair of views, and everything downstream compares the views.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DSN = os.environ.get(
    "SHADOWMIG_DSN",
    "postgresql://shadowmig:shadowmig@localhost:55433/shadowmig",
)

SCHEMA = """
DROP VIEW IF EXISTS legacy_observable, candidate_observable;
DROP TABLE IF EXISTS legacy_accounts, candidate_accounts, applied_commands;

CREATE TABLE legacy_accounts (
    order_id      text PRIMARY KEY,
    authorized    bigint NOT NULL,
    captured      bigint NOT NULL,
    refunded      bigint NOT NULL,
    charged_back  bigint NOT NULL,
    fees          bigint NOT NULL,
    status        text   NOT NULL,
    applied_at    integer NOT NULL
);

-- The candidate's own schema: different names, a different status encoding,
-- and the net figure materialised rather than derived.
CREATE TABLE candidate_accounts (
    order_ref         text PRIMARY KEY,
    auth_minor        bigint NOT NULL,
    settled_minor     bigint NOT NULL,
    returned_minor    bigint NOT NULL,
    reversed_minor    bigint NOT NULL,
    commission_minor  bigint NOT NULL,
    net_minor         bigint NOT NULL,
    state_code        integer NOT NULL,
    internal_id       text,
    applied_at        integer NOT NULL
);

-- Which commands each side has applied, so the checker can tell a key that is
-- behind from one that disagrees.
CREATE TABLE applied_commands (
    side      text    NOT NULL,
    order_id  text    NOT NULL,
    seq       integer NOT NULL,
    at        integer NOT NULL,
    PRIMARY KEY (side, seq)
);

-- The abstraction, as a pair of views. Every comparison is between these and
-- never between the tables, which is what lets the candidate own its schema.
CREATE VIEW legacy_observable AS
SELECT order_id,
       authorized, captured, refunded, charged_back, fees,
       captured - refunded - charged_back - fees AS net,
       status
FROM legacy_accounts;

CREATE VIEW candidate_observable AS
SELECT order_ref AS order_id,
       auth_minor       AS authorized,
       settled_minor    AS captured,
       returned_minor   AS refunded,
       reversed_minor   AS charged_back,
       commission_minor AS fees,
       net_minor        AS net,
       CASE state_code
           WHEN 0 THEN 'none'    WHEN 1 THEN 'authorized'
           WHEN 2 THEN 'part_captured' WHEN 3 THEN 'captured'
           WHEN 4 THEN 'refunded' WHEN 5 THEN 'charged_back'
           WHEN 6 THEN 'expired'  ELSE 'unknown'
       END AS status
FROM candidate_accounts;
"""

STATUS_CODE = {
    "none": 0, "authorized": 1, "part_captured": 2, "captured": 3,
    "refunded": 4, "charged_back": 5, "expired": 6,
}

#: Comparison through the abstraction, with no timing rule: every row where the
#: two views differ, whether or not the candidate has caught up.
#:
#: Note what this is *not*. It is not the naive diff a shadow deployment
#: performs, which compares raw state -- and that comparison cannot be written
#: here at all, because the two tables share no column names. Needing the
#: abstraction merely to express the query is itself part of the argument. As
#: a comparator it sits between the naive diff and the contract, and isolates
#: what the abstraction buys from what the convergence rule buys.
ABSTRACTION_ONLY_SQL = """
SELECT COALESCE(l.order_id, c.order_id) AS order_id
FROM legacy_observable l
FULL OUTER JOIN candidate_observable c USING (order_id)
WHERE l.order_id IS NULL OR c.order_id IS NULL
   OR (l.authorized, l.captured, l.refunded, l.charged_back, l.fees, l.net, l.status)
    IS DISTINCT FROM
      (c.authorized, c.captured, c.refunded, c.charged_back, c.fees, c.net, c.status)
ORDER BY 1;
"""

#: The contract. Three verdicts, decided by whether the candidate has caught
#: up on that key and, if not, how long it has been behind.
CONTRACT_SQL = """
WITH progress AS (
    SELECT order_id,
           max(at) FILTER (WHERE side = 'legacy')    AS legacy_at,
           max(at) FILTER (WHERE side = 'candidate') AS candidate_at
    FROM applied_commands
    GROUP BY order_id
),
differing AS (
    SELECT COALESCE(l.order_id, c.order_id) AS order_id
    FROM legacy_observable l
    FULL OUTER JOIN candidate_observable c USING (order_id)
    WHERE l.order_id IS NULL OR c.order_id IS NULL
       OR (l.authorized, l.captured, l.refunded, l.charged_back, l.fees, l.net, l.status)
        IS DISTINCT FROM
          (c.authorized, c.captured, c.refunded, c.charged_back, c.fees, c.net, c.status)
)
SELECT d.order_id,
       CASE
           -- No commands on either side: both are caught up by definition, so
           -- a difference here is the candidate disagreeing about state it
           -- inherited rather than about anything it processed. The first
           -- version treated a missing progress row as "infinitely behind"
           -- and reported the whole pre-cutover population as lagging.
           WHEN p.legacy_at IS NULL
               THEN 'divergent'
           WHEN p.candidate_at IS NOT NULL AND p.candidate_at >= p.legacy_at
               THEN 'divergent'
           WHEN %(now)s - p.legacy_at <= %(bound)s
               THEN 'undetermined'
           ELSE 'lagging'
       END AS verdict
FROM differing d
LEFT JOIN progress p USING (order_id)
ORDER BY 1;
"""


@dataclass
class DualStore:
    """Create the schemas, load a snapshot, run the two comparisons."""

    dsn: str = DSN

    def _connect(self):
        import psycopg

        return psycopg.connect(self.dsn)

    def available(self) -> bool:
        try:
            with self._connect():
                return True
        except Exception:                       # noqa: BLE001
            return False

    def reset(self) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(SCHEMA)
            conn.commit()

    def load(self, legacy, candidate, applied: list[tuple[str, str, int, int]],
             at: int) -> None:
        """Write both sides' current state and each side's progress."""
        lo, co = legacy.observable(), candidate.observable()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE legacy_accounts, candidate_accounts, applied_commands")
            with cur.copy(
                "COPY legacy_accounts (order_id, authorized, captured, refunded, "
                "charged_back, fees, status, applied_at) FROM STDIN"
            ) as cp:
                for order, v in lo.values.items():
                    cp.write_row((order, v["authorized"], v["captured"], v["refunded"],
                                  v["charged_back"], v["fees"], v["status"], at))
            with cur.copy(
                "COPY candidate_accounts (order_ref, auth_minor, settled_minor, "
                "returned_minor, reversed_minor, commission_minor, net_minor, "
                "state_code, internal_id, applied_at) FROM STDIN"
            ) as cp:
                for order, v in co.values.items():
                    cp.write_row((order, v["authorized"], v["captured"], v["refunded"],
                                  v["charged_back"], v["fees"], v["net"],
                                  STATUS_CODE.get(v["status"], 7),
                                  v.get("internal_id"), at))
            with cur.copy(
                "COPY applied_commands (side, order_id, seq, at) FROM STDIN"
            ) as cp:
                for side, order, seq, t in applied:
                    cp.write_row((side, order, seq, t))
            conn.commit()

    def abstraction_only(self) -> list[str]:
        """Differences through the abstraction, ignoring whether it converged."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(ABSTRACTION_ONLY_SQL)
            return [r[0] for r in cur.fetchall()]

    def contract(self, *, now: int, bound: int) -> dict[str, str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(CONTRACT_SQL, {"now": now, "bound": bound})
            return {r[0]: r[1] for r in cur.fetchall()}
