# CO₂ Emission Data Visualizer

[![CI](https://github.com/TechCat-Hello/co2_viz/actions/workflows/ci.yml/badge.svg)](https://github.com/TechCat-Hello/co2_viz/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.13-blue.svg)](https://www.python.org/)
[![Django](https://img.shields.io/badge/django-5.2-092E20.svg)](https://www.djangoproject.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

世界銀行（World Bank）のオープンデータ API から国別の CO₂ 排出量を取得し、
表とグラフで可視化する Django 製の Web アプリケーションです。
取得したデータは CSV / Excel 形式でダウンロードできます。

**デモ:** https://co2-viz-b6d8014c247d.herokuapp.com

## 主な機能

- 地域別プルダウンからの国名選択（主要 100 か国）と、対象期間（開始年・終了年）の指定
- 取得したデータを一覧表と棒グラフ（matplotlib）で表示
- データを CSV / Excel 形式でダウンロード
- 年の指定ミス・API 障害時のエラー画面表示

## 技術スタック

| 分類 | 使用技術 |
| --- | --- |
| 言語 | Python 3.13 |
| フレームワーク | Django 5.2 |
| データ処理 | pandas / openpyxl |
| グラフ描画 | matplotlib（`Agg` バックエンド） |
| データソース | [World Bank Indicators API](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392)（指標: `EN.GHG.CO2.MT.CE.AR5`） |
| DB | PostgreSQL（本番） / SQLite（開発） |
| キャッシュ | Django DB キャッシュ（国ごとの全期間を30日保持） |
| 配信 | Gunicorn + WhiteNoise |
| インフラ | Heroku |
| CI | GitHub Actions（ruff による Lint + Django テスト） |

## スクリーンショット

| メインページ | 結果画面 |
| --- | --- |
| ![Main Page](image/main_co2viz_page.png) | ![Graph Page](image/graph_co2viz_page.png) |

| CSV 出力 | Excel 出力 | エラー画面 |
| --- | --- | --- |
| ![CSV Screen](image/csv_co2viz_view.png) | ![Excel Screen](image/excel_co2viz_view.png) | ![Error Screen](image/error_co2viz1_page.png) |

## 使い方

1. プルダウンから国を選びます（アジア・ヨーロッパなど地域ごとに分かれています）。
2. 開始年と終了年を入力します（1960〜2024 年）。
3. 「データを送信」ボタンをクリックして結果を確認します。
4. ダウンロードする場合は、画面下部の「CSV としてダウンロード」または
   「Excel としてダウンロード」をクリックします。

対象は、世界銀行が CO₂ 排出量データを提供している主要国に絞っています。
提供期間は国によって異なり、多くの国では 1970 年代以降のデータが利用可能で、
直近数年分は未公開のことがあります。

## ローカル環境での実行

### 1. リポジトリをクローンする

```bash
git clone https://github.com/TechCat-Hello/co2_viz.git
cd co2_viz
```

### 2. 仮想環境を作成して有効化する

```bash
python -m venv venv
```

```bash
# Windows
venv\Scripts\activate

# macOS / Linux
source venv/bin/activate
```

### 3. 依存関係をインストールする

```bash
pip install --require-hashes -r requirements.txt
```

### 4. 環境変数を設定する

`.env.example` を `.env` にコピーし、値を設定します。

```bash
cp .env.example .env
```

| 変数名 | 必須 | 説明 |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | ○ | Django のシークレットキー |
| `DEBUG` | - | 開発環境は `True`、本番環境は `False`（既定値は `False`） |
| `DJANGO_ALLOWED_HOSTS` | 本番のみ | 許可するホスト名（カンマ区切り） |
| `DJANGO_ENV` | - | `production` のとき PostgreSQL を使用。それ以外は SQLite |
| `DATABASE_URL` | 本番のみ | PostgreSQL の接続 URL |

シークレットキーは次のコマンドで生成できます。

```bash
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

### 5. マイグレーションを実行して起動する

```bash
python manage.py migrate
python manage.py createcachetable   # API レスポンス用のキャッシュテーブルを作成
python manage.py runserver
```

ブラウザで http://127.0.0.1:8000 を開きます。

## テスト

```bash
python manage.py test
```

`main` ブランチへの push と Pull Request で GitHub Actions が Lint（ruff）と
テストを実行します。結果は上部の CI バッジから確認できます。

Lint をローカルで実行する場合:

```bash
pip install ruff
ruff check .
```

## キャッシュのウォームアップ（任意）

World Bank API は時折応答しなくなります。全対象国のデータを先に読み込んでおくと、
API の状態に関係なくアプリが即座に結果を返せます。**実行は任意**で、行わなくても
アプリは正常に動作します（検索のたびにキャッシュが埋まります）。

```bash
# ローカル
python manage.py warm_cache

# 本番（Heroku）
heroku run python manage.py warm_cache --app co2-viz
```

失敗した国だけを時間をおいて自動で再試行します。オプション:

| オプション | 既定値 | 説明 |
| --- | --- | --- |
| `--retries` | 3 | 失敗した国をやり直す回数 |
| `--wait` | 30 | やり直すまでの待機秒数 |
| `--force` | - | キャッシュ済みの国も取得し直す |

## セキュリティ・運用方針

- シークレットは環境変数（Heroku Config Vars）で管理し、リポジトリには含めていません。
- 本番環境では HTTPS を強制し、HSTS と Secure Cookie を有効にしています
  （ローカル開発では `DEBUG=True` のとき自動的に無効化されます）。
- 認証機能を持たない公開アプリのため、Django 管理画面（`/admin/`）は
  公開していません（`django.contrib.admin` を無効化）。
- Python のバージョンは [.python-version](.python-version) で `3.13` に固定しています。
  パッチバージョンは固定せず、セキュリティ修正を自動で取り込みます。
- 依存関係は [requirements.txt](requirements.txt) にバージョンとハッシュを固定しています。
  更新する場合のみ、次のコマンドを実行します。

  ```bash
  pip install pip-tools
  pip-compile --generate-hashes --allow-unsafe --output-file requirements.txt requirements.in
  ```

## プロジェクト構成

```
.
├── .github/workflows/ci.yml   # GitHub Actions（Lint + テスト）
├── weatherco2app/
│   ├── countries.py           # 日本語国名 ⇔ ISO3 コードの変換
│   ├── views.py               # API 取得・キャッシュ・グラフ生成・ファイル出力
│   ├── tests.py               # テスト
│   ├── urls.py
│   ├── management/commands/
│   │   └── warm_cache.py      # 全対象国のデータを先読みする管理コマンド
│   └── templates/weatherco2app/
├── weatherco2project/         # Django プロジェクト設定
├── Aptfile                    # Heroku 用フォント（日本語表示対応）
├── Procfile                   # Heroku のプロセス定義
└── requirements.txt           # ハッシュ固定した依存関係
```

## 開発時に工夫した点

- **API 障害への耐性**: World Bank API への問い合わせに再試行（429 / 5xx）と
  タイムアウトを設定し、障害時はエラー画面を返します。
  例外の詳細は画面に出さずログにのみ記録します。
- **入力ミスが起きない UI 設計**: 国名は自由入力ではなく、地域で分けた
  プルダウンから選ばせています。自由入力だと「どの国名なら通るのか」を
  利用者が知る手段がなく、表記ゆれ（「アメリカ」と「米国」）でも弾かれるためです。
  対象を ISO 3166 の全 249 件にせず主要 100 か国に絞っているのは、ISO には
  南極やオーランド諸島のように統計の対象外の地域も含まれ、選んでも必ず
  「No data」しか返らない選択肢を並べたくなかったためです。候補は実際に API を
  呼び出して検証し、全年が null だった国（セルビア・台湾）は除いています。
  `warm_cache` はデータが 0 年分の国を警告表示するので、今後も同じ取りこぼしに
  気づけます。なお
  **プルダウンでも POST は偽装できるため、サーバー側の検証は残しています**。
- **外部 API への依存を減らすキャッシュ**: CO₂ 排出量は年次更新の統計なので、
  取得結果を **30 日キャッシュ**します。キャッシュの単位を「国 × 期間」ではなく
  **国ごとの全期間（1960〜2024）**にしているのが要点で、一度取得した国は
  どの期間を指定されても API を呼び出しません。「国 × 開始年 × 終了年」だと
  組み合わせが 15 万通りを超え、事前に温めることも実質不可能になります
  （この方式ならキー数は国数と同じ 100 件）。
  バックエンドにプロセス内キャッシュではなく DB キャッシュを選んだのは、
  Heroku の dyno が 1 日 1 回再起動し、gunicorn も複数ワーカーで動くためです
  （Postgres はセッション用に既に使っており、追加のアドオンは不要）。
  **失敗はキャッシュしません** — 一時的な障害を保持すると、API が復旧しても
  画面が直らなくなるためです。
- **プラットフォーム制約に合わせた時間設計**: Heroku のルーターは 30 秒で応答が
  ないとアプリの処理を待たずに H12 を返すため、そのままでは Django のエラー画面に
  到達できず「Application error」が表示されてしまいます。そこで再試行・待機を含む
  API 呼び出し全体に **15 秒の上限**を設け、残り時間を各試行のタイムアウトに
  割り当てることで、上流がハングしても必ず自前のエラー画面を返します。
- **欠損データの扱い**: データが無い年は「No data」と表示し、グラフでは
  `NaN` として棒を描画しません（0 として描くと「排出量ゼロ」に誤読されるため）。
- **サーバー側での入力検証**: HTML の `min` / `max` はブラウザ側の制限なので、
  年の範囲チェックをサーバー側でも行っています。
- **メモリリーク対策**: matplotlib の figure を例外発生時も必ず `close()` します。
- **日本語ファイル名**: ダウンロードファイル名を RFC 6266 形式でエンコードし、
  日本語の国名でもヘッダーが壊れないようにしています。

## ライセンス

MIT License のもとで公開しています。詳細は [LICENSE](LICENSE) を参照してください。

## 作者

- TechCat-Hello — [GitHub](https://github.com/TechCat-Hello)
