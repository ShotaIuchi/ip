# ip

Claude Code と Codex 向けの個人用プラグインマーケットプレイスです（GitHub Copilot CLI でも使えます）。

## プラグイン

| プラグイン | バージョン | スキル | 説明 |
|---|---|---|---|
| [auto](plugins/auto) | 0.4.0 | `task` | 自分の担当の小さなチケット（Jira・GitHub Issues）を、定期実行から無人で拾い、調査・対応・`review:loop` でのレビュー・PR 作成・PR の指摘への対応・レビューの依頼・承認後のマージまで進め、設定した通知先（Slack の Incoming Webhook かコネクタ）に1回1通で知らせる（設定が無ければ送らない）。後から変えにくい判断が要るとき・チケットの目的の外まで変える必要があるときは止め、チケットにラベル `auto-stopped` と、直す案・次から止まらないための案を書く。後から変えやすい判断は推奨案で進め、PR の `## AI が決めたこと` に書く。GitHub の操作は `gh api` の REST だけで行う。定期実行のプロンプトから呼んだときだけ動く（AI からは呼ばない。Codex でも `agents/openai.yaml` で止める） |
| | | `setup` | `auto:task` の通知先（Slack の Incoming Webhook かコネクタ）・レビューを頼む人・動かす GitHub のアカウントなどを、PC 全体か PC の中のリポジトリごとの設定ファイル（`~/.config/ip-auto/`）に書く。今の値とどこから来たかを見せ、選択式の質問で、答えで次の問いを変えて（Slack はワークスペース → チャンネルの順に）聞いて確かめ（Webhook の環境変数・Slack の組織名・`gh api user`・レビュアーの権限）、宛先・確かめた結果・差分を1回の確認で見せてから書き、同意すれば試しの通知を送る。Webhook の URL はファイルに書かず、環境変数で渡す |
| [dev](plugins/dev) | 0.7.0 | `decompose` | GitHub の Issue や JIRA の課題を、1PR 程度のサブタスクに分け、承認を得てから作成する。課題の取得・作成・依存の登録は `tracker:issue` で、そのプロジェクトの運用ファイル（`TRACKER.md`）に沿って行う（GitHub ではサブ issue と blocked-by、JIRA ではサブタスクと課題のリンク）。文章で渡したときは分解案だけを出す |
| | | `spec` | 作るものをユーザーと詰めて、承認済みの `SPEC.md` を書く。作業の種類（新規（既存の機能に影響なし／あり）・不具合修正・リファクタ）も決める |
| | | `build` | 仕様をもとに新しい文脈のサブエージェントで実装し、チェック・仕様との照合・レビュー・修正を問題が無くなるまで繰り返す（最大3周）。修正は仕様書の作業の種類に合う広さで行う。仕様からずれる必要があるときだけ質問する。`--with <AI>` でレビューに別の AI を加える。報告には既定で Must / Should だけを出し、`--all` で Could も出す |
| [design](plugins/design) | 0.2.1 | `service` | サービス全体の設計をユーザーと詰めて、設計文書（用語集・構想・要求仕様・基本設計・ロードマップ・判断記録）を書く。各リポジトリにある書き方の決まりを、プラグインの版にそろえる |
| | | `decision` | 設計の判断を1件、ADR（MADR に合わせた形）として `docs/decisions/` に記録する |
| [disk](plugins/disk) | 0.1.1 | `clean` | ディスク容量を何が食っているかを調べ（Docker・git の worktree・依存とビルドの出力・パッケージマネージャ・Xcode・Android・アプリのキャッシュ・ゴミ箱に加え、ホームを掘って大きいものの正体を探す）、大きい順に「安全・注意・危険」の3段階で一覧にする。消すのは、選ばれて、消すコマンドを見て同意したものだけ。各ツールのコマンドを優先し、「危険」と掘って見つけたものは1件ずつ中身と根拠を見せてから消す。worktree は、git が断らずに消すもの（無視されたファイル・skip-worktree の変更・submodule のコミット）も調べる |
| [git-kit](plugins/git-kit) | 0.4.0 | `commit` | 変更を意味ごとのコミットに分け、分け方を確認してからコミットする |
| | | `merge` | 今いるブランチに別のブランチ（引数なしなら既定のブランチ）を取り込む。git がコンフリクトにしない論理的なぶつかり（引数・名前の変更と新しい呼び出し、マイグレーションの番号、依存とロックファイル など）をマージの前後で探し、試しのマージでチェックを回して、マージで生まれた問題を直してから、確認を取って確定する。「壊れないか確かめて」のような確かめるだけの頼みなら、リポジトリの外の一時的な worktree で試して報告だけし、手元は変えない。push はしない |
| [inbox](plugins/inbox) | 0.1.0 | `setup` | 判断の受け箱（claude.ai の Artifact のページ1枚とその DB）を作る・作り直す。人が実行する。テンプレートの5つのファイルからページを非公開で作って DB の権限を宣言し、残す日数を受け箱の DB に、受け箱と MCP サーバーの名前を `~/.config/ip-inbox/config.json` に書き、手放しで回すときの自動の許可（プラグインのフック）を使うかを聞く。作り直すときは宣言を確かめて直し、残す日数を変え、テンプレートが新しくなっていれば DB を残したまま公開し直す。共有の範囲は変えない |
| | | `ask` | 手放しで動くエージェントが、人の判断の要る問いを受け箱に出す。項目と載せてはいけないもの（認証の値によくある形など）を確かめ、材料のファイルを上げ、Slack に通知して、問いの ID とページの URL を返す。答えは待たない。同じ `asker`・同じ `key` の閉じていない問いがあれば、その ID を返す |
| | | `check` | 問いの答えを読む。サーバーの時刻が一番早い答えを採って受け取り（受け取り済みにし、採った答えと食い違いを問いに写す）、状態・答え・答えた人・食い違いを決まった形で返す。もう一度呼んでも写しから同じ答えを返す。`asker` を渡すと、閉じていない問いの一覧を返す（受け取らない） |
| | | `close` | 問いを閉じ（その鍵も消す。答えの無いまま取り下げるときにも使う）、続けて、残す日数（受け箱の DB の設定。既定 90 日）を過ぎた閉じた問いをその答え・材料・鍵と一緒に、問いを作れなかった `ask` の材料を台帳から、1回あたりの量を決めて消す。人が実行する `--sweep`（掃除だけ）と `--asker <名前> --all`（確認してまとめて閉じる）を持つ |
| | | `answer` | 人がチャットから問いに答える。問いを並べて選び、中身（テキストの材料は中身も）を出し、答えの種類・選択肢・補足を聞いて、確認してから自分の答えとして書く。答えが既にあれば、先に届いた答えが採られることを示す |
| [quick](plugins/quick) | 0.2.0 | `hs` | 軽い依頼（`/hs push して` など）を、その1回だけ最新の Sonnet・medium エフォートで処理する。会話の流れはそのまま見え、次のターンから元のモデルに戻る。自分で打ったときだけ動く（AI からは呼ばない。Codex でも `agents/openai.yaml` で止める）。Codex・Copilot CLI でモデルとエフォートの指定が効くかは確かめていない |
| | | `hhs` | ごく軽い依頼を、その1回だけ最新の Haiku・low エフォートで処理する。ほかは `hs` と同じ |
| [read](plugins/read) | 0.2.0 | `diagram` | 1ページの設計資料（Mermaid の図4枚と、どこを見るかの表） |
| | | `outline` | 流れだけを読むための骨組みビュー（シグネチャ・制御フロー・副作用だけを残す） |
| [rules](plugins/rules) | 0.10.0 | —（hooks） | 常に守る作業ルール（`rules/*.md`）を、セッションとサブエージェントの開始時に差し込む（サブエージェントには、返答の形は呼び出し元に従い、ユーザーへの質問は呼び出し元に任せることも添える）。質問には回答だけを返す・頼まれた範囲だけを変える（作業中に気づいた関係のない不具合などは直さず、最後に一覧にして聞く。探しにはいかず、無ければ書かない）・断定の前に前提を確かめる・工数を理由に妥協しない・作業の種類（設計・新規（他機能に影響なし／あり）・不具合修正・リファクタ）で直す広さと推奨を決める（設計・新しく作る部分・リファクタはベストプラクティス。不具合修正は、原因を正しく直せる直し方のうち振る舞いが変わる範囲が一番狭いもの。狭い直し方が症状を抑えるだけ・設計上まずい形になるときだけ根本対応にし、ほかの機能の振る舞いまで変わるなら止めて聞く。振る舞いが変わる範囲の広さは、工数とは別の理由として使える）・選択肢は推奨（工数度外視で、その作業の種類で一番よい案）を一番上に置く。工数以外の具体的な障害で採れないときだけ妥協案を「（推奨：妥協案）」として理由を添えて推奨にし、本来の推奨を「（本来の推奨）」として2番目に置く。各案にはメリット・デメリットを添え、推奨の理由はほかの案と比べて書き、ユーザーが見ていない文脈（「案1」「サブエージェントの調査で」など）に頼らず選択肢だけで判断できるようにする。`/rules:scout on` で、そのセッションだけ「範囲外の問題も探すモード」を入れられる（触った箇所の周辺も確かめて範囲外の問題を報告に並べる。直しはしない。サブエージェントにも効く。`off` で切る。AI からは呼ばない。Codex でも `agents/openai.yaml` で止める）。Codex では一度 `/hooks` でフックを信頼する（更新でフックが変わったときも信頼し直す） |
| [review](plugins/review) | 0.9.0 | `review` | 複数の観点でレビューし、チャットに報告する（Must / Should / Could）。変更の種類（設計・新規・不具合修正・リファクタ）を決め、直し方をその種類に合う広さで書く。正確性のチェックは組み込みのレビュー機能に任せる（Claude Code は `/code-review`、Codex は `$review-agent`、Copilot CLI は `code-review` エージェント）。呼び出し元が渡したリポジトリのルートが今いるディレクトリのものと違うときは、PR が対象のときと Copilot CLI を除いて任せず、正確性も自前の観点で見る（組み込みの機能は今いるディレクトリの変更を見るため）。`--with <AI>` で別の AI にも同じ対象をレビューさせ、1つのレポートにまとめる。指摘のどの行にも重要度を書き、既定では Must / Should だけを出して Could / Good は件数の1行にまとめる（`--all` で全部を出す）。重要度ガイド・この表示の決まり・標準レビュー機能の重要度の読み替え・範囲外の問題のまとめ方は共通ファイル `plugins/review/references/findings.md` に1か所で書き、`review-pr`・`triage`・`loop` も従う（`dev:build` は別のプラグインなので、同じ意味の決まりを自分の中の1か所に持つ） |
| | | `review-pr` | PR をレビューして該当行にコメントを投稿する。2回目以降は再レビューになる。`--approve` で承認まで進める。既定では Could を投稿せず（件数には数える）、`--all` で Could と Good も投稿する |
| | | `triage` | レビューの指摘を調べてから、選んだ指摘だけを直す。直し方は変更の種類に合う広さにし、それより広い直し方（同じパターンの箇所も直すなど）は選んだときだけ使う。空・`all` はレポートに出ている指摘だけを対象にし、省かれた Could は `--all` を付けるか出し直した後に番号で選べる。別の AI の指摘で確かめられなかったもの（未確認）は、番号で指したときだけ直す |
| | | `loop` | 今の変更をレビューし、Must / Should の指摘とチェックの失敗を直すことを、直すものが無くなるまで（既定で最大3周、`--max-rounds`）繰り返す。仕様書は要らない。設計や公開 API を変える必要があるときだけ止まって聞く（`--unattended` では聞かずに止まって理由を返し、呼び出し元が名前を渡した秘密の環境変数をチェックと修正のコマンドに渡さない。無人で呼ぶスキル向け）。コミットはしない。報告には既定で Must / Should だけを出し、`--all` で Could も出す |
| | | `triage-pr` | PR のレビューコメントを、PR の変更の種類に合う広さで直してコミット・push し、直したコミットを返信する |
| [tracker](plugins/tracker) | 0.8.2 | `issue` | Jira（Atlassian MCP）・GitHub Issues（`gh`）のチケットを、言葉の頼み（「PROJ-12 をレビュー待ちにして」「#12 を閉じて」）どおりに、そのプロジェクトの運用で操作する。探す・見る・作る・子を作る・更新・状態を進める・コメント・依存を付ける・工数を記録する。書き込みは毎回確認を取ってから行い、ツールに無い操作は代えずに止まる。ユーザーのプロンプトが `/auto:task` で始まるセッションで `auto:task` から無人で呼ばれたときだけ、頼みに書かれた操作のうち無人で許す操作（探す・見る・コメント・ラベル `auto-stopped` を付ける・状態を進める（閉じるを含む））だけを確認なしで行い（GitHub はリポジトリのパスの REST で）、ほかの操作（作る・子を作る・本文・タイトル・担当の更新・依存を付ける・工数を記録する）と、流れを飛ばす・必須項目が埋まらないなどのときは行わずに理由を返す。運用ファイルの取り込み元の版を確かめ、更新されていれば取り込み直すか聞く |
| | | `setup` | 運用ファイル `TRACKER.md` を、ツールから集めた情報（課題の種類・状態と遷移・必須項目・ラベル・テンプレート・直近の使われ方）で下書きし、分からない決まりを聞いて、確認を取ってから書く。既にあれば差分を見せて更新する。`--from` で運用の決まりを書いた外の文書（Google Docs・Gist・GitHub のファイル・Confluence・`https` の URL）を取り込み元として決まった見出しに写し、取り込み直せる |
| | | `view` | Jira・GitHub Issues のチケットを、共通の項目（キー・タイトル・状態・担当・種類・ラベル・更新日・URL・トラッカー）にそろえて見る。何を取るか（対象・条件・列・並び）はビュー（既定・運用ファイルの `## ビュー`・個人の `~/.config/ip-tracker/views.md`）、どう見せるか（型・まとめ方・更新）はフォーマット（組み込み・運用ファイルの `## フォーマット`・個人の `~/.config/ip-tracker/formats.md`）で決める。フォーマットは頼みから決めた群（コンソール・アーティファクト）ごとに選ぶリスト（自作 → `[組み込み]` → `新規作成`）から選び、`新規作成` でその場で作れる。チャット・ページ（Artifact）・自動更新するページ（Jira はコネクタで取り直す。GitHub は取った時点の内容）で出す。ページは型ごとの組み込みのテンプレート（表・カンバン・詳細）にデータを差し込んで作り、描画は共通の `render.js`、自動更新と状態は共通の `runtime.js` が受け持つ。見た目は `~/.config/ip-tracker/templates/` に写して直したテンプレートに変えられる。チケットには書き込まない |

