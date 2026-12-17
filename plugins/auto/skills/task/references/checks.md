# チェックの結果を読む

`auto:task` が、PR の head のチェックが終わったか・成功したか・直すか・待つか・知らせるかを決める読み方と、push の時刻の取り方。いつ使うかは `<チェックを読む手順>` にある。
チェックの結果を取る操作は `github-pr.md` の「チェックの結果」（1つ目が check run、2つ目が suite、3つ目が status）。
時刻は、チェック自身（check run の `started_at`・`completed_at`、suite の `created_at`、status の `created_at`・`updated_at`）と下の「push の時刻」で数え、コミットの日時は使わない
（コミットの日時は push の時刻ではなく、古いコミットを push すると待ちがすぐ切れて、CI が始まる前に終わって成功としうるため）。
`auto:team` も同じ読み方を使う。スキルごとに変わる値と、ほかの文書の名前は、文の中の `<…>` の置き換えにしてあり、次の表の、動いているスキルの列のものを入れる（置き換え1つにつき1行）。

| 値 | `auto:task` | `auto:team` |
|---|---|---|
| `<チェックを読む手順>` | SKILL.md の Step 2 | pr.md の「PR の指摘への対応」 |
| `<止め方: 環境>` | SKILL.md の「環境の問題」 | `auto:team` の「例外の扱い」 |
| `<止め方: 行き来の上限>` | SKILL.md の「直しても収まらない」 | `auto:team` の「人の判断が要る」 |
| `<人の操作を待つ知らせ>` | SKILL.md の「人の操作を待つ PR の知らせ」 | `auto:team` の「例外の扱い」 |
| `<チェック無しを書く所>` | SKILL.md の報告とレビューを依頼する通知 | 書かない（pr.md の「チェックの失敗」は直す失敗だけを扱う） |

## push の時刻

```bash
gh api -X GET 'repos/<owner>/<repo>/activity' --paginate -F per_page=100 -f ref='refs/heads/<PR のブランチ>' --jq '.[] | {activity_type, before, after, timestamp, actor: .actor.login}'
```
PR のブランチへの活動（新しい順）のうち `branch_deletion` 以外が push で、`timestamp` がその時刻、`after` がその push の後の head の sha である（GitHub のブランチの更新も入る）。
今の head の push の時刻は、`after` が今の head の sha のもののうち最も新しいもの。断られたら（403・404 など）`<止め方: 環境>` とする。

## 読み方

- **終わった**: check run の `status` がすべて `completed`、suite の `status` もすべて `completed`（check run が1件も無いまま、suite 自身の `created_at` から1時間たった suite は数えない。
  チェックを作らないアプリの suite も push のたびに作られるため）、status の `total_count` が 0 か `state` が `pending` でない（`total_count` が 0 のときの `state` は `pending` になるので、0 なら status は無いものとする）。
- **チェックが無い**（check run も status も0件）: まだ始まっていないものとして、今の head の push の時刻から1時間は、実行中と同じに次の実行を待つ。
  1時間たっても0件なら、ベースの今の先頭（`git -C '<起動したディレクトリ>' rev-parse 'origin/<ベース>'`）と head の1つ前のコミット（`unset <外す名前の並び> && git -C '<起動したディレクトリ>' rev-parse '<head の sha>^1'`）のどちらにも数えるチェックが無く
  （`github-pr.md` の「チェックの結果」をその sha で取る。check run と status を数え、どちらのコミットでも、そのコミットの下の「PR で走らない Actions」の check run だけは数えない）、
  下の「PR で走るチェックの定義」も無いときだけチェック無しとする。どれかがあれば、チェック無しにせず、知らせて待つ。チェック無しは終わって成功したものと扱い、`<チェック無しを書く所>` に書く。
- **成功**: check run の `conclusion` が `success`・`skipped`・`neutral` だけで、status の `state` が `success`（無ければ問わない）。
- **コードを直す失敗**: check run の `conclusion` が `failure`、status の `state` が `failure`・`error` のものだけ。中身は `gh api 'repos/<owner>/<repo>/check-runs/<id>' --jq .output` で読み、
  `app` が `github-actions` なら check run の `id` がジョブの id なので、`gh api 'repos/<owner>/<repo>/actions/jobs/<id>/logs'` でログも読む。
