#!/usr/bin/env python3
"""Make Instagram post drafts for 相馬水産 (koji-usui/soma-instagram).

library/<store>/index.json lists the photos one store may use. Photos come from
  - the store's own past Instagram posts   (source "instagram", added by harvest)
  - photos the owner sends by email          (source "mail", added by add-photo)
  - photos added by hand                     (source "local")
A photo is only ever used for the store whose folder it is in.

Subcommands
  harvest   [--store KEY] [--limit N]
            copy the store's own past Instagram photos into its library and refresh
            likes / reach / saves. Safe to run again: known posts are only updated.
  add-photo --store KEY --file PATH [--note TEXT] [--source mail|local] [--msg GMAIL_ID]
  skip      --file LIBRARY_FILE --reason TEXT      never offer this photo again
  photos    --store KEY [--json]                   the photos, least recently used first
  slots     --week-of YYYY-MM-DD                   free posting slots of that week (enabled stores)
  render    --store KEY --photo FILE --copy T --sub T [--en T] [--pos "50% 50%"] --out PATH
            a test picture only; nothing else changes
  draft     --store KEY --at ISO --slug ascii-words --title T --photo FILE --copy T --sub T
            [--en T] [--pos "50% 40%"] --caption-file PATH
            render posts/<id>/1.jpg, copy the caption and add the post to queue.json as a draft
  redraw    --id ID [--copy T] [--sub T] [--en T] [--pos ..] [--title T] [--caption-file PATH]
            change an automatic draft that has not been asked yet
  drop      --id ID                                remove an automatic draft that has not been asked yet

Network: graph.facebook.com gets its Authorization header from the environment's proxy.
Instagram photo files come from *.cdninstagram.com / *.fbcdn.net, which the environment
must allow; when they are blocked, harvest still records the posts and retries the files later.
"""
import argparse
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import igq  # noqa: E402  (same folder: queue, accounts, Graph helpers)

from PIL import Image, ImageOps  # noqa: E402

try:  # iPhone photos (HEIC) need `pip install pillow-heif`; without it they cannot be opened
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

ROOT = igq.ROOT
LIB = ROOT / "library"
TPL = ROOT / "templates"
JST = igq.JST
LONG_SIDE = 1600


# ---------- library files ----------

def lib_index_path(store):
    return LIB / store / "index.json"


def load_lib(store):
    p = lib_index_path(store)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def save_lib(store, items):
    p = lib_index_path(store)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def accounts():
    return igq.load(igq.ACCOUNTS)


def store_or_die(key):
    acc = accounts()
    if key not in acc:
        sys.exit(f"unknown store {key}; known: {', '.join(acc)}")
    return acc[key]


def save_photo(src_path, dst_path):
    """Store a photo upright, RGB, long side at most LONG_SIDE, as JPEG."""
    im = Image.open(src_path)
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((LONG_SIDE, LONG_SIDE), Image.LANCZOS)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst_path, "JPEG", quality=88, optimize=True)
    return im.size


def rel(path):
    return str(Path(path).resolve().relative_to(ROOT)).replace("\\", "/")


def now_iso():
    return datetime.now(JST).isoformat(timespec="seconds")


# ---------- harvest ----------

def download(url, dst):
    r = subprocess.run(["curl", "-sS", "-L", "--max-time", "90", "-o", str(dst), "-w", "%{http_code}", url],
                       capture_output=True, text=True)
    code = r.stdout.strip()
    if r.returncode != 0 or code != "200":
        raise RuntimeError(f"download failed (HTTP {code or '-'}): {r.stderr.strip()[:200]}")


def media_pages(ig, limit):
    fields = ("id,caption,media_type,media_url,thumbnail_url,timestamp,permalink,like_count,comments_count,"
              "children{id,media_type,media_url,thumbnail_url}")
    got, after = [], None
    while len(got) < limit:
        params = {"fields": fields, "limit": min(50, limit - len(got))}
        if after:
            params["after"] = after
        data = igq.graph_get(f"{ig}/media", **params)
        got += data.get("data", [])
        after = data.get("paging", {}).get("cursors", {}).get("after")
        if not after or not data.get("paging", {}).get("next"):
            break
    return got


