#!/usr/bin/env python3
"""Import a chat dump into the private self-chat (target).

Correctly handles messages WITH file attachments: uploads each local file
from media/ into the chat (each upload posts a message), and for messages
whose files are unavailable, posts a text note.  Also sends the remaining
text-only messages.  Tracks progress in state.json so a run interrupted
mid-way resumes where it left off.
"""
import json
import os
import sys
import subprocess
import base64
import tempfile

BASE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(BASE, "manifest.json")
STATE = os.path.join(BASE, "state.json")
MEDIA = os.path.join(BASE, "media")
CHAT = "135"            # private self-chat (dialog id) for messages
CHAT_FILE = "chat2387"  # chat id for file uploads


def norm(t):
    return " ".join((t or "").lower().split())


def build_body(x):
    a = x.get("author") or ""
    ts = x.get("timestamp") or ""
    hm = ts[11:16] if len(ts) >= 16 else ""
    date = ts[5:10] if len(ts) >= 10 else ""
    txt = x.get("text") or ""
    if a:
        return "%s (%s %s)\n%s" % (a, date, hm, txt)
    return txt


def _run(cmd, stdin_text=None, stdin_bytes=None):
    """Run a command capturing output. stdin_text->file, stdin_bytes->bytes file."""
    d = tempfile.mkdtemp(prefix="imp-")
    inp = None
    if stdin_bytes is not None:
        inp = os.path.join(d, "data.bin")
        with open(inp, "wb") as f:
            f.write(stdin_bytes)
    elif stdin_text is not None:
        inp = os.path.join(d, "data.txt")
        with open(inp, "w", encoding="utf-8") as f:
            f.write(stdin_text)
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0, r.stdout, r.stderr


def send_message(text):
    """Post a text message to the target chat. Returns (ok, out, err)."""
    d = tempfile.mkdtemp(prefix="imp-")
    with open(os.path.join(d, "val"), "w", encoding="utf-8") as f:
        f.write(text)
    enc = r'''
import os, sys, json
d = sys.argv[1]
value = open(os.path.join(d, "val"), encoding="utf-8").read().rstrip("\r\n")
if value == "":
    sys.exit("empty text")
print(json.dumps({"message": value}))
'''
    argjson = os.path.join(d, "arg.json")
    subprocess.run([sys.executable, "-c", enc, d], check=True,
                   stdout=open(argjson, "w"), stderr=subprocess.PIPE)
    cmd = ["python3", "/bin/b24_rest_wrapper.py", "call", "POST",
           "/v1/chats/135/messages", "--body", "@" + argjson, "--confirm-write"]
    return _run(cmd)


def upload_file(filename, content_bytes, message=None):
    """Upload a file to the target chat (posts a message). Returns (ok, out, err)."""
    d = tempfile.mkdtemp(prefix="imp-")
    with open(os.path.join(d, "name"), "w", encoding="utf-8") as f:
        f.write(filename)
    with open(os.path.join(d, "content"), "wb") as f:
        f.write(content_bytes)
    if message is not None:
        with open(os.path.join(d, "msg"), "w", encoding="utf-8") as f:
            f.write(message)
    enc = r'''
import os, sys, base64, json
d = sys.argv[1]
name = open(os.path.join(d, "name"), encoding="utf-8").read().rstrip("\r\n")
if not name.strip():
    sys.exit("filename is empty")
data = open(os.path.join(d, "content"), "rb").read()
body = {"filename": name, "content": base64.b64encode(data).decode()}
msgp = os.path.join(d, "msg")
if os.path.exists(msgp):
    body["message"] = open(msgp, encoding="utf-8").read().rstrip("\r\n")
print(json.dumps(body))
'''
    argjson = os.path.join(d, "arg.json")
    subprocess.run([sys.executable, "-c", enc, d], check=True,
                   stdout=open(argjson, "w"), stderr=subprocess.PIPE)
    cmd = ["python3", "/bin/b24_rest_wrapper.py", "call", "POST",
           "/v1/chats/chat2387/files", "--body", "@" + argjson, "--confirm-write"]
    return _run(cmd)


def process_message(x, state, failures):
    """Process one manifest message (files + text). Returns (ok, note)."""
    i = x["i"]
    files = x.get("files") or []
    body_text = build_body(x)
    if not files:
        ok, out, err = send_message(body_text)
        return ok, "text" if ok else ("FAIL:" + err[-300:])

    # Message with attachments.
    first = True
    for f in files:
        name = f.get("name", "")
        path = f.get("path")
        if f.get("unavailable") or not path:
            # No local bytes: post a note instead of the file.
            note = "\n[вложение недоступно: %s]" % name
            note_text = body_text + note if body_text.strip() else (
                "%s\n%s" % (body_text.split("\n")[0], note) if "\n" in body_text else note)
            if not body_text.strip():
                # keep author/date header if present
                header = build_body(x).split("\n")[0] if x.get("author") else ""
                note_text = ("%s\n%s" % (header, note)) if header else note
            ok, out, err = send_message(note_text)
            if not ok:
                return False, "FAIL unavail:" + err[-300:]
            continue

        full = os.path.join(MEDIA, os.path.basename(path))
        if not os.path.exists(full):
            place = "\n[вложение недоступно: %s]" % name
            hdr = build_body(x).split("\n")[0] if x.get("author") else ""
            ok, out, err = send_message(("%s\n%s" % (hdr, place)) if hdr else place)
            if not ok:
                return False, "FAIL missing:" + err[-300:]
            continue

        with open(full, "rb") as fh:
            data = fh.read()
        # attach the caption+text as the message on the first file only
        msg = body_text if first else None
        ok, out, err = upload_file(name, data, msg)
        first = False
        if not ok:
            # The upload failed (outcome unknown); do NOT repeat blindly. Post a
            # placeholder so the import is not blocked, record it for the report.
            hdr = build_body(x).split("\n")[0] if x.get("author") else ""
            place = "\n[вложение недоступно: %s]" % name
            note_text = ("%s\n%s" % (hdr, place)) if hdr else place
            sob, sout, serr = send_message(note_text)
            failures.append("%s (%s)" % (name, x["timestamp"]))
            continue
    return True, "files"


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    manifest = json.load(open(MANIFEST, encoding="utf-8"))
    state = json.load(open(STATE, encoding="utf-8"))
    done = set(state.get("done", []))
    done_count = len(done)
    processed = 0
    stopped = None
    failures = []
    for x in manifest:
        if processed >= n:
            break
        if x["i"] in done:
            continue
        ok, note = process_message(x, state, failures)
        if not ok:
            stopped = "idx %d: %s" % (x["i"], note)
            break
        done.add(x["i"])
        done_count += 1
        processed += 1
    state["done"] = sorted(done)
    state.setdefault("total_sent", 0)
    state["total_sent"] += processed
    json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)
    print("processed this batch: %d | total done: %d/%d" % (processed, done_count, len(manifest)))
    if failures:
        print("UPLOAD FAILURES this batch:")
        for f in failures:
            print("  -", f)
    if stopped:
        print("STOPPED:", stopped)


if __name__ == "__main__":
    main()