- **直さない結論**: `cancelled`・`timed_out`・`startup_failure`・`stale` はコードを直さずに次の実行を待ち、`completed_at` から1時間たっても同じ head で走り直していなければ知らせる。
  `action_required` は人の操作が要ることとして知らせる。どちらも、直した後にまた失敗したもの（`<止め方: 行き来の上限>`）に数えない。走り直させる操作（rerun）はしない。
- **終わらないチェック**: check run か suite の `status` が `waiting`（環境の保護の承認待ち）なら、`action_required` と同じく人の操作を待つ知らせにする。
  `queued`・`in_progress`・`requested`・`pending` のまま、check run 自身の `started_at`（無ければその suite の `created_at`）か suite の `created_at` から2時間を過ぎたもの、
  `pending` のまま `updated_at` から2時間を過ぎた status も、終わらないものとして同じく知らせる。どちらも次の実行を待つことは変えず、直した後にまた失敗したものに数えない。
- 知らせるのは、`<人の操作を待つ知らせ>` のとおりにする。

## PR で走るチェックの定義

```bash
gh api -X GET 'repos/<owner>/<repo>/contents/.github/workflows' -f ref='<head の sha | ベースの先頭の sha>' --jq '.[] | select(.type == "file") | .path'
gh api -X GET 'repos/<owner>/<repo>/contents/<パス>' -f ref='<head の sha | ベースの先頭の sha>' -H 'Accept: application/vnd.github.raw'
gh api 'repos/<owner>/<repo>/branches/<URL エンコードしたベース>' --jq '.protection.required_status_checks.contexts // []'
gh api 'repos/<owner>/<repo>/rules/branches/<URL エンコードしたベース>' --jq '[.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context]'
```
1つ目で workflow のファイル（`.yml`・`.yaml`）を並べ、2つ目で中身を読む。起動条件（`on`）に、この PR で走るもの（`pull_request`・`pull_request_target`）か、このブランチへの push で走るもの（`push`）があり、
その絞り込み（`branches`・`branches-ignore`・`paths` など。`push` はこのブランチの名前、ほかはベースの名前で見る）に当たるものが、PR で走るチェックの定義である（迷ったら当たるとみなす）。
読む版は GitHub が workflow を読む版にそろえる: `pull_request_target` はベースの版（ベースの先頭の sha）、`push` は head の版、`pull_request` はベースと head を合わせた版で走るので、どちらの版にあっても当たるとみなす。
3つ目（ブランチの保護）と4つ目（ルールセット）は、ベースのブランチで必須のチェックの名前を返し、1つでもあれば定義がある（パスのベースは git.md の「共通」のとおり確かめて符号化する）。
1つ目の 404 は workflow が無いという答えで、断られたのではない。ほかの 403・404 は `<止め方: 環境>` とする。どれも読み取りだけで、走り直させる操作はしない。

## PR で走らない Actions

```bash
gh api -X GET 'repos/<owner>/<repo>/actions/runs' --paginate -F per_page=100 -f head_sha='<比べるコミットの sha>' --jq '.workflow_runs[] | {check_suite_id, event, path}'
```
比べるコミット（上の「チェックが無い」の2つ）ごとに、そのコミットで走った GitHub Actions の run の check suite・起こした event・workflow のファイルを返す。そのファイルを同じコミットの版で読んで（「PR で走るチェックの定義」の2つ目の `ref` に `<比べるコミットの sha>`）、
起動条件（`on`）に `pull_request`・`pull_request_target` が無い run の check suite（check run の `suite`）の check run は、起こした event（`push`・`schedule`・`issue_comment` など）を問わず、
PR で走らない Actions のチェックである（PR の head では走らないので、比べるコミットにあっても、この PR のチェックがまだ始まっていない印にならないため。新しい PR では比べる2つが同じコミットになるので、片方でだけ除くと数えてしまう）。
ファイルを読めない run（`path` が workflow のファイルでない など）と、Actions でない app の check run・status は除かない（定義から分からないものは数える）。断られたら（403・404）`<止め方: 環境>` とする。