def insights(mid):
    try:
        data = igq.graph_get(f"{mid}/insights", metric="reach,saved")
    except Exception:
        return {}
    out = {}
    for m in data.get("data", []):
        vals = m.get("values") or [{}]
        out[m["name"]] = vals[0].get("value")
    return out


def cmd_harvest(a):
    acc = accounts()
    keys = [a.store] if a.store else [k for k, v in acc.items() if v.get("enabled") and v.get("ig_user_id")]
    summary = []
    for key in keys:
        ac = acc[key]
        ig = ac.get("ig_user_id")
        if not ig:
            summary.append({"store": key, "error": "no Instagram account connected"})
            continue
        items = load_lib(key)
        by_id = {(it.get("media_id"), it.get("part", 0)): it for it in items if it.get("source") == "instagram"}
        s = {"store": key, "posts_seen": 0, "new": 0, "downloaded": 0, "failed": 0, "first_error": None}
        try:
            media = media_pages(ig, a.limit)
        except Exception as e:
            s["first_error"] = str(e)[:300]
            summary.append(s)
            continue
        for n, m in enumerate(media):
            s["posts_seen"] += 1
            parts = []
            if m.get("media_type") == "CAROUSEL_ALBUM":
                for k, c in enumerate((m.get("children") or {}).get("data", [])):
                    if c.get("media_type") == "IMAGE":
                        parts.append((k, c.get("media_url"), False))
                    elif c.get("thumbnail_url"):
                        parts.append((k, c.get("thumbnail_url"), True))
            elif m.get("media_type") == "IMAGE":
                parts.append((0, m.get("media_url"), False))
            elif m.get("thumbnail_url"):
                parts.append((0, m.get("thumbnail_url"), True))
            stats = insights(m["id"]) if n < 30 else {}
            for k, url, is_video in parts:
                it = by_id.get((m["id"], k))
                if not it:
                    it = {"file": None, "source": "instagram", "media_id": m["id"], "part": k,
                          "video_thumb": is_video, "added_at": now_iso(), "used": [], "skip": False}
                    items.append(it)
                    by_id[(m["id"], k)] = it
                    s["new"] += 1
                it.update(permalink=m.get("permalink"), posted_at=m.get("timestamp"),
                          caption=(m.get("caption") or "")[:1500], media_type=m.get("media_type"),
                          likes=m.get("like_count"), comments=m.get("comments_count"))
                if stats:
                    it.update(reach=stats.get("reach"), saved=stats.get("saved"))
                if it.get("file") or it.get("skip") or not url:
                    continue
                day = (m.get("timestamp") or "")[:10].replace("-", "")
                dst = LIB / key / f"ig_{day}_{m['id']}_{k}.jpg"
                try:
                    with tempfile.TemporaryDirectory() as td:
                        tmp = Path(td) / "in"
                        download(url, tmp)
                        w, h = save_photo(tmp, dst)
                    it.update(file=rel(dst), size=[w, h], download_error=None)
                    s["downloaded"] += 1
                except Exception as e:
                    it["download_error"] = str(e)[:200]
                    s["failed"] += 1
                    s["first_error"] = s["first_error"] or str(e)[:200]
        items.sort(key=lambda it: it.get("posted_at") or it.get("added_at") or "", reverse=True)
        save_lib(key, items)
        summary.append(s)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


# ---------- add-photo / skip / photos ----------

