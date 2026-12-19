# soma-instagram

SUSHI SOMA（LA）と相馬水産の各店の Instagram 投稿を置く場所です。

- 置くのは投稿用の画像と投稿文、その材料の写真だけです。パスワードやトークンは置きません。
- 投稿は、担当者がメールで「OK」と返信したものだけが、決めた時刻に公開されます。

## 中身

- `queue.json`：投稿の予定表（日時・店・画像・状態）
- `posts/<ID>/1.jpg` と `caption.txt`：画像（1080×1350 の JPEG）と投稿文
- `accounts.json`：店と Instagram アカウントの対応、画像の札の店名と住所、投稿の曜日と時刻、休みの日（まだつながっていない店は `enabled: false`）
- `stores/<店>.md`：投稿案に書いてよいこと（確認済みの商品、売っていないもの、ハッシュタグ）
- `library/<店>/`：その店の写真と一覧 `index.json`（過去の Instagram 投稿の写真、メールで届いた写真、手で入れた写真）。写真はその店の投稿にだけ使います。
- `templates/`：画像のデザイン（上が写真、下が紺の帯）
- `PLAYBOOK.md`：毎週の投稿案の作り方の決まり
- `notes/learnings.md`：毎週の反応から分かったこと
- `scripts/igq.py`：予定表の操作と投稿
- `scripts/studio.py`：写真の取り込み、画像づくり、下書きの追加

## 流れ

1. 毎週月曜 10:30：メールで届いた写真と過去の投稿の写真を取り込み、翌週の投稿案（各店 週2回、火・金 11:00）を作って、これからの投稿案をメールで送る（`studio.py` → `igq.py ask` → `igq.py email`）
2. 毎日 10:00 と 11:00：返信の「OK」「NG」を読み取る（`igq.py decide`）
3. 同じとき、OK 済みで時刻が来た投稿を公開する（`igq.py publish --run`）

## 投稿の状態

`draft`（下書き）→ `asked`（メールで確認中）→ `approved`（OK）または `rejected`（NG）→ `published`（公開済み）

時刻から3時間すぎても出せなかったものは `missed`、2回失敗したものは `failed` になります。
すでに同じ投稿文が Instagram にあるときは、もう一度は出しません。
