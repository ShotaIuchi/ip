# 準備（環境の確かめ）

`auto:task` の Step 1 で、始めに確かめること・取ってくること・控えることと、前の実行の作業場所の片付け。足りないときの扱いは SKILL.md の Step 1 にある。

## 確かめること

- 引数と環境変数（SKILL.md の「引数」）
- `origin` が GitHub で、`gh api repos/<owner>/<repo>`（`github-pr.md` の「リポジトリ」）が通る。既定のブランチ（`git.md` の「共通」のとおり名前を確かめる）と、許されているマージの方法を控える
- 下の「取ってくる」で、すべてのブランチと履歴を取る（浅い clone なら `--unshallow`）。以後の `origin/…` と sha の読み取りはこの後に行い、読めなければ環境の問題とする
- 自分のログイン名（`gh api user --jq .login`）
- `tracker`（`tracker:issue`）と `review`（`review:loop`）が入っている
- 通知先: Slack のコネクタがあれば、`me` なら自分（コネクタで自分のプロフィールを読んで分かるユーザー）、チャンネルならそのチャンネルに送れること。コネクタがあるのに宛先が使えなければ、
  設定の誤りとして足りないものに数える。コネクタが無いことは足りないものに数えず、通知をやめて最後の報告だけにし、そのことを報告に書いて続ける
- 運用ファイル（`tracker:issue` と同じ置き場所の `TRACKER.md`）のトラッカーと、運用ファイルの「状態の流れ」を控える。無ければ、`origin` の GitHub の Issue を対象にし、流れは無いものとする。
  Jira なら、Atlassian MCP の `atlassianUserInfo` で自分の accountId を控える（自分の印を比べるため）
- `--reviewers` の各人を `github-pr.md` の「レビュー」の権限の確かめで見る。自分と、権限の無い人（404 か `none`）は、環境の問題として通知に載せて一覧から外し、足りないものには数えずに続ける（依頼が断られ続けないため）
- 下の「手元のチェックアウトの印」で、手元のリポジトリのパスと印を控える（係が作業場所でなく手元に書いた誤りを、push の前と、通知・報告の前に比べて見つけるため）

## 取ってくる

```bash
git rev-parse --is-shallow-repository
git fetch origin '+refs/heads/*:refs/remotes/origin/*'
git fetch --unshallow origin '+refs/heads/*:refs/remotes/origin/*'
```
Step 1 で1回行う。1つ目が `false` なら2つ目、`true`（浅い clone）なら3つ目で、すべてのブランチと履歴を取る（浅い clone は既定のブランチしか取らず、分岐点も読めないので、取る範囲を書く）。
以後の `origin/…` と sha の読み取りはこの後に行う。読めなければ、Step 1 より後に push された sha ならもう一度取ってから読み、それでも読めなければ環境の問題とする（SKILL.md の「環境の問題」）。

## 手元のチェックアウトの印

```bash
git rev-parse --show-toplevel
git rev-parse HEAD; git --no-optional-locks status --porcelain=v1 -z | git hash-object --stdin; git diff --no-ext-diff --no-textconv --no-color --binary HEAD | git hash-object --stdin; git -c core.quotePath=false ls-files --others --exclude-standard -z -- ':/' | xargs -0 git hash-object -- | git hash-object --stdin
```
どちらも `-C` を付けずに、手元のチェックアウト（このセッションが始まったディレクトリ）で走らせる。1つ目の出力が、係に変えないと渡す `<手元のリポジトリのパス>`、2つ目の出力（4行）が手元の印である。
印は、HEAD・`git status` の一覧・追跡しているファイルの中身・未追跡のファイル（無視するものを除く）の中身を、この順に1行ずつにしたもの（`git status` だけでは、コミットされたときと、もう変わっていたファイルや未追跡のファイルがさらに変えられたときが分からないため。
ファイルの一覧は `:/` で、始まったディレクトリでなく手元のリポジトリ全体を見る。`--no-optional-locks` は手元の index を書き換えないため、`--no-textconv` は設定で中身の変化が隠れないため）。
シェルが呼び出しごとに手元へ戻るので起きやすい、係（AI）が作業場所でなく手元に書いた誤りを見つけるためのもので、Step 1 で2つ目を取り、push の前（`git.md` の「push」）と、
通知・報告の前（SKILL.md の Step 4 の始め。通知を送らない実行でも）に取り直して比べる
（手元への書き込みが害になるのは、作業場所に入るはずの変更が抜けた PR を出すときだから）。違えば、手元に書き込まれたもの（係か人が書いた）には触れずに、その実行を終える:
push せず、残りの PR とチケットも進めず、作業場所を消して、環境の問題（SKILL.md の「環境の問題」）として Step 4 の通知と Step 5 の報告に載せる（どの書き込みが誤りか分からないので、その PR・その Step だけでは終えない）。
git の設定・フック・`.git/info` は印に入れない（作業場所の worktree と共にしていて、依存を入れる・チェック（husky など）が正当に書き換えるので、係の誤りと見分けられないため）。
リポジトリのコードは同じ利用者の権限でどこにでも書けるので、その守りはこの印ではなく、分けた環境で動かすこと（README）に任せる。人の編集とも見分けられないので、手元の定期実行は、人が作業するチェックアウトではなく専用の clone から呼ぶ（README）。

## 前の実行の作業場所を片付ける

確かめではなく、確かめの後に行う。

```bash
git worktree list --porcelain
find '<パス>' -maxdepth 0 -mmin +1440
git worktree remove --force '<パス>'
```
1つ目は、空行で区切った組ごとに `worktree <パス>` の行で始まる。パスの最後の名前が `auto-task.` で始まり、組に `prunable` の行がある（ディレクトリが無い）か、2つ目がパスを出す（作ってから24時間より古い）ものだけを、3つ目で消す。
それより新しいものは、重なって動いている別の実行の作業場所なので消さない。管理情報をまとめて消す操作（prune）は、人のほかの worktree の分まで消すので使わない。消せなければ、報告に書いて続ける。
