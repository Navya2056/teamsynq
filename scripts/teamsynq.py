#!/usr/bin/env python3
"""Small standard-library owner CLI."""
import argparse, json, os, pathlib, subprocess, sys, time, urllib.request
ROOT=pathlib.Path(os.environ.get("TEAMSYNQ_DATA_DIR",pathlib.Path.home()/".teamsynq"))
def token(): return (ROOT/"owner.token").read_text(encoding="utf-8").strip()
def request(path, method="GET", body=None):
    data=json.dumps(body).encode() if body is not None else None
    r=urllib.request.Request("http://127.0.0.1:8710"+path,data=data,method=method,headers={"Authorization":"Bearer "+token(),"Content-Type":"application/json"})
    with urllib.request.urlopen(r,timeout=3) as x:return json.loads(x.read())
def main():
    p=argparse.ArgumentParser(); s=p.add_subparsers(dest="cmd",required=True)
    for c in ("serve","up","status","project","member","activity","show"): s.add_parser(c)
    a=p.parse_args()
    if a.cmd=="serve":
        import uvicorn; uvicorn.run("teamsynq.server:app",host=os.getenv("TEAMSYNQ_HOST","127.0.0.1"),port=int(os.getenv("TEAMSYNQ_PORT","8710")))
    elif a.cmd=="up":
        try: urllib.request.urlopen("http://127.0.0.1:8710/health",timeout=1)
        except Exception: subprocess.Popen([sys.executable,"-m","uvicorn","teamsynq.server:app","--host",os.getenv("TEAMSYNQ_HOST","127.0.0.1"),"--port",os.getenv("TEAMSYNQ_PORT","8710")],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(30):
            try: urllib.request.urlopen("http://127.0.0.1:8710/health",timeout=1); print("TEAMSYNQ is running."); break
            except Exception: time.sleep(.2)
    elif a.cmd=="status":
        try: print(request("/health"))
        except Exception: print("TEAMSYNQ is not running.")
    else: p.print_help()
if __name__=="__main__": main()
