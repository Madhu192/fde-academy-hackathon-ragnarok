"""Ask a few scenario questions by id and print the replies: python eval/ask_subset.py D1 F2 ..."""
import json, sys, urllib.request
URL = "http://127.0.0.1:8000/ask"
ids = set(sys.argv[1:])
for line in open("scenarios/questions.jsonl"):
    q = json.loads(line)
    if q["id"] in ids or q["scenario"] in ids:
        body = json.dumps({k: q[k] for k in ("question", "user", "conversation_id")}).encode()
        req = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(req, timeout=90))
        print(q["id"], json.dumps(r, ensure_ascii=False)[:700], "\n")
