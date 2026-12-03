import json, subprocess, re, os, base64

meta=json.load(open("file_meta.json"))
results={}
CAP=10485760
def read_file_bytes(path):
    if os.path.exists(path):
        return open(path,"rb").read()
    return None

for fid, v in meta.items():
    name = v.get("name"); size=int(v.get("size") or 0)
    entry={"name":name,"size":size}
    if size > CAP:
        entry["status"]="unavailable_too_large"; results[fid]=entry; continue
    safe = re.sub(r'[/\\\x00-\x1f]','_', name or ("file-%s"%fid))
    p=subprocess.run(["python3","/bin/b24_rest_wrapper.py","call","GET","/v1/chats/files/%s/content"%fid,"--spool","content"],capture_output=True,text=True)
    out=p.stdout.strip()
    try: d=json.loads(out)
    except Exception:
        entry["status"]="error_parse"; entry["out"]=out[:300]; results[fid]=entry; continue
    if not d.get("success"):
        entry["status"]="error"; entry["code"]=str(d.get("error")); entry["out"]=out[:300]; results[fid]=entry; continue
    data=d.get("data") or {}
    enc=data.get("encoding"); content=data.get("content")
    path=os.path.join("media", safe)
    # if spooled
    if isinstance(content, dict) and content.get("spooled"):
        spath=content.get("file")
        raw=read_file_bytes(spath)
        if raw is None:
            # try find under cwd
            raw=read_file_bytes(os.path.join(".spool", os.path.basename(spath)))
        if raw is None:
            entry["status"]="spool_missing"; entry["file"]=spath; results[fid]=entry; continue
        # spool file holds either utf-8 text as-is or base64 string
        # for binary, content file is utf-8 readable showing base64; read as text then decode bytes
        stext = raw.decode("utf-8", errors="replace")
        if enc=="base64":
            try:
                raw2=base64.b64decode(stext)
                open(path,"wb").write(raw2)
            except Exception as e:
                entry["status"]="decode_err"; entry["err"]=str(e)[:100]; results[fid]=entry; continue
        else:
            open(path,"w",encoding="utf-8").write(stext)
        entry["status"]="ok"; entry["path"]=path; results[fid]=entry; continue
    # inline
    if content is None:
        entry["status"]="no_content"; entry["out"]=out[:300]; results[fid]=entry; continue
    if enc=="base64":
        try:
            raw=base64.b64decode(content); open(path,"wb").write(raw)
        except Exception as e:
            entry["status"]="decode_err"; entry["err"]=str(e)[:100]; results[fid]=entry; continue
    else:
        open(path,"w",encoding="utf-8").write(content)
    entry["status"]="ok"; entry["path"]=path; results[fid]=entry
json.dump(results, open("download_results.json","w"), ensure_ascii=False, indent=1)
from collections import Counter
print(Counter(v["status"] for v in results.values()))
