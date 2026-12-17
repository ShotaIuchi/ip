# GitHub の PR の操作（REST）

`auto:task` が PR を扱う操作。claude.ai の定期実行では GitHub の GraphQL・`gh pr`・`gh issue` が断られる（403）ので、すべて `gh api` の REST で書く。
チケット（Issue）の操作はここに書かない（`tracker:issue` が受け持つ）。git の操作は `git.md` に書く。
`auto:team` も「共通」「リポジトリ」、読む操作（「PR を探す」の3・4つ目、「PR の状態を見る」「チェックの結果」「レビュー」「行のコメント」と「会話のコメント」の1つ目）、「返信」と「PR の本文を直す」を使う（「断られたとき」は使わない）。
`auto:team` は本文の書き戻しとほかの書く操作を `gh pr` で行う（pr.md の「PR の操作」）。スキルごとに変わる値と、ほかの文書の名前は、
コマンドと文の中の `<…>` の置き換えにしてあり、次の表の、動いているスキルの列のものを入れる（置き換え1つにつき1行）。

| 値 | `auto:task` | `auto:team` |
|---|---|---|
| `<止め方: 作業単位の失敗>` | SKILL.md の「直しても収まらない」 | `auto:team` の「例外の扱い」 |
| `<止め方: 環境>` | SKILL.md の「環境の問題」 | `auto:team` の「例外の扱い」 |
| `<API に断られたとき>` | `github-pr.md` の「断られたとき」で分ける | `auto:team` の「例外の扱い」のとおり止める（理由を問わない） |
| `<ブランチ名の確かめ>` | SKILL.md の「ブランチ名」 | `auto:team` の「ブランチ」 |
| `<ブランチの PR を見る所>` | SKILL.md の「PR の無いブランチ」「未着手」 | flow.md の「実装〜PR」 |
| `<書いた PR を読む所>` | state.md の「チケットに書いた PR」 | pr.md の「マージ・閉じた後」 |
| `<指摘の分け方>` | state.md の「PR の指摘を分ける」 | pr.md の「PR の指摘への対応」 |
| `<一時ファイルを作る>`（`<作業場所の置き場所>` は git.md の表） | `mktemp '<作業場所の置き場所>/auto-task-file.XXXXXX'` | `mktemp '<作業場所の置き場所>/auto-team-file.XXXXXX'` |

## 共通

- **ホスト**: `origin` のホストを、`github.com` でも `--hostname '<host>'` で毎回付ける（下のコマンドでは略す）。パスは `repos/<owner>/<repo>/...` の形で書く。
- **値の渡し方**: 値は単一引用符で囲む（中の `'` は `'\''`）。文字列は `-f`、数・真偽は `-F`、配列は `-f 'reviewers[]=<値>'` を値の数だけ並べる。
  ブランチ名は `git.md` の「共通」の値の渡し方で確かめたものだけを渡す（このスキルのブランチは形、ベースと既定のブランチは `git check-ref-format --branch`。パスに入れるベースは符号化した `<URL エンコードしたベース>`）。
  タイトルと本文は外から来る文字列を含むので、下の「一時ファイル」に書いて（タイトルは改行を付けずに）`-F title=@'<file>'`・`-F body=@'<file>'` で渡す（`@` で読んだ値は文字列のまま送られる）。
  `-f`/`-F` を付けた読み取りには `-X GET` を付ける（付けないと POST になる）。一覧は `--paginate` と `-F per_page=100` で最後のページまで取る。
- **一時ファイル**: 外から来る文字列を含む文（PR のタイトルと本文・コミットのメッセージ・通知の文 など）は、シェル（heredoc・`echo`・`printf`）で書かず、ファイルを書くツール（Claude Code の Write など）で、
  リポジトリの外の一時ファイル（`<一時ファイルを作る>` で作る）に書く（中の引用符や `$` をシェルに解釈させないため）。使い終えたら `command rm -f -- '<file>'` で消す（`command` は、別名の `rm -i` で止まらないため）。
  作った一時ファイルにコマンドの出力を書くときは `>|` で書く（利用者のシェルが `noclobber` でも、`mktemp` が作ったファイルに書けるように）。