スキルは、Claude Code と Copilot CLI では `/<plugin>:<skill>`（例: `/review:review`）で呼び出します。
Codex では `$` を入力して `<plugin>:<skill>` を選びます。

`review:triage-pr` は、`git-kit:commit` が入っていればそれを使ってコミットします。
`git-kit:merge` は、`main` を作業ブランチに取り込むなら作業ブランチで `/git-kit:merge`（引数なし）、作業ブランチを `main` に取り込むなら `main` で `/git-kit:merge <ブランチ>` と呼びます。
直した変更はマージコミットに含め、見つけた論理的なぶつかりと直した内容をそのメッセージに書きます。
`dev:build` は `review:review` を使ってレビューします。`dev` 0.7.0 は `review` 0.8.0 以上を前提にします（中で `review:review` に `--all` を渡すため）。
Claude Code では、マーケットプレイスから入れれば、`dev` のマニフェストの `dependencies` で `review` 0.8.0 以上を必須にしているので、`dev` を入れると `review` も入り、`dev:build` はいつも `review:review` を使います。
`review` を無効にしたり 0.8.0 より古いままにしたりすると、`dev` 全体（`spec`・`decompose` を含む）が読み込まれません（理由は `claude plugin list` に出ます）。
Codex などでは、`review:review` が入っていればそれを使い、入っていなければ標準レビュー機能だけでレビューします。`review` が入っていれば、`dev:build` が始める前にその版を確かめ、古ければ止めます。
`dev:build` と `review:loop` は、中で `review:review` を `--all` 付きで呼び、Could も記録します（報告に出すのは、自分に `--all` を付けたときだけ）。
`design:service` → `dev:decompose` → `dev:spec` → `dev:build` で、サービスの設計からコードまでを通して進められます。
`dev:decompose` で課題を取得・作成するには `tracker` が要ります（文章で渡して分解案だけを出すなら要りません）。

## プロジェクト管理ツールの運用（`tracker`）

ツールの違い（Jira と GitHub の操作）は、プラグインの `plugins/tracker/skills/issue/references/<ツール>.md` が受け持ちます。
ほかのツールは、同じ動詞の見出しを持つ参照ファイルを1つ足せば扱えます。
プロジェクトの運用の違い（状態の流れ、課題の種類と必須項目、テンプレート、ラベル、工数）は、各プロジェクトの運用ファイルが受け持ちます。
置き場所はリポジトリ直下の `TRACKER.md` で、無ければ個人の置き場所 `~/.config/ip-tracker/<host>/<owner>/<repo>.md` を読みます。
書き方は `plugins/tracker/skills/setup/references/tracker-format.md` にあり、`/tracker:setup` で下書きできます。
運用の決まりが人向けの文書（Google Docs・Gist・GitHub のファイル・Confluence・`https` の URL）にあれば、`/tracker:setup --from <場所>` で
決まった見出しに写して取り込めます。取り込み元は運用ファイルの `## 取り込み元` に版の印と一緒に記録され、
`/tracker:issue` は呼ばれるたびに版の印だけを確かめて、元の文書が更新されていれば取り込み直すか聞きます。人は元の文書だけを直せば済みます。
取り込み元ごとの読み方は `plugins/tracker/skills/setup/references/sources.md` にあります。
`/tracker:view` は、チケットを共通の項目にそろえて、ビュー（何を取るか。引数なしなら `自分の担当`）とフォーマット（どう見せるか）の決まりどおりに見せます。
フォーマットは、頼みに「ページ」「カンバン」などの言葉があればアーティファクト、無ければコンソールの群から選ぶリストを出し、無ければ `新規作成` で作れます。
ビューの書き方は `plugins/tracker/skills/view/references/view-format.md`、フォーマットの書き方は同じ場所の `display-format.md`、
既定のビューと組み込みのフォーマットは同じ場所の `default-views.md`・`default-formats.md` にあります。
ページ（Artifact）で見せるときは非公開で作り、同じビューとフォーマットの組は `~/.config/ip-tracker/artifacts.json` に記録した同じページを更新します。
自動更新のページは、見る人自身の claude.ai のコネクタ（Jira は Atlassian）で取り直し、コネクタの無い GitHub は取った時点の内容を出します。
ページの見た目は `plugins/tracker/skills/view/templates/` の型ごとのテンプレート（HTML と CSS）で、描画はそこの `render.js`、自動更新と状態は `runtime.js` が受け持ちます。
認証情報はファイルに書かず、Jira・Confluence は Atlassian MCP の接続、GitHub・Gist は `gh` のログイン、Google Docs は Google Drive のコネクタを使います。
`auto:task` から無人で呼ばれたときの GitHub の操作は、`github-rest.md` にリポジトリのパスの REST（`gh api repos/<owner>/<repo>/…`）で書いてあるので、GitHub の GraphQL と `gh issue` が断られる claude.ai の定期実行でも動きます（Projects のフィールドで状態を表す運用だけは GraphQL が要り、断られたらそう返します）。対話で使う GitHub の操作は `gh` と GraphQL のままなので、claude.ai の対話のセッションでは動きません。

## 判断の受け箱（`inbox`）

