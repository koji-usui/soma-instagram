#!/usr/bin/env python3
"""Instagram post queue for 相馬水産 / SUSHI SOMA (koji-usui/soma-instagram).

queue.json lists every post. A post moves through these states:
  draft -> asked (numbered in an approval email) -> approved / rejected
  approved -> publishing -> published   (or missed / failed)

Subcommands
  list    [--from YYYY-MM-DD] [--to YYYY-MM-DD]
  ask     --from D --to D --batch NAME      number the draft posts in the range for one email
  email   --batch NAME [--out DIR] [--note-file F]   write subject.txt and body.html for that email
  decide  --batch NAME --msg GMAIL_ID [--ok all|1,2] [--ng 3,4]
  seen    --msg GMAIL_ID                    remember a reply that changed nothing
  publish [--run] [--now ISO] [--only ID] [--check-container]
          publish approved posts whose time has come (a dry run unless --run)

It runs in the Claude cloud environment. HTTPS requests to graph.facebook.com get the
Authorization header from the environment's network proxy, so this script never sees a token.
"""
import argparse
import html
import json
import subprocess
import sys
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "queue.json"
ACCOUNTS = ROOT / "accounts.json"
GRAPH = "https://graph.facebook.com/v27.0"
RAW = "https://raw.githubusercontent.com/koji-usui/soma-instagram/main/"
JST = timezone(timedelta(hours=9))
EARLY = timedelta(minutes=10)  # a post may go out up to 10 minutes before its time
LATE = timedelta(hours=3)      # later than this, the post is marked missed instead
MAX_ATTEMPTS = 2
WEEKDAY = "月火水木金土日"


# ---------- files ----------

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_queue(q):
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def when(p):
    return datetime.fromisoformat(p["publish_at"])


def jp_time(dt):
    dt = dt.astimezone(JST)
    return f"{dt.month}/{dt.day}（{WEEKDAY[dt.weekday()]}）{dt:%H:%M}"


def numbers(text):
    if not text:
        return set()
    text = text.replace("、", ",").replace("，", ",").replace(" ", ",")
    return {int(x) for x in text.split(",") if x.strip()}


def caption_of(p):
    return (ROOT / p["caption_file"]).read_text(encoding="utf-8").strip()


# ---------- list / ask / email / decide ----------

def cmd_list(a):
    q, acc = load(QUEUE), load(ACCOUNTS)
    for p in sorted(q["posts"], key=when):
        d = when(p).date()
        if a.frm and d < date.fromisoformat(a.frm):
            continue
        if a.to and d > date.fromisoformat(a.to):
            continue
        tag = f'{p["batch"]} #{p["no"]}' if p.get("batch") else "-"
        name = acc.get(p["store"], {}).get("name", p["store"])
        print(f'{jp_time(when(p))}  {name}  {p["title"]}  [{p["status"]}]  {tag}  {p["id"]}')


def cmd_ask(a):
    q, acc = load(QUEUE), load(ACCOUNTS)
    if any(p.get("batch") == a.batch for p in q["posts"]):
        sys.exit(f"batch {a.batch} already exists")
    lo, hi = date.fromisoformat(a.frm), date.fromisoformat(a.to)
    picked = [p for p in sorted(q["posts"], key=when)
              if p["status"] == "draft"
              and lo <= when(p).date() <= hi
              and acc.get(p["store"], {}).get("enabled")]
    for i, p in enumerate(picked, 1):
        p.update(status="asked", batch=a.batch, no=i)
    if picked:
        save_queue(q)
    print(json.dumps([{"no": p["no"], "id": p["id"]} for p in picked], ensure_ascii=False))