- **断られたとき**: 返った `message` と状態コードを控え、`<API に断られたとき>`。
- **書き手**: 返る `user`（ログイン名）と `user_type`（`Bot` なら bot）で、自分のものか・writers.md の「従う書き手」か（bot は `trusted-bots` に挙げたものだけ）を見る。自分の印は、作者が自分（`gh api user --jq .login`）のものだけを数える。
  REST は書き換えた人を返さない。`updated_at`（コメントを最後に編集した時刻。レビューの本文には無い）は、bot への呼びかけを後から足したかを見るのに使う（state.md の「bot の出力に従うか」）。
  会話のコメントの `app`（`performed_via_github_app`）が空でなければ GitHub App が利用者の代わりに書いたもので、その app の出力として扱う（writers.md の「GitHub App が書いたもの」。行のコメントとレビューは REST がこれを返さない）。

## 断られたとき

API の拒否は、返った `message` と状態コードで分ける（`auto:team` は使わない）。
403・404 は権限か環境の問題として扱う（`<止め方: 環境>`）。例外は「レビュー」の権限の確かめ（`collaborators/<login>/permission`）の 404 で、断られたのではなく、その人に権限が無いという答えである（403 は `<止め方: 環境>`）。
409 と、確かめた後に状態が変わったための 422（head が変わった・同じ PR が既にある など）は、見直せば通りうるので次の実行で見直す。PR の作成が、変えた中身（差分・ファイル）を理由に断られたら、`<止め方: 作業単位の失敗>` で止める（push の拒否は `git.md` の「断られたとき」）。

## リポジトリ

```bash
gh api 'repos/<owner>/<repo>' --jq '{full_name, default_branch, visibility, allow_squash_merge, allow_merge_commit, allow_rebase_merge}'
```
`visibility` は `public`・`private`・`internal` のどれか。`allow_*` はリポジトリに書き込めないと `null` になる。どれも `null` なら、許されている方法は分からないものとする。

## PR を探す

```bash
gh api -X GET 'repos/<owner>/<repo>/pulls' --paginate -f state=open -F per_page=100 --jq '.[] | select(.user.login == "<自分>" and (.head.ref | startswith("claude/")) and ((.body // "") | contains("<!-- auto:task "))) | {number, head: .head.ref, body, html_url, labels: [.labels[].name]}'
gh api -X GET 'repos/<owner>/<repo>/issues' --paginate -f state=closed -f creator='<自分>' -F per_page=100 --jq '.[] | select(.pull_request and ((.body // "") | contains("<!-- auto:task ")) and (any(.labels[]; .name == "auto-task-done") | not)) | .number'
gh api -X GET 'repos/<owner>/<repo>/pulls' -f head='<owner>:<ブランチ>' -f state=all --jq '.[] | {number, state, draft, author: .user.login, body}'
gh api 'repos/<owner>/<repo>/pulls/<N>' --jq '{number, author: .user.login, head: .head.ref, body, html_url, state, merged_at, closed_at, labels: [.labels[].name]}'
```
1つ目（`auto:task` だけが使う）は開いている PR を、SKILL.md の「このスキルの PR」の作者・ブランチ・本文の印で絞ったもの。
2つ目（`auto:task` だけが使う）は、自分の作った閉じた Issue と PR から、本文に印があり処理を終えた印のラベル `auto-task-done`（「ラベル」）の無い PR の番号を最後のページまで取り（PR の一覧はリポジトリ全体の閉じた PR を返すので使わない）、
4つ目で1件ずつ読み直して作者とブランチを1つ目と同じに確かめる。3つ目は、ブランチ1つの PR（閉じたものを含む。何も出なければ PR が無い。`draft` は Draft か）と本文の印を見る（`<ブランチの PR を見る所>`）。
4つ目は、チケットに書いた URL の PR（`<書いた PR を読む所>`）を読むのにも使う。返った `head` は、`<ブランチ名の確かめ>` の形に合うものだけを以後のコマンドに渡す。

## PR を作る