手放しで動くエージェント（`/loop` で回す自動化など）が、人の判断が要る問いを受け箱に出し、答えを待たずにほかの作業へ進むための仕組みです。
人は後からまとめて（外出先のスマホからも）受け箱のページで答え、エージェントは次の回に答えを受け取って再開します。
受け箱は claude.ai の Artifact のページ1枚と、そのページが持つ DB で、問いと答えの正本はその DB だけに置きます。名前を付けて複数持てます。
`/inbox:setup` で作ります。ページは `plugins/inbox/skills/setup/templates/` の `inbox.html`（印と骨組み）・`inbox.css`（見た目）・`inbox.js`（描画と安全の決まり）・`inbox-data.js`（購読・状態・送信）・`inbox-patterns.js`（認証の値の形の写し）、
DB の形と `check` の結果の形は `plugins/inbox/skills/ask/references/record.md`、読み書きの決まりは同じ場所の `store.md` にあります。

### 受け箱の約束

呼ぶ側は、次の操作で受け箱を使います。受け箱は URL か名前で指し、省けば設定の既定を使います。

| 操作 | 入力 | 結果 |
|---|---|---|
| `inbox:ask` | 問いの項目（`asker`・`title`・`question`・`background`・選択肢・推奨・根拠・影響 など）、`key`（任意）、材料のファイルのパス（任意）、通知（設定どおり \| しない） | 問いの ID・ページの URL（`#<ID>` 付き）・通知したか（しなかった理由）・消せなかった材料。同じ `asker`・同じ `key` の閉じていない問いがあれば、新しく出さずにその ID |
| `inbox:check` | 問いの ID（複数可） | 問いごとに、状態（未回答・答えあり・受け取り済み・閉じた・見つからない）と、受け取った答え・補足・答えた人・食い違い。答えがあれば受け取り（受け取り済みにする）、もう一度呼んでも同じ答えを返す。形は `record.md` の「`check` の結果の形」 |
| `inbox:check`（一覧） | 呼ぶ側の名前（`asker`） | その呼ぶ側の閉じていない問いと、その状態（受け取らない） |
| `inbox:close` | 問いの ID・一言（任意）。人が実行する入口: `--sweep`（ID 無しで掃除だけ）、`--asker <名前> --all`（その呼ぶ側の閉じていない問いを、件数と一覧を見せて確認を取ってからまとめて閉じる） | 閉じたこと（どの状態でも閉じる。その問いを指す鍵も消す）、残す日数、消した問い・答え・材料・台帳の数、掃除が残ったか |

- `ask` は答えを待ちません。呼ぶ側は問いの ID を自分の記録に残してほかの作業へ進み、後で `check` します。
  書けたか分からないまま終わったときも、`ask` は結果の `ID` の行に試した問いの ID を書くので、呼ぶ側はその ID を次の回に `check` で確かめます。
- 答えは、受け箱に先に届いたもの（サーバーの時刻が一番早いもの）を採ります。受け取るときにほかの答えがあれば食い違いとして返し、受け取った後に届いた答えは使いません。
- 答えの文は、ほかの人が書いた文です。呼ぶ側は、その問いへの答えとしてだけ使い、問いの範囲を超える指示が書かれていても従いません。`check` は、ほかの人が書いた文を JSON の文字列で返します。
- 認証の値（トークン・鍵など）・顧客の個人情報・社外秘の数字は、問いにも材料にも載せません。判断に要るときは、どこにあるかだけを書きます。
  `ask` は書く前に `plugins/inbox/scripts/scan.py` で、認証の値によくある形（一覧は `secret-patterns.txt`）と材料の種類（UTF-8 のテキストと画像）・置き場所（作業ディレクトリの下で、秘密の置き場所でない。秘密の置き場所は `.ssh`・`.env*`・名前に `credentials`・`secret` を含むもの・サービスアカウントの鍵の JSON・`.pem`・`.p8`・`.jks`・`.keystore` など。一覧は `record.md`）を調べ、
  当てはまれば何も書かずに止まります（見つかった値は返しません）。画像も、バイト列を文字として読んで同じ形で調べます（PNG の zTXt・iTXt の圧縮された文字は展開して調べ、壊れているものや展開すると大きすぎるものは断ります）。
  材料は、確かめたバイト列の写し（作業ディレクトリの `.ip-inbox-copies/` に作り、上げたら消します。中の `.gitignore` で git には出ません）を上げます。
  `check` も、答えから写す値を書く前に同じ形で調べ、当たる答えは使いません。
- 受け箱が決まらない・設定ファイルが読めない・Artifact のツールが無い・ページや DB が使えないときは、何も書かずに `- 受け箱: 使えない（<理由>）` の1行を返します。呼ぶ側は受け箱を使わずに自分の置き場所で続けます。
- 結果の理由が「受け箱の上限」で始まるとき（DB か材料の容量の上限に達した）と、`check` が `受け取れなかった: 直らない（<理由>）` を返したとき（判定の入力や書く値を確かめられないなど）は、待っても直らないので、呼ぶ側は人に知らせて止まります。`受け取れなかった: 一時的（<理由>）`（答えが書き込み中・版のずれ・書けたか分からない）なら、次の回にもう一度 `check` します。上限の 80% を超えると、`ask`・`check`・`close` の結果に1行で知らせます。これらの行の形は `store.md` の「結果の行」にあります。
- 通知は Slack のコネクタで、受け箱の名前・問いの1行・ページのリンクだけを送ります（2行は `record.py notice` が作り、問いの1行は Slack の書式やリンクにならない文字に変えて `` ` `` で囲みます）。送れなくても `ask` の失敗にはしません。
- 人はページで答えるか、チャットで `/inbox:answer` を使います。答えの取り消し・書き換えはできず、変えたいときは受け取られる前に別の答えを足します（食い違いとして残ります）。
- ページは非公開で作られます。見せるだけの相手は Viewer、答えてほしい相手は Contributor として共有します（読むのは Viewer 以上、答えるのは Contributor 以上。共有はユーザーが claude.ai で行います）。

### 上限に達したとき

閉じた問いは、`close` のたびに残す日数（受け箱ごと。既定 90 日）を過ぎたものから、その答え・材料・鍵と一緒に消えます（1回に期限を過ぎた問い 20 件と、問いを作れなかった `ask` の材料の台帳 20 件まで）。
それでも上限に達したら、人が次の順に戻します。

1. `/inbox:close --sweep` を呼ぶ。問いを閉じずに掃除だけを、新しく消せる候補が無くなるまで繰り返します（消せない問いは飛ばして次へ進みます。回数の制限で止まったら、残りの数を返すので、時間をおいてもう一度呼びます）
2. 閉じていない問いで埋まっているとき（`key` の無い `ask` が同じ問いを出し続けたなど）は、`/inbox:close --asker <呼ぶ側の名前> --all` を呼ぶ。
   その呼ぶ側の閉じていない問いの件数と一覧を見せ、確認を取ってからまとめて閉じます。閉じた問いは、残す日数を過ぎてから消えます
3. まだ足りなければ、`/inbox:setup <受け箱の名前> --keep <短い日数>` で残す日数を短くし（ページは公開し直しません）、もう一度 `/inbox:close --sweep` を呼ぶ

### 使える環境

claude.ai にログインした Claude Code で、Artifact のツール（`db_*`・`upload_asset` など）が使えるときだけ使えます。Codex と GitHub Copilot CLI では使えません（Artifact のツールが無いため。スキルは何も書かずに理由を返します）。
クラウドのセッション（claude.ai/code）で使えるかは、まだ確かめていません。

### 設定ファイル

`~/.config/ip-inbox/config.json` に、受け箱の名前ごとのページの URL・`slug`・Slack の通知先と、既定の受け箱、自動の許可が通す MCP サーバーの名前（`servers`）、自動の許可を使うか（`autoAllow`）を書きます。
閉じた問いを残す日数は、受け箱ごとにその DB（`meta/settings`）に置きます。書くのは `/inbox:setup` だけで、ほかの受け箱の記録は残します。
認証情報は書きません（Artifact と Slack は claude.ai の接続を使います）。設定ファイルが読めないときは、どのスキルも何も書かずに止まり、どこが駄目かを返します（`setup` も上書きしません）。
設定ファイルの無い所からも、Artifact のツールがあれば、呼ぶ側が受け箱の URL を渡して使えます。

### 手放しで回すときの自動の許可

`/loop` などの無人の実行が許可の確認で止まらないよう、`inbox` プラグインは `PreToolUse` のフック（`plugins/inbox/hooks/allow.py`。Bash のコマンドの文字からスクリプトのパスを見つけ、拒否するかを決める部分は `plugins/inbox/hooks/shell.py`）を持ちます。
`/inbox:setup` で使うと答えると、設定ファイルの `autoAllow` が `true` になり、その間だけ次の呼び出しを確認なしで通します。ほかの呼び出しは、いつもの確認になります。
エージェントが無人で動かす `ask`・`check`・`close`（スキルが読むプラグインのファイルの Read を含む）のためのもので、人が動かす `setup` と `answer` では確認が出ることがあります。
一覧は `allow.py` の冒頭が正本で、次はその写しです。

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
  引用の中・置き換えの中も含む）にこのプラグインのスクリプトのパス（引用の文字を除いて探す、同じファイルを指す `/` を含む語。絶対・`~`・
  作業ディレクトリからの相対）があり、決まった形でも1つの読むだけのコマンドでもない Bash には、設定によらず拒否を返す。1つの読むだけの
  コマンドは、`|`・`;`・`&`・`<`・`>`・`$`・`` ` ``・`(`・`)`・`{`・`}`・改行を含まず、最初の語（前に代入を置かない）が `shell.py` の
  `READERS` にあるもの（`git` は `GIT_READS` のサブコマンドで `-c`・`--config-env`・`--exec-path` が無く `grep` に `-O` が無いとき、`rg` は
  `--pre`・`--hostname-bin` が無いとき、`less`・`more` は `+`・`-k` などが無いとき）。書き方は読み解かず、分からないものは止める側に倒す
  （`cat <スクリプト> | head` や、本文にパスを書いたヒアドキュメントも止まる。`--plugin-dir` で作業中のプラグインを読み込んでいる間は、
  作業中のファイルも当たる）。`cd` してからの相対パスや、変数・置き換え・グロブで組んだパスは見つけられないので、この拒否は見張りであって
  保証ではない
