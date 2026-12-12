import csv, json, re, time, socket, hashlib, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, UploadFile, File, HTTPException, Query
from pymongo import MongoClient
import redis

router = APIRouter(prefix="/api/v1", tags=["Upload, Recherche & MongoDB"])
mongo = MongoClient("mongodb://localhost:27017/")["saas_monitoring"]
rdb = redis.Redis(host="localhost", port=6379, decode_responses=True)

ALLOWED_EXT = {".csv", ".json", ".txt"}
REQ_FIELDS = ["timestamp","level","service","endpoint","error_type",
              "message","response_time_ms","status_code","user_id"]
TXT_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),(\d+)\s+"
    r"(INFO|WARNING|WARN|ERROR|CRITICAL|DEBUG)\s+\[([^\]]+)\]\s+"
    r"(.+?)\s+\(user=([^)]+)\)$"
)

def send_logstash(docs):
    s = socket.create_connection(("localhost", 5044), timeout=5)
    for d in docs:
        s.sendall((json.dumps(d, ensure_ascii=False) + "\n").encode("utf-8"))
    s.close()

def invalidate_cache():
    for k in rdb.keys("search:*"):
        rdb.delete(k)

@router.post("/upload")
async def upload_log_file(file: UploadFile = File(...)):
    t0 = time.time()
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(415, "Format non autorise (CSV, JSON, TXT)")
    raw = await file.read()
    text = raw.decode("utf-8", errors="strict")
    file_hash = hashlib.sha256(raw).hexdigest()[:16]
    docs = []
    if ext == ".csv":
        lines = [l for l in text.splitlines() if l.strip()]
        hdr = [h.strip() for h in lines[0].split(",")]
        if hdr != REQ_FIELDS:
            raise HTTPException(400, f"Colonnes CSV invalides: {hdr}")
        for idx, line in enumerate(lines[1:], start=2):
            parts = list(csv.reader([line]))[0]
            if len(parts) != 9:
                raise HTTPException(400, f"ligne {idx} : {len(parts)} cols")
            row = dict(zip(REQ_FIELDS, parts))
            row["response_time_ms"] = int(row["response_time_ms"])
            row["status_code"] = int(row["status_code"])
            row["@timestamp"] = row["timestamp"]
            row["file_name"] = file.filename
            row["msg"] = row["message"]
            docs.append(row)
    elif ext == ".json":
        st = text.strip()
        items = json.loads(st) if st.startswith("[") else [json.loads(l) for l in text.splitlines() if l.strip()]
        for obj in items:
            obj["@timestamp"] = obj.get("timestamp", datetime.now(timezone.utc).isoformat())
            obj["file_name"] = file.filename
            obj["msg"] = obj.get("message", "")
            docs.append(obj)
    elif ext == ".txt" and text.lstrip().startswith("timestamp,"):
        lines = [l for l in text.splitlines() if l.strip()]
        for line in lines[1:]:
            parts = list(csv.reader([line]))[0]
            if len(parts) == 9:
                row = dict(zip(REQ_FIELDS, parts))
                row["response_time_ms"] = int(row["response_time_ms"])
                row["status_code"] = int(row["status_code"])
                row["@timestamp"] = row["timestamp"]
                row["file_name"] = file.filename
                row["msg"] = row["message"]
                docs.append(row)
    elif ext == ".txt":
        for idx, line in enumerate(text.splitlines(), 1):
            if not line.strip(): continue
            m = TXT_RE.match(line.strip())
            if not m: raise HTTPException(400, f"TXT invalide ligne {idx}")
            ts, ms, lvl, svc, msg, uid = m.groups()
            iso = ts.replace(" ", "T") + f".{ms}Z"
            docs.append({"timestamp":iso,"@timestamp":iso,"level":lvl,"service":svc,"endpoint":"/app","error_type":"APP_LOG","message":msg,"msg":msg,"response_time_ms":100,"status_code":500 if lvl=="ERROR" else 200,"user_id":uid,"file_name":file.filename})
    send_logstash(docs)
    time.sleep(1.5)
    invalidate_cache()
    lvl_c, err_c, svc_c, rts, err5xx = {}, {}, {}, [], 0
    for d in docs:
        lv = d.get("level", "INFO")
        et = d.get("error_type", "NONE")
        sv = d.get("service", "app")
        lvl_c[lv] = lvl_c.get(lv, 0) + 1
        err_c[et] = err_c.get(et, 0) + 1
        svc_c[sv] = svc_c.get(sv, 0) + 1
        rts.append(int(d.get("response_time_ms", 0)))
        if str(d.get("status_code", "")).startswith("5"):
            err5xx += 1
    meta = {
        "file_id": f"f_{int(time.time())}_{file_hash[:6]}",
        "filename": file.filename, "type": ext.lstrip("."),
        "size_bytes": len(raw), "status": "indexed",
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "uploaded_by": "fehri", "total_lines": len(docs),
        "indexed_lines": len(docs), "failed_lines": 0,
        "ingestion_ms": round((time.time() - t0) * 1000),
        "level_counts": lvl_c, "error_type_counts": err_c,
        "service_counts": svc_c,
        "avg_response_ms": round(sum(rts) / max(len(rts), 1)),
        "errors_5xx": err5xx
    }
    mongo["files"].insert_one(meta)
    meta.pop("_id", None)
    return {"status": "indexed", "ingested": len(docs), "file": meta}

