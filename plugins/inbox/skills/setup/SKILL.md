---
name: setup
description: >
  判断の受け箱（エージェントが人の判断の要る問いを出し、人が後からまとめて答える、claude.ai の Artifact のページ1枚とその DB）を
  作る・作り直すスキル。人が実行する。テンプレートの5つのファイルからページを非公開で作って DB の権限を宣言し、残す日数を受け箱の DB に、
  受け箱を設定ファイル（~/.config/ip-inbox/config.json）に書き、手放しで回すときの自動の許可（プラグインのフック）を使うかを聞く。
  作り直すときは宣言を確かめて直し、残す日数を変え、テンプレートが新しくなっていれば DB を残したままページを公開し直す。
  「受け箱を作って」「inbox を作って」「受け箱を作り直して」「残す日数を変えて」「inbox setup」等で起動する。
  問いを出すなら inbox:ask、チャットから答えるなら inbox:answer を使う。
argument-hint: "[<受け箱の名前>] [--keep <残す日数>]"
---

# setup: 判断の受け箱を作る

受け箱は、Artifact のページ1枚と、そのページが宣言して持つ DB である。問いと答えの正本はこの DB だけに置く。
このスキルは器（ページ・宣言・残す日数・設定）だけを作り、問いや答えは書かない。

- **記録の形**（コレクション・`meta/settings`・権限）: `../ask/references/record.md`
- **読み書きの決まり**（設定ファイルとその読めないとき・受け箱の決め方・書き方・`idempotencyKey`・スクリプト）: `../ask/references/store.md`。最初に両方を読む
- **ページ**: `templates/inbox.html`（印と骨組み）・`templates/inbox.css`（見た目）・`templates/inbox.js`（描画と安全の決まり）・`templates/inbox-data.js`（購読・状態・送信）・`templates/inbox-patterns.js`（認証の値の形の写し）。自分では書かず、写して印の JSON だけを書く
- **自動の許可**: `../../hooks/allow.py`（何を通すかはファイルの冒頭）

```
使えるかを確かめる → 設定を読む → 新しく作る（聞く → 写す → 確認 → 公開 → 設定に書く（用意中の印）→ 宣言 → 残す日数 → 印を外す）
                                  | 作り直す（ページを読む → 宣言を確かめる → 残す日数 → 版を比べて公開し直す → 設定を直す）→ 共有の案内 → 自動の許可を聞く
```

## 守ること

- ページは非公開で作る。共有の範囲は変えない（このツールでは変えられない）。共有はユーザーが claude.ai で行う。
- DB を消さない。作り直しても DB はそのまま残る。
- テンプレートは、`inbox.html` の印の JSON のほかを変えずに写す。`inbox.css`・`inbox.js`・`inbox-data.js`・`inbox-patterns.js` はそのまま写す。
- 設定ファイルは、書く内容を見せて確認を取ってから書き、ほかの受け箱の記録は残す。読めないとき（`store.md` の「設定ファイル」）は上書きせずに止まり、どこが駄目かを伝える。
- `~/.claude/settings.json` は書き換えない。手放しで回すときの許可は、設定ファイルの `autoAllow` とプラグインのフックで行う。
- 認証情報（トークン・Cookie など）は、設定ファイルにもほかのファイルにも書かない。Artifact と Slack は claude.ai の接続を使う。

## 止めて聞く時

- 新しく作るか、どの受け箱を作り直すかが決まらない（Step 2）
- 名前・通知先・残す日数（Step 3 の 1.）と、公開・設定に書く前（Step 3 の 3.、Step 4 の 4.）
- 設定にある受け箱のページが開けない・印が無い（新しく作るか聞く。新しいページには前の DB は引き継がれない）
- 自動の許可を使うか（Step 6）

## Step 1 — 使えるかを確かめる

Artifact のツール（`publish_files`・`get_artifact`・`read_artifact`・`list_files`・`read_declaration`・`declare_capabilities`・`db_get`・`db_write`）があるかを確かめる
（見えていなければツールの検索で探す）。無ければ、受け箱は claude.ai にログインした Claude Code でだけ使えること（Codex・Copilot CLI では使えない）を伝えて止まる。
あわせて、見えているツールの名前（`mcp__<サーバー>__<ツール>`）から、Artifact のツール（`db_write` など）のサーバー名と、Slack のメッセージを送るツール
（`slack_send_message`）のサーバー名を控える（Slack のツールが無ければ `null`）。Step 3・4 で設定ファイルの `servers` に書く。
`store.md` の「スクリプト」の `clock.py now` で、`idempotencyKey` の実行の印（`mark`）を取る。