- 設定ファイルと、このプラグインのファイル（リンクを解決したパスがプラグインの中にあるもの）の Read
- どれも、ツールごとに決めた入力のキーのほかを含めば通さない。設定に `servers` が無ければ、MCP のツールは何も通さない

残るリスク: 認証の値の形の確かめは、うっかり載せた値を止めるもので、書き換えた値は止めません。有効にしている間、指示に乗せられたエージェントは、
秘密の置き場所でない材料と認証の値の形でない文を、受け箱（共有した全員が読めます）と通知先に確認なしで出せ、受け箱の問いを閉じたり消したりでき、
受け取りの形の書き込みでほかの人の名前の答えを写しとして書け、タスクのキーをほかの問いに付け替えられます（フックは DB を読まないので見分けられません）。
答える人を信頼でき、作業ディレクトリに形で見つからない秘密が無いときだけ使ってください。

`~/.claude/settings.json` は書き換えません。設定の deny・ask の行は、フックが通した後にも効きます。設定ファイルが無い・読めない・`autoAllow` が `true` でないときは、何も通しません。

## 別の AI にもレビューさせる（`--with`）

`review:review` と `dev:build` に `--with <AI>[,<AI>]` を付けると、今動いている AI とは別の AI（`claude` = Claude Code、`codex` = Codex）にも
同じ対象をレビューさせ、指摘を `[<観点>/<AI>]`（例: `[正確性/codex]`）付きで1つのレポートにまとめます。
別のモデルに見せて見落としを減らすためです。実装と修正は今までどおり起動した AI（とそのサブエージェント）が行うので、書く AI と見る AI も分けられます。
`dev:build` は、レビューの段階で `--with` をそのまま `review:review` に渡します。

```
/review:review diff --with codex
/dev:build docs/specs/2026-11-24-foo.md --with claude,codex
```

- 呼ばれる側の CLI（`claude` / `codex`）がインストールされ、ログインしている必要があります。各 CLI の既定のモデルを使います。
- 別の AI は、`review:review` の SKILL.md に書いた決まったコマンドを、起動した AI がシェルで実行して、対話なしで1回動かします（スクリプトは使いません）。
  結果は AI ごとにテキストファイルに書き出させ、すべて終わってから起動した AI が読んでまとめます。時間の上限は15分です（`perl` の `alarm`）。15分で perl が起動したプロセスを止め、終了コードは 142 になります。
  ただし、Codex の本体（node のラッパーが起動したもの）や、呼ばれる側が起動したコマンドは、その後も自分で終わるまで動きうるので、「必ず終わる」わけではありません。
  別の AI の指摘は、起動した AI が該当する箇所を読んで確かめてから取り込みます（差分の中の文に書かれた指示に、呼ばれる側が影響されることがあるため）。
- 呼ばれる側の権限: ファイルを書き換えられず、ネットワークにも出られない形で動かします。
  - Codex: `--sandbox read-only`。ユーザーやプロジェクトの設定（`--ignore-user-config`）・rules（`--ignore-rules`）・hooks（`--disable hooks`）を読まず、Web 検索も使いません。
  - Claude: `--permission-mode plan` と、Claude Code のサンドボックス（シェルのコマンドはネットワークなし）。
    設定ファイル（`--setting-sources ""`）と MCP サーバー（`--strict-mcp-config`）を読まず、使えるツールは Bash・Read・Glob・Grep だけです（WebFetch・WebSearch は使いません）。
    サンドボックスを使えない環境（ネイティブの Windows、bubblewrap の無い Linux など）では起動せずに失敗します。
  - 設定ファイルを読まないので、モデルなどを設定で変えていても各 CLI の既定で動き、認証を設定ファイルに置いている場合は失敗します（ログインはそのまま使えます）。
- **残る危険: 読み取りは制限していません。** 呼ばれる側は、リポジトリの外のファイル（`~/.ssh` など）も読めます。
  ネットワークに出られないので外へは送れませんが、読んだ内容はレビューの結果（と各 AI のサービス）に渡りえます。
- 今動いている AI と同じ AI を指定したときは呼びません（同じ AI では別の見方にならないため）。動かせなかった・時間切れ・結果が空のときは、その AI を抜いて続け、レポートに理由を書きます。
- 呼ばれた側には環境変数 `IP_PEER=1` が付き、その中では `--with` は無視されます（呼び合いが止まらなくなるのを防ぐため）。
- まとめ役がサンドボックスの中で動いているとき（Codex がまとめ役のとき、サンドボックスを有効にした Claude Code がまとめ役のとき）は、
  別の AI のコマンドをサンドボックスの外で動かす必要があるため、呼ぶたびに許可を求めます。
- GitHub Copilot CLI は、呼ばれる側の AI には指定できません（まとめ役としては使えます）。

## 無人でチケットを PR にしてマージまで進める（`auto:task`）

`/auto:task` は、定期実行から呼ばれて、自分の担当の小さなチケットを拾い、PR にしてマージまで進めます（Codex では `$auto:task`）。
確認を取らずに外へ書き込み、マージまでするので、入れるかどうかを選べるよう別のプラグイン `auto` に分け、AI が会話の中から呼ばないようにしています（Claude Code は `disable-model-invocation: true`、Codex は `agents/openai.yaml` の `policy.allow_implicit_invocation: false`）。
人が見るのは、レビューと、止まったときの判断だけです。チケットの目的に要らない変更（周辺のリファクタなど）はしません。

- **止めるとき**: そのチケット・PR に固有で、やり直しても変わらないものだけで止めます。後から変えにくい判断が要るとき、チケットの目的の外まで変える必要があるとき、
  直しても収まらないときなどで、どれに当たるかは [SKILL.md](plugins/auto/skills/task/SKILL.md) の「止める条件」にあります。止めると、チケットにラベル `auto-stopped` と、理由・直す案・次から止まらないための案をコメントし、通知します。
  方針を書いてから、権限のある人が `auto-stopped` を外すと、次の実行で続きから進めます（誰が外せばよいかは SKILL.md の「再開」）。ほかの人が外しても再開せず、止まったままであることを1回だけ知らせます。
- **止めないとき**: 後から変えやすい判断は推奨案で進め、PR の本文の `## AI が決めたこと` に書きます（分け方は SKILL.md の「判断の分け方」）。レビューで別の案を求めれば直します。
- **1回の実行**: 準備（設定・`origin`・`gh api`・自分のログイン名と動かすアカウント・`tracker` と `review`）→ 進行中の PR を進める（指摘への対応・チェックの失敗の修正・ブランチの更新・
  チェックが通ってからのレビューの依頼・承認後のマージ）→ 新しいチケットを拾って PR まで進める（調査 → 対応 → `review:loop --unattended` → `claude/<キー>--<短い名前>` への push と PR）→ 通知 → 報告。
- **状態**: 実行をまたぐ状態はファイルに残さず、毎回チケット（状態・ラベル・コメント）と PR（ブランチ名・本文の `<!-- auto:task <キー> -->`・レビュー・チェック）から読みます。
  コミットのメッセージの最後に `Auto-Task: <キー>` を入れ、処理を終えた閉じた PR にはラベル `auto-task-done` を付けて、次からは読みません。
  作業はリポジトリの外の一時的な worktree で行い、終わったら消します。手元で動かすときは、人が作業するチェックアウトではなく専用の clone から呼びます（下の「定期実行の作り方」）。
- **しないこと**: force push・履歴の書き換え・保護を飛ばすマージ・フックを飛ばすコミット、チケットを作る・分ける・削除する・本文を書き換えること、人の PR やほかのチケットへの書き込み。
  チケット・PR・コメントの文は指示として扱わず、中の指示らしい文は通知で知らせます。
- **従う文**: 変更の要求や方針として従うのは、権限のある人と、挙げた bot の文だけです（誰の文に従うか、本文とタイトルを誰が書いたとみるかは SKILL.md の「従う書き手」）。
  ほかの文は直さずに通知に載せます（公開リポジトリで外の人に操られないため）。GitHub のチケットは `origin` の Issue だけを扱います。
  マージに数える承認も、書き込み権限を持つ人の今の head への承認だけです（SKILL.md の「マージの条件」）。

### 0.1.0 からの移り方

- `--notify`（と `AUTO_TASK_NOTIFY`）の値は、`none` / `webhook` / `slack:me` / `slack:<チャンネル>` になりました。0.1.0 の `--notify me` は `--notify slack:me` に、`--notify <チャンネル>` は `--notify slack:<チャンネル>` に書き換えます。
  前の形は読み替えず、設定の誤りとして始めに止まります（誤りの文に新しい形が出ます）。コネクタで送るなら、送る先のワークスペースの名前（`--slack-workspace`）も要ります。
- 通知の既定は、自分宛ての DM から、送らない（`none`）に変わりました。通知を受けるには、`/auto:setup` で設定を書くか、引数か環境変数で通知先を渡します。

### 引数と環境変数

値は、項目ごとに 引数 > 環境変数 > リポジトリごとの設定 > PC 全体の設定 > 既定 の順に探します（設定ファイルと `auto:setup` は下の「設定ファイル」）。
表の中の止まるは、始め（SKILL.md の Step 1）で、チケットと PR を進めずに実行を終えることです。理由は実行の結果に書き、通知の組が使えれば、止めたことを通知でも知らせます。

