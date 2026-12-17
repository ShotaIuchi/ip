# GitHub Issues（無人の道。gh api の REST）

`unattended.md` から指す、無人で呼ばれたときの GitHub の操作。無人で許す操作（呼び出し元ごとに `unattended.md` の「行うこと」の表のもの。探す・見る・コメント・ラベル・状態を進める・子を作る・依存を付ける）だけを、
リポジトリのパス（`repos/<owner>/<repo>/…`）の REST で書く。無人で呼ぶスキルは claude.ai の定期実行でも動き、そこでは GraphQL と `gh issue` が断られる（403）ため。対話で呼ばれたときは `github.md` を使い、ここは使わない。
`search/` と `user` は使わない（クラウドの GitHub の中継が通すと確かめていないため）。できない操作・断られた操作の扱いは `issue` の SKILL.md と `unattended.md` に従う。

## 共通

- **接続とホスト**: `gh` のログインを使い、接続先のホストを `github.com` でも `--hostname '<host>'` で毎回渡す。`gh api --hostname '<host>' 'repos/<owner>/<repo>' --jq .full_name` が通るかで確かめ、
  通らなければ（`gh` が無い・ログインしていない・403 など）、ほかの操作で代えずに、断られた操作として理由を返す。
- **自分**: 自分のログイン名は、呼び出し元が頼みに書いたものを使う（`user` を問い合わせない）。要るのに頼みに無ければ、`unattended.md` の「行わずに理由を返す」のとおり返す。
- **値の渡し方**: 値は単一引用符で囲む（中の `'` は `'\''`）。文字列は `-f`、数は `-F`、配列は `-f 'labels[]=<値>'` を値の数だけ並べ、本文はリポジトリの外の一時ファイル（`mktemp` で作る。作業ディレクトリに書くと、呼び出し元の手元の変更に混ざる）に書いて `-F body=@'<file>'` で渡し、使い終えたら消す。
  `-f`/`-F` を付けた読み取りには `-X GET` を付ける（付けないと POST になる）。パスに入れるラベルは `printf '%s' '<ラベル>' | env HOME=/dev/null jq -Rrs '@uri|explode|map({"33": "%21", "39": "%27", "40": "%28", "41": "%29", "42": "%2A"}[tostring] // ([.]|implode))|add // ""'` で URL エンコードする（ラベルは jq の引数（`--arg`）でなく標準入力で渡す。プログラムに `$v` を書く形は、無人の回の許可の規則で断られるため（`references/unattended.md` の「コマンドの形」と同じ理由）。jq 1.6 までの `@uri` は `!*'()` を残すので、それも `%XX` にして、予約しない文字（`A-Za-z0-9-._~`）と `%XX` だけにする。残すと、単一引用符の中に置いたときに `'` が引用を閉じる。jq は `env HOME=/dev/null` で走らせ、利用者の `~/.jq`（組み込みの関数を差し替えうる）で結果を変えない）。
- **状態**: Issue は open / closed だけである。それ以外の状態は、運用ファイルで決めたラベル（または Projects のフィールド）で表す。`issues` の一覧は PR も返すので除く。

## 探す

```bash
gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues' -f state='<open | closed | all>' -f sort='<updated | created>' -f direction='<desc | asc>' -F per_page=100 -F page=<N> --jq '{count: length, issues: [.[] | select(.pull_request | not) | {number, title, state, labels: [.labels[].name], assignees: [.assignees[].login], created_at, updated_at, html_url}]}'
```
頼みに合わせて `-f assignee='<ログイン名>'`（自分なら頼みのログイン名）と `-f labels='<ラベル>,<ラベル>'`（すべてを持つもの）を足す。並びは既定で作られた新しい順（`created`・`desc`）、作られた古い順なら `created`・`asc`。
1回で返るのは PR を含めて `per_page` 件までで、そのうちの Issue が `issues`、PR を含めた件数が `count` に出る。頼みの件数（無ければ50件）に届くか、`count` が `per_page` より少ない（最後のページ）ところまで `page` を1から1つずつ進め、
超えた分は並びの後ろから捨てる。全部を取るときは、`-F page=<N>` の代わりに `--paginate` を付けて最後のページまで取る。
この一覧は、ラベルを「持たない」ことも言葉も表せない。頼みにそれがあれば、取った `labels` で「持たない」を除き、言葉では絞らずに返して、言葉で絞っていないことを結果に書く（呼び出し元が読んでから確かめる）。

## 見る