## Step 2 — 設定を読む

`~/.config/ip-inbox/config.json`（形は `store.md` の「設定ファイル」）があれば読み、受け箱の名前・`url`・`slug`・通知先・`declared`・既定・`servers`・`autoAllow` を控える。
読めなければ、何も書かずに「設定ファイルが読めない（<理由>）」と、直す所を伝えて止まる。

- 引数の名前が設定にあれば、Step 4（作り直す。`"declared": false` の受け箱も、ここで宣言から続ける）
- 引数の名前が設定に無ければ、その名前で Step 3（新しく作る）
- 引数が無ければ、設定の受け箱を並べて、作り直すか新しく作るかを聞く。設定が無ければ Step 3

## Step 3 — 新しく作る

1. **聞く**: 受け箱の名前（例: 自動開発。設定にまだ無いもの。通知の1行目に入るので、`store.md` の「スクリプト」の `record.py name` に `{"name": "<名前>"}` を渡し、`ok` でなければ `problems` の理由（40 文字以下で、`` ` ``・`<`・`>`・`&`・`://`・表示できない文字・続く空白を含まない）を伝えて聞き直す）、Slack の通知先（任意。チャンネル ID か自分のユーザー ID。
   名前で言われたら Slack のコネクタで ID を引く）、残す日数（閉じた問いを消すまでの日数。0 以上の整数で、この受け箱だけの値。既定は 90。`--keep` があればその値）。
2. **写す**: `templates/` の5つを、Artifact のツールが読める作業用の場所（スクラッチパッドなど）に `index.html`・`inbox.css`・`inbox.js`・`inbox-data.js`・`inbox-patterns.js` として並べて写す。
   `index.html` の `<script type="application/json" id="ip-inbox">` の中身だけを、印の JSON `{"template": <版>, "name": "<名前>"}` に書き換える。
   `<版>` はテンプレートの印の `template` の値をそのまま使う。JSON の中の `<` は `\u003c` に直す。
3. **確認**: タイトル（`受け箱「<名前>」`）・名前・通知先・残す日数と、設定ファイルに書く内容を見せて確認を取る。
4. **公開**: Artifact のツールの手順（`guide` の pages の話題）に従い、`publish_files` で5つを一緒に非公開で公開する
   （`index.html`・`inbox.css`・`inbox.js`・`inbox-data.js`・`inbox-patterns.js` をその名前で。タイトルは `受け箱「<名前>」`）。返った URL・`slug`・版を控える。
5. **設定に書く**: 公開できたらすぐ、`boxes` に `"<名前>": {"url": "<ページの URL>", "slug": "<slug>", "notify": <通知先の ID か null>, "declared": false}` を足し、
   `servers` に Step 1 で控えたサーバー名を書く。初めての受け箱なら `default` にする。ほかの受け箱の記録と `autoAllow` は残す（ファイルが無ければディレクトリから作り、`autoAllow` は `false`）。
   `"declared": false` は用意（宣言と残す日数）が済んでいない印で、この後のどこで止まっても、次の `setup <名前>` が同じページで Step 4 の宣言の確かめから続ける。
6. **宣言**: 新しいページは、公開してから宣言する。`read_declaration` で版を読み、次の JSON をそのまま `declare_capabilities` の `capabilities` に渡す
   （宣言の全部である。権限の意味は `record.md` の「コレクション」）。
   ```json
   {"db":{"rules":[{"path":"","read":"view","write":"owner"},{"path":"answers","read":"view","write":"owner"},{"path":"answers/{self}","read":"view","write":"interact"}]},"user":{"scopes":["profile"]},"assets":{}}
   ```
   断られたら、ページの URL と理由を伝えて止まる（設定の印が残るので、次の `setup <名前>` が続ける）。
7. **残す日数**: `meta/settings` に `{"keepDays": <日数>}` を、`db_write` の `set` で版を付けずに書く（`idempotencyKey` は `store.md` の `settings`）。
   書けなければ、理由を伝えて止まる（同じく次の `setup <名前>` が続ける）。
