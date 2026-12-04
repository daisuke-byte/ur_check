# UR賃貸 空室ウォッチャー（新浦安・東京23区）

新浦安エリアと東京23区のUR賃貸住宅の空室を1時間おきにチェックし、**新しく出た空室**をSlackに通知します。

- 監視している団地: 浦安市内のUR団地6か所＋東京23区の全UR団地（`config.yaml`）
  - 東京23区は区ごとの団地一覧を毎回取り直し、空室がある団地だけ部屋の詳細を取得します（団地の新設・廃止にも自動で追従）
- 条件: 家賃＋共益費が200,000円以下（面積・間取り・階数の条件も `config.yaml` で追加できます）
- 実行場所: GitHub Actions（毎時17分ごろ。手動でも実行できます）
- データの取得元: URのサイトが内部で使っているJSON API（[docs/data-source.md](docs/data-source.md)）

## 通知のされ方

| タイミング | Slackに届くもの |
|---|---|
| 初回の実行／`search_areas` にエリアを追加した直後 | 🏠 現在の空室一覧（全件。0件でも「監視を始めました」と届きます） |
| 新しい空室が出た | 🆕 新着の空室（1部屋ずつ、間取り・面積・階数・家賃・共益費・合計・最寄り駅・部屋ページへのリンク）。前回から埋まった部屋があれば末尾に小さく添えます |
| 変化がない／埋まっただけ | 何も届きません |
| 同じ団地の取得に3回連続で失敗した | ⚠️ エラー通知（復旧するまでは1回だけ） |

例:

```
🆕 新浦安エリアに新着の空室 1件
条件: 家賃+共益費 ≤ ¥200,000 | 2026-10-16 17:00 時点
──────────────
🆕 浦安マリナイースト２１望海の街　11号棟2608号室   [部屋を見る]
1LDK ／ 54㎡ ／ 26階（28階建）
¥164,300 + ¥7,100 = ¥171,400
🚉 JR京葉線「新浦安」駅 徒歩22～26分 又はバス7～10分 徒歩1～4分
🕘 神谷町まで 約65分（乗換1回） ／ 大森まで 約71分（乗換2回）
──────────────
埋まった空室（1件）: 浦安マリナイースト２１海園の街　5号棟204号室
```

部屋名と「部屋を見る」ボタンは、URの部屋ページにリンクしています。

## セットアップ

### 1. Slack の Incoming Webhook を作る

1. https://api.slack.com/apps を開いて **Create New App** → **From scratch** を選ぶ
2. App Name に `UR空室ウォッチャー` などと入れ、通知したいワークスペースを選んで **Create App**
3. 左のメニューの **Incoming Webhooks** を開き、**Activate Incoming Webhooks** をオンにする
4. 下の **Add New Webhook to Workspace** を押し、通知を流したいチャンネルを選んで **許可する**
5. `https://hooks.slack.com/services/...` で始まる **Webhook URL** をコピーする
   （このURLを知っている人は誰でもそのチャンネルに投稿できるので、他人に見せたりコードに書いたりしないでください）

### 2. GitHub の Secrets に Webhook URL を登録する

1. GitHub でこのリポジトリを開き、**Settings** → **Secrets and variables** → **Actions** を開く
2. **New repository secret** を押す
3. Name に `SLACK_WEBHOOK_URL`、Secret に手順1でコピーしたURLを貼り付けて **Add secret**

### 3. Actions を動かす

1. ワークフロー（`.github/workflows/watch.yml`）を **デフォルトブランチ（main）に入れる**
   （スケジュール実行はデフォルトブランチにあるワークフローだけが対象です）
2. **Settings** → **Actions** → **General** → **Workflow permissions** が
   「Read and write permissions」になっているか確認する（`state/vacancies.json` をcommitするため）
3. **Actions** タブ → **UR vacancy watch** → **Run workflow** で手動実行する
4. Slack に「🏠 新浦安エリアの現在の空室 N件」が届けば完了です。以降は毎時17分ごろに自動で動きます
   （GitHub側の混雑で数分〜十数分遅れることがあります）

> **注意:** GitHub は、リポジトリに60日間コミットなどの動きがないとスケジュール実行を自動で止めます。
> 空室の変化があれば state のcommitで動きが出ますが、止まった場合は Actions タブから再度有効にしてください。

### 4. （推奨）cron-job.org から毎時実行する

