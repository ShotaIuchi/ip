---
name: review-pr
description: >
  GitHub の PR を複数の専門家の観点でレビューし、指摘を PR の該当行へのコメントとして投稿するスキル。
  同じPRに以前このスキルでレビューしていれば再レビューになり、前回の指摘が直ったかを確認して
  （直ったスレッドは解決済みにし）、前回以降に追加されたコミットだけを新たにレビューする。
  --approve を付けると、Should 以上の指摘が無ければ承認（Approve）まで進める。
  「PRをレビューしてコメントして」「PRレビューを投稿」「再レビューして」「PRの修正を確認して」
  「問題なければ承認して」等で起動する。チャットにレポートを出すだけなら review を使う。
argument-hint: "[<PR番号 | PR URL>] [--approve] [--all]"
---

# review-pr: PRをレビューして投稿する

PR をレビューし、指摘を該当行へのコメントとして投稿する。2回目以降は再レビューとして、前回の指摘の確認と新しい変更のレビューを行う。
`triage-pr`（PRのコメントを直して返信する）と対になっており、
`review-pr` → `triage-pr` → `review-pr`（再レビュー）の往復で回せる。

## 守ること

- 投稿・返信・スレッドの解決・承認の前に、内容を見せてユーザーの確認を取る。すべて外から見える操作である。
- 承認は `--approve` が付いている時だけ。付いていなければ、指摘が無くても承認しない。
- 変更されていない行の問題は、行コメントの指摘にしない（差分だけがレビュー対象）。気づいたものは捨てずに、まとめコメントの「見つけた範囲外の問題」に載せる。
- 投稿する行コメントとまとめコメント、投稿前の確認は、共通ファイルの「表示の決まり」に従う（下の「表示の決まりの当て方」）。

## 指摘の決まり

重要度ガイド・表示の決まり・標準レビュー機能の重要度の読み替え・範囲外の問題のまとめ方は、このプラグインの共通ファイル
`../../references/findings.md`（この SKILL.md のディレクトリからの相対パス）にある。最初にそれを読み、ここには書き写さない。

## 表示の決まりの当て方

決まりそのものは共通ファイルの「表示の決まり」にある。このスキルでは次のように当てる。

- 既定では、Could を行コメントにもまとめコメントにも投稿しない。まとめコメントの件数の表は、共通ファイルの「件数・番号・控え」のとおりに数える
- 承認のときに Could をコメントとして付けるのも、Good をまとめコメントに書くのも、`--all` のときだけ
- 省いた件数の1行は、共通ファイルの「省いた件数の1行の形」のとおり、まとめコメントでは公開される PR のコメントの形
  （`--all` の案内なし）、手元で見せる投稿前の確認（Step 5）の「新しい指摘」では Good を並べない所の形にする
- 再レビューでは、前回投稿したスレッドを、重要度に関わらず（前回 `--all` で投稿した Could も）すべて確かめる（3-1）。すでに PR にあるためである。
  その判定の行（Step 5 の「前回の指摘の確認」と、まとめコメントの「一部だけ・直っていない」の行）も、`--all` が無くても Could を含めてすべて出し、各行に重要度を付ける
- 投稿前の確認（Step 5）にも、省いた件数の1行を出す

## Step 1 — 対象のPRと前回のレビューを確認する

PRを特定する（番号・URLの指定、無ければ今のブランチのPR: `gh pr view --json number`）。

```bash
gh pr view <number> --json number,title,body,url,author,headRefOid,baseRefName,headRefName,isDraft
gh api user --jq .login   # 自分のlogin
```

- **自分のPRかどうか**: `author.login` が自分なら、承認も「修正を依頼」もできない（GitHubの仕様）。
  この場合レビューの種類は常に「コメント」になる。`--approve` が付いていたら、承認できない旨を最初に伝える。
- **前回のレビューがあるか**: 自分が投稿したレビューのうち、本文に `<!-- review-pr -->` を含むものを探す。

```bash
gh api repos/<owner>/<repo>/pulls/<number>/reviews --paginate \
  --jq '[.[] | select(.user.login=="<me>" and (.body|contains("<!-- review-pr -->")))] | last | {id, commit_id, submitted_at}'
```