```bash
gh api --hostname '<host>' 'repos/<owner>/<repo>/issues/<N>' --jq '{id, number, title, body, author: .user.login, author_type: .user.type, author_app: .performed_via_github_app.slug, state, state_reason, labels: [.labels[].name], type: .type.name, assignees: [.assignees[].login], updated_at, html_url}'
gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/comments' --paginate -F per_page=100 --jq '.[] | {id, user: .user.login, user_type: .user.type, app: .performed_via_github_app.slug, created_at, updated_at, body, html_url}'
gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/events' --paginate -F per_page=100 --jq '.[] | select(.event == "labeled" or .event == "unlabeled" or .event == "renamed") | {event, label: .label.name, actor: .actor.login, actor_type: .actor.type, actor_app: .performed_via_github_app.slug, created_at}'
gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/dependencies/blocked_by' --paginate -F per_page=100 --jq '.[] | {id, number, title, state, state_reason, labels: [.labels[].name], html_url}'
gh api --hostname '<host>' -X GET 'repos/<owner>/<repo>/issues/<N>/sub_issues' --paginate -F per_page=100 --jq '.[] | {id, number, title, state, state_reason, labels: [.labels[].name], html_url}'
```
1行目の `type` は Issue の種類の名前で、種類が付いていなければ `null` になる（呼び出し元が、課題タイプの名前で種類を見分けるため）。
書き手は本文が `author`、コメントが `user` で、書き換えた人は REST では取れない（書き換えられるのは作者と、その Issue のリポジトリに書き込める人）。GitHub App が利用者の代わりに書いた・操作したものは、`author_app`・`app`・`actor_app` にその app の slug が入る（それ以外は `null`）。
コメントの `updated_at` は最後に編集した時刻（本文の編集の時刻は取れない。1行目の `updated_at` はラベルやコメントでも進む）。3行目のラベルを付けた・外した記録とタイトルを変えた記録（`renamed`）は、頼みにそれがあるときだけ取る（呼び出し元が、ラベルを外した書き手とタイトルの書き手で分けるため）。
4行目の blocked by の一覧（先に終わるべき Issue）と5行目の子の一覧も、頼みにそれがあるときだけ取る（呼び出し元が、未完了の依存と、子を二重に作らないことを確かめるため）。どちらも別のリポジトリの Issue を含みうる（`html_url` で分かる）。

## コメント

```bash
gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<N>/comments' -F body=@'<file>' --jq .html_url
```

## ラベル

```bash
gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<N>/labels' -f 'labels[]=<ラベル>'
gh api --hostname '<host>' -X DELETE 'repos/<owner>/<repo>/issues/<N>/labels/<URL エンコードしたラベル>'
```
呼び出し元ごとに無人で許す付け外しだけに使う（`auto:task` は `auto-stopped` を付けることと、「状態を進める」の中の状態のラベルの付け替え、`auto:team` は `auto-team` で始まるラベルの付け外し。`unattended.md` の「行うこと」の表）。
`PATCH` の `labels` は全体の置き換えになるので使わない。外すラベルは、先に「見る」で付いていることを確かめる（付いていないラベルを外すと 404 が返りうる）。

## 状態を進める

運用ファイルの「状態の流れ」で、今と目的の状態の表し方を確かめ、違うところをすべて変える（状態のラベルの付け替えは「ラベル」の操作、閉じる・開き直すは下の操作）。
```bash
gh api --hostname '<host>' -X PATCH 'repos/<owner>/<repo>/issues/<N>' -f state=closed -f state_reason='<completed | not_planned>'
gh api --hostname '<host>' -X PATCH 'repos/<owner>/<repo>/issues/<N>' -f state=open
```
Projects のフィールドで表すときは、`github.md` の「状態を進める」のとおり行う。断られたら（claude.ai の定期実行では 403）、ほかの操作で代えずに、断られた操作として理由を返す（呼び出し元は、状態の移しを断られたときと同じに扱う）。

## 子を作る

Issue を作り（1行目）、親のサブ issue に加える（2行目）。親の既にある子は、先に「見る」の子の一覧で取り、同じ子を二重に作らない。
```bash
gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues' -f title='<タイトル>' -F body=@'<file>' -f 'labels[]=<ラベル>' --jq '{id, number, html_url}'
gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<親の N>/sub_issues' -F sub_issue_id=<作った Issue の id> --jq empty
```
ラベルは値の数だけ `-f 'labels[]=<ラベル>'` を並べ、無ければ付けない。2行目の `sub_issue_id` は1行目が返した `id` で、`number` ではない。2行目が返す Issue が親か子かは文書に無いので、出さない（`--jq empty`）。
2行目が断られたら、作った Issue は消さずに（削除しない）、その番号と URL を、親に加えられなかったこととして返す。加えた後は「見る」で、子の一覧に入ったことと、ラベルが付いたこと（書き込みの権限が無いと黙って落とされる）を確かめる。

## 依存を付ける

後の Issue に、先の Issue を blocked by として付ける。`issue_id` は先の Issue の「見る」（1行目）の `id` で、`number` ではない。
```bash
gh api --hostname '<host>' -X POST 'repos/<owner>/<repo>/issues/<後の N>/dependencies/blocked_by' -F issue_id=<先の Issue の id> --jq empty
```
既に付いているかは、先に「見る」の blocked by の一覧で確かめ、付いていれば付け直さない。返る Issue がどちらかは文書に無いので出さず、付けた後にその一覧で付いたことを確かめる。
