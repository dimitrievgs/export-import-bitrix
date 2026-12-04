# Экспорт чата Bitrix24 — полная инструкция (без скачивания архивов)

Всё нужное — в одном файле: инструкция для агента + все скрипты целиком (из `export_scripts/`).
Работает на https://centr5rtc.bitrix24.ru/ (около 20 минут на чат).

## Что дать агенту (подставив свои значения)

```
используя скрипты из инструкции ниже (файл EXPORT-full.md), сделай экспорт чата, пришли архив в ответе
```

Если в запросе не указано, какой именно чат экспортировать (название или ID) и куда прислать архив —
сначала спроси это у пользователя, не угадывай сам.

## Порядок работы

1. Создай рабочую папку `chatexport/<chat>/`.
2. Сохрани в неё скрипты из этого файла (`collect_messages.py`, `download_files.py`, `merge_dump.py`).
3. В `collect_messages.py` поправь `DIALOG` и URL эндпоинта (`/v1/chats/<ID>/messages`) и пути вывода на рабочую папку.
   Запусти `python3 collect_messages.py` — скрипт идёт по пагинации (lastId / meta.hasMore) до конца истории.
   Убедись, что нет "CAP reached".
4. Получи метаданные всех FILE_ID (имя, размер) → `file_meta.json` (через REST-обёртку `/v1/chats/files/<ID>` или disk-методы).
5. Запусти `python3 download_files.py` — файлы лягут в `media/`, отчёт — `download_results.json`.
   Недоступные файлы (>10 МБ и т.п.) не прерывают процесс — попадут в дамп с пометкой.
6. В `merge_dump.py` впиши словарь пользователей чата (id → {name, avatar}) через im.user.get,
   поправь пути на рабочую папку, запусти `python3 merge_dump.py` → `chat_merged.json`.
   Проверь: число записей = TOTAL messages из шага 3.
7. Переименуй в `<chat>_merged.json`, упакуй ZIP `<chat>_dump.zip`:
   внутри `<chat>_merged.json` + папка `media/` (пути в `path` должны совпадать с расположением в архиве).
   Недоступные/слишком большие файлы в архив не включай — запись в JSON остаётся с пометкой.
8. Загрузи ZIP на Диск (disk.storage.uploadfile или imbot.file.add) и пришли архив сообщением в целевой чат.

## Правила для агента

- Не пропускай и не суммируй сообщения — нужен 1:1 дамп; пагинация до конца истории.
- Не редактируй логику скриптов — только константы/пути под текущий чат и рабочую папку.
- Если скрипт упал — разбери ошибку по выводу и продолжи с этого места; скачанное не перекачивай.
- После отправки архива временную рабочую папку удали.

## Формат итогового дампа (`chat_merged.json`)

```json
[
  {
    "source": "bitrix",
    "author": "Имя Фамилия",
    "avatar": "URL аватара или пустая строка",
    "timestamp": "YYYY-MM-DD HH:MM:SS",
    "text": "текст сообщения",
    "files": [{"name": "имя файла", "path": "media/имя_файла"}]
  }
]
```

## Скрипт 1: collect_messages.py

```python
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
```

## Скрипт 2: download_files.py

```python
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
```

## Скрипт 3: merge_dump.py

```python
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
```