見つかれば（`id` が null でなければ）再レビュー（Step 3）、無ければ初回レビュー（Step 2）。

前回レビューしたコミット（`commit_id`）がローカルに無ければ取得する:

```bash
git fetch origin "pull/<number>/head"
git cat-file -e <commit_id> 2>/dev/null || echo "前回のコミットが見つからない"
```

force push などで前回のコミットが見つからない場合は、前回の指摘の確認だけ行い、新しい変更のレビューは PR 全体を対象にする（その旨をまとめに書く）。

## Step 2 — 初回レビュー

PRの差分（`gh pr diff <number>`）を、PRのタイトル・本文・リンクされた Issue を文脈にしてレビューする。
PR の変更の種類（設計・新規（影響なし）・新規（影響あり）・不具合修正・リファクタ）を、`review` スキルの Step 1 の
「変更の種類を決める」と同じ決め方で、PR のタイトル・本文・リンクされた Issue から決める（再レビューでも同じ決め方をする）。
手順は `review` スキルと同じ:

1. 関係する観点を選ぶ — 正確性 / テスト / セキュリティ / パフォーマンス / 設計・保守性 / 並行性・状態 / 信頼性 /
   最新動向（Web検索が使える場合のみ）。無関係な観点は使わない。
   正確性は、実行環境の標準レビュー機能に任せる。Claude Code なら `code-review` スキルに PR の URL を渡す（番号だけだと、作業ディレクトリが対象のリポジトリでない時に失敗する）
   （`--comment` は渡さない。投稿はこのスキルがまとめて行う）。Codex なら `$review-agent` に
   `gh pr diff` の差分（再レビューでは前回のコミットからの差分）のレビューを任せる。GitHub Copilot CLI なら
   `task` ツールで agent_type `code-review` のサブエージェントに同じ差分を渡し、返った指摘に重要度を付け直す。
   返ってきた指摘の重要度は、共通ファイルの「標準レビュー機能の重要度の読み替え」のとおりに読み替える
   （pre_existing は、まとめコメントの「見つけた範囲外の問題」に入れる）。
   どれも使えなければ、正確性も自前で回す。
2. サブエージェントを起動できる環境では観点ごとに並列に、できなければ1観点ずつ順にレビューする。
   各観点には差分（対象）と変更ファイル全体（参照用の文脈）を区別して渡し、`review` スキルの「直し方の広さ」（変更の種類を入れたもの）も渡して、
   `{severity, title, location(path:line), detail, recommendation}` の形で指摘を返させる（重要度は、共通ファイルの「重要度ガイド」の表を渡して付けさせる）。
   変更されていない行で気づいた問題は、指摘とは別に `review` スキルと同じ `out_of_scope`（重要度付き）で返させる。
3. 指摘を統合する — 重要度順に並べ、同じ問題を複数観点が指摘していれば1件にまとめる。
   pre_existing と `out_of_scope` は、共通ファイルの「範囲外の問題のまとめ方」のとおりにまとめて、まとめコメントの「見つけた範囲外の問題」に入れる。

続けて Step 4 へ。

## Step 3 — 再レビュー

### 3-1. 前回の指摘が直ったか確認する

前回のレビューで付けたスレッドを取得する（自分のコメントで始まり `<!-- review-pr -->` を含むスレッド）。
1回で返るのはスレッド100件・1スレッドのコメント100件までなので、残りがあればページを送って全部取る（途中で止めると、前回の指摘や返信を黙って落とす）:

```bash
gh api graphql -f owner=<owner> -f repo=<repo> -F num=<number> -f query='
query($owner:String!,$repo:String!,$num:Int!,$cursor:String){
  repository(owner:$owner,name:$repo){
    pullRequest(number:$num){
      reviewThreads(first:100,after:$cursor){
        pageInfo{ hasNextPage endCursor }
        nodes{
          id isResolved isOutdated path line
          comments(first:100){
            pageInfo{ hasNextPage endCursor }
            nodes{ databaseId author{login} body url }
          }
        }
      }
    }
  }
}'
```