GitHub の自動実行（schedule）は混雑時に間引かれ、数時間動かないことがあります。
確実に1時間おきに動かすため、無料の [cron-job.org](https://cron-job.org) から毎時 `workflow_dispatch` を呼んでいます。
workflow 内の schedule は予備として残しています（同時に動いても `concurrency` で順番に処理されます）。

1. GitHub で Fine-grained personal access token を作る
   （対象リポジトリはこのリポジトリだけ、権限は **Actions: Read and write** のみ）
2. cron-job.org で次の cronjob を作る
   - URL: `https://api.github.com/repos/daisuke-byte/ur_check/actions/workflows/watch.yml/dispatches`
   - スケジュール: 毎時
   - Method: `POST`
   - Headers: `Authorization: Bearer <トークン>`、`Accept: application/vnd.github+json`、`Content-Type: application/json`
   - Body: `{"ref":"claude/ur-vacancy-watcher-uuo4ez"}`
3. TEST RUN で 204 が返れば成功

トークンを作り直したときは、cron-job.org の Authorization も更新してください。

### 5. （任意）神谷町・大森までの通勤時間を載せる

通知に「🕘 神谷町まで 約65分（乗換1回） ／ 大森まで 約71分（乗換2回）」の行を足します。
所要時間は NAVITIME のAPI（RapidAPI の「NAVITIME Route(totalnavi)」）で、次の平日の朝8時に団地を出て駅に着くまでの時間（電車の待ち時間・乗換時間込み）を調べます。

1. https://rapidapi.com でアカウントを作り、「NAVITIME Route(totalnavi)」を検索して無料（Basic）プランに Subscribe する
2. そのAPIのページに出る `X-RapidAPI-Key` を、GitHub の Secrets に **`RAPIDAPI_KEY`** という名前で登録する（Slack の Webhook と同じ画面）

キーを登録しなければこの行が出ないだけで、空室の通知はこれまでどおり届きます。
APIのエラーや回数制限に当たったときも、その回は通勤時間の行を省いて通知します。

- 団地の位置は、団地の住所を国土地理院の住所検索で緯度経度にして `state/vacancies.json` の `geocode` に保存しています
- NAVITIME の利用規約で経路の結果を保存できないため、所要時間は通知を送るときに毎回調べ、保存しません
- 調べるのは通知に載る団地だけで、1回の実行で最大20団地です（`config.yaml` の `commute.max_danchi_per_run`）
- RapidAPI 版の NAVITIME はバスの経路に対応していないため、バス便の団地は徒歩＋電車で計算されます
- 行き先は `config.yaml` の `commute.destinations` で変えられます

## 条件や団地を変える

`config.yaml` を編集してcommitします。

```yaml
filters:
  max_total_rent: 200000   # 家賃＋共益費の上限（必須）
  min_area: 50             # 50㎡以上
  min_layout: "1DK"        # 1DK以上（1K < 1DK < 1LDK < 2K < 2DK < 2LDK < ...）
  min_floor: 3             # 3階以上
```

区や市をまとめて監視するときは `search_areas` に追加します（東京都＝`tdfk: "13"`、`skcs` は市区町村コードの下3桁。例: 八王子市＝`"201"`）。

```yaml
search_areas:
  - name: 東京23区
    block: kanto
    tdfk: "13"
    skcs: ["101", "102", ..., "123"]
```

団地を1つずつ追加するときは、団地ページのURL（例: `https://www.ur-net.go.jp/chintai/kanto/chiba/30_5120.html`）から
IDを `30_512_0` の形で書きます（`30` / `512` / 末尾の `0`）。

条件を変えると、新しく条件に合うようになった部屋は次回「新着」として通知されます。

## ローカルで動かす

```bash
pip install -r requirements.txt -r requirements-dev.txt

# Slack に送らず、通知の内容を表示する（state も更新しません）
python -m src.main --dry-run

# Block Kit の JSON も見たいとき
python -m src.main --dry-run --json

# テスト（URにはアクセスしません）
pytest
```

## ファイル構成

```
.github/workflows/watch.yml  毎時の実行と state のcommit
src/fetch.py                 URのAPIから団地ごとに空室を取得（リトライ・ページ送り）
src/filter.py                config.yaml の条件で絞り込み
src/diff.py                  前回との差分（新着／埋まった）
src/commute.py               通勤時間（国土地理院で団地の位置、NAVITIME で経路）
src/notify.py                Slack の Block Kit メッセージの作成と送信
src/main.py                  全体の流れ・--dry-run
config.yaml                  監視する団地と条件
state/vacancies.json         前回の空室一覧（Actionsが自動で更新）
docs/data-source.md          URのAPIの調査メモ
tests/                       テスト
```

## 安定性のための工夫

- リクエストの間に1.5秒空け、User-Agent にツール名を明示しています（1時間に40回前後のアクセス。23区の一覧23回＋空室のある団地の数）
- 区の団地一覧の取得に失敗したときも、その区の前回の空室をそのまま残します
- 取得に失敗したら、2・4・8秒と間隔を延ばしながら最大3回リトライします
- それでも取れなかった団地は **前回の空室をそのまま残す** ので、「全部埋まった」と誤って判定しません
- Slack への送信に失敗したら state を保存しないので、次の回にもう一度通知されます
