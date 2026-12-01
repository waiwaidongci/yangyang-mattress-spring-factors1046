"""Blind-sample seals and reading-claim ledger.

Seal identity is the mattress number (observation id), not the batch name,
so re-importing the same mattresses under a new name keeps them sealed.
"""
LOCK_SEED = 71928


def lock_dataset(conn, dataset_id):
    """Serialize sealing against review finalization for one batch."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, %s))", (str(dataset_id), LOCK_SEED))


def lock_mattresses(conn, ids):
    """Serialize sealing against reading-claim recording, in a stable order."""
    conn.execute(
        """SELECT pg_advisory_xact_lock(hashtextextended(id, %s))
        FROM (SELECT DISTINCT id FROM unnest(%s::text[]) AS t(id) ORDER BY id) AS s""",
        (LOCK_SEED, list(ids)),
    )


def all_ids(conn):
    rows = conn.execute("SELECT mattress_id FROM blind_seals").fetchall()
    return {row["mattress_id"] for row in rows}


def existing(conn, ids):
    if not ids:
        return set()
    rows = conn.execute(
        "SELECT mattress_id FROM blind_seals WHERE mattress_id = ANY(%s)", (list(ids),),
    ).fetchall()
    return {row["mattress_id"] for row in rows}


def sealed_before(conn, ids, moment):
    """Sealed ids whose seal predates (or ties) the given moment."""
    if not ids:
        return []
    rows = conn.execute(
        "SELECT mattress_id FROM blind_seals WHERE mattress_id = ANY(%s) AND sealed_at <= %s ORDER BY mattress_id",
        (list(ids), moment),
    ).fetchall()
    return [row["mattress_id"] for row in rows]


def blocked_ids(conn, ids):
    """Ids that can no longer be sealed: readings claimed or a report queryable."""
    if not ids:
        return []
    rows = conn.execute(
        """SELECT t.id FROM unnest(%s::text[]) AS t(id)
        WHERE EXISTS (SELECT 1 FROM reading_claims c WHERE c.mattress_id = t.id)
           OR EXISTS (SELECT 1 FROM runs r JOIN datasets d ON d.id = r.dataset_id
                      WHERE r.state = 'succeeded'
                        AND d.rows @> jsonb_build_array(jsonb_build_object('id', t.id)))
        ORDER BY t.id""",
        (list(ids),),
    ).fetchall()
    return [row["id"] for row in rows]


def insert(conn, ids, actor_id, dataset_id):
    if not ids:
        return
    conn.execute(
        """INSERT INTO blind_seals(mattress_id, sealed_by, source_dataset_id)
        SELECT t.id, %s, %s FROM unnest(%s::text[]) AS t(id)
        ON CONFLICT (mattress_id) DO NOTHING""",
        (actor_id, dataset_id, list(ids)),
    )


def record_claims(conn, dataset_id, user_id, mattress_ids):
    if not mattress_ids:
        return
    lock_mattresses(conn, mattress_ids)
    conn.execute(
        """INSERT INTO reading_claims(dataset_id, mattress_id, user_id)
        SELECT %s, t.id, %s FROM unnest(%s::text[]) AS t(id)
        ON CONFLICT DO NOTHING""",
        (dataset_id, user_id, list(mattress_ids)),
    )


LISTING = """s.mattress_id, s.sealed_at, s.source_dataset_id, u.username AS sealed_by"""


def latest(conn, limit, offset):
    return conn.execute(
        f"""SELECT {LISTING} FROM blind_seals s JOIN users u ON u.id = s.sealed_by
        ORDER BY s.sealed_at DESC, s.mattress_id LIMIT %s OFFSET %s""",
        (limit, offset),
    ).fetchall()


def for_mattresses(conn, ids):
    if not ids:
        return []
    return conn.execute(
        f"""SELECT {LISTING} FROM blind_seals s JOIN users u ON u.id = s.sealed_by
        WHERE s.mattress_id = ANY(%s) ORDER BY s.sealed_at DESC, s.mattress_id""",
        (list(ids),),
    ).fetchall()
