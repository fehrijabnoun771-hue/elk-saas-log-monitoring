import csv, json, os, random, sys
from collections import Counter
from datetime import datetime, timedelta

OUT = sys.argv[1] if len(sys.argv) > 1 else "/home/fehri/elk-saas-log-monitoring/test_logs"
os.makedirs(OUT, exist_ok=True)
rnd = random.Random(42)
BASE = datetime(2026, 12, 5, 8, 0, 0)
FIELDS = ["timestamp","level","service","endpoint","error_type","message","response_time_ms","status_code","user_id"]

def build(plan, step):
    rows = []
    for et, lvl, svc, ep, st, (a, b), msg, n in plan:
        for _ in range(n):
            rows.append({
                "level": lvl, "service": svc, "endpoint": ep, "error_type": et,
                "message": msg.format(p=rnd.randint(88,99), n=rnd.randint(1,4),
                                      ms=rnd.randint(a,b), t=rnd.choice(["tasks","projects","invoices"])),
                "response_time_ms": rnd.randint(a, b), "status_code": st,
                "user_id": "u_%04d" % rnd.randint(1000, 1099)})
    rnd.shuffle(rows)
    t = BASE
    for r in rows:
        t += timedelta(seconds=rnd.randint(step // 2, step))
        r["timestamp"] = t.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return [{k: r[k] for k in FIELDS} for r in rows]

plan1 = [
    ("SQL_DEADLOCK","ERROR","db-service","/api/v1/tasks",500,(800,3000),"Deadlock detected while updating table {t}",8),
    ("SQL_SLOW_QUERY","ERROR","db-service","/api/v1/reports",200,(3500,9000),"Slow SQL query detected: SELECT * FROM {t} took {ms} ms",7),
    ("SQL_CONNECTION_REFUSED","CRITICAL","db-service","/api/v1/projects",503,(30,200),"SQL connection refused by postgres:5432",5),
    ("CPU_HIGH","ERROR","worker","/api/v1/reports",200,(1500,4000),"CPU usage at {p}% on node app-0{n}",10),
    ("CPU_HIGH","CRITICAL","api-gateway","/api/v1/tasks",503,(2500,6000),"CPU usage at {p}% on node app-0{n} - throttling requests",5),
    ("DISK_FULL","CRITICAL","worker","/api/v1/invoices",507,(50,300),"Disk usage {p}% on /var/lib/postgresql - no space left",8),
    ("DB_POOL_EXHAUSTED","ERROR","db-service","/api/v1/users",500,(1000,5000),"Connection pool exhausted (max=20) for service db-service",7)
]
rows1 = build(plan1, 90)
with open(f"{OUT}/1_sql_cpu_erreurs.csv","w",newline="",encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=FIELDS); w.writeheader(); w.writerows(rows1)

plan2 = [
    ("HTTP_500","ERROR","api-gateway","/api/v1/tasks",500,(200,1500),"Internal server error: unhandled exception in handler",15),
    ("HTTP_502","ERROR","api-gateway","/api/v1/projects",502,(100,900),"Bad gateway: upstream billing-service unreachable",10),
    ("HTTP_503","CRITICAL","billing-service","/api/v1/invoices",503,(30,400),"Service unavailable: billing-service overloaded",10),
    ("TIMEOUT","ERROR","api-gateway","/api/v1/reports",504,(30000,31000),"Request timeout after 30s waiting for db-service",10),
    ("OUT_OF_MEMORY","CRITICAL","worker","/api/v1/reports",500,(500,2000),"OutOfMemoryError: container worker killed (memory limit 512Mi)",8),
    ("AUTH_FAILED","ERROR","auth-service","/login",401,(20,150),"Authentication failed: token expired for user",7)
]
rows2 = build(plan2, 80)
with open(f"{OUT}/2_api_erreurs.json","w",encoding="utf-8") as f:
    for r in rows2: f.write(json.dumps(r, ensure_ascii=False) + "\n")

MSG = {
    "INFO":["User login successful","Task created","Project exported","Invoice generated","Health check OK"],
    "WARNING":["Response time above 2s","Cache miss ratio high","Retrying payment request","Deprecated endpoint called"],
    "ERROR":["Payment gateway timeout after 30s","Failed to send notification email","Unable to parse webhook payload","Database query failed"],
    "DEBUG":["Loading user preferences","Cache key refreshed","Session extended"]
}
SERV = ["auth-service","billing-service","api-gateway","db-service","worker"]
lvls = ["INFO"]*15 + ["WARNING"]*10 + ["ERROR"]*10 + ["DEBUG"]*5
rnd.shuffle(lvls); t = BASE + timedelta(hours=2); l3 = []
for lv in lvls:
    t += timedelta(seconds=rnd.randint(20,90))
    l3.append("%s,%03d %s [%s] %s (user=u_%04d)" % (t.strftime("%Y-%m-%d %H:%M:%S"),rnd.randint(0,999),lv,rnd.choice(SERV),rnd.choice(MSG[lv]),rnd.randint(1000,1099)))
with open(f"{OUT}/3_app_mixte.txt","w",encoding="utf-8") as f: f.write("\n".join(l3)+"\n")

with open(f"{OUT}/invalide_colonnes.csv","w") as f:
    f.write(",".join(FIELDS)+"\n2026-12-05T08:00:00.000Z,ERROR,db-service,/api/v1/tasks,SQL_DEADLOCK,msg,900,500,u_1001\n2026-12-05T08:01:00.000Z,ERROR,db-service\n")
with open(f"{OUT}/invalide_syntaxe.json","w") as f:
    f.write('{"timestamp":"2026-12-05T08:00:00.000Z","level":"ERROR"\n')
with open(f"{OUT}/invalide_extension.pdf","w") as f:
    f.write("Faux PDF pour test extension refusee\n")
print("6 FICHIERS GENERES DANS", OUT)
