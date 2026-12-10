"""回填台账旧行 score_raw 快照（v4 列上线前写入的行为 NULL）。
读取侧已有 COALESCE 兜底，回填只为让快照列完整、防未来结论改写污染。"""
import sys
sys.path.insert(0, r'C:\QuantDesk')
import quantdb as qdb

db = qdb.get_conn()
cur = db.execute("""
UPDATE ledger
SET score_raw = (
    SELECT c.score_raw FROM conclusions c
    WHERE c.code = ledger.code AND c.date = ledger.sig_date
      AND c.session = 'postmarket' AND c.score_raw IS NOT NULL
    ORDER BY c.id DESC LIMIT 1
)
WHERE score_raw IS NULL""")
db.commit()
r = db.execute("SELECT COUNT(*) n, SUM(CASE WHEN score_raw IS NOT NULL THEN 1 ELSE 0 END) s FROM ledger").fetchone()
print(f'backfilled: ledger rows={r["n"]} with score_raw={r["s"]}')