# Making the weekly drafts

Every Monday the cloud task makes **next week's** Instagram drafts (Monday to Sunday) for every
enabled store in `accounts.json`, then emails them to the owner. Nothing is posted without the
owner's OK by email. Tools: `scripts/studio.py` (photos, pictures, drafts) and `scripts/igq.py`
(queue, approval email, publishing).

## 0. Photos the owner sends by email

The owner sends new photos from usui@somasuisan.com to the connected Gmail with the subject
「写真 店名」 (the body may say what the dish is). Search with the Gmail connector:
`from:usui@somasuisan.com has:attachment subject:写真 newer_than:10d`, with includeTrash set to true
(the owner sometimes tidies emails into the trash; they still count).

Which store: read the subject first, then the body. Match these words only:

| store | words |
|---|---|
| ginza | 銀座店, コリドー |
| ginza_sushi | 鮨処, 銀座鮨, 寿司処 |
| toyosu | 豊洲, 千客万来 |
| musako | 武蔵小山, むさこ |
| okei | おけい, 外苑前 |
| fujimi | 富士見 |
| la | LA, SOMA LA, ハリウッド |

「銀座」 alone, two stores, or no store word: do not guess. Import nothing from that email and say
in the email note: 「件名『…』の写真は店が分からないため取り込んでいません。件名を『写真 店名』にして送り直してください」.

For each image attachment (jpg, jpeg, png, heic, heif; not pdf or video) of each message:
1. `grep -rl '"msg": "<messageId>"' library/*/index.json` — if found, this message was already imported; skip it.
2. Get the file with the connector's `download_gmail_attachment` (messageId + filename). Find where
   it was saved: the path in the tool result, or else the newest image file under /tmp or
   ~/.claude created after you started the download. HEIC/HEIF: run `pip install -q pillow-heif` once first.
3. `python3 scripts/studio.py add-photo --store <key> --file <path> --source mail --msg <messageId> --note "<what the email says about the photo, short; empty if nothing>"`
4. Read the new library file. If it shows a recognisable face, a document or mostly text, run
   `studio.py skip` on it (see section 3).
If an attachment cannot be saved to a file, say so in the email note with the file name.

## 1. Slots

`python3 scripts/studio.py slots --week-of <next Monday>` lists each store's posting slots
(`post_days`, `post_time` in accounts.json: Tuesday and Friday 11:00). Make one draft per slot where
`free` is true. Skip a slot when `closed_that_day` is true (the store is closed that day).

## 2. Facts you may use

- `stores/<store>.md`: the confirmed facts, the items that are no longer sold, and items that must
  not be used yet.
- The caption of the past post a photo came from, only if that post is at most 12 months old
  (older menus may have changed). The `note` of a photo the owner sent by email.

Never write what these do not say: no prices, opening hours, "limited", "today only", rankings
("No.1", "人気1位"), grades or origins (本まぐろ, 天然, 産地), awards, health claims. Never invent
a dish. When you cannot tell what a dish is from these sources, do not name it: write about the
store, the mood or tuna in general, or pick another photo. Items in "売っていない" or "分からない" in
`stores/<store>.md` are never shown or named.

Two more rules:
- **Event and limited items.** If the past post a photo came from presents the dish as an event or a
  one-off (やりすぎシリーズ, 無くなり次第終了, 数量限定, 本日の…, 入荷しましたら, チャレンジ, a course
  of the day), do not use that photo unless `stores/<store>.md` lists the dish as sold now. Showing it
  would make guests expect a dish that may not be there.
- **The shop itself.** Do not describe seats, a counter, private rooms, the view, the staff or the
  service unless `stores/<store>.md` says so.

## 3. Photos

`python3 scripts/studio.py photos --store <store>` lists the store's photos, least recently used first.
A photo may only be used for the store whose library folder it is in.

Look at each candidate (Read the jpg) before choosing. Prefer, in this order:
1. photos the owner sent by email (`mail`) that were never used,
2. photos not used in the last 8 weeks, with more reach / saves,
3. anything else that is suitable.

Never use, and mark with `studio.py skip --file <f> --reason <why>` so it is not offered again:
recognisable faces of staff or guests, documents, receipts, screenshots, flyers or pictures that are
mostly text or already designed with text, prices on the picture, items that are no longer sold,
blurry, dark or very small pictures. Use a video thumbnail (`video`) only when nothing else is left.
Do not use the same photo twice within 8 weeks, and do not show the same dish twice in a row for a store.

If a store has no suitable photo for a slot, make no draft for it and say so in the email note
("〇〇店の写真が足りません。写真を送ってください").

## 4. The picture text

- `--copy`: the headline, Japanese, up to 15 characters (16 to 20 is allowed, the font gets smaller),
  calm and appetising, often ending with "。", like 「まぐろの、勝つサンド。」「年の瀬の豊洲で、焼きたてを。」
- `--sub`: one short Japanese line, up to about 34 characters.
- `--en`: up to about 4 English words, or leave it out. Example: "Hot off the grill."
- `--pos`: CSS background-position so the food sits well in the 1080x1000 photo area, e.g. "50% 40%".
- `--slug`: a few lowercase ascii words for the file name, e.g. `tuna-skewers`.

## 5. The caption

Same shape as `posts/20261222-toyosu-katsusando/caption.txt`:

```
<the headline>

<1 to 3 short, polite sentences. Plain Japanese, no exaggeration, few or no emoji.>

<plate_name from accounts.json>
<plate_addr from accounts.json>

<one simple English sentence>

<8 to 12 hashtags: the store's tags from stores/<store>.md first, then 2 to 4 about the dish or season>
```

## 6. Season and variety

Think about the week: New Year, 成人の日, 節分, バレンタイン, ひな祭り, お花見, GW, 母の日, 梅雨,
夏休み, お盆, 敬老の日, 紅葉, 忘年会, 年末. Mention the season only in words; never claim a seasonal
menu unless `stores/<store>.md` says it exists. Rotate the themes across the weeks: the signature
dish, tuna and the wholesaler behind it, the shop and its mood, how to enjoy it.

## 7. Learn from the results

Before writing, look at the store's last 4 weeks: published posts in `queue.json` and their reach /
saves / likes in `library/<store>/index.json` (harvest updates them). Lean towards the kind of photo
and theme that did better. Add one line per store per week to `notes/learnings.md`
(date, store, what did well, what you will try).

## 8. Make and check

1. Write the caption to a temporary file, then run
   `python3 scripts/studio.py draft --store <s> --at <ISO time> --slug <slug> --title <短い題> --photo <library file> --copy ... --sub ... [--en ...] [--pos ...] --caption-file <file>`
2. Read `posts/<id>/1.jpg` and check it: the headline fits on one line, nothing is cut off, the food
   is well framed. Fix with `studio.py redraw --id <id> --pos ... --copy ...`, or `studio.py drop --id <id>`
   and start again.
3. Never edit queue.json, library index files or posts by hand; only through the scripts.
