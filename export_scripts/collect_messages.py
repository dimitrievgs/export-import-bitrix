import json, subprocess, sys

DIALOG = "71"

def call(args):
    p = subprocess.run(args, capture_output=True, text=True)
    return p

# page through messages newest-first using lastId
msgs = []
last_id = None
page = 0
while True:
    q = {"limit": 50}
    if last_id:
        q["lastId"] = last_id
    p = call(["python3","/bin/b24_rest_wrapper.py","call","GET","/v1/chats/71/messages","--query",json.dumps(q)])
    out = p.stdout.strip()
    try:
        data = json.loads(out)
    except Exception as e:
        print("PARSE FAIL page", page, "exit", p.returncode)
        print(out[-2000:])
        sys.exit(1)
    items = data["data"]["messages"]
    msgs.extend(items)
    meta = data.get("meta", {})
    if not meta.get("hasMore") or not meta.get("nextLastId"):
        break
    last_id = meta["nextLastId"]
    page += 1
    if page > 500:
        print("CAP reached")
        break

print("TOTAL messages:", len(msgs))
# collect file ids from params
file_ids = set()
for m in msgs:
    for k,v in (m.get("params") or {}).items():
        if k == "FILE_ID":
            if isinstance(v, list):
                for x in v: file_ids.add(x)
            else:
                file_ids.add(v)
print("FILE_ID count:", len(file_ids), sorted(file_ids)[:200])
json.dump(msgs, open("/workspace/.work/chatexport/messages.json","w"), ensure_ascii=False, indent=1)
print("saved messages.json")