def cmd_email(a):
    q, acc = load(QUEUE), load(ACCOUNTS)
    ps = sorted([p for p in q["posts"] if p.get("batch") == a.batch], key=lambda p: p["no"])
    if not ps:
        sys.exit(f"no posts in batch {a.batch}")
    first, last = when(ps[0]), max(when(p) for p in ps)
    subject = f"【Instagram 投稿案】{first.month}/{first.day}〜{last.month}/{last.day}　{len(ps)}件［{a.batch}］"
    rows = []
    for p in ps:
        ac = acc[p["store"]]
        imgs = "".join(
            f'<img src="{RAW}{html.escape(i)}" width="216" alt="" '
            f'style="display:block;margin:0 0 6px;border:1px solid #ddd">' for i in p["images"])
        rows.append(
            '<tr>'
            f'<td style="padding:14px 12px 14px 0;vertical-align:top;border-top:1px solid #ddd;width:220px">{imgs}</td>'
            '<td style="padding:14px 0;vertical-align:top;border-top:1px solid #ddd">'
            f'<div style="font-size:18px;font-weight:bold">{p["no"]}．{html.escape(jp_time(when(p)))}</div>'
            f'<div style="margin:2px 0 8px">{html.escape(ac["name"])}（@{html.escape(ac["username"])}）　{html.escape(p["title"])}</div>'
            f'<div style="white-space:pre-wrap;font-size:13px;line-height:1.6;background:#f6f6f6;padding:8px 10px">{html.escape(caption_of(p))}</div>'
            '</td></tr>')
    body = (
        '<div style="font-family:sans-serif;font-size:14px;line-height:1.7;max-width:720px">'
        '<p>これからの Instagram の投稿案です。<b>このメールに返信して</b>、出してよいものを教えてください。</p>'
        '<ul>'
        '<li>全部よければ「<b>OK</b>」</li>'
        '<li>一部だけなら「<b>OK 1,3,5</b>」のように番号で</li>'
        '<li>出さないものは「<b>NG 2</b>」（例：「OK、ただし 2 は NG」）</li>'
        '<li><b>すでにスマホで予約したものは NG にしてください</b>（二重に投稿されるのを防ぐため）</li>'
        '</ul>'
        '<p>OK の返信がなかった投稿は出しません。返信は、それぞれの投稿の前の日までにお願いします。'
        '文を直したいときは、その番号を NG にして、直したい内容を書いてください。</p>'
        + (f'<div style="background:#fff8e1;border-left:4px solid #C9A85C;padding:8px 12px;margin:10px 0;'
           f'white-space:pre-wrap">{html.escape(Path(a.note_file).read_text(encoding="utf-8").strip())}</div>'
           if a.note_file else '') +
        f'<table style="border-collapse:collapse;width:100%">{"".join(rows)}</table>'
        f'<p style="color:#777;font-size:12px">このメールは自動で送っています（{html.escape(a.batch)}）。</p>'
        '</div>')
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "subject.txt").write_text(subject + "\n", encoding="utf-8")
    (out / "body.html").write_text(body + "\n", encoding="utf-8")
    print(json.dumps({"subject": subject, "body_html": str(out / "body.html"), "posts": len(ps)}, ensure_ascii=False))


def cmd_decide(a):
    q = load(QUEUE)
    if a.msg in q["processed_messages"]:
        print("already processed")
        return
    ps = {p["no"]: p for p in q["posts"] if p.get("batch") == a.batch}
    if not ps:
        sys.exit(f"no posts in batch {a.batch}")
    ok = set(ps) if a.ok == "all" else numbers(a.ok)
    ng = numbers(a.ng)
    unknown = (ok | ng) - set(ps)
    if unknown:
        sys.exit(f"unknown numbers in {a.batch}: {sorted(unknown)}")
    now = datetime.now(JST).isoformat(timespec="seconds")
    changed = []
    for n in sorted(ok - ng):
        p = ps[n]
        if p["status"] in ("asked", "rejected"):
            p.update(status="approved", approved_at=now, approval_msg=a.msg)
            changed.append(f"{n}: OK")
    for n in sorted(ng):
        p = ps[n]
        if p["status"] in ("asked", "approved"):
            p.update(status="rejected", approved_at=None, approval_msg=a.msg)
            changed.append(f"{n}: NG")
    q["processed_messages"].append(a.msg)
    save_queue(q)
    print(", ".join(changed) or "no change")


def cmd_seen(a):
    q = load(QUEUE)
    if a.msg not in q["processed_messages"]:
        q["processed_messages"].append(a.msg)
        save_queue(q)
    print("recorded")


# ---------- publish ----------

def curl_json(args):
    r = subprocess.run(["curl", "-sS", "--max-time", "90"] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"curl failed ({r.returncode}): {r.stderr.strip()[:300]}")
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"not JSON: {r.stdout[:300]}")
    if isinstance(data, dict) and "error" in data:
        e = data["error"]
        raise RuntimeError(f'Graph error {e.get("code")}/{e.get("error_subcode")}: {e.get("message")}')
    return data


def graph_get(path, **params):
    url = f"{GRAPH}/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return curl_json([url])


def graph_post(path, **fields):
    args = ["-X", "POST", f"{GRAPH}/{path}"]
    for k, v in fields.items():
        args += ["--data-urlencode", f"{k}={v}"]
    return curl_json(args)


def check_image(url):
    r = subprocess.run(["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code} %{content_type}",
                        "--max-time", "60", url], capture_output=True, text=True)
    code, _, ctype = r.stdout.strip().partition(" ")
    if code != "200":
        raise RuntimeError(f"image not reachable ({r.stdout.strip() or r.stderr.strip()}): {url}")
    return ctype


def squash(text):
    return "".join((text or "").split())


def already_on_instagram(ig, caption, since):
    data = graph_get(f"{ig}/media", fields="id,caption,timestamp,permalink", limit=12)
    head = squash(caption)[:60]
    for m in data.get("data", []):
        ts = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
        if ts >= since and squash(m.get("caption"))[:60] == head:
            return m
    return None


