# AURA移住・多拠点まとめ情報（ijuproject）

全国の市区町村の移住支援（移住支援金・住まい・子育て・仕事・お試し移住）を、条件で探して比べられる Web サービス。
AURA の姉妹サイトとして独立して運用する（コード・Heroku アプリ・DB はすべて AURA と別）。

## 機能（MVP）

| URL | 内容 |
|---|---|
| `/` | トップ。都道府県・分類・対象・キーワードで制度を検索 |
| `/programs/` | 支援制度の検索結果 |
| `/municipalities/` | 自治体一覧（都道府県・名前で絞り込み） |
| `/municipalities/<5桁コード>/` | 自治体ページ。国・県・市町村の制度と、移住相談窓口・空き家バンク・お試し移住へのリンク |
| `/pref/<県のローマ字>/` | 都道府県ページ。県内の市区町村の制度を件数と上限額で一覧（検索からの入口） |
| `/admin/stats/` | 閲覧数の変化（管理者だけ） |
| `/compare/` | 最大4自治体の比較（セッションに保存。ログイン不要） |
| `/admin/` | 制度とリンクの入力 |

制度は「国」「都道府県」「市区町村」の3段で持ち、自治体ページには3段すべてを合わせて出す。
制度には出典URLと最終確認日を必ず持たせ、確認日が無いものは画面に「未確認」と出す。
受付が終わった制度は `closed_on`（受付終了を確認した日）を入れる。「受付終了」の印が付いて一覧の最後に並び、件数・上限額・地図・比較から外れる。
一部の区分だけ終わった制度には入れず、説明文にどれが終わったかを書く。年度が替わると受付が再開する制度が多いので、4月に見直して空に戻す。

## データ

- `data/municipalities_v1.json` … 1,741 市区町村のコードと代表点。AURA の `data/culture/muni_point_v2.json` を複製
  （Wikidata P625、境界外は国土数値情報 N03 の重心）
- `data/aura_slugs_v1.json` … 市区町村コード → AURA の自治体ページ（`/area/<slug>/`）。AURA の `search_index_v1.json` から作成。`import_municipalities` が一緒に取り込む（リンク先は環境変数 `AURA_BASE_URL`、既定は https://aurapoetry.com）
- `data/programs_v1.json` … 制度と対象タグの初期データ。`key` で upsert する。受付が終わった制度は `"closed_on": "2026-12-27"` のように書く。
  説明文（`summary`）で読む人へ案内するときは「〜でご確認ください」「〜へご相談ください」と書き、「〜で確認すること」とは書かない（テストで検査する）
- `data/municipality_links_v1.json` … 自治体ごとの移住ページ・相談窓口・空き家バンク・お試し移住のURL。開いて確認できたものだけ書く

- `data/coverage_v1.json` … 市区町村ごとに、公式サイトを調べた日と結果（制度あり・見つからない・読めない）。画面には出さない。制度を足したり調べ直したりしたら書き換える

- `data/aura_teasers_v1.json` … AURA の自治体ページの書き出しの一文と、近くの名物・町並み・催し・温泉。画面はこのファイルを直接読む（DB への取り込みは不要）

```bash
python manage.py import_municipalities   # --dry-run で件数だけ確認
python manage.py load_programs           # --dry-run で検査と、DB と違う件数の確認だけ
python manage.py load_municipality_links # --dry-run で検査だけ
```

### 出典ページの変化を見つける

`.github/workflows/watch.yml` が毎週日曜 3:17 に `tools/watch.py` を動かす（AI は使わない）。全国の出典ページ（個人向けと、法人向けの `data/business/`）と、1,741市区町村の公式サイトを見る。

- 出典ページの本文を前回と比べ、変わった行と、金額・条件・受付に関わる行の数、添付ファイルの差し替えを数える。メニュー、日付、リンクだけの行は比べない
- 自治体の公式サイトの支援制度の一覧をたどり、新しく増えた補助・助成などのリンクを拾う
- 同じ県のサイトは1つずつ読む（岩手、宮城、秋田、山形、福島、新潟は合わせて1列）。続けて3サイトに断られたら、その県は次の回まで休む。何度も続けて動かさない
- 止めるときは、GitHub の Actions の画面で watch を開き、Disable workflow を選ぶ
- 結果は `watch-data` ブランチの `reports/` に置く。main は変えない。制度データは、報告を読んで人か Claude が直す
- 手元で試すとき: `python tools/watch.py --prefs 01 --state /tmp/watch`

## AURA への導線

