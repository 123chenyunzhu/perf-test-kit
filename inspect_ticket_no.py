import pymysql

conn = pymysql.connect(host="127.0.0.1", port=3307, user="kit", password="kit1234",
                       database="workorder", charset="utf8mb4")
cur = conn.cursor()
cur.execute("SELECT MIN(id), MAX(id), COUNT(1) FROM ticket")
print("id 范围 / 总行数:", cur.fetchone())
cur.execute("SELECT COUNT(1) FROM ticket WHERE ticket_no LIKE 'WO-20261201-%'")
print("今天生成的业务单号行数:", cur.fetchone())
cur.execute("SELECT id, ticket_no, LEFT(title, 20) FROM ticket WHERE id IN (265, 10265, 20265)")
for row in cur.fetchall():
    print("  ", row)
cur.execute("SELECT id, ticket_no FROM ticket WHERE ticket_no LIKE 'WO-20261201-0265'")
print("WO-20261201-0265 占用:", cur.fetchall())
cur.execute("SELECT id, ticket_no FROM ticket WHERE id BETWEEN 20260 AND 20270")
for row in cur.fetchall():
    print("  near20265", row)
conn.close()
