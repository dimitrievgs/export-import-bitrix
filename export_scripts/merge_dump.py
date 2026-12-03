import json, os, datetime

msgs=json.load(open("messages.json"))
results=json.load(open("download_results.json"))
user={"71":{"name":"Григорий Димитриев","avatar":"..."}}
AUTHOR=lambda aid: user.get(str(aid),{}).get("name","") or ""
AVATAR=lambda aid: user.get(str(aid),{}).get("avatar","") or ""
def ts(s):
    try: return datetime.datetime.fromisoformat(s.replace("Z","+00:00"))
    except Exception: return None
records=[]
for m in msgs:
    aid=m.get("author_id"); date=m.get("date"); text=m.get("text") or ""
    files=[]
    for k,v in (m.get("params") or {}).items():
        if k=="FILE_ID":
            ids=v if isinstance(v,list) else [v]
            for fid in ids:
                r=results.get(str(fid)) or results.get(fid) or {}
                if r.get("status")=="ok":
                    files.append({"name":r.get("name"),"fileId":fid,"path":r.get("path")})
                else:
                    files.append({"name":r.get("name") or ("file-%s"%fid),"fileId":fid,"unavailable":True})
    records.append({"source":"bitrix","author":AUTHOR(aid),"avatar":AVATAR(aid),
        "timestamp":date or "","text":text,"files":files})
records.sort(key=lambda r: ts(r["timestamp"]) or datetime.datetime.max)
json.dump(records, open("chat_merged.json","w"), ensure_ascii=False, indent=1)
