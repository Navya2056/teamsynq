from urllib.parse import urlparse

def normalize_remote(v):
    v=(v or "").strip().rstrip("/")
    if v.startswith("git@"):
        h,_,p=v.partition(":"); v=h[4:]+"/"+p
    elif "://" in v:
        u=urlparse(v); v=(u.hostname or "").lower()+u.path
    return v.lower().removesuffix(".git").strip("/")

def match_project(projects, remote, name):
    wanted=normalize_remote(remote)
    if wanted:
        for p in projects:
            if normalize_remote(p.remote)==wanted: return p
    for p in projects:
        if p.folder and p.folder.casefold()==str(name or "").casefold(): return p
    return None