AURA へのリンクは `{% aura_link パス 場所 %}`（`places/aura.py`）で作り、どこから来たかを `utm_content` に入れる。
AURA は前回選んだ言語で開くため、`lang=ja` も付けて必ず日本語ページを開く。
AURA の Google アナリティクスで、セッションの参照元が `ijuproject` のものを「セッションの手動広告コンテンツ」で分けて見る。

| 場所の名前 | 画面 |
|---|---|
| `detail_side` / `detail_nearby` / `detail_nearby_more` | 自治体ページの紹介カード / 近くにあるもの / 「すべて見る」 |
| `program_card` / `search_pref` | 検索結果などの制度カード / 県で絞ったときの県の案内 |
| `list_pref` | 自治体一覧の県の案内 |
| `shindan_home` / `shindan_home_shima` | トップの町診断（住む町 / 離島） |
| `shindan_list` / `shindan_map` / `shindan_footer` | 自治体一覧 / 地図 / フッターの町診断 |
| `compare` / `map_popup` / `home_town` / `footer` | 比較表 / 地図の吹き出し / トップの日替わりの町 / フッター |

町診断（AURA の `/shindan/`）は、`{% aura_link '/shindan/' 場所 'sumu' %}` のように3つ目で入り口を選ぶ。
`sumu`（住む町）と `shima`（離島）は、開くとすぐ最初の質問が出る。

AURA の文章や催しが変わったら `python manage.py fetch_aura_teasers`（10分ほど）で取り直し、JSON をコミットする。

## ローカル起動

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py import_municipalities && python manage.py load_programs && python manage.py load_municipality_links
python manage.py createsuperuser
python manage.py runserver
```

テスト: `python manage.py test`

## Heroku へのデプロイ（初回）

```bash
heroku create <アプリ名>
heroku addons:create heroku-postgresql:essential-0
heroku config:set SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(50))')" DEBUG=False
git push heroku main            # release フェーズで migrate が走る
heroku run python manage.py import_municipalities
heroku run python manage.py load_programs
heroku run python manage.py load_municipality_links
heroku run python manage.py createsuperuser
```

### ブラウザ（スマホ可）だけで行う場合

1. GitHub で PR を `main` にマージする
2. Heroku Dashboard で New → Create new app
3. Resources で `Heroku Postgres`（Essential-0）を追加（DATABASE_URL が自動で入る）
4. Settings → Config Vars に `SECRET_KEY`（50文字以上のランダムな文字列）と `DEBUG=False` を入れる
5. Deploy → GitHub を接続し、`nagayasu999/ijuproject` の `main` を Deploy Branch（release で migrate が走る）
6. 右上の More → Run console で `python manage.py import_municipalities`、`python manage.py load_programs`、
   `python manage.py load_municipality_links` を順に実行（合わせて1分ほど）。管理画面を使うなら `python manage.py createsuperuser`

取り込みは key で upsert するので、データを更新したら再デプロイ後に `load_programs` をもう一度流せばよい。
JSON にある制度は管理画面で直した内容も JSON の値に戻るため、先に `load_programs --dry-run` で変わる項目を見る。
Postgres は文字数の上限を守る（SQLite は守らない）ので、`places.tests` の列長テストを通してからデプロイする。

## 独自ドメインと検索向けの設定

環境変数（Heroku の Config Vars）で切り替える。

| 名前 | 値 | 働き |
|---|---|---|
| `SITE_URL` | `https://iju.aurapoetry.com` | 正規 URL とサイトマップがこのドメインに揃い、herokuapp.com への閲覧は 301 で転送される。**独自ドメインが https で開けることを確かめてから入れる**。戻すときは消す |
| `GOOGLE_SITE_VERIFICATION` | Search Console の HTML タグの content の値 | 所有権の確認用（DNS で確認済みなら不要） |

- `iju.aurapoetry.com` は `ALLOWED_HOSTS` の既定に入っている。別のドメインにするときも `SITE_URL` を入れれば自動で足される
- 検索結果に出すのはトップ・都道府県・自治体ページなど。絞り込みの結果と比較は `noindex`（`places/seo.py`）
- `/sitemap.xml` に載せる自治体は、独自の制度を登録済みのものだけ。登録すると自動で入る

## トップの点の地図

`/map-dots.svg` は `places/dots.py` が DB の制度の件数から描く。制度を取り込むと、10分ほどで新しい件数の地図に変わるので、画像の作り直しは要らない。

## 閲覧数の計測

`static/js/hit.js` がページの表示と AURA へのクリックを `/api/hit/` に知らせ、日付・ページ・来た元ごとの回数だけを `PageHit` に足す。
IP アドレスや Cookie は保存しない。`/admin/stats/` を開いたブラウザは運営者とみなして数えない（ドメインごとに1回開く）。
施策の日を「施策の記録」に入れると、前後の1日平均を比べられる。