`reviewThreads.pageInfo.hasNextPage` が true なら、`-f cursor=<その endCursor>` を足して同じコマンドを実行し、false になるまで繰り返す。
スレッドの `comments.pageInfo.hasNextPage` が true なら、そのスレッドの残りのコメントを、false になるまで次で取る:

```bash
gh api graphql -f id=<スレッドの id> -f cursor=<そのスレッドの comments.pageInfo.endCursor> -f query='
query($id:ID!,$cursor:String){
  node(id:$id){
    ... on PullRequestReviewThread{
      comments(first:100,after:$cursor){
        pageInfo{ hasNextPage endCursor }
        nodes{ databaseId author{login} body url }
      }
    }
  }
}'
```

解決済みでない各スレッドについて、重要度に関わらずすべて（`--all` が無くても、前回投稿した Could のスレッドも）、指摘の内容と、前回のコミットから今の HEAD までの変更
（`git diff <commit_id>..<headRefOid> -- <path>`）、スレッド内の返信（`triage-pr` の「`<sha>` で修正」など）を突き合わせて判定する:

| 判定 | 意味 | 投稿すること |
|---|---|---|
| 直った | 指摘が解消されている | 「確認しました: <何を確かめたかを1行>」と返信し、スレッドを解決済みにする |
| 一部だけ | 解消が不十分 | 何が足りないかを返信する（解決しない） |
| 直っていない | 変化なし、または別の形で残っている | 残っている理由を返信する（解決しない） |

コードを読んで確認すること。返信に「直した」と書かれているだけで直ったと判定しない。

### 3-2. 新しい変更だけをレビューする

前回のコミットから今の HEAD までの差分（`git diff <commit_id>..<headRefOid>`）だけを、Step 2 と同じ手順でレビューする。
修正によって新たに入った問題を探すのが目的で、PR全体をレビューし直すことはしない。

`code-review` には差分の範囲を渡せず、PR の URL を渡すと PR 全体がレビューされる。そのため、返ってきた指摘のうち
この差分で変わった行（またはその変更が直接の原因の問題）にかかるものだけを新しい指摘として採用する。
それ以外は捨てずに、まとめコメントの「見つけた範囲外の問題」に入れる。pre_existing 以外のものは、PR が入れた問題を前回のレビューが
見落としたものかもしれないので、重要度の後に「前回のレビュー以降のコミットの外:」と付けて、pre_existing と見分けられるようにする。
この項目の Must・Should は、Step 4 で承認を止める。
前回の指摘（3-1 で確かめたスレッド）と同じ問題は入れない。

続けて Step 4 へ。

## Step 4 — レビューの種類を決める

| 条件 | レビューの種類 |
|---|---|
| 自分のPR | コメント（COMMENT） |
| `--approve` 無し | コメント（COMMENT） |
| `--approve` 有り、かつ Must・Should の指摘が残っていない（初回: Must/Should が0件。再レビュー: 前回の指摘が全て「直った」で、新しい Must/Should も、「前回のレビュー以降のコミットの外:」の Must/Should も0件） | 承認（APPROVE）。`--all` のときだけ、Could もコメントとして一緒に付ける |
| `--approve` 有り、かつ Must・Should の指摘（再レビューでは「前回のレビュー以降のコミットの外:」の Must・Should も含む）が残っている | 修正を依頼（REQUEST_CHANGES） |

## Step 5 — 投稿内容を見せて確認を取る

投稿する前に、全部をまとめて見せる:

```
PR #123 に次の内容でレビューを投稿します（種類: 承認 | 修正を依頼 | コメント）
変更の種類: <種類>（<決めた根拠>）

[前回の指摘の確認]（再レビューの場合）直った 2件・一部だけ 1件・直っていない 0件
  ✓ [Must] path:line — タイトル → 直った。返信して解決済みにする
  ✓ [Could] path:line — タイトル → 直った。返信して解決済みにする
  △ [Should] path:line — タイトル → 一部だけ（<足りないこと>）。返信のみ
  <前回投稿したスレッドは、`--all` が無くても Could を含めてすべて並べる>

[新しい指摘] 4件（Must 1・Should 2・Could 1。まとめコメントの件数の表と同じく、投稿しない Could も数える）
  1. [Must] [セキュリティ] path:line — タイトル
  2. [Should] [パフォーマンス] path:line — タイトル
  3. [Should] [設計・保守性] （行に紐づかない）— タイトル → まとめコメントに入れる
  <Could は `--all` のときだけ並べる。省いたら「Could N件は省略（`--all` で表示）」の1行（Good はここに並べないので数えない。省いた Could は投稿しない）>

[まとめコメント]
  <下のテンプレートの内容>

投稿しますか？（外したい指摘があれば番号で指定）
```