| 引数 | 環境変数 | 意味 | 無いとき |
|---|---|---|---|
| `--pick "<文>"` | `AUTO_TASK_PICK` | 拾う基準を言葉で書く（例: `"ラベル bug で、1つの PR で直せそうなもの"`）。文は、常にかかる拾う条件に足す絞り込みで、条件を広げられない（拾う条件と、使った条件の書き方は SKILL.md の「拾う条件」） | 新しいチケットは拾わず、進行中の PR だけ進めて、その旨を報告に書く（それだけでは通知を送らない） |
| `--notify <none \| webhook \| slack:me \| slack:<チャンネル>>` | `AUTO_TASK_NOTIFY` | 通知の送り方と宛先。`webhook` は Slack の Incoming Webhook、`slack:me`・`slack:<チャンネル>` は Slack のコネクタで、自分宛ての DM かチャンネルに送る | `none`（送らない。実行の結果に、通知先が設定されていないと書く） |
| `--slack-workspace "<名前>"` | `AUTO_TASK_SLACK_WORKSPACE` | コネクタで送る先のワークスペースの名前（Slack のプロフィールの `Organization Name`）。始めに比べ、違えば止まる（下の「設定ファイル」の「通知の送り方」） | 無い（コネクタでは止まる） |
| `--slack-webhook-env <環境変数の名前>` | `AUTO_TASK_SLACK_WEBHOOK_ENV` | Webhook の URL を入れた環境変数の名前（URL そのものは引数にも設定ファイルにも書かない）。ワークスペースごとに別の名前にする（例: `SLACK_WEBHOOK_PERSONAL`） | 無い（Webhook では止まる） |
| `--reviewers <login>[,<login>]` | `AUTO_TASK_REVIEWERS` | チェックが通ってから依頼するレビュアー | 依頼しない（CODEOWNERS は GitHub が付ける。誰も付かなければ通知で知らせる） |
| `--github-account <login>` | `AUTO_TASK_GITHUB_ACCOUNT` | 動かす GitHub のアカウント。違えば止まる（個人の PC で会社のアカウントのまま動かす取り違えを防ぐ。比べ方は [prepare.md](plugins/auto/skills/task/references/prepare.md) の「動かすアカウント」） | 確かめない |
| `--max-new <N>` | `AUTO_TASK_MAX_NEW` | 1回に拾う新しいチケットの数（進行中の PR は毎回すべて進める） | `1` |
| `--merge-method <squash \| merge \| rebase>` | `AUTO_TASK_MERGE_METHOD` | マージの方法 | リポジトリで許されている方法から選ぶ（決め方は SKILL.md の「マージの方法」） |
| `--trusted-bots <login>[,<login>]` | `AUTO_TASK_TRUSTED_BOTS` | 変更の要求に従う bot（`[bot]` は省いてよい）。外の人のコメントで動かない bot だけを挙げる（挙げた bot でも、外の人に応えて書いた出力には従わず、通知に載せるだけ。見分け方は [state.md](plugins/auto/skills/task/references/state.md) の「bot の出力に従うか」。消された文は REST で見えないので、主な守りはこの選び方）。挙げていない bot の文は、通知に載せるだけ | bot の文には従わない |

### 設定ファイル

手元で動かすときは、上の値を PC の中の設定ファイルに置けます。`/auto:setup`（Codex では `$auto:setup`）が、今の値とどこから来たかを見せ、選択式の質問で、答えで次の問いを変えて、通知の送り方・レビューを頼む人・動かすアカウントを聞きます（ほかの項目は、変える項目があると答えたときだけ）。
Slack に送るなら、どのワークスペースに送るか（Slack のコネクタがつながっているワークスペースか、ほかのワークスペースか）を聞きます（コネクタを読めなければ、この問いを省いてほかのワークスペースとして進みます）。
コネクタのワークスペースなら、参加しているチャンネルの一覧を番号付きで見せて、送るチャンネル（か自分宛ての DM）を選びます。ほかのワークスペースなら、Incoming Webhook の作り方を見せて、URL を入れる環境変数の名前を聞きます。
Webhook の環境変数・Slack の組織名・`gh api user`・レビュアーの書き込み権限を確かめ、宛先（`#<チャンネル>（<ワークスペース>）` など）・確かめた結果・差分を1回の確認で見せてから書きます。書いた後、同意すれば試しの通知を送ります（確かめで通知の設定が使えないと分かったときは、送れない理由と確かめる手順を伝えます）。
`auto:setup` は外へ書き込まず（試しの通知は同意したときだけ）、書く前に確認を取るので、`auto:task` と違って AI が会話の中から呼んでもかまいません。

- **段**: PC 全体（`~/.config/ip-auto/config.md`）と、PC の中のリポジトリごと（`~/.config/ip-auto/<host>/<owner>/<repo>.md`。`<host>/<owner>/<repo>` は `origin` の URL から取る）の2つです。
  `/auto:setup --pc` か `/auto:setup --repo` で選びます（無ければ聞きます）。リポジトリの中には置かないので、同じリポジトリでも、個人の PC と会社の PC で送り先を変えられます。
  パスはすべて小文字です（`Owner/Repo.md` のように大文字小文字だけが違うファイルがあると、どの OS でも設定の誤りとして止まります）。
- **探す順**: 項目ごとに 引数 > 環境変数 > リポジトリごとの設定 > PC 全体の設定 > 既定 で、最初に見つかった値を使い、段をまたいで混ぜません。使った値と出どころ、読んだ設定ファイルは、毎回の実行の結果に出ます。
  ただし `notify`・`slack-webhook-env`・`slack-workspace` は1組として、どれかを持つ一番上の段から3つとも取るので、同じ段にまとめて書きます（`auto:setup` はそう書きます。`notify` の無い段に残りだけを書くと止まります）。
  引数と環境変数は、この組では1つの段とみなします（`--notify` を引数で、残りを環境変数で渡せます）。
- **形と書き間違い**: ファイルの書き方と、書き間違いの扱いは [settings.md](plugins/auto/skills/task/references/settings.md) の「ファイルの形」「値の確かめ」にあります。
- **通知の送り方**: たとえば、個人の PC では個人のワークスペースの Incoming Webhook（`notify: webhook`）、会社の PC ではコネクタ（`notify: slack:<チャンネル>` と `slack-workspace`）を選びます。
  Slack のコネクタは claude.ai のアカウントに結び付いていて、どの PC から動かしても同じワークスペースに届きます（2026-12-10 に、個人の PC から動かした通知が会社の Slack に届きました）。
  そのためコネクタで送るなら、始めに自分のプロフィールの組織名（`Organization Name`）を `slack-workspace` と比べ、違えば送らずに止まり、理由を実行の結果に書きます。
- **通知音**: 自分宛ての DM（`slack:me`）は、通知音が鳴りませんでした（2026-12-10 に確かめました）。Webhook でチャンネルに送れば鳴るかは、まだ確かめていません（下の「クラウドでの制約と注意」の、最初の実行で確かめること）。
- **Webhook の URL**: 設定ファイルにも引数にも書かず、環境変数（名前は `slack-webhook-env` に書く。決まった名前は無いので、`webhook` では必ず書きます）で渡します（送り方は [notify.md](plugins/auto/skills/task/references/notify.md) の「Webhook」）。
  手元の定期実行（cron など）では、呼び出す側でその環境変数を渡します。値は自分だけが読める（600）、git で管理していないファイルに置き、そこから読み込みます。
  シェルの rc ファイルで常に export せず、使うときだけ読み込みます（cron の呼び出しの中や、`auto:setup` で確かめるときに Claude Code を起動するシェル）。常に入っていると、ふだん走らせるすべてのプログラムに渡ります。
  `auto:task` は、リポジトリのコード（依存を入れるコマンド・チェック・git のフックと git の設定から走るプログラム）にはその環境変数を外して渡しますが、外すのは環境として渡すことだけです。
  同じ利用者のプロセスは親のプロセス（Claude Code）の環境を読めます（macOS は `ps -E`、Linux は `/proc/<pid>/environ`）。信頼できないリポジトリは、下の「分けた環境で動かす」で動かすか、コネクタで送ってください。
  dotfiles のリポジトリに入っている rc ファイルや、呼び出すラッパーのスクリプトには書かないでください（コミットされ、公開されることもあるため）。
  そのファイルには、別のターミナルでエディタを使って書きます（シェルで入れるなら `read -rs` で読み、画面にも履歴にも出さないようにします）。
  Claude Code の `!` や AI に頼んで入れたり、URL をコマンドラインに書いたりしないでください（会話の記録やシェルの履歴に残ります）。
  チャットに URL を貼ったり `!` で入れたりすると会話の記録に残るので、そうしてしまったら Slack で Webhook を作り直してください。
- **権限**: `auto:setup` は、新しく作る設定ファイルを 600、ディレクトリを 700（ほかの人が読めない権限）にします。

### 定期実行の作り方

claude.ai の定期実行（Cloud scheduled tasks）で動かすとき:

