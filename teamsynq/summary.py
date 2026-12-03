import json
def summarize(transcript):
    requests=[]; files=[]; title=""; final=""
    for line in transcript.splitlines():
        try: ev=json.loads(line)
        except ValueError: continue
        if not isinstance(ev,dict): continue
        if ev.get("type")=="custom-title": title=ev.get("customTitle") or title
        msg=ev.get("message") or {}; content=msg.get("content",[])
        if isinstance(content,str): content=[{"type":"text","text":content}]
        if ev.get("type")=="user" and not ev.get("isMeta"): requests += [b.get("text","") for b in content if isinstance(b,dict) and b.get("type")=="text"]
        if ev.get("type")=="assistant":
            for b in content if isinstance(content,list) else []:
                if isinstance(b,dict) and b.get("type")=="text": final=b.get("text","")
                if isinstance(b,dict) and b.get("type")=="tool_use" and b.get("name") in ("Edit","Write","MultiEdit","NotebookEdit"):
                    f=(b.get("input") or {}).get("file_path")
                    if f: files.append(f)
    return {"title":title or (requests[0][:200] if requests else ""), "first_request":requests[0] if requests else "", "request_count":len(requests), "files":files, "last_message":final}