def cmd_add_photo(a):
    store_or_die(a.store)
    src = Path(a.file)
    digest = hashlib.sha1(src.read_bytes()).hexdigest()
    items = load_lib(a.store)
    for it in items:
        if it.get("sha1") == digest:
            print(json.dumps({"result": "already in the library", "file": it["file"]}, ensure_ascii=False))
            return
    day = datetime.now(JST).strftime("%Y%m%d")
    n = 1
    while (LIB / a.store / f"{a.source}_{day}_{n}.jpg").exists():
        n += 1
    dst = LIB / a.store / f"{a.source}_{day}_{n}.jpg"
    w, h = save_photo(src, dst)
    it = {"file": rel(dst), "source": a.source, "note": a.note or "", "msg": a.msg, "sha1": digest,
          "size": [w, h], "added_at": now_iso(), "used": [], "skip": False}
    items.insert(0, it)
    save_lib(a.store, items)
    print(json.dumps({"result": "added", "file": it["file"], "size": [w, h]}, ensure_ascii=False))


def find_item(file):
    file = file.replace("\\", "/")
    m = re.match(r"library/([^/]+)/", file)
    if not m:
        sys.exit(f"not a library file: {file}")
    store = m.group(1)
    items = load_lib(store)
    for it in items:
        if it.get("file") == file:
            return store, items, it
    sys.exit(f"not in library/{store}/index.json: {file}")


def cmd_skip(a):
    store, items, it = find_item(a.file)
    it.update(skip=True, skip_reason=a.reason)
    save_lib(store, items)
    print("skipped")


def last_used(it):
    return max((u["at"] for u in it.get("used", [])), default="")


def cmd_photos(a):
    store_or_die(a.store)
    items = [it for it in load_lib(a.store) if it.get("file") and not it.get("skip")]
    items.sort(key=lambda it: (last_used(it), {"mail": 0, "local": 1}.get(it["source"], 2),
                               -(it.get("reach") or 0)))
    if a.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for it in items:
        text = it.get("note") or it.get("caption") or ""
        text = " ".join(text.split())[:70]
        print(f'{it["file"]}  [{it["source"]}{" video" if it.get("video_thumb") else ""}]  '
              f'posted={(it.get("posted_at") or "")[:10]}  likes={it.get("likes")}  reach={it.get("reach")}  '
              f'saved={it.get("saved")}  last_used={last_used(it)[:10] or "-"}  {text}')


# ---------- slots ----------

def in_ranges(d, ranges):
    return any(date.fromisoformat(lo) <= d <= date.fromisoformat(hi) for lo, hi in ranges)


def cmd_slots(a):
    monday = date.fromisoformat(a.week_of)
    monday -= timedelta(days=monday.weekday())
    acc, q = accounts(), igq.load(igq.QUEUE)
    out = []
    for key, ac in acc.items():
        if not (ac.get("enabled") and ac.get("ig_user_id")):
            continue
        hh, mm = map(int, ac.get("post_time", "11:00").split(":"))
        for wd in ac.get("post_days", [1, 4]):
            d = monday + timedelta(days=wd)
            taken = [p["id"] for p in q["posts"]
                     if p["store"] == key and igq.when(p).date() == d and p["status"] != "rejected"]
            at = datetime(d.year, d.month, d.day, hh, mm, tzinfo=JST)
            out.append({"store": key, "name": ac["name"], "at": at.isoformat(),
                        "day": igq.jp_time(at), "free": not taken, "taken_by": taken,
                        "closed_that_day": in_ranges(d, ac.get("closed", []))})
    print(json.dumps(out, ensure_ascii=False, indent=2))


# ---------- render / draft ----------

def chrome():
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        p = shutil.which(n)
        if p:
            return p
    sys.exit("Chrome is not installed")