ユーザーが指摘を外したら、Step 4 の判定をやり直す（外した結果 Must・Should が0件になれば承認になりうる）。
その場合は種類が変わったことを明示して、もう一度確認する。

## Step 6 — 投稿する

### 行コメント付きのレビューを投稿する

投稿する指摘（`--all` が無ければ Must と Should だけ）のうち、差分に含まれる行を指すものは行コメントにする。差分外の行や場所の無い指摘はまとめコメント（本文）に入れる。
JSON をファイルに書いてから投稿する:

```json
{
  "commit_id": "<headRefOid>",
  "event": "APPROVE | REQUEST_CHANGES | COMMENT",
  "body": "<まとめコメント>\n\n<!-- review-pr -->",
  "comments": [
    {
      "path": "src/auth.ts",
      "line": 42,
      "side": "RIGHT",
      "body": "**[Must] SQLインジェクション**\n\n<詳細>\n\n**提案:** <修正案>\n\n<!-- review-pr -->"
    }
  ]
}
```

```bash
gh api repos/<owner>/<repo>/pulls/<number>/reviews -X POST --input <file.json>
```

行の指定が差分外だとエラーになる。その指摘はまとめコメントに移して投稿し直す。

まとめコメントのテンプレート:

```markdown
## レビュー結果（<初回 | 再レビュー>）

| Must | Should | Could |
|---|---|---|
| N | N | N |

<再レビューの場合>
**前回の指摘**: <N>件中 <M>件が直っていることを確認しました。
<一部だけ・直っていない ものがあれば1行ずつ `[<重要度>] path:line — タイトル — 一部だけ | 直っていない`（`--all` が無くても Could も出す）>

<行に紐づかない指摘があればここに（重要度を付ける）>
<投稿しない Could があれば「Could N件は投稿していません」の1行（番号付きの指摘で投稿しない分だけを数える。`--all` の案内は書かない）>

<`--all` のときだけ: Good があれば、続けてほしい点を短く>

## 見つけた範囲外の問題
- [<重要度>] <path:line — 何が問題か — 直す案。`code-review` の pre_existing と、観点が変更されていない行で気づいた問題。
  再レビューで `code-review` が前回のレビュー以降のコミットの外に見つけた問題（3-2）は、重要度の後に「前回のレビュー以降のコミットの外:」と付ける。
  番号は振らない。無ければこの節は書かない>
<Could の行は `--all` のときだけ出す。省いたら「範囲外の Could N件は投稿していません」の1行（`--all` の案内は書かない）>
```

まとめコメントは PR を読む人に向けたものなので、範囲外の問題をどれを直すかは書かず、Step 7 の手元の報告で聞く。

### 前回の指摘への返信とスレッドの解決（再レビューの場合）

各スレッドに返信する:

```bash
gh api repos/<owner>/<repo>/pulls/<number>/comments/<最初のコメントのdatabaseId>/replies \
  -f body="<確認結果>
<!-- review-pr -->"
```

「直った」スレッドだけ解決済みにする:

```bash
gh api graphql -f id=<thread id> -f query='mutation($id:ID!){ resolveReviewThread(input:{threadId:$id}){ thread{ isResolved } } }'
```

## Step 7 — 結果を伝える

投稿したレビューのURL、レビューの種類、件数を伝える。
Must・Should の指摘があれば（レビューの種類に関わらず）「直すなら `triage-pr`」と1行添える。
まとめコメントに「見つけた範囲外の問題」を載せたときは、どれを直すかを聞く。
自分のPRで `--approve` が付いていた場合は、承認できなかったことをもう一度伝える。