```bash
gh api -X POST 'repos/<owner>/<repo>/pulls' -F title=@'<タイトルのファイル>' -f head='claude/<キー>--<短い名前>' -f base='<既定のブランチ>' -F body=@'<本文のファイル>' -F draft=false --jq '{number, html_url, author: .user.login}'
```
draft にはしない（draft を外す操作は GraphQL にしか無い）。作るときにレビュアーは指定しない。作った直後に `author` が自分のログイン名と同じかを確かめる（SKILL.md の 3-4）。

## PR の本文を直す

```bash
gh api 'repos/<owner>/<repo>/pulls/<N>' | env HOME=/dev/null jq -j '.body // ""' >| '<本文のファイル>'
gh api -X PATCH 'repos/<owner>/<repo>/pulls/<N>' -F body=@'<本文のファイル>'
```
今の本文をそのまま取り（`--jq` は末尾に改行を足し、本文が無いと `null` と書くので使わない）、直す節（`## AI が決めたこと` など）だけを変えて書き戻す。人が書き足した部分と印は残す。

## PR の状態を見る

```bash
gh api 'repos/<owner>/<repo>/pulls/<N>' --jq '{state, merged, merged_at, closed_at, mergeable, mergeable_state, head_sha: .head.sha, head: .head.ref, base: .base.ref, requested_reviewers: [.requested_reviewers[].login], requested_teams: [.requested_teams[].slug]}'
```
`mergeable_state` は `clean`（マージできる）・`has_hooks`（できる。フックがある）・`unstable`（必須でないチェックが失敗）・`blocked`（保護の条件が足りない）・
`behind`（ベースより遅れている）・`dirty`（コンフリクト）・`draft`・`unknown`。`unknown` か `mergeable` が `null` なら GitHub が計算中なので、同じ実行の中で10秒ほどあけて3回まで取り直し、それでも決まらなければ次の実行で見直す。

## チェックの結果

```bash
gh api -X GET 'repos/<owner>/<repo>/commits/<head の sha>/check-runs' --paginate -F per_page=100 --jq '.check_runs[] | {id, name, status, conclusion, started_at, completed_at, html_url, app: .app.slug, suite: .check_suite.id}'
gh api -X GET 'repos/<owner>/<repo>/commits/<head の sha>/check-suites' --paginate -F per_page=100 --jq '.check_suites[] | {id, status, conclusion, created_at, app: .app.slug, latest_check_runs_count}'
gh api 'repos/<owner>/<repo>/commits/<head の sha>/status' --jq '{state, total_count, statuses: [.statuses[] | {context, state, created_at, updated_at, target_url}]}'
```
終わったか・成功か・直すか・待つか・知らせるかの読み方と、push の時刻の取り方は `checks.md` にある（時刻はチェック自身と push の時刻で数え、コミットの日時は使わない）。

## レビュー

```bash
gh api -X GET 'repos/<owner>/<repo>/pulls/<N>/reviews' --paginate -F per_page=100 --jq '.[] | {id, user: .user.login, user_type: .user.type, state, commit_id, body, submitted_at, html_url}'
gh api 'repos/<owner>/<repo>/collaborators/<login>/permission' --jq '{permission, role_name}'
```
レビュアーごとに、`APPROVED`・`CHANGES_REQUESTED`・`DISMISSED` のうち最新のものがその人の判定である（`COMMENTED` は判定を変えない）。本文のある `CHANGES_REQUESTED`・`COMMENTED`（と、提案を含む `APPROVED`）の本文は、指摘として扱う。
- **書き込み権限**（2つ目）: `permission` が `admin` か `write`（`maintain` は `write` になる）なら write 以上。404 か `none` なら権限が無い（404 は断られたのではなく、権限が無いという答え）。
  `author_association`（`MEMBER` など）は組織の一員かを表すだけで書き込み権限を表さないので、それで決めない。同じ実行の中では1人1回だけ確かめる。
- **今の head への承認**（`auto:task` だけが使う）: `commit_id` が今の head の sha の承認だけを数える。
  違うときは、承認より後のコミットがブランチの更新だけ（`git-history.md` の「ブランチの更新だけかを確かめる」）のときだけ数え、1つでも違うコミットがあるか確かめられなければ数えない（承認より後に push したものとして、SKILL.md のとおり依頼し直す）。