@router.get("/files")
def list_files():
    items = list(mongo["files"].find({}, {"_id": 0}).sort("uploaded_at", -1))
    return {"total": len(items), "files": items}

@router.get("/files/{file_id}/stats")
def file_stats(file_id: str):
    doc = mongo["files"].find_one({"file_id": file_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Fichier introuvable")
    return doc

@router.get("/stats")
def global_stats():
    files = list(mongo["files"].find({}, {"_id": 0}))
    q = json.dumps({"size": 0, "aggs": {
        "by_lvl": {"terms": {"field": "level.keyword", "size": 10}}
    }}).encode()
    u = "http://localhost:9200/saas-logs-*/_search"
    req = urllib.request.Request(u, q, {"Content-Type": "application/json"})
    res = json.loads(urllib.request.urlopen(req).read())
    total = res["hits"]["total"]["value"]
    b = {x["key"]: x["doc_count"] for x in res["aggregations"]["by_lvl"]["buckets"]}
    errs = b.get("ERROR", 0) + b.get("CRITICAL", 0)
    return {"total_logs": total, "files": len(files), "errors": errs, "by_level": b}

@router.get("/logs")
def query_logs(
    q: Optional[str] = None,
    mode: str = Query("auto", pattern="^(auto|exact|fuzzy|wildcard|regex)$"),
    level: Optional[str] = Query(None, pattern="^(INFO|WARNING|WARN|ERROR|CRITICAL|DEBUG)$"),
    service: Optional[str] = None,
    file_name: Optional[str] = None,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200)
):
    ck = f"search:{q}:{mode}:{level}:{service}:{file_name}:{page}:{size}"
    cached = rdb.get(ck)
    if cached:
        out = json.loads(cached); out["cached"] = True; return out
    must, flt = [], []
    if q:
        if mode == "exact": must.append({"match_phrase": {"message": q}})
        elif mode == "fuzzy": must.append({"match": {"message": {"query": q, "fuzziness": "AUTO"}}})
        elif mode == "wildcard": must.append({"wildcard": {"error_type.keyword": q}})
        elif mode == "regex": must.append({"regexp": {"error_type.keyword": q}})
        else: must.append({"query_string": {"query": f"*{q}*", "fields": ["message","msg","error_type","service"]}})
    if level: flt.append({"term": {"level.keyword": level}})
    if service: flt.append({"term": {"service.keyword": service}})
    if file_name: flt.append({"term": {"file_name.keyword": file_name}})
    body = json.dumps({"from": (page-1)*size, "size": size, "sort": [{"@timestamp": {"order": "desc"}}],
                       "query": {"bool": {"must": must, "filter": flt}}}).encode()
    req = urllib.request.Request("http://localhost:9200/saas-logs-*/_search", body, {"Content-Type": "application/json"})
    res = json.loads(urllib.request.urlopen(req).read())
    total = res["hits"]["total"]["value"]
    logs = [dict(h["_source"], _id=h["_id"]) for h in res["hits"]["hits"]]
    mongo["search_history"].insert_one({"q": q, "mode": mode, "level": level, "service": service, "total": total})
    out = {"total": total, "page": page, "size": size, "cached": False, "logs": logs}
    rdb.setex(ck, 30, json.dumps(out))
    return out
