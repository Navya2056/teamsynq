import re
from urllib.parse import urlparse

def normalize_remote(v):
    v=(v or "").strip().rstrip("/")
    if v.startswith("git@"):
        h,_,p=v.partition(":"); v=h[4:]+"/"+p
    elif "://" in v:
        u=urlparse(v); v=(u.hostname or "").lower()+u.path
    return v.lower().removesuffix(".git").strip("/")

def _folder_names(name, cwd):
    """The session folder's name first, then its parent folders' names, deepest first."""
    names=[str(name or "")]
    parts=[x for x in re.split(r"[\\/]+", str(cwd or "")) if x and not x.endswith(":")]
    names+=list(reversed(parts))
    return [n.casefold() for n in names if n]

def match_project(projects, remote, name, cwd=None):
    """Match by git remote first, then by folder name, so work in a subfolder of a project folder still counts."""
    wanted=normalize_remote(remote)
    if wanted:
        for p in projects:
            if normalize_remote(p.remote)==wanted: return p
    for n in _folder_names(name, cwd):
        for p in projects:
            if p.folder and p.folder.casefold()==n: return p
    return None