## 行のコメント

```bash
gh api -X GET 'repos/<owner>/<repo>/pulls/<N>/comments' --paginate -F per_page=100 --jq '.[] | {id, in_reply_to_id, user: .user.login, user_type: .user.type, body, path, line, created_at, updated_at, html_url}'
```
`in_reply_to_id` が無いコメントがスレッドの先頭で、返信の `in_reply_to_id` は先頭の `id` を指す。スレッドは返信まで含めて1つとして扱う。

## 会話のコメント

```bash
gh api -X GET 'repos/<owner>/<repo>/issues/<N>/comments' --paginate -F per_page=100 --jq '.[] | {id, user: .user.login, user_type: .user.type, app: .performed_via_github_app.slug, body, created_at, updated_at, html_url}'
gh api -X POST 'repos/<owner>/<repo>/issues/<N>/comments' -F body=@'<本文のファイル>' --jq .html_url
```
1つ目で読み、2つ目で書く（止めたことの知らせ・チェックを直したことの知らせ・レビュー本文と会話のコメントへの返信）。

## 返信

```bash
gh api -X POST 'repos/<owner>/<repo>/pulls/<N>/comments/<スレッドの先頭の id>/replies' -F body=@'<本文のファイル>' --jq .html_url
```
行のコメントはそのスレッドに返信する。レビュー本文と会話のコメントには返信の操作が無いので、元の URL を本文に入れて会話のコメントを書く。スレッドを解決済みにする操作は GraphQL にしか無いので、しない。返信の印で対応済みかを見分ける（`<指摘の分け方>`）。

## レビューの依頼

```bash
gh api -X POST 'repos/<owner>/<repo>/pulls/<N>/requested_reviewers' -f 'reviewers[]=<login>' --jq '[.requested_reviewers[].login]'
```
1人ずつ依頼する（断られた人を見分けるため）。PR の作者（自分）と、リポジトリの collaborator でない人は 422 で断られる（SKILL.md の「レビューの依頼」のとおり扱う）。依頼し直すときも同じ操作を使う（レビュー済みの人にもう一度依頼が届く）。

## ラベル

```bash
gh api -X POST 'repos/<owner>/<repo>/issues/<N>/labels' -f 'labels[]=auto-task-done'
gh api -X DELETE 'repos/<owner>/<repo>/issues/<N>/labels/auto-task-done'
```
PR のラベルは、PR の番号のまま Issue の操作で付け外しする。1つ目は処理を終えた閉じた PR に付け、2つ目は開き直された PR から外す（SKILL.md の Step 2）。

## ブランチの更新

```bash
gh api -X PUT 'repos/<owner>/<repo>/pulls/<N>/update-branch' -f expected_head_sha='<head の sha>'
```
GitHub が、ベースの今の先頭を PR のブランチにマージするコミットを足す（履歴は書き換えない）。返るのは 202 で、終わるのを待たない。`expected_head_sha` が今の head と違えば 422 で断られる（確かめた後に push されたので、次の実行で見直す）。

## マージ

```bash
gh api -X PUT 'repos/<owner>/<repo>/pulls/<N>/merge' -f merge_method='<squash | merge | rebase>' -f sha='<head の sha>' --jq '{merged, sha, message}'
```
- 呼ぶのは、SKILL.md の「マージの条件」がそろったときだけにする（権限によっては、保護の条件を満たしていなくても GitHub がマージを通すことがあるため、先に自分で確かめる）。`sha` で、確かめた head のときだけマージさせる。
- 断られたら（405・409・422 など）、「PR の状態を見る」で読み直す。`merged` が `true` なら（同じころに人がマージした など）SKILL.md の「マージの後」へ進む。そうでなければ `message` を控え、409（確かめた後に head が変わった）・422 は次の実行で見直し、405 はマージできない理由（方法が許されていない など）として知らせる。
- マージの後のブランチの削除はしない（リポジトリの設定に任せる）。