def render(store, photo, copy, sub, en, pos, out_jpg):
    ac = store_or_die(store)
    photo = ROOT / photo
    if not photo.exists():
        sys.exit(f"photo not found: {photo}")
    fields = {
        "CLASS": "nomark" if ac.get("nomark") else "",
        "POS": pos or "50% 50%",
        "ALT": copy,
        "COPY": copy,
        "COPY_CLASS": "long" if len(copy) > 15 else "",
        "SUB": sub,
        "EN": en or "",
        "STORE": ac.get("plate_name", ac["name"]),
        "ADDR": ac.get("plate_addr", ""),
    }
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        for f in ("post.css", "fonts.css"):
            shutil.copy(TPL / f, td / f)
        shutil.copytree(TPL / "img", td / "img")
        im = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
        im.save(td / "photo.jpg", "JPEG", quality=92)
        page = (TPL / "photo_post.html").read_text(encoding="utf-8")
        for k, v in fields.items():
            page = page.replace("{{%s}}" % k, html.escape(v, quote=True))
        if not fields["EN"]:
            page = page.replace('　<span class="en"></span>', "")
        (td / "index.html").write_text(page, encoding="utf-8")
        png = td / "shot.png"
        base = ["--disable-gpu", "--no-sandbox", "--hide-scrollbars", "--force-device-scale-factor=1",
                "--window-size=1080,1350", "--virtual-time-budget=20000", f"--screenshot={png}",
                (td / "index.html").as_uri()]
        for mode in ("--headless=new", "--headless"):
            r = subprocess.run([chrome(), mode] + base, capture_output=True, text=True, timeout=180)
            if png.exists():
                break
        if not png.exists():
            sys.exit(f"Chrome made no picture: {r.stderr[-500:]}")
        shot = Image.open(png).convert("RGB")
        if shot.size != (1080, 1350):
            shot = shot.crop((0, 0, 1080, 1350))
        out_jpg = Path(out_jpg)
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        shot.save(out_jpg, "JPEG", quality=90, optimize=True)
    return out_jpg


def cmd_render(a):
    out = render(a.store, a.photo, a.copy, a.sub, a.en, a.pos, a.out)
    print(json.dumps({"result": "rendered", "file": str(out)}, ensure_ascii=False))


def check_caption(text):
    problems = []
    if len(text) > 2200:
        problems.append(f"caption is {len(text)} characters (Instagram allows 2200)")
    if len(re.findall(r"#\S+", text)) > 30:
        problems.append("more than 30 hashtags")
    return problems


def cmd_draft(a):
    ac = store_or_die(a.store)
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", a.slug):
        sys.exit("--slug must be lowercase ascii words joined by '-'")
    at = datetime.fromisoformat(a.at)
    if at.tzinfo is None:
        at = at.replace(tzinfo=JST)
    caption = Path(a.caption_file).read_text(encoding="utf-8").strip()
    problems = check_caption(caption)
    if problems:
        sys.exit("; ".join(problems))
    store, items, item = find_item(a.photo)
    if store != a.store:
        sys.exit(f"this photo belongs to {store}, not {a.store}")
    if item.get("skip"):
        sys.exit(f"this photo is marked skip: {item.get('skip_reason')}")
    q = igq.load(igq.QUEUE)
    ids = {p["id"] for p in q["posts"]}
    pid = f"{at:%Y%m%d}-{a.store}-{a.slug}"
    n = 2
    while pid in ids:
        pid = f"{at:%Y%m%d}-{a.store}-{a.slug}-{n}"
        n += 1
    folder = ROOT / "posts" / pid
    render(a.store, a.photo, a.copy, a.sub, a.en, a.pos, folder / "1.jpg")
    (folder / "caption.txt").write_text(caption + "\n", encoding="utf-8")
    q["posts"].append({
        "id": pid, "store": a.store, "title": a.title, "publish_at": at.isoformat(),
        "images": [f"posts/{pid}/1.jpg"], "caption_file": f"posts/{pid}/caption.txt",
        "status": "draft", "batch": None, "no": None, "approved_at": None, "approval_msg": None,
        "attempts": 0, "media_id": None, "permalink": None, "published_at": None, "error": None,
        "photo": a.photo, "made_by": "auto",
        "render": {"copy": a.copy, "sub": a.sub, "en": a.en or "", "pos": a.pos or "50% 50%"},
    })
    q["posts"].sort(key=igq.when)
    igq.save_queue(q)
    item.setdefault("used", []).append({"post": pid, "at": at.isoformat()})
    save_lib(store, items)
    print(json.dumps({"result": "draft added", "id": pid, "image": f"posts/{pid}/1.jpg",
                      "time": igq.jp_time(at), "store": ac["name"]}, ensure_ascii=False))


