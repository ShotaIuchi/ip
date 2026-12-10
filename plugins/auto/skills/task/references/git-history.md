# 履歴を読んで確かめる git の操作

`auto:task` が、ブランチや承認をこのスキルの続きとして扱えるかを、履歴を読んで確かめる操作。いつ使うかは SKILL.md と `github-pr.md` にあり、ここには操作だけを書く。
どれも `prepare.md` の「取ってくる」の後に行う（浅い clone では分岐点と履歴を読めないため）。作業場所の操作は `git.md`。
`unset` の付いた形とそうでない形の分け方は、git.md の「共通」の「Webhook の環境変数を渡さない」。

## PR の無いブランチを確かめる

```bash
(unset <外す名前の並び> && git ls-remote origin 'refs/heads/claude/*')
git log --no-show-signature --no-mailmap --format='%H %(trailers:key=Auto-Task,valueonly,separator=%x2C)' 'origin/<既定のブランチ>..origin/<ブランチ>'
```
`<ブランチ>` には、1つ目が出したブランチのうち `git.md` の「ブランチ名」の2つ目が通るものだけを入れる（合わないものはコマンドに渡さず、扱わなかったブランチとして報告に書く）。
そのうち、`github-pr.md` の「PR を探す」で集めたどの PR の `head` でもなく、ブランチで絞った一覧（`github-pr.md` の「PR を探す」の3つ目。閉じた PR も数える）でも PR の無いものが、PR の無いブランチである。
2つ目は、ブランチにだけあるコミットごとに1行で、sha の後に `Auto-Task:` の値を出す（無ければ空）。1行以上あり、すべての行の値が同じ1つのキーのときだけ、そのキーで SKILL.md の「PR の無いブランチ」の残りを確かめる。
どの行にも値が無い（行が無いときも）なら、このスキルのブランチではない。

## ブランチの更新だけかを確かめる

```bash
(unset <外す名前の並び> && git merge-base --is-ancestor '<承認の commit_id>' '<head の sha>')
(unset <外す名前の並び> && git rev-list --parents '<承認の commit_id>..<head の sha>' --not 'origin/<ベース>')
git merge-base --is-ancestor '<親>' 'origin/<ベース>'
(unset <外す名前の並び> && git merge-tree --write-tree '<親1>' '<親2>')
(unset <外す名前の並び> && git rev-parse '<コミット>^{tree}')
```
承認の `commit_id` が今の head でないときに、承認より後のコミットが、ベースを取り込むマージ（GitHub のブランチの更新など）だけかを見る。次がすべてそろうときだけ、ブランチの更新だけとする。
1つ目が成功する（承認のコミットが head の祖先）。2つ目の各行（先頭がコミット、続くのがその親。承認の後に足され、ベースに無いもの）が、親が2つで、片方の親で3つ目が成功し（ベースの側にある）、
4つ目がコンフリクトなしに（終了コード 0）作る tree（出力の1行目）が、そのコミットの5つ目と同じ（取り込むほかに書き換えていない）。どれかが失敗した・使えない（`merge-tree --write-tree` は git 2.38 から）ときは、確かめられないので承認を数えない。
