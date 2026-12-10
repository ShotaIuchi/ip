# 作業場所の git の操作

`auto:task` が作業場所（リポジトリの外の worktree）とブランチを扱う git の操作。いつ何をするかは SKILL.md、しない操作は SKILL.md の「守ること」にあり、ここには操作だけを書く。
GitHub の操作は `github-pr.md`、履歴を読んで確かめる操作は `git-history.md`、すべてのブランチと履歴を取る操作は `prepare.md` の「取ってくる」。

## 共通

- **作業場所のパス**: シェルの変数（`dir=$(…)` など）で持ち回らない。Claude Code・Codex のシェルは呼び出しをまたいで変数を残さないので次の呼び出しでは空になり、
  `git -C ""` は失敗せずに今いるリポジトリ（手元のチェックアウト）でステージ・コミット・push するため。作業場所を作った直後に git が返す正式なパス（下の「作業場所を作る・push する・消す」の3つ目）を控え、
  以後のコマンドとサブエージェントに渡すパスには、それを直接書く（下の `<作業場所>`。macOS では `mktemp -d` の出力（`/var/folders/…`）と git が返すパス（`/private/var/folders/…`）が違うため）。
  作業場所に対する git の操作（Step 2 の修正・3-3・3-4・片付け）は、すべてこの絶対パスで行う。
- **コマンドを走らせる場所**: シェルは呼び出しごとに元のディレクトリ（手元のチェックアウト）に戻り、作業場所（リポジトリの外）への `cd` は次の呼び出しに残らない。
  git は `-C '<作業場所>'` で、チェック・依存を入れるコマンドなどほかのすべては、毎回 `(cd '<作業場所>' && <コマンド>)` の形で走らせる（前の `cd` に頼ると、手元のチェックアウトで走るため）。
  下の「Webhook の環境変数を渡さない」がかかるコマンドは、そこにある両方をまとめた形にする。
- **Webhook の環境変数を渡さない**: リポジトリのコードが走るコマンド（依存を入れるコマンド・チェック（テスト・lint・ビルド））は `(cd '<作業場所>' && unset <外す名前の並び> && <コマンド>)` の形
  （「コマンドを走らせる場所」と両方がかかる形）にする。git の操作は、下の「設定のプログラムを走らせない読み取り」にあるものだけをそのまま走らせ、ほかはすべて `(unset <外す名前の並び> && git …)` の形にする
  （git の設定から別のプログラム（フック（husky などの `core.hooksPath` も）・ssh のコマンド・認証の helper・remote helper・フィルタ・textconv・`core.fsmonitor`・マージドライバ・`gpg.program` など）が走り、
  git の設定は作業場所と手元のチェックアウトで共にしていて、依存を入れるコマンドが書き換えうるため。外す操作を名前で並べると、新しく足した操作が漏れるため）。
  どちらもサブシェルの中だけで外す（URL をそのコードに渡さず、通知を送るときには残す）。差分の印を取る `diff` には `--no-textconv` も付ける（設定の textconv を走らせないため）。
  `<外す名前の並び>` は、settings.md の「スクリプト」の出力の `unset`（どの段の `slack-webhook-env` の名前も。送り方によらない）を1つずつ単一引用符で囲んで空白で並べたもの。
  一覧が空なら `unset <外す名前の並び> &&` を除く（`unset ''` は zsh と macOS の bash 3.2 で失敗するので書かない）。一覧がそろうのは終了コードが 0 のときだけ（settings.md の「終了コード」）で、
  そうでなければ名前が分からないので、これらのコマンドを走らせない（Step 1 で止まる。prepare.md の「取ってくる」）。外しても守れないことは notify.md の「守りの限り」。
- **設定のプログラムを走らせない読み取り**: ref とコミット（`config --get`・`remote get-url` は設定）だけを読み、作業ツリー・index・tree・blob を読まず、ネットワークに出ない次の形だけ（git 2.52 の実際の動きと文書で確かめた）:
  `rev-parse`（ref・コミットを指す名前と `--show-toplevel`・`--is-shallow-repository`・`--abbrev-ref`・`--verify` だけ）・`merge-base`・`rev-list`（`--objects`・`--format` を付けない）・
  `log --no-show-signature --no-mailmap --format='<%G を含まない形>'`（差分を出すオプションを付けない。`--no-mailmap` は部分 clone で `mailmap.blob` を取りにいかないため）・
  `show-ref`・`config --get`・`remote get-url`。ほか（`ls-remote`・`merge-tree`・`worktree`・`check-ref-format` も）は外す形にする。
  `log` は `log.showSignature` か署名の形（`%G…`）で `gpg.program` を走らせ、既定で有効な `log.mailmap` で `mailmap.blob` の blob を読む。
  `remote get-url` は設定の URL を `insteadOf` で書き換えて出すだけで、remote に繋がない。`^{tree}`・`<rev>:<パス>` は tree を読むので入れない。読むコミットは、ref の名前（`HEAD`・`origin/…`）か、
  手元の git が出した sha（`rev-list` が出した親など）で指すものだけにし、API から来た sha（承認の `commit_id`・head の sha）を読むものは外す形にする
  （部分 clone は手元に無い tree・blob・コミットを読むときに取りにいき、ssh のコマンドや認証の helper が走るため）。ページャーは出力が端末のときだけ走り、このスキルのコマンドの出力は端末でないので数えない。