def cmd_redraw(a):
    """Render a draft again with a different crop or text (only while it is still a draft)."""
    q = igq.load(igq.QUEUE)
    p = next((p for p in q["posts"] if p["id"] == a.id), None)
    if not p:
        sys.exit(f"no post {a.id}")
    if p["status"] != "draft" or p.get("made_by") != "auto":
        sys.exit("only automatic drafts that have not been asked yet can be redrawn")
    r = dict(p.get("render") or {})
    for k in ("copy", "sub", "en", "pos"):
        v = getattr(a, k)
        if v is not None:
            r[k] = v
    render(p["store"], p["photo"], r["copy"], r["sub"], r.get("en"), r.get("pos"), ROOT / p["images"][0])
    if a.caption_file:
        caption = Path(a.caption_file).read_text(encoding="utf-8").strip()
        problems = check_caption(caption)
        if problems:
            sys.exit("; ".join(problems))
        (ROOT / p["caption_file"]).write_text(caption + "\n", encoding="utf-8")
    if a.title:
        p["title"] = a.title
    p["render"] = r
    igq.save_queue(q)
    print(json.dumps({"result": "redrawn", "id": p["id"], "image": p["images"][0]}, ensure_ascii=False))


def cmd_drop(a):
    """Remove an automatic draft that was never asked (for example a bad one), and free its photo."""
    q = igq.load(igq.QUEUE)
    p = next((p for p in q["posts"] if p["id"] == a.id), None)
    if not p:
        sys.exit(f"no post {a.id}")
    if p["status"] != "draft" or p.get("made_by") != "auto":
        sys.exit("only automatic drafts that have not been asked yet can be dropped")
    q["posts"].remove(p)
    igq.save_queue(q)
    shutil.rmtree(ROOT / "posts" / p["id"], ignore_errors=True)
    if p.get("photo"):
        store, items, item = find_item(p["photo"])
        item["used"] = [u for u in item.get("used", []) if u.get("post") != p["id"]]
        save_lib(store, items)
    print(json.dumps({"result": "dropped", "id": p["id"]}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("harvest"); s.add_argument("--store"); s.add_argument("--limit", type=int, default=100)
    s = sub.add_parser("add-photo"); s.add_argument("--store", required=True); s.add_argument("--file", required=True)
    s.add_argument("--note"); s.add_argument("--source", default="mail", choices=["mail", "local"]); s.add_argument("--msg")
    s = sub.add_parser("skip"); s.add_argument("--file", required=True); s.add_argument("--reason", required=True)
    s = sub.add_parser("photos"); s.add_argument("--store", required=True); s.add_argument("--json", action="store_true")
    s = sub.add_parser("slots"); s.add_argument("--week-of", required=True)
    for name in ("render", "draft"):
        s = sub.add_parser(name)
        s.add_argument("--store", required=True); s.add_argument("--photo", required=True)
        s.add_argument("--copy", required=True); s.add_argument("--sub", required=True)
        s.add_argument("--en"); s.add_argument("--pos")
        if name == "render":
            s.add_argument("--out", required=True)
        else:
            s.add_argument("--at", required=True); s.add_argument("--slug", required=True)
            s.add_argument("--title", required=True); s.add_argument("--caption-file", required=True)
    s = sub.add_parser("redraw"); s.add_argument("--id", required=True)
    for k in ("copy", "sub", "en", "pos", "title", "caption-file"):
        s.add_argument(f"--{k}")
    s = sub.add_parser("drop"); s.add_argument("--id", required=True)
    a = ap.parse_args()
    {"harvest": cmd_harvest, "add-photo": cmd_add_photo, "skip": cmd_skip, "photos": cmd_photos,
     "slots": cmd_slots, "render": cmd_render, "draft": cmd_draft, "redraw": cmd_redraw,
     "drop": cmd_drop}[a.cmd](a)


if __name__ == "__main__":
    main()
