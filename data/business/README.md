# 法人向けの移転・進出の制度

会社が拠点を移すときに使える制度のデータ。法人向けページ（`/business/`、`places/business.py`）が、このファイルを直接読む。
画面に出るのは、`kinds` に `hq` か `office` があり、`needs_check` が空の制度だけ。
自治体へは問い合わせず、公式サイト（要綱、条例、PDF を含む）で確認できる内容だけで構成する。読み取れない項目は空のままにすると「出典に記載なし」と出る。補足は `site_note` に書く。前の年度より前から更新されていないページには、更新日が自動で出る（例規集を除く）。直したら反映（デプロイ）だけでよく、データの取り込みは要らない。
DB には入れない。個人向けの `data/programs_v1.json` と分け、件数・地図・比較・町診断に混ざらないようにしている。`load_programs` はこのフォルダーを読まない。

- `programs_v1.json` … 制度。1行が1つの制度
- `prefecture_leads_v1.json` … 都道府県の制度を調べる入口（内閣府の一覧が元。2026-12-27 に確認）
- 市区町村の入口は、watch-data ブランチの `business_links.json`（見張りが題名で拾ったもの。中身は未確認）

## 項目

| 項目 | 内容 |
|---|---|
| `key` | `biz-<国はnat、県は2桁、市区町村は5桁のコード>-<短い名前>` |
| `scope` / `area` | `national`（area は null）/ `prefecture`（2桁）/ `municipality`（5桁） |
| `kinds` | 目的。`hq` 本社機能、`factory` 工場・設備、`research` 研究所、`office` オフィス・サテライトオフィス、`jobs` 雇用、`tax` 税、`site` 用地・空き工場。複数可 |
| `form` | 受け取り方。`subsidy` 補助・助成、`tax` 税の優遇、`loan` 融資、`facility` 施設の貸し出し、`service` 相談・紹介 |
| `industries` | 対象の業種。確かめていなければ「未確認」 |
| `min_investment_yen` / `min_new_jobs` | 新設で使うときの最低の投資額と雇用の増加数。区分で違うときは代表的な区分の値を入れ、違いを `summary` に書く |
| `sme_min_investment_yen` / `sme_min_new_jobs` | 中小企業だけ条件が緩いときの値。同じなら null |
| `investment_text` / `jobs_text` | 画面に出す条件の文。空なら上の数字から作る |
| `investment_optional` | 賃借や業種によって投資額の条件が無いとき true。投資額で絞り込まない |
| `rate` / `max_amount_yen` | 補助率と上限額。公式ページで確認できたものだけ。無ければ空と null |
| `max_amount_period` / `max_amount_note` | 上限額が総額でなければ `年` か `初年度`。上限額が当てはまる場合の説明 |
| `apply_timing` | 申請の時期。着工や契約の前に申請が必要な制度が多く、過ぎると使えない |
| `contact` | 担当課と電話番号 |
| `source_url` / `source_updated_on` | 出典と、そのページに書かれた更新日（無ければ null） |
| `verified_on` / `valid_until` / `closed_on` | 確認日、受付期限、受付終了を確認した日 |
| `site_note` | 出典を読んでも分からないこと、出典の古さなど。カードの「出典について」に出る。無ければ空 |
| `needs_check` | 画面に出さない理由（続いているか確かめられない、移転する会社向けでない など）。空なら画面に出る |

`python manage.py test places.test_business_data` で形を検査する。