- **値の渡し方**: パス・ref・ブランチ名・ファイル名は単一引用符で囲み、中の `'` は `'\''` に置き換える。外から来る文字列（チケット・PR の文、API と `git ls-remote` で読んだブランチ名）は、確かめたものだけを渡す:
  このスキルのブランチ（`claude/` で始まるもの）は下の「ブランチ名」の2つ目が通るもの、ベースと既定のブランチ（`<ベース>`・`<既定のブランチ>`）は `(unset <外す名前の並び> && git check-ref-format --branch '<名前>')` が通り、名前そのものを出すもの
  （`-` で始まる名前などをオプションや別の ref として読ませないため）。API のパスに入れるベースは `env HOME=/dev/null jq -rn --arg v '<名前>' '$v|@uri'` で符号化する（`<URL エンコードしたベース>`。`/` も `%2F` になる）。
  パスを渡す git の操作には `git --literal-pathspecs` を付ける（付けないと `[`・`*`・`?` を glob として読み、ほかのファイルまで拾う）。

## ブランチ名

```bash
printf '%s' '<キー>' | LC_ALL=C tr 'A-Z' 'a-z' | LC_ALL=C sed -E 's/[^a-z0-9]+/-/g; s/^-//; s/-$//'
printf '%s' '<ブランチ名>' | env -u GREP_OPTIONS LC_ALL=C grep -Ezqx 'claude/[a-z0-9]+(-[a-z0-9]+)*--[a-z0-9]+(-[a-z0-9]+)*'
```
1つ目の出力がブランチ名のキー（短い名前も同じ形で作る）、2つ目が成功（終了コード 0）すれば、このスキルのブランチの形である（SKILL.md の「PR の印と作業場所」）。`-z` は、改行を含む名前を1行ずつ別に比べて通さないため（`env -u GREP_OPTIONS LC_ALL=C` は notify.md の「Webhook」と同じ）。

## 作業場所を作る・push する・消す

```bash
mktemp -d "${TMPDIR:-/tmp}/auto-task.XXXXXX"
(unset <外す名前の並び> && git worktree add --detach '<作業場所>' 'origin/<既定のブランチ | PR のブランチ | PR の無いブランチ>')
git -C '<作業場所>' rev-parse --show-toplevel
(cd '<作業場所>' && unset <外す名前の並び> && <依存を入れるコマンド>)
(unset <外す名前の並び> && git -C '<作業場所>' push origin 'HEAD:refs/heads/<claude/<キー>--<短い名前> | PR のブランチ | PR の無いブランチ>')
(unset <外す名前の並び> && git worktree remove --force '<作業場所>')
```
2・3つ目の `<作業場所>` は1つ目が出力した絶対パスで、3つ目が出力した正式なパスを、以後の `<作業場所>` にする（「共通」）。名前の `auto-task.` は、前の実行の残りを見分ける印である（`prepare.md` の「前の実行の作業場所を片付ける」）。
- **依存を入れる**: 4つ目は、調査係が返した依存を入れるコマンド（`install`。ロックファイルどおりに入れるもの）を作業場所の中だけで実行する形である（環境のセットアップが入れるのは clone の側だけで、
  作業場所には追跡していない依存が無いため。サブシェルなので今いるディレクトリも変えない）。`unset` は「共通」の「Webhook の環境変数を渡さない」。いつ実行するかは SKILL.md の「作業場所」にある。失敗したら環境の問題とする（SKILL.md の「環境の問題」）。
- **push**: ローカルのブランチは作らず、5つ目の push で名前を付ける。push の前に `prepare.md` の「手元のチェックアウトの印」のとおり比べる。断られたら下の「断られたとき」で分ける。

## 断られたとき

push の拒否は出力で分ける。リモートが先に進んでいた（`fetch first`・`non-fast-forward`）なら、まとめ直さずにその PR をここまでにし、次の実行で見直す。
変更の中身が理由のもの（`GH013` のうち中身にかかる規則（秘密らしい文字列の検出・ファイルのパスや大きさの制限）、workflow を変える権限が無い（`refusing to allow … workflow`）、
`pre-receive hook declined`、`GH001` などのファイルの大きさの上限）は、やり直しても通らないので SKILL.md の「直しても収まらない」で止める。ほか（認証・権限・ネットワーク、ref の作成・更新の制限）は環境の問題とする。

## レビューとコミットに入れるファイル

