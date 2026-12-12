import os, json, time
from datetime import datetime, timezone
from fastapi import FastAPI, Header, Header, HTTPException
import requests, redis
from pymongo import MongoClient

app = FastAPI(title="SaaS ELK Monitoring KPI API")

import time, socket, json as js_elk
from fastapi import Request

@app.middleware("http")
async def log_real_requests_to_elk(request: Request, call_next):
    t0 = time.time()
    response = await call_next(request)
    ms = round((time.time() - t0) * 1000, 1)
    path = request.url.path.lower()
    if response.status_code >= 400 or ms > 3000:
        ltype, svc, ten = "app", "fastapi-prod", "acme-corp"
        if any(k in path for k in ("kpi", "login", "auth", "secret")): ltype, svc, ten = "auth", "core-backend", "globex"
        elif any(k in path for k in ("admin", "audit", "config")): ltype, svc, ten = "audit", "core-backend", "acme-corp"
        elif any(k in path for k in ("facture", "pay", "billing", "card")): ltype, svc, ten = "payment", "billing-saas", "initech"
        elif any(k in path for k in ("sql", "db", "data", "table")): ltype, svc, ten = "database", "postgres-primary", "globex"
        elif any(k in path for k in ("gateway", "rate", "waf")): ltype, svc, ten = "gateway", "api-gateway", "initech"
        elif any(k in path for k in ("job", "worker", "export", "upload")): ltype, svc, ten = "jobs", "celery-worker", "globex"
        elif any(k in path for k in ("ui", "page", "front", "checkout")): ltype, svc, ten = "frontend", "web-client", "acme-corp"
        elif any(k in path for k in ("cpu", "infra", "health", "server")): ltype, svc, ten = "infra", "worker-node-01", "acme-corp"
        payload = {"log_type": ltype, "level": "ERROR", "service": svc, "tenant_id": ten, "user_id": "usr-visitor", "status_code": response.status_code, "response_time_ms": ms, "duration_ms": ms, "cpu_pct": 91.5 if ltype=="infra" else 35.0, "msg": f"Real HTTP {response.status_code} on {request.method} {request.url.path}"}
        try:
            with socket.create_connection(("localhost", 5044), timeout=1) as s:
                s.sendall((js_elk.dumps(payload) + "\n").encode())
        except Exception:
            pass
    return response

from fastapi.staticfiles import StaticFiles
from api.enriched_routes import router as enriched_router
app.include_router(enriched_router)

@app.get("/api/alerts")
def alias_alerts(x_api_key: str = Header(None)):
    from api.enriched_routes import get_all_alerts
    return get_all_alerts(x_api_key)

@app.get("/api/v1/demo/{kind}")
def trigger_real_demo(kind: str):
    import socket, json
    sc = {
      "lat1": ("gateway","WARN","api-gateway","acme-corp",200,3400,"Latence 3.4s"),
      "lat2": ("gateway","WARN","api-gateway","globex",200,4800,"Latence 4.8s"),
      "lat3": ("app","WARN","core-backend","initech",200,5200,"Latence 5.2s"),
      "lat4": ("gateway","WARN","kong-gateway","umbrella",200,6100,"Latence 6.1s"),
      "500":  ("app","ERROR","core-backend","acme-corp",500,420,"Crash HTTP 500"),
      "502":  ("gateway","ERROR","api-gateway","globex",502,890,"Bad Gateway 502"),
      "503":  ("app","ERROR","auth-service","initech",503,1200,"Service Unavailable 503"),
      "504":  ("gateway","ERROR","kong-gateway","umbrella",504,5000,"Gateway Timeout 504"),
      "sql1": ("database","WARN","postgres-primary","acme-corp",200,2450,"Slow SQL SELECT 2.4s"),
      "sql2": ("database","WARN","postgres-primary","globex",200,3800,"Slow SQL JOIN 3.8s"),
      "sql3": ("database","ERROR","postgres-replica","initech",200,5100,"SQL Lock Wait 5.1s"),
      "sql4": ("database","WARN","redis-cluster","umbrella",200,2900,"Slow Query Analytics 2.9s"),
      "cpu1": ("infra","ERROR","worker-node-01","acme-corp",200,88.5,"CPU Spike 88.5%"),
      "cpu2": ("infra","ERROR","worker-node-02","globex",200,94.2,"CPU Saturation 94.2%"),
      "cpu3": ("infra","ERROR","elk-indexer","initech",200,97.8,"CPU Overload 97.8%"),
      "cpu4": ("infra","ERROR","api-pod-03","umbrella",200,91.0,"CPU High 91.0%"),
      "401a": ("security","ERROR","auth-service","acme-corp",401,45,"Invalid Token 401"),
      "401b": ("security","ERROR","core-backend","globex",401,38,"Brute Force Login 401"),
      "402a": ("payment","ERROR","billing-saas","acme-corp",402,310,"Stripe Card Declined 402"),
      "402b": ("payment","ERROR","billing-saas","globex",402,280,"Invoice Payment Failed 402"),
      "402c": ("payment","ERROR","checkout-api","initech",402,410,"Subscription Renewal 402"),
      "429a": ("gateway","WARN","kong-gateway","acme-corp",429,25,"Rate Limit Exceeded 429"),
      "429b": ("gateway","WARN","kong-gateway","globex",429,30,"API Quota Burst 429"),
      "429c": ("gateway","WARN","api-gateway","umbrella",429,22,"DDoS Throttle 429"),
      "dlq1": ("pipeline","ERROR","logstash-01","acme-corp",500,150,"DLQ Parse Error"),
      "dlq2": ("pipeline","ERROR","logstash-02","initech",500,190,"Pipeline Lag Alert")
    }
    t,l,s,tn,c,ms,msg = sc.get(kind, sc["500"])
    ev = {"log_type":t,"level":l,"service":s,"tenant_id":tn,"status_code":c,
          "response_time_ms":ms,"duration_ms":ms,"cpu_pct":ms,
          "msg":f"Test URL /demo/{kind} -> {msg}"}
    sock = socket.create_connection(("localhost", 5044))
    sock.sendall((json.dumps(ev) + "\n").encode()); sock.close()
    return {"status": "triggered", "scenario": kind, "event": ev}


from api.scenario_d import router as sc_d_router
app.include_router(sc_d_router)

from api.scenario_d import router as sc_r
app.include_router(sc_r)
app.mount("/", StaticFiles(directory="webapp", html=True), name="webapp")

