# ip

Claude Code と Codex 向けの個人用プラグインマーケットプレイスです（GitHub Copilot CLI でも使えます）。

## プラグイン

| プラグイン | バージョン | スキル | 説明 |
|---|---|---|---|
| [dev](plugins/dev) | 0.6.0 | `decompose` | GitHub の Issue や JIRA の課題を、1PR 程度のサブタスクに分け、承認を得てから作成する。課題の取得・作成・依存の登録は `tracker:issue` で、そのプロジェクトの運用ファイル（`TRACKER.md`）に沿って行う（GitHub ではサブ issue と blocked-by、JIRA ではサブタスクと課題のリンク）。文章で渡したときは分解案だけを出す |
| | | `spec` | 作るものをユーザーと詰めて、承認済みの `SPEC.md` を書く。作業の種類（新規（既存の機能に影響なし／あり）・不具合修正・リファクタ）も決める |
| | | `build` | 仕様をもとに新しい文脈のサブエージェントで実装し、チェック・仕様との照合・レビュー・修正を問題が無くなるまで繰り返す（最大3周）。修正は仕様書の作業の種類に合う広さで行う。仕様からずれる必要があるときだけ質問する。`--with <AI>` でレビューに別の AI を加える |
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
| [quick](plugins/quick) | 0.1.0 | `hs` | 軽い依頼（`/hs push して` など）を、その1回だけ最新の Sonnet・medium エフォートで処理する。会話の流れはそのまま見え、次のターンから元のモデルに戻る。自分で打ったときだけ動く（AI からは呼ばない）。Codex と Copilot CLI でモデルとエフォートの指定が効くかは確かめていない |
| | | `hhs` | ごく軽い依頼を、その1回だけ最新の Haiku・low エフォートで処理する。ほかは `hs` と同じ |
| [read](plugins/read) | 0.2.0 | `diagram` | 1ページの設計資料（Mermaid の図4枚と、どこを見るかの表） |
| | | `outline` | 流れだけを読むための骨組みビュー（シグネチャ・制御フロー・副作用だけを残す） |
| [rules](plugins/rules) | 0.9.0 | —（hooks） | 常に守る作業ルール（`rules/*.md`）を、セッションとサブエージェントの開始時に差し込む（サブエージェントには、返答の形は呼び出し元に従い、ユーザーへの質問は呼び出し元に任せることも添える）。質問には回答だけを返す・頼まれた範囲だけを変える（作業中に気づいた関係のない不具合などは直さず、最後に一覧にして聞く。探しにはいかず、無ければ書かない）・断定の前に前提を確かめる・工数を理由に妥協しない・作業の種類（設計・新規（他機能に影響なし／あり）・不具合修正・リファクタ）で直す広さと推奨を決める（設計・新しく作る部分・リファクタはベストプラクティス。不具合修正は、原因を正しく直せる直し方のうち振る舞いが変わる範囲が一番狭いもの。狭い直し方が症状を抑えるだけ・設計上まずい形になるときだけ根本対応にし、ほかの機能の振る舞いまで変わるなら止めて聞く。振る舞いが変わる範囲の広さは、工数とは別の理由として使える）・選択肢は推奨（工数度外視で、その作業の種類で一番よい案）を一番上に置く。工数以外の具体的な障害で採れないときだけ妥協案を「（推奨：妥協案）」として理由を添えて推奨にし、本来の推奨を「（本来の推奨）」として2番目に置く。各案にはメリット・デメリットを添え、推奨の理由はほかの案と比べて書き、ユーザーが見ていない文脈（「案1」「サブエージェントの調査で」など）に頼らず選択肢だけで判断できるようにする。`/rules:scout on` で、そのセッションだけ「範囲外の問題も探すモード」を入れられる（触った箇所の周辺も確かめて範囲外の問題を報告に並べる。直しはしない。サブエージェントにも効く。`off` で切る）。Codex では一度 `/hooks` でフックを信頼する（更新でフックが変わったときも信頼し直す） |
| [review](plugins/review) | 0.7.0 | `review` | 複数の観点でレビューし、チャットに報告する（Must / Should / Could）。変更の種類（設計・新規・不具合修正・リファクタ）を決め、直し方をその種類に合う広さで書く。正確性のチェックは組み込みのレビュー機能に任せる（Claude Code は `/code-review`、Codex は `$review-agent`、Copilot CLI は `code-review` エージェント）。`--with <AI>` で別の AI にも同じ対象をレビューさせ、1つのレポートにまとめる |
| | | `review-pr` | PR をレビューして該当行にコメントを投稿する。2回目以降は再レビューになる。`--approve` で承認まで進める |
| | | `triage` | レビューの指摘を調べてから、選んだ指摘だけを直す。直し方は変更の種類に合う広さにし、それより広い直し方（同じパターンの箇所も直すなど）は選んだときだけ使う |
| | | `loop` | 今の変更をレビューし、Must / Should の指摘とチェックの失敗を直すことを、直すものが無くなるまで（既定で最大3周、`--max-rounds`）繰り返す。仕様書は要らない。設計や公開 API を変える必要があるときだけ止まって聞く。コミットはしない |
| | | `triage-pr` | PR のレビューコメントを、PR の変更の種類に合う広さで直してコミット・push し、直したコミットを返信する |
| [tracker](plugins/tracker) | 0.7.0 | `issue` | Jira（Atlassian MCP）・GitHub Issues（`gh`）のチケットを、言葉の頼み（「PROJ-12 をレビュー待ちにして」「#12 を閉じて」）どおりに、そのプロジェクトの運用で操作する。探す・見る・作る・子を作る・更新・状態を進める・コメント・依存を付ける・工数を記録する。書き込みは毎回確認を取ってから行い、ツールに無い操作は代えずに止まる。運用ファイルの取り込み元の版を確かめ、更新されていれば取り込み直すか聞く |
| | | `setup` | 運用ファイル `TRACKER.md` を、ツールから集めた情報（課題の種類・状態と遷移・必須項目・ラベル・テンプレート・直近の使われ方）で下書きし、分からない決まりを聞いて、確認を取ってから書く。既にあれば差分を見せて更新する。`--from` で運用の決まりを書いた外の文書（Google Docs・Gist・GitHub のファイル・Confluence・`https` の URL）を取り込み元として決まった見出しに写し、取り込み直せる |
| | | `view` | Jira・GitHub Issues のチケットを、共通の項目（キー・タイトル・状態・担当・種類・ラベル・更新日・URL・トラッカー）にそろえて見る。何を取るか（対象・条件・列・並び）はビュー（既定・運用ファイルの `## ビュー`・個人の `~/.config/ip-tracker/views.md`）、どう見せるか（型・まとめ方・更新）はフォーマット（組み込み・運用ファイルの `## フォーマット`・個人の `~/.config/ip-tracker/formats.md`）で決める。フォーマットは頼みから決めた群（コンソール・アーティファクト）ごとに選ぶリスト（自作 → `[組み込み]` → `新規作成`）から選び、`新規作成` でその場で作れる。チャット・ページ（Artifact）・自動更新するページ（Jira はコネクタで取り直す。GitHub は取った時点の内容）で出す。ページは型ごとの組み込みのテンプレート（表・カンバン・詳細）にデータを差し込んで作り、描画は共通の `render.js`、自動更新と状態は共通の `runtime.js` が受け持つ。見た目は `~/.config/ip-tracker/templates/` に写して直したテンプレートに変えられる。チケットには書き込まない |

スキルは、Claude Code と Copilot CLI では `/<plugin>:<skill>`（例: `/review:review`）で呼び出します。
Codex では `$` を入力して `<plugin>:<skill>` を選びます。

`review:triage-pr` は、`git-kit:commit` が入っていればそれを使ってコミットします。
`git-kit:merge` は、`main` を作業ブランチに取り込むなら作業ブランチで `/git-kit:merge`（引数なし）、作業ブランチを `main` に取り込むなら `main` で `/git-kit:merge <ブランチ>` と呼びます。
直した変更はマージコミットに含め、見つけた論理的なぶつかりと直した内容をそのメッセージに書きます。
`dev:build` は、`review:review` が入っていればそれを使ってレビューします。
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

## インストール

### Claude Code

```
/plugin marketplace add ShotaIuchi/ip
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
```

## テスト

```
python3 -m unittest discover -s tests -v
```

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