def make_container(ig, urls, caption):
    if len(urls) == 1:
        return graph_post(f"{ig}/media", image_url=urls[0], caption=caption)["id"]
    children = [graph_post(f"{ig}/media", image_url=u, is_carousel_item="true")["id"] for u in urls]
    return graph_post(f"{ig}/media", media_type="CAROUSEL", children=",".join(children), caption=caption)["id"]


def wait_ready(cid):
    for _ in range(10):
        status = graph_get(cid, fields="status_code").get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"container {cid} is {status}")
        time.sleep(6)
    raise RuntimeError(f"container {cid} was not ready in time")


def cmd_publish(a):
    if a.check_container and not a.only:
        sys.exit("--check-container needs --only")
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(JST)
    q, acc = load(QUEUE), load(ACCOUNTS)
    report, changed = [], False
    for p in sorted(q["posts"], key=when):
        if a.only and p["id"] != a.only:
            continue
        if not a.check_container and p["status"] not in ("approved", "publishing"):
            continue
        at = when(p)
        if not a.check_container and now < at - EARLY:
            continue
        ac = acc.get(p["store"], {})
        ig = ac.get("ig_user_id")
        entry = {"id": p["id"], "store": ac.get("name", p["store"]), "title": p["title"], "time": jp_time(at)}
        report.append(entry)
        if not ac.get("enabled") or not ig:
            entry["result"] = "skipped: this Instagram account is not connected yet"
            continue
        late = not a.check_container and now > at + LATE
        if late and p["status"] == "approved":
            entry["result"] = "missed: the time passed more than 3 hours ago"
            if a.run:
                p["status"] = "missed"
                changed = True
            continue
        caption = caption_of(p)
        urls = [RAW + i for i in p["images"]]
        try:
            dup = already_on_instagram(ig, caption, at - timedelta(days=2))
            if dup:
                entry["result"] = "already on Instagram: not posted again"
                entry["permalink"] = dup.get("permalink")
                if a.run:
                    p.update(status="published", media_id=dup["id"], permalink=dup.get("permalink"),
                             error="found already on Instagram, so not posted again")
                    changed = True
                continue
            if late:  # an earlier run stopped half-way and the time has passed: do not post late
                entry["result"] = "failed: an earlier run stopped half-way and the time has passed"
                if a.run:
                    p.update(status="failed", error="stopped half-way earlier; not posted late")
                    changed = True
                continue
            entry["image_type"] = [check_image(u) for u in urls]
            if a.check_container:
                cid = make_container(ig, urls, caption)
                wait_ready(cid)
                entry["result"] = f"container ready, NOT published (it expires in 24 hours): {cid}"
                continue
            if not a.run:
                entry["result"] = "dry run: would publish now"
                continue
            p["status"] = "publishing"
            p["attempts"] = p.get("attempts", 0) + 1
            save_queue(q)
            cid = make_container(ig, urls, caption)
            wait_ready(cid)
            mid = graph_post(f"{ig}/media_publish", creation_id=cid)["id"]
            link = graph_get(mid, fields="permalink").get("permalink")
            p.update(status="published", media_id=mid, permalink=link, error=None,
                     published_at=datetime.now(JST).isoformat(timespec="seconds"))
            entry["result"] = "published"
            entry["permalink"] = link
            changed = True
        except Exception as e:  # keep going with the other posts
            msg = str(e)[:500]
            entry["result"] = "failed"
            entry["error"] = msg
            if a.run:
                p["error"] = msg
                p["status"] = "failed" if p.get("attempts", 0) >= MAX_ATTEMPTS else "approved"
                changed = True
        if a.run:
            save_queue(q)
    if a.run and changed:
        save_queue(q)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list"); s.add_argument("--from", dest="frm"); s.add_argument("--to")
    s = sub.add_parser("ask"); s.add_argument("--from", dest="frm", required=True)
    s.add_argument("--to", required=True); s.add_argument("--batch", required=True)
    s = sub.add_parser("email"); s.add_argument("--batch", required=True); s.add_argument("--out", default="/tmp/igq_email")
    s.add_argument("--note-file", help="a short message shown above the posts (plain text)")
    s = sub.add_parser("decide"); s.add_argument("--batch", required=True); s.add_argument("--msg", required=True)
    s.add_argument("--ok"); s.add_argument("--ng")
    s = sub.add_parser("seen"); s.add_argument("--msg", required=True)
    s = sub.add_parser("publish"); s.add_argument("--run", action="store_true"); s.add_argument("--now")
    s.add_argument("--only"); s.add_argument("--check-container", action="store_true")
    a = ap.parse_args()
    {"list": cmd_list, "ask": cmd_ask, "email": cmd_email, "decide": cmd_decide,
     "seen": cmd_seen, "publish": cmd_publish}[a.cmd](a)


if __name__ == "__main__":
    main()
