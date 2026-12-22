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
| `/compare/` | 最大4自治体の比較（セッションに保存。ログイン不要） |
| `/admin/` | 制度とリンクの入力 |

制度は「国」「都道府県」「市区町村」の3段で持ち、自治体ページには3段すべてを合わせて出す。
制度には出典URLと最終確認日を必ず持たせ、確認日が無いものは画面に「未確認」と出す。

## データ

- `data/municipalities_v1.json` … 1,741 市区町村のコードと代表点。AURA の `data/culture/muni_point_v2.json` を複製
  （Wikidata P625、境界外は国土数値情報 N03 の重心）
- `data/aura_slugs_v1.json` … 市区町村コード → AURA の自治体ページ（`/area/<slug>/`）。AURA の `search_index_v1.json` から作成。`import_municipalities` が一緒に取り込む（リンク先は環境変数 `AURA_BASE_URL`、既定は https://aurapoetry.com）
- `data/programs_v1.json` … 制度と対象タグの初期データ。`key` で upsert する
- `data/municipality_links_v1.json` … 自治体ごとの移住ページ・相談窓口・空き家バンク・お試し移住のURL。開いて確認できたものだけ書く

```bash
python manage.py import_municipalities   # --dry-run で件数だけ確認
python manage.py load_programs           # --dry-run で検査だけ
python manage.py load_municipality_links # --dry-run で検査だけ
```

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
Postgres は文字数の上限を守る（SQLite は守らない）ので、`places.tests` の列長テストを通してからデプロイする。

独自ドメインを使うときは `ALLOWED_HOSTS` と `CSRF_TRUSTED_ORIGINS` にそのドメインを足す。