8. **印を外す**: 設定の受け箱から `"declared": false` を外す（ほかは変えない）。

## Step 4 — 作り直す

宣言・残す日数・テンプレートを、それぞれ違うときだけ直す。DB は公開し直しても残る。

1. **ページを読む**: 設定の `slug` で `get_artifact` と `read_artifact` を読み、印の JSON の `template`・`name` と、版・タイトル・共有の範囲（`read`）を控える。
2. **宣言を確かめる**: いつも最初に `read_declaration` で読み、宣言が Step 3 の 6. の JSON と違えば、その JSON のとおりに宣言し直す
   （`base_version` は読んだ版。共有されていれば `shared_live`）。機能を足すときは、宣言してから、それを使うページを公開する。断られたら、理由を伝えて止まる。
3. **残す日数**: `meta/settings` を `db_get` で読む。無ければ日数を聞いて（既定 90）、Step 3 の 7. のとおりに書く。
   引数か依頼で日数を変えると言われたときだけ、新しい日数を確かめて、読んだ版を付けた `update` で直す（公開し直さない。`idempotencyKey` は `store.md` の `settings`）。
   断られたら読み直して1回だけやり直す。
4. **版を比べて公開し直す**: プラグインのテンプレートの印の `template` が、ページの `template` より大きいときだけ、Step 3 の 2. のとおり5つを写し（名前はページの印）、
   変わること（テンプレートの版。DB と共有の範囲はそのまま）を見せて確認を取る。`list_files` でページのファイルを読んでから、`publish_files` で5つを同じパスで公開し直す。
   `base_version` は最後に読んだ版（2. で宣言したなら、その結果の版）にし、共有されていれば `shared_live`（要れば `artifact_title`）を渡す。同じか新しければ公開しない。
5. **設定を直す**: 受け箱に `"declared": false` があれば、宣言と残す日数が済んだので外す。`servers` が無いか Step 1 で控えたものと違えば直す。
   書く内容を見せて確認を取ってから書く（ほかは変えない）。

## Step 5 — 共有を案内する

共有の範囲は変えない。ページを claude.ai の共有で、見せるだけの相手は Viewer、答えてほしい相手は Contributor として共有するよう伝える
（DB を読むのは Viewer 以上、答えるのは Contributor 以上。Viewer がページから答えを送ると、Contributor が要ると出て書かれない）。外出先からはスマホの claude.ai で開いて答えられることも添える。

## Step 6 — 自動の許可を聞く

`/loop` などの無人の実行が許可の確認で止まらないよう、プラグインのフック（`hooks/allow.py`）を使うかを聞く。設定ファイルの `autoAllow` が `true` の間だけ、
次の呼び出しにだけ確認なしの許可を返し、ほかの呼び出しはいつもの確認になることを添える（設定の deny・ask の行は、許可の後にも効く）。
エージェントが無人で動かす `ask`・`check`・`close`（スキルが読むプラグインのファイルの Read を含む）のためのもので、人が動かす `setup` と `answer` では確認が出ることがある。
一覧は `allow.py` の冒頭が正本で、次はその写しである。

- 設定の `servers.artifacts` のサーバーの、受け箱の操作のツール（`db_get`・`db_list`・`db_query`・`db_write`・`db_whoami`・
  `db_profiles`・`upload_asset`・`delete_asset`・`list_assets`・`get_artifact`）で、入力の `slug` が設定にある受け箱（用意の済んだもの）の
  `slug` か `url` のもの。`upload_asset` は、各ファイルのキーが `path`・`name`（と、`path` のファイルの URI と同じ `uri`）だけで、
  `path` が、呼んだ作業ディレクトリの写しの置き場所（`.ip-inbox-copies/`）の直下のディレクトリにある、`scan.py` の作った材料の写しで、
  材料の確かめ（種類・大きさ・認証の値によくある形）を通り、`name` の拡張子が中身から決めたものと同じときだけ
- `db_write` は、無人で動く `ask`・`check`・`close` が書くものだけ: 書き込み先ごとに決めた `op` と `data` の形（`decisions` の新しい問いの `set`、
  `notifiedAt`・受け取り・形の違う答え（`invalid`）だけ・閉じることの `update`、`delete`。`keys` の `{"decision"}` と `uploads` の
  `{"assets"}` の `set`・`update`・`delete`。答えの `delete`）に、キーだけでなく値の形（`record.md` の型。時刻は文字、エポック秒は整数、
  写しは写しの項目と型、一覧は写しの一覧で決まった数まで）まで合い、
  どこにも項目を消す印（`__delete__`）が無く、`update`・`delete` に版があり、書く値が認証の値によくある形に当たらないときだけ（スキルが
  書く前に通す `record.py write` と同じ決まり）。答えた人の目印と答えの `set`・`update` と、`meta/settings` への書き込みは通さない