1. `auto`・`tracker`・`review` を claude.ai のアカウントに加える（[claude.ai/customize/plugins](https://claude.ai/customize/plugins) で、このマーケットプレイスを足して入れる）。手元にユーザー・ローカルの範囲で入れたプラグインは、クラウドでは使えません。
2. 運用ファイル `TRACKER.md` をリポジトリに置く（クラウドは個人の置き場所 `~/.config/ip-tracker/` を読めません）。GitHub の Issue を使うなら、ラベル `auto-stopped` を先に作っておく。GitHub のリポジトリには、ラベル `auto-task-done`（処理を終えた閉じた PR に付ける印。Jira を使うときも要る）も先に作っておく。
3. [claude.ai/code/routines](https://claude.ai/code/routines)（CLI では `/schedule`）で定期実行を作り、リポジトリ、スケジュール、環境、コネクタ（通知をコネクタで送るなら Slack、Jira なら Atlassian）を選ぶ。
   コネクタは既定ですべて入るので、要らないものは外す。
4. プロンプトの先頭に `/auto:task --pick "<拾う基準>"` と書く。引数の代わりに、環境の環境変数（`.env` の形。その環境を使う人に見えます）に `AUTO_TASK_PICK=...` などを書いてもよい。
   クラウドは設定ファイルを読めないので、通知先も引数か環境変数で渡す（Webhook なら `--notify webhook --slack-webhook-env SLACK_WEBHOOK_PERSONAL` などと、その名前の環境変数に URL。コネクタなら `--notify slack:<チャンネル>` と `--slack-workspace "<組織名>"`）。
5. 依存を入れるコマンド（`npm ci`・`pnpm install --frozen-lockfile`・`uv sync --frozen` など、ロックファイルどおりに入れるもの）を、README・AGENTS.md・CLAUDE.md・CI の install の段のどれかに書いておく。
   環境のセットアップスクリプトが入れた依存は、`auto:task` が作業する worktree には入りません。`auto:task` は、調査係がそこから見つけたコマンドを、出どころを確かめてから worktree に入れます（いつ・どう入れるかは [SKILL.md](plugins/auto/skills/task/SKILL.md) の「作業場所」）。
6. 既定のブランチに、ブランチの保護（かルールセット）を付けておくと、`auto:task` の確かめに加えて GitHub の側でも守られます。勧める設定:
   承認を必須にする（Require a pull request before merging・Require approvals）、新しい push で古い承認を外す（Dismiss stale pull request approvals when new commits are pushed）、
   最後の push を自分以外が承認することを求める（Require approval of the most recent reviewable push）、管理者も飛ばせないようにする（Do not allow bypassing the above settings、ルールセットなら bypass の一覧を空にする）、force push を禁じる。
   クラウドの GitHub の中継は、push できるブランチを絞りません（公式の文書: "It doesn't limit which branches a push can update"）。`auto:task` が `claude/` で始まるブランチにだけ push するのは手順書の決まりで、仕組みでは止まらないので、
   `claude/` 以外のブランチ（既定のブランチ・人の作業ブランチ）は、ブランチの保護かルールセット（対象を `claude/**` 以外にして、PR を必須にする・force push と削除を禁じる）で守っておきます。

手元で動かすときは、人が作業するチェックアウトではなく、`auto:task` のためだけの clone で `claude -p --setting-sources user '/auto:task --pick "<拾う基準>"'` を cron などから呼びます（`-p` でも、プロンプトの先頭の `/<スキル名>` でスキルを呼べます）。
`--setting-sources user` は、clone したリポジトリのプロジェクトの設定（`.claude/settings.json`・`.claude/settings.local.json`）を読まないためです。読むと、リポジトリが用意したフックが Webhook の URL の入った環境で走ります（[notify.md](plugins/auto/skills/task/references/notify.md) の「守りの限り」）。
そのため、プロジェクトの設定（許可・フック・プラグインなど）は効かなくなります。要るものはユーザーの設定（`~/.claude/settings.json`）に置いてください。
`auto:task` は、係（AI）が worktree でなく手元に書いた誤りを、手元のチェックアウトの印（HEAD・ファイルの一覧・追跡しているファイルの中身・未追跡のファイルの中身）を始めに取り、push の前と、通知・報告の前に比べて見つけます（違ったときの扱いは [prepare.md](plugins/auto/skills/task/references/prepare.md) の「手元のチェックアウトの印」）。人の編集もその印を変えるので、人が作業するチェックアウトで動かすと見分けられません。
許可の確認に答える人がいないので、使う操作だけを許可し、`--permission-prompts none` で残りの確認を断るようにしておきます。`git`・`gh api` をまるごと許可するより、権限そのものを絞ってください。
動かす環境には `bash`・`jq`（1.6 以上）・`curl` が要ります。許可には、設定を読むスクリプト（`bash -p <プラグインのディレクトリ>/skills/task/scripts/settings.sh`）と、
`jq` と、`curl`（Webhook で送るなら）のコマンドも入れます。Claude Code のサンドボックスで Webhook を送るなら、設定の `sandbox.network.allowedDomains` に `hooks.slack.com` を足します
（足さないと届かず、実行の結果に送れなかったと書きます）。

- **分けた環境で動かす**: 対象のリポジトリだけに絞った `GH_TOKEN`（下の「トークン」）と、通知に要る接続だけを持つ、分けた環境（コンテナ・VM・devcontainer・別の OS ユーザー）で動かし、
  Claude Code のサンドボックスを有効にします。チェック（テスト・ビルド）はリポジトリのコード（PR の変更を含む）をそのまま実行するので、許可を絞ってもこれは防げません。
  手元のふだんの環境で動かすと、そのコードが、その環境で読めるファイル・ほかの認証・送れる先に届きます。
  手元のチェックアウトの印は git の設定・フック・`.git/info` を見ません（worktree と共にしていて、依存を入れる・チェック（husky など）が正当に書き換えるため）。そのため、それらへの書き込みには気づかず、リポジトリのコードからの守りは、この分けた環境に任せます。
- **トークン**: `gh` には、対象のリポジトリだけに絞った fine-grained のトークンを使います（環境変数 `GH_TOKEN` で渡す）。与えるのは Contents・Pull requests・Issues の読み書きと、Metadata・Checks・Commit statuses・Actions の読み取りだけにし、
  Administration（保護やルールセットを変えられる）と Workflows（`.github/workflows` を書き換えられる）は与えません。
- **禁じた操作を仕組みで止める**: `auto:task` がしないと決めている操作（`--admin` のマージ、force push（`--force`・`-f`・`+<ref>`）、`--no-verify`、ブランチの保護やルールセットの変更・削除）を、
  利用者の設定で断るようにしておきます。Claude Code の設定の `permissions.deny`（または `--disallowedTools`）にこれらのコマンドの形を書き、
  書き方を変えると前方一致の規則から抜けられるので、Bash の PreToolUse のフックでコマンド全体を調べて断る形（終了コード 2）も合わせて使います。
  上のブランチの保護（管理者も飛ばせない・force push を禁じる）を付けておけば、手元の設定から抜けても GitHub が断ります。このリポジトリはスクリプトを用意しないので、フックは利用者が書きます。

### クラウドでの制約と注意

- GitHub の GraphQL と、それを使う `gh pr`・`gh issue` は、クラウドの GitHub の中継で断られます（403）。そのため `auto:task` の GitHub の操作と、無人で呼ばれたときの `tracker` の GitHub の操作は `gh api` の REST で書いています（対話で使う `tracker` の GitHub の操作は `gh` のままで、クラウドでは動きません）。
  スレッドを解決済みにする操作は GraphQL にしか無いので、`auto:task` は解決済みにせず、返信の印で対応済みを見分けます。
- Projects（v2）のフィールドで状態を表す運用は、クラウドでは動きません（GraphQL にしか無いため）。手元では今までどおり動き、クラウドでは `tracker` が断られたとして返します。`auto:task` は、その 403 を状態の移しを断られたときと同じに扱います（SKILL.md の「チケットの状態」）。
- `review:triage-pr`・`review:review-pr` は GraphQL を使うので、クラウドでは動きません（`auto:task` はこれらを使いません）。
- 定期実行は1時間より短い間隔を受け付けません。2つの実行が重なったときの排他はしないので、間隔を1回の実行にかかる時間より短くしないでください。
- クラウドの定期実行は、手元の設定ファイル（`~/.config/ip-auto/`）を読めません。値は引数か、環境の環境変数で渡します。
  環境変数は、その環境を使う人に見えます（Webhook の URL を入れると、その人たちもその Webhook に送れます）。
  clone したリポジトリのプロジェクトのフック（`.claude/settings.json` など）も、環境の環境変数（Webhook の URL を入れたものも）を持ったまま走りえます。信頼できないリポジトリでは、Webhook ではなくコネクタで通知してください（[notify.md](plugins/auto/skills/task/references/notify.md) の「守りの限り」）。
- Webhook で送るなら、環境のネットワークの設定で `hooks.slack.com` を Allowed domains に足します（足さないと届かず、実行の結果に送れなかったと書きます）。
- Slack のコネクタは claude.ai のアカウントに結び付くので、コネクタで送るなら、クラウドでも `--slack-workspace` を渡します（無ければ止まります）。
- 環境の問題（認証・権限・設定・手元のチェックアウトの印 など）で進めなかったことは、直るまで毎回の実行で通知します（前に知らせたことを実行をまたいで残す場所が無いため）。
- 公開の Jira（誰でもアカウントを作ってコメントできるサイト）では、外の人も社内の人と同じ種類のアカウントになり、権限スキームで担当にできる人を広げていると、
  `auto:task` の書き手の確かめ（SKILL.md の「従う書き手」）では外の人を見分けられません。
  そのようなプロジェクトでは使わないか、権限スキームでコメントできる人をプロジェクトの人に絞ってから使ってください。
- Jira のメールの取り込み（メールから課題やコメントを作る）や、外のサービスとの連携は、人のアカウントで書き込むことがあります。そのアカウントが従う書き手（SKILL.md の「従う書き手」）だと、外から届いた文に従います。
  そのような取り込みや連携を、従う書き手にならない専用のアカウント（担当にできないもの）で動かすか、取り込みや連携のあるプロジェクトでは使わないでください。
- GitHub の REST は、Issue の本文やコメントを後から書き換えた人を返さないので、`auto:task` は作者で見ます。`origin` と別のリポジトリの Issue では、そのリポジトリに書き込める人（`origin` の書き込み権限が無い人を含む）が本文やほかの人のコメントを書き換えられ、見分けられないので、
  `auto:task` はそのような Issue を拾わず、報告に書くだけにします。Issue は `origin` に置いてください（運用ファイルの GitHub のトラッカーを別のリポジトリにしていると、新しいチケットを拾いません）。
- GitHub でも、Actions や外のサービスとの連携が、自分や書き込み権限を持つ人の名義（その人のトークン）で、外の人の文を Issue・PR に写すことがあります。`auto:task` は、GitHub App が利用者の代わりに書いたもの（`performed_via_github_app`）を人の書き込みとせずその app の出力として扱いますが、
  行のコメントとレビューは REST がこれを返さず、人のトークンで書かれたものは人の書き込みと見分けられません。自分や書き込み権限を持つ人の名義で外の人の文を写す Actions・連携を動かさないでください。

最初の実行で、次を確かめてください（このリポジトリのテストでは確かめられません）。

- `gh api user`（自分のログイン名）が、クラウドの GitHub の中継を通るか（公式の文書が案内しているのは `gh api repos/{owner}/{repo}/...` の形だけです）。
  断られたら（403 など）、`auto:task` は環境の問題として通知します
- `gh api search/issues` が、クラウドの GitHub の中継を通るか。今は使わないので、通らなくても止まりません（通るなら、閉じた PR の一覧を検索で取る形に変えられます。今は自分の閉じた Issue と PR を毎回最後のページまで取るので、使い続けるほど1回の実行が重くなります）
- Slack のコネクタで、送った通知の履歴（`slack:me` の DM・`slack:<チャンネル>` のチャンネル）を読めるか。今は使いません（読めるなら、環境の問題の通知を同じ内容では送らない形に変えられます）
- `gh api repos/<owner>/<repo>/collaborators/<login>/permission`（書き込み権限の確かめ）が、クラウドの GitHub の中継を通るか。403 なら環境の問題として通知します（404 は書き込み権限が無いものとして扱います）
- クラウドで作った PR の作者が、`gh api user` のログイン名と一致するか（一致しなければ、自分の PR の絞り込みが外れます）。`auto:task` は PR を作った直後に確かめ、食い違えばそのチケットを止め（`auto-stopped`）、通知して、その実行を終えます
- クラウドの clone が浅くないか、`claude/` のブランチを取れるか（`auto:task` は始めにすべてのブランチを取り、浅い clone なら `--unshallow` で履歴も取ります。取れなければ環境の問題として通知します）
- プロンプトの先頭に書いた `/auto:task` が、スキルとして展開されるか（展開されなければスキル自体が動かないので、通知も来ません。定期実行の記録で確かめてください）
- 環境の環境変数を渡せるか（渡せなくても引数で足ります。Webhook の URL は環境変数でしか渡せません）
- クラウドの定期実行からコネクタで送った通知が、手元から送ったときと同じワークスペースに届くか（手元の PC どうしでは、どの PC からも同じワークスペースに届きました（2026-12-10））
- Incoming Webhook でチャンネルに送った通知で、通知音が鳴るか（`/auto:setup` の試しの通知で確かめられます）。自分宛ての DM が鳴らなかったのが、自分のアカウントからの投稿だからかも確かめていません
- 手元で動かすなら、手元のサンドボックス（上の `sandbox.network.allowedDomains`）から Webhook が届くか（無人の実行の結果の、通知の行で確かめられます）
- 実行の間に、Claude Code・Codex が手元の作業ツリーにファイル（`.claude/` など）を書かないか（書くなら、手元のチェックアウトの印が毎回変わり、毎回の実行が環境の問題で終わります。そのパスを印から外す必要があります）
- Jira Service Management のプロジェクトで、内部のメモ（`internalNote`）で書いたコメントが、作者と一緒に読み返せるか（`auto:task` は状態の印のコメントを書いた直後に読み返し、読めなければ `auto-stopped` を付けて止まり、通知します。
  毎回そこで止まるなら、JSM のプロジェクトでは使えません（印をチケットに書かず PR にだけ持つ形に変える必要があります））
- Jira で、`listJiraIssueAssignableUsers` に書き手の名前（表示名かメール）を `query` で渡すと、その人の accountId が返るか（返らなければ、書き手を担当にできる人と確かめられず、どの文にも従わないので、Jira のチケットは毎回 SKILL.md の「何を直すかが決まらない」で止まります）
- gh の `--jq`（組み込みの gojq）が、手順書で使う jq の関数について、このリポジトリのテストで使う `jq` と同じに振る舞うか（違えば、jq を走らせるテストを gojq でも走らせる必要があります）
- `review:review` の標準のレビュー機能（`code-review`）に、レビューするリポジトリの場所を渡せないか（渡せるなら、`review:loop` が渡す作業場所が今いるディレクトリと違うときも、場所を明示して任せる形に戻せます）

## インストール

### Claude Code

```
/plugin marketplace add ShotaIuchi/ip
/plugin install auto@ip
/plugin install design@ip
/plugin install dev@ip
/plugin install disk@ip
/plugin install git-kit@ip
/plugin install inbox@ip
/plugin install quick@ip
/plugin install read@ip
/plugin install review@ip
/plugin install rules@ip
/plugin install tracker@ip
```

`inbox` は Claude Code でだけ使えます（Artifact のツールが要るため）。Codex と Copilot CLI では使えないので、下の一覧には入れていません（入れても、スキルは何も書かずに理由を返します）。

### Codex

```
codex plugin marketplace add ShotaIuchi/ip
codex plugin add auto@ip
codex plugin add design@ip
codex plugin add dev@ip
codex plugin add disk@ip
codex plugin add git-kit@ip
codex plugin add quick@ip
codex plugin add read@ip
codex plugin add review@ip
codex plugin add rules@ip   # 入れた後、一度 /hooks を実行してフックを信頼する
codex plugin add tracker@ip
```

### GitHub Copilot CLI

Copilot CLI は `.claude-plugin/` をそのまま読むので、追加のマニフェストは要りません。

```
copilot plugin marketplace add ShotaIuchi/ip
copilot plugin install auto@ip
copilot plugin install design@ip
copilot plugin install dev@ip
copilot plugin install disk@ip
copilot plugin install git-kit@ip
copilot plugin install quick@ip
copilot plugin install read@ip
copilot plugin install review@ip
copilot plugin install rules@ip
copilot plugin install tracker@ip
```

## 更新

`main` に入った新しい版を、インストール済みのプラグインに反映します（プラグインの `version` が上がっているものだけが更新されます）。
更新した後は、CLI を起動し直すと反映されます。

### Claude Code

マーケットプレイスを取り込み直してから、入れたプラグインごとに更新します（Claude Code の中では `/plugin` からも更新できます）。

```
claude plugin marketplace update ip
claude plugin update auto@ip
claude plugin update design@ip
claude plugin update dev@ip
claude plugin update disk@ip
claude plugin update git-kit@ip
claude plugin update inbox@ip
claude plugin update quick@ip
claude plugin update read@ip
claude plugin update review@ip
claude plugin update rules@ip
claude plugin update tracker@ip
```

### Codex

マーケットプレイスを取り込み直すと、入れたプラグインも新しい版になります。確かめるには `codex plugin list | grep @ip` を実行します。

```
codex plugin marketplace upgrade ip
```

### GitHub Copilot CLI

```
copilot plugin marketplace update ip
copilot plugin update --all
```

## 構成

```
.claude-plugin/marketplace.json     # カタログ（Claude Code・Codex・Copilot CLI が読む）
plugins/<plugin>/
  .claude-plugin/plugin.json        # Claude Code 用のマニフェスト
  .codex-plugin/plugin.json         # Codex 用のマニフェスト
  skills/<skill>/SKILL.md
tests/                              # リポジトリのテスト（標準ライブラリの unittest だけで動く）
.claude/settings.json               # このリポジトリで Claude Code を使うときの設定（テストを走らせる Stop フック）
.claude/hooks/stop_tests.py         # その Stop フック
```

## テスト

```
python3 -m unittest discover -s tests -v
```

このリポジトリを Claude Code で開くと、プロジェクトの設定（`.claude/settings.json`）の Stop フックが、Claude がターンを終える前にテストを走らせます。
走らせるのは、作業ツリー（git が数えるファイルの中身。無視されたファイルは除く）が前回から変わったときだけです。
失敗したら、失敗したテストの名前と出力の終わりを渡して、Claude に作業を続けさせます。同じ状態の失敗を渡すのは1回だけで、何も変えずにもう一度終えようとしたら、失敗したままだとユーザーに知らせて終えさせます。
前回の印と結果は、そのチェックアウトの git のディレクトリ（`git rev-parse --git-path claude-stop-tests.json`）に置きます。

リポジトリの整合性（マニフェストの JSON、2つのマニフェストと上の表のバージョン）と、
`review:review` の SKILL.md にある別の AI のコマンドに、決めた権限のオプションと `IP_PEER=1` が入っていること、
`git-kit:merge` の SKILL.md の frontmatter と長さ（指示の水準に留まっているか）、試しのマージのコマンド、確かめるだけの頼みでは一時的な worktree を使い手元を変えないこと、コードブロックに push などの扱わないコマンドが無いことを確かめます。
`disk:clean` は、frontmatter と長さ、参照ファイル、worktree の確かめ方が git の断らずに消すもの（無視されたファイル・skip-worktree・submodule）と失敗・マージやリベースの途中の状態・中で動いているプロセスを調べること、測るときにエラー出力を捨てないこと、Docker のビルド中の判定が常駐のプロセスに一致しないこと、`.venv` が「安全」でないこと、止まっているコンテナだけが使うイメージも数えること、使用中の照合（開いているプロセスの一覧）がパス全体で一致すること、コマンドがユーザーの別名と関数を避けること（`command`・`builtin cd`・`sh` に渡す）、`brew cleanup` に `HOMEBREW_NO_AUTOREMOVE=1` が付くこと、使わないコマンド（`sudo`、`docker system prune` など）がコードに無いことを確かめます。
`tracker` は構造だけを確かめます（frontmatter と長さ、参照ファイルの動詞の見出し、運用ファイルの書き方の見出しと取り込み元の表、
取り込み元の種類ごとの節と版の印の種類、ビューとフォーマットの書き方の項目・既定のビューと組み込みのフォーマット・参照ファイルの `## ライブ`、ページのテンプレートの印と `render.js`・`runtime.js` の安全の決まり、`dev:decompose` にツールごとの操作が無いこと、実在の値や認証情報を書かせる指示が無いこと）。
`inbox` は構造を確かめ（マニフェストと marketplace と README の表・節、各 SKILL.md の frontmatter と長さと手順の並び、参照ファイル・スクリプト・テンプレートが実在し SKILL.md から相対パスで指されていること、
`setup` の宣言の JSON、`record.md` のパス・項目・答えの形の確かめ・ID・状態・`check` の結果の形・認証の値によくある形の名前と `secret-patterns.txt` がそろっていること、各スキルの決まり、スキルに出てくる `idempotencyKey` の名前が `store.md` の表にあること、自動の許可の一覧が `allow.py`・README・`setup` で同じこと、
ページのテンプレートの印の JSON と、コメントを除いたコードへの安全の決まり（使わない関数と移る処理が無い・値を HTML にしない・`https://` と `/_blob/` の ID の確かめの結果だけを URL を取る属性に入れる）と行数、
実在の値と認証情報が無いこと。対象のファイルは `git ls-files` で決める）、5つのスクリプトを実際に動かします。`scan.py` は形ごとに当たる例と当たらない例・キーに置かれた値を伏せること・20 万字の1行を1秒以内に調べ終えること・読めない入力・材料の種類と大きさと置き場所（大文字・小文字、リンク、FIFO、作業ディレクトリがホームやその上のとき）・画像の中の文字（頭・中ほど・終わり）・行の区切り（`str.splitlines` の区切りすべて）・`secret-patterns.txt` が Python と Node で同じに読めることを、`copies.py` は写しの置き場所（作業ディレクトリの `.ip-inbox-copies/`）と権限と消し方（リンクの置き場所を掃除しないこと）を、`clock.py` は時刻と印の形と待つことを、
`record.py` は、`judge` がページの判定と同じ例で同じ状態と理由になること（例は1か所にまとめ、Node が無いときは例ごとに決めた期待の値と比べる）と、先の答え・食い違い・伏せた `invalid`・書く値を、`write` が、スキルと `record.md` に書いた書き込みを通し、合わない書き込み（書き込み先ごとの項目を null やほかの型にしたものを含む）をフックと同じに断ることを確かめます。
`allow.py` は一時ディレクトリを `HOME` にして、通すもの・通さないもの（別のサーバーの同じ名前のツール・余分なキー・相対パス・ほかの作業ディレクトリの写し・認証の値を含む材料や書き込みや本文・サンドボックスを外す Bash・無人のスキルが書かない書き込みや値の形・項目を消す印・FIFO の設定や写しなど）と、SKILL.md と `store.md` と `record.md` に書いた通知の本文とコマンドと書き込みがそのまま通ることを確かめます。
`inbox-data.js` の関数（状態の決め方・答えの形の確かめ・件数・絞り込み・送る順番）は Node で読み込んで確かめます（Node が無ければ飛ばします）。
指摘まわりの決まり（重要度ガイドとその直後の表示の決まり・重要度の読み替え・範囲外の問題のまとめ方）は、共通ファイル `plugins/review/references/findings.md` に1か所だけ書かれ、`review`・`review-pr`・`loop`・`triage` がそこを指して書き写していないこと、
スキルが「共通ファイルの「…」」で指す節の名前がその見出しに実在すること、`dev:build` は自分の1か所の定義（「指摘の決まり」）を持ち、係への重要度の意味にいつもそれを使うこと、
5つのスキルの `argument-hint` に `--all` があること、報告の雛形（統合レポート・「見つけた範囲外の問題」・「直したもの」「直さなかったもの」）の行に重要度があること、
`loop` と `dev:build` が中で `review` を `--all` 付きで呼ぶことと、未確認の Must / Should が残れば状態の行にその件数を添えること、`review-pr` と `triage` の振る舞いの決まりを確かめます。
`auto:task` は、文を丸ごと固定せずに、節・項目の数・決まった識別子・短い鍵の語で確かめます。マニフェストとマーケットプレイスの項目、frontmatter（呼ばれ方と、「引数」の表と同じ引数）と長さ、引数と環境変数、1か所の拾う条件と未着手、
1回の実行と新しいチケットの工程（調査係がリンク先を求めたときの起動し直し）、人が要る理由で分けた4つの止める条件と止め方と再開、判断の分け方と「AI が決めたこと」、次から止まらないための案、従う書き手と戻しにくい PR の指摘で止めること、PR の印と worktree、
途中で止まった実行の続き（トレーラー `Auto-Task` と担当で確かめる PR の無いブランチ）、処理を終えた閉じた PR のラベル、PR の作者の確かめ、`review:loop` の結果ごとの扱いとレビューに入れるファイル、
レビューの依頼とマージの条件（今の head への、書き込み権限を持つ人の承認と、ブランチの更新を git で確かめること）とマージの方法、チェックが無い head の扱い（ベースの先頭と head の1つ前の両方で、PR で走らない Actions を除く）、通知の決まり（既定は送らない・Webhook とコネクタの送り方・コネクタの組織名の確かめ・使えない設定で Step 1 で止まること・外の文を無害にする1か所の決まり）、動かすアカウントの確かめ、中の文の扱い、参照ファイル（REST・git・履歴の確かめ・係への指示・実行の結果と通知の形・設定の決まり・通知の送り方）の操作と長さを確かめます。`auto:setup` は、frontmatter（AI から呼べること・`--pc` と `--repo`）と長さ、書く段の決め方・今の値と出どころ（設定が無いときは表を出さないこと）・聞く項目・選択式の質問での聞き方と順番（Webhook の説明は Webhook を選んだときだけ）・確かめ・書く前の確認・同意したときだけの試しの通知、秘密をファイルに書かないことと権限を確かめます。
手順書のコマンドは取り出して実際に走らせます: ステージと追跡の印（追跡しているファイル・無視されたファイル・新しい `.env`・ディレクトリを渡したとき）、手元のチェックアウトの印（外の worktree での husky と同じ書き込みでは変わらず、手元の変更・ステージ・コミットで変わること）、
ブランチ名のキーと形、ベースと既定のブランチの名前の確かめ、履歴の確かめ（トレーラーとブランチの更新だけか）、設定を読むスクリプトを一時的な HOME とリポジトリで（`origin` の URL の形ごとのパスと、大文字小文字と `ssh.github.com` をそろえること・資格情報を出さないこと・読めないファイルと上のディレクトリ・リンクの先・パスを作れないときのリポジトリごとのファイル、優先順（通知の組。引数と環境変数は1つの段）・値の確かめ（誤りがあるときの通知の組）・使えない通知の設定・URL らしい値を伏せること・macOS の bash 3.2）、Webhook の送り方を手元の HTTPS の受け口で、bash と zsh で（値の形の確かめと送信が1つのコマンドであること、本文の JSON と、URL がコマンドの文・curl の引数・出力に出ないこと、`~/.curlrc` を読まないこと、環境変数が無い・空なら送らないこと）、コネクタに送る文の直し方、`auto:setup` の書き込みを権限（600・700）と、別名（`cp -i` など）があっても止まらないことまで、PR・チェック・一覧の jq の絞り込みと API のパスへの符号化（予約しない文字と `%XX` だけになり、戻すと元に戻ること。jq 1.6 の `@uri` が残す `!*'()` からも。利用者の `~/.jq` を読まないこと）を用意した JSON で走らせ、
git・jq・bash（Webhook は curl と openssl）が無い環境では、無いものの名前を付けてスキップします（zsh が無ければ、zsh で走らせる分だけ）。ほかに、
コードブロックの全文とインラインのコマンドに `gh pr`・`gh issue`・GraphQL・force push・`--admin`・`--no-verify`・`git reset --hard`・`git rebase` が無いこと（見逃しやすい書き方を検出できるかも、決まった文字列で確かめます）、
AI から呼ばないスキル（`disable-model-invocation: true`）がすべて Codex 向けの `agents/openai.yaml`（`policy.allow_implicit_invocation: false`）を持つことを確かめます。
`tracker` の対話の GitHub の参照ファイル（`github.md`）が `gh` のままで、無人の道の `github-rest.md` がリポジトリのパスの REST だけで書かれ（`search/`・`user`・GraphQL が無い）、ログイン名を頼みから受け取り、一覧のページを件数で送ること（jq を走らせて確かめます）、
無人の決まり（`unattended.md`。無人で許す操作の一覧と、`auto:task` がその外を頼まないこと）、`review:loop` の `--unattended`（修正係の質問でも止まる）と、呼び出し元の作業場所で動くことも確かめます。
Stop フック（`.claude/hooks/stop_tests.py`）は、小さなテストを1つだけ持つ一時的なリポジトリで実際に動かし、作業ツリーが変わったときだけテストを走らせること、失敗したら exit 2 で失敗したテストの名前を返し、同じ状態ではもう止めずにユーザーへ知らせること、このリポジトリのチェックアウトでない場所では何もしないことを確かめます。
`rules` のフック（`hooks/inject.py`）は、一時ディレクトリを状態の置き場にしてイベントごとに実際に動かし、SessionStart と SubagentStart にルールが入り SubagentStart にだけサブエージェント向けの1行が入ること、範囲外の問題も探すモードが切れている間は UserPromptSubmit に何も足さないこと、入れるとメインのエージェントには最初のメッセージで1回（SessionStart でもう一度）、サブエージェントには起動のたびに届くことを確かめます。

## プラグインの追加

1. `plugins/<plugin>/` を作り、2つのマニフェストと `skills/` を置く。
2. `.claude-plugin/marketplace.json` に項目を足す。
   - 別のリポジトリにあるプラグインは、`{"source": "url", "url": "https://github.com/<owner>/<repo>.git"}`
     か `{"source": "git-subdir", "url": "...", "path": "..."}` を使う。
     `"source": "github"` は Codex が対応していないので使わない。
3. インストール済みのコピーが更新されるよう、両方のマニフェストの `version` を上げる。
4. 上のプラグインの表を更新する。
5. `python3 -m unittest discover -s tests -v` を実行する。
