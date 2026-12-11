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