```bash
(unset <外す名前の並び> && git --literal-pathspecs -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- '<パス>' '<パス>' | git -C '<作業場所>' hash-object --stdin)
(unset <外す名前の並び> && git -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- ':(literal)<パス>' ':(exclude,literal)<パス>/' ':(literal)<パス>' ':(exclude,literal)<パス>/' | git -C '<作業場所>' hash-object --stdin)
(unset <外す名前の並び> && git -C '<作業場所>' -c core.quotePath=false ls-files --others --exclude-standard -z -- ':(literal)<パス>' ':(exclude,literal)<パス>/' ':(literal)<パス>' ':(exclude,literal)<パス>/' | git --literal-pathspecs -C '<作業場所>' add -N --pathspec-from-file=- --pathspec-file-nul)
(unset <外す名前の並び> && git -C '<作業場所>' diff --no-ext-diff --no-textconv --no-color --no-renames --full-index --src-prefix=a/ --dst-prefix=b/ '<分岐点>' | git -C '<作業場所>' hash-object --stdin)
(unset <外す名前の並び> && git -C '<作業場所>' add -u)
(unset <外す名前の並び> && git -C '<作業場所>' commit -F '<メッセージのファイル>')
(unset <外す名前の並び> && git -C '<作業場所>' diff --no-ext-diff --no-textconv --no-color --no-renames --full-index --src-prefix=a/ --dst-prefix=b/ '<分岐点>' HEAD | git -C '<作業場所>' hash-object --stdin)
```
- **パスの渡し方**: git が出したパスは、AI が書き写さずにパイプで次の git に渡す（`-z` の出力は NUL が空白に見えてパスの切れ目が分からず、書き写すと別のパスになるため）。NUL 区切り（`-z` と `--pathspec-file-nul`）なので、日本語や改行・タブ・`"`・`\` を含むパスも引用とエスケープなしにそのまま渡る。
- **レビューの前**: 実装係が返した `changed_files` を、そのまま1〜3つ目に同じに渡す（2・3つ目はパスごとに2つの形で。追跡しているファイルと無視されたファイルは、どれにも出ない）。
  1つ目は渡したパスで git が出す未追跡のファイル（ディレクトリを渡すと、その下の `.env` などすべてが出る）の印、2つ目はそのうち渡したパスと完全に一致するものだけの印である。2つの印が同じときだけ、
  2つ目から `-z` と `| git … hash-object --stdin` を除いて走らせ、これから追跡の印を付ける新しいファイルの名前を読む（読むためだけで、ほかの git には渡さない）。
  名前を下の「秘密らしい名前」で確かめ、止めなければ3つ目で印を付ける（中身はステージしない）。印が違えば、印を付けずに SKILL.md の「人の判断が要る」で止め、止めたコメントにファイル名を書く。
  `review:loop` が作ったファイルは `review:loop` が印を付け、付けなかったものは結果の `## 追跡の印を付けなかったファイル` に出る。
- **秘密らしい名前**: 追跡の印を付ける新しいファイルの名前に秘密らしいもの（`.env`・鍵 など）があれば、印を付けずに SKILL.md の「人の判断が要る」で止め、止めたコメントにファイル名を書く（入れるかは人が決める）。
  例外は名前を挙げたファイル: 再開の方針（SKILL.md の「再開」）で従う書き手が名前を挙げて追跡に入れると書いたファイルのうち、作業場所のルートからのパスが挙げた名前と完全に一致するもの。
  これは止めずに、まとめ役が印を付けて `review:loop` にレビューさせる。結果の `## 追跡の印を付けなかったファイル` に出たものが名前を挙げたファイルだけなら、挙げた名前を1〜3つ目に渡して印を付け、
  `review:loop` を呼び直す（SKILL.md の「3-3. レビュー」。呼び直しは SKILL.md の「直しても収まらない」の回数に数える）。
- **レビューした中身の印**: `review:loop` が `完了` を返したら4つ目（分岐点から作業ツリーまでの差分の中身の印）を取り、`review:loop` の「レビューした差分の印」（同じオプションで取る）と同じときだけ控える（SKILL.md の 3-3）。
  外の差分ツール・設定の textconv・色・名前の変更の検出・省いた sha・設定で変わる前置き（`diff.mnemonicPrefix` など）で出力が変わらないよう、オプションを固定する。
- **コミット**: 5つ目で、追跡しているファイル（3つ目で印を付けた新しいファイルを含む）の作業ツリーの変更を、変えた・消した・移した（`git rm`・`git mv` も）ものごとすべてステージし、6つ目でコミットする。
  4つ目の差分も追跡しているファイルだけを比べるので、ステージするのはレビューの差分に入ったファイルと同じになる（7つ目で確かめる）。
  変わったパスを並べて `add` に渡す形にしないのは、`git rm`・`git mv` で消したパスが index にも作業ツリーにも無く、`git add` がそのパスで失敗して何もステージしないため。
  `add` に `-A` は付けない（未追跡のファイルまでステージするため）。未追跡のまま残ったファイルは入れない。メッセージは `github-pr.md` の「一時ファイル」に書き、最後の段落に `Auto-Task: <キー>` の行（トレーラー）を入れる。
- **確かめ**: コミットの後に7つ目（分岐点からコミットまでの差分の中身の印）を取り、控えた印と比べる。違えば（入れ忘れ・余分に入ったもの・フックが書き換えた中身）、SKILL.md の 3-4 のとおり扱う。
