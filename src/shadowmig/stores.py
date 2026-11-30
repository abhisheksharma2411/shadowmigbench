"""The two schemas, and the contract's verdict rules written as SQL.

Both implementations' state is held in one PostgreSQL 16.4 instance, in two
tables with deliberately different column names and status encodings; the
abstraction is a pair of views. This is a co-located design: it is not two
independent stores.

Each account row carries ``position``, the ``seq`` of the last command on that
key the row reflects, written in the same transaction as the state. A single
SQL statement reads one MVCC snapshot, so the contract query sees every row's
state together with its own position and the progress log consistently. That
is assumption (A4) of :mod:`shadowmig.shadow`, and it holds here only because
both sides are in one database. Independent stores would need coordinated
checkpoints, versioned state, or another way of obtaining both sides at a
common prefix.

In this harness the tables are loaded from in-process snapshots taken at one
instant (``DualStore.load``); E5 checks that the query and the Python rules
give the same verdicts. Nothing here talks to a payment provider.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .model import Snapshot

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
    position      bigint NOT NULL      -- seq of the last command this row reflects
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
    log_position      bigint NOT NULL
);

-- Every command each side has applied, by log position. The lag clock reads
-- the arrival time of the oldest legacy command the candidate has not reached.
CREATE TABLE applied_commands (
    side      text    NOT NULL,
    order_id  text    NOT NULL,
    seq       bigint  NOT NULL,
    at        bigint  NOT NULL,
    PRIMARY KEY (side, seq)
);
CREATE INDEX applied_by_key ON applied_commands (side, order_id, seq);

CREATE VIEW legacy_observable AS
SELECT order_id,
       authorized, captured, refunded, charged_back, fees,
       captured - refunded - charged_back - fees AS net,
       status, position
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
       END AS status,
       log_position AS position
FROM candidate_accounts;
"""

STATUS_CODE = {
    "none": 0, "authorized": 1, "part_captured": 2, "captured": 3,
    "refunded": 4, "charged_back": 5, "expired": 6,
}

#: Every key whose observables differ, with no progress rule.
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

#: The contract. Positions come from the rows themselves; a key with no row
#: on a side is at position -1 there. Only non-equivalent keys are returned.
CONTRACT_SQL = """
WITH obs AS (
    SELECT COALESCE(l.order_id, c.order_id)  AS order_id,
           COALESCE(l.position, -1)          AS lp,
           COALESCE(c.position, -1)          AS cp,
           (l.order_id IS NULL OR c.order_id IS NULL
            OR (l.authorized, l.captured, l.refunded, l.charged_back, l.fees,
                l.net, l.status)
               IS DISTINCT FROM
               (c.authorized, c.captured, c.refunded, c.charged_back, c.fees,
                c.net, c.status))            AS differs
    FROM legacy_observable l
    FULL OUTER JOIN candidate_observable c USING (order_id)
),
behind AS (
    SELECT o.order_id, min(a.at) AS oldest_unapplied_at
    FROM obs o
    JOIN applied_commands a
      ON a.side = 'legacy' AND a.order_id = o.order_id AND a.seq > o.cp
    WHERE o.cp < o.lp
    GROUP BY o.order_id
)
SELECT o.order_id,
       CASE
           WHEN o.lp = o.cp AND o.differs THEN 'divergent'
           WHEN o.cp > o.lp                THEN 'undetermined'
           WHEN %(now)s - b.oldest_unapplied_at > %(bound)s THEN 'lagging'
           ELSE 'undetermined'
       END AS verdict
FROM obs o
LEFT JOIN behind b USING (order_id)
WHERE NOT (o.lp = o.cp AND NOT o.differs)
ORDER BY 1;
"""


@dataclass
class DualStore:
    """Create the schemas, load a pair of snapshots, run the comparisons."""

    dsn: str = DSN

    def _connect(self):
        import psycopg

        return psycopg.connect(self.dsn, connect_timeout=5)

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

    def load(self, legacy: Snapshot, candidate: Snapshot) -> None:
        """Write both snapshots, each row with its own position, in one transaction."""
        lo, co = legacy.observable(), candidate.observable()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE legacy_accounts, candidate_accounts, applied_commands")
            with cur.copy(
                "COPY legacy_accounts (order_id, authorized, captured, refunded, "
                "charged_back, fees, status, position) FROM STDIN"
            ) as cp:
                for order, v in lo.values.items():
                    cp.write_row((order, v["authorized"], v["captured"], v["refunded"],
                                  v["charged_back"], v["fees"], v["status"],
                                  legacy.position_of(order)))
            with cur.copy(
                "COPY candidate_accounts (order_ref, auth_minor, settled_minor, "
                "returned_minor, reversed_minor, commission_minor, net_minor, "
                "state_code, internal_id, log_position) FROM STDIN"
            ) as cp:
                for order, v in co.values.items():
                    cp.write_row((order, v["authorized"], v["captured"], v["refunded"],
                                  v["charged_back"], v["fees"], v["net"],
                                  STATUS_CODE.get(v["status"], 7),
                                  v.get("internal_id"), candidate.position_of(order)))
            with cur.copy(
                "COPY applied_commands (side, order_id, seq, at) FROM STDIN"
            ) as cp:
                for side, snap in (("legacy", legacy), ("candidate", candidate)):
                    for order, arr in snap.arrivals.items():
                        for seq, at in arr:
                            cp.write_row((side, order, seq, at))
            conn.commit()

    def abstraction_only(self) -> list[str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(ABSTRACTION_ONLY_SQL)
            return [r[0] for r in cur.fetchall()]

    def contract(self, *, now: int, bound: int) -> dict[str, str]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(CONTRACT_SQL, {"now": now, "bound": bound})
            return {r[0]: r[1] for r in cur.fetchall()}
