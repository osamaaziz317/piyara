"""Time indexed searches, history pages and an account ledger with 100,000 documents."""

import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shop.db import connect
from shop.queries import browse, ledger

with connect() as conn:
    assert conn.info.dbname.startswith("fm_solutions_verification_")
    base = conn.execute("SELECT max(sequence)+1 n FROM document").fetchone()["n"]
    conn.execute(
        """INSERT INTO document(id,kind,number,day,sequence,status,source,posted,search_text)
       SELECT 'volume-'||n,'sale','QA-'||n,date '2025-01-01'+(n %% 365),%s+n,'posted',p,p,'QA-'||n
       FROM generate_series(1,100000) n CROSS JOIN LATERAL (SELECT jsonb_build_object(
          'id','volume-'||n,'number','QA-'||n,'kind','sale','title','Credit sale','order',n,
          'date',(date '2025-01-01'+(n %% 365))::text,'total',10,'paid',0,'balance',10,'partyId','volume-party-'||(n %% 1000)) p) q""",
        (base,),
    )
    conn.execute(
        """INSERT INTO journal(document_id,account,day,debit,credit)
       SELECT id,'volume-party-'||(sequence-%s)%%1000,day,10,0 FROM document WHERE id LIKE 'volume-%%'""",
        (base,),
    )
    conn.execute("""INSERT INTO master(kind,id,code,details) VALUES('parties','volume-party-1','QA-1',
       '{"id":"volume-party-1","code":"QA-1","name":"Sample","groupId":"","accountType":"Customer","active":true}')""")
    conn.execute("ANALYZE document")
    conn.execute("ANALYZE journal")
    admin = {"role": "Administrator"}
    for title, fn in [
        ("Search", lambda: browse(conn, admin, {"search": "QA-92451", "size": 8})),
        ("History", lambda: browse(conn, admin, {"kind": "sale", "page": 20, "size": 8})),
        ("Ledger", lambda: ledger(conn, "volume-party-1", {"from": "2025-01-01", "to": "2025-12-31"})),
    ]:
        t = perf_counter()
        r = fn()
        assert len(r["rows"]) == {"Search": 1, "History": 8, "Ledger": 100}[title]
        print(f"{title}: {(perf_counter() - t) * 1000:.1f} ms")
    conn.rollback()