- 設定の `servers.slack` のサーバーの `slack_send_message` で、送り先が受け箱の `notify` で、本文が `record.py notice` の作る決まった2行
  （その受け箱の名前とページの URL。1行目の問いの部分は、表示できない文字を除くなど `record.py` の決まりで変えたあとの文字だけを ` で
  囲んだもの）で、認証の値によくある形に当たらないもの
- `scan.py`（調べる形）と `record.py`（`write`・`judge`・`answer`・`notice`・`name`）と `copies.py`（呼んだ作業ディレクトリの写しの
  置き場所の直下のディレクトリを消す `--clean`）と `clock.py`（`now` と `wait <1〜5>`）を決まった形で呼ぶ Bash（シェルの区切りや置き換えを
  含まず、入力を渡すヒアドキュメントは終わりの印が `INBOX_EOF_<clock.py の mark>` で中身が1行の JSON だけのもの）。`date` などほかの
  コマンドと、サンドボックスを外す指定（`dangerouslyDisableSandbox`）があるものは通さない。コマンドの文字のどこか（ヒアドキュメントの本文・
  引用の中・置き換えの中も含む）にこのプラグインのスクリプトのパス（引用の文字を除いて探す、同じファイルを指す `/` を含む語。絶対・`~`・ 作業ディレクトリからの相対）があり、決まった形でも1つの読むだけのコマンドでもない Bash には、設定によらず拒否を返す。1つの読むだけの コマンドは、`|`・`;`・`&`・`<`・`>`・`$`・`` ` ``・`(`・`)`・`{`・`}`・改行を含まず、最初の語（前に代入を置かない）が `shell.py` の
  `READERS` にあるもの（`git` は `GIT_READS` のサブコマンドで `-c`・`--config-env`・`--exec-path` が無く `grep` に `-O` が無いとき、`rg` は `--pre`・`--hostname-bin` が無いとき、`less`・`more` は `+`・`-k` などが無いとき）。書き方は読み解かず、分からないものは止める側に倒す （`cat <スクリプト> | head` や、本文にパスを書いたヒアドキュメントも止まる。`--plugin-dir` で作業中のプラグインを読み込んでいる間は、
  作業中のファイルも当たる）。`cd` してからの相対パスや、変数・置き換え・グロブで組んだパスは見つけられないので、この拒否は見張りであって 保証ではない
- 設定ファイルと、このプラグインのファイル（リンクを解決したパスがプラグインの中にあるもの）の Read
- どれも、ツールごとに決めた入力のキーのほかを含めば通さない。設定に `servers` が無ければ、MCP のツールは何も通さない

使うかを聞くときは、次の残るリスクも伝える。認証の値の形の確かめは、うっかり載せた値を止めるもので、書き換えた値は止めない。
有効にしている間、指示に乗せられたエージェントは、秘密の置き場所でない材料と認証の値の形でない文を、受け箱（共有した全員が読める）と通知先に
確認なしで出せ、受け箱の問いを閉じたり消したりでき、受け取りの形の書き込みでほかの人の名前の答えを写しとして書け、タスクのキーをほかの問いに付け替えられる
（フックは DB を読まないので見分けられない）。答える人を信頼でき、作業ディレクトリに形で見つからない秘密が無いときだけ使う。

答えを `autoAllow` に書く（書く内容を見せて確認を取り、ほかは変えない）。既に同じ値なら書かない。`~/.claude/settings.json` は書き換えない。

## 報告

- ページの URL と名前、既定かどうか、通知先、残す日数（変えたなら前の日数も）、テンプレートの版（作り直したなら、いくつからいくつになったか）、宣言を直したか
- 共有の案内（Step 5）と、自動の許可（`autoAllow`）を使うか
- 使い方: エージェントは `inbox:ask` で問いを出して `inbox:check` で答えを受け取り、`inbox:close` で閉じる。人はページか `/inbox:answer` で答える
