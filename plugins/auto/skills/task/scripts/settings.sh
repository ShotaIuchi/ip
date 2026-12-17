#!/usr/bin/env bash
# auto:task と auto:team の設定を読むスクリプト（../references/settings.md の「スクリプト」）。
# 決まり（置き場所・ファイルの形・優先順・値の確かめ）は settings.md に言葉で書いてあり、ここはそれを動かす1か所である。
#
#   bash -p settings.sh [--skill task|team] [--lines] [--setup-pc] [--draft pc|repo <ファイル>] [--no-required] -- [<引数の名前> <引数の値>]...
#
# 作業中のリポジトリのディレクトリで走らせる（`origin` からリポジトリごとの置き場所を決めるため）。-p（privileged）は、利用者のシェルの
# 設定（BASH_ENV・環境から来る関数・SHELLOPTS）でこのスクリプトの振る舞いを変えないため。付いていなければ呼び方の誤りにする。
#   --skill <スキル>         どのスキルの設定か（task か team。無ければ task）。置き場所・見出し・環境変数の接頭辞・項目が変わる
#   --lines                 読んだ設定ファイルの行を、URL らしい値を伏せて出す（auto:setup が今のファイルを見せるため）
#   --setup-pc              auto:setup が PC 全体の段を書く。origin からパスを作れなくても、リポジトリごとの設定ファイルを探さない
#   --draft <段> <ファイル>  その段（pc か repo）の設定ファイルが無いか読めるとき、その代わりに下書きのファイルを読む（auto:setup が
#                           書く前に確かめるため。読めない段は誤りのまま）。出力の files は、下書きでなく設定ファイルそのものの状態
#   --no-required           必須の項目（auto:team の run）がどの段にも無くても誤りにしない（auto:team-setup が、走らせるときの
#                           引数に任せる項目のある設定を、今の値を見せて確かめるため）
#   -- の後                 スキルに与えられた引数を、名前（-- を付けたまま）と値の2つずつ並べる（値の無い引数は空の値）
# auto:setup と書いた所は、auto:team では auto:team-setup である。
#
# 出力は1つの JSON。終了コードは、0 が誤り無し、10 が設定の誤りあり（errors）、11 が jq 1.6 以上が無い（出力は無い）、
# 2 が呼び方の誤り（出力は無い）。ほか（jq 自身の失敗など）も、出力の無いこのスクリプトの失敗。10・11 は jq が自分では使わない番号にする。
# 誤りの文に値は書かない。Webhook の URL は形を確かめるだけで、出さない。
# macOS の /bin/bash（3.2）でも動くように書く（連想配列・${x,,}・mapfile を使わない）。
# 利用者の環境変数で振る舞いが変わる道具には頼らない: 形の確かめと置き場所の組み立ては jq で行い（grep・sed・tr は GREP_OPTIONS・
# ロケールなどで出力が変わる）、find はロケールに依らない C で走らせる。CDPATH は cd を変えるので外す（bash 3.2 の -p は外さない）。
# git は環境（GIT_DIR など）をそのまま使う: この実行のほかの git と gh も同じ環境で同じ origin を読むので、そろえるため。
# 走らせる git は `git remote get-url origin` だけで、git.md の「設定のプログラムを走らせない読み取り」の1つ（設定の URL を insteadOf で
# 書き換えて出すだけで、remote に繋がず、フック・ssh のコマンド・認証の helper・core.fsmonitor などを走らせない）。外す名前はこの
# スクリプトの出力で決まるので、Webhook の環境変数を外さずに走らせる（git.md の「Webhook の環境変数を渡さない」）。
# jq は HOME=/dev/null で走らせ、利用者の ~/.jq（組み込みの関数を差し替えうる）を読まない（notify.md の「Webhook」の1つ目）。

set -o pipefail
export LC_ALL=C
unset CDPATH

# Incoming Webhook の URL の形。notify.md の「Webhook」の送るコマンドの確かめと同じ（テストで同じかを確かめる）
webhook_form='https://hooks\.slack\.com/services/[A-Za-z0-9]+/[A-Za-z0-9]+/[A-Za-z0-9]+'

usage() {
  printf 'settings.sh: %s\n' "$1" >&2
  exit 2
}

# ---- 呼び方 ----
case $- in *p*) ;; *) usage 'bash -p で走らせる（settings.md の「スクリプト」）' ;; esac
skill=task lines=false setup_pc=false draft_tier='' draft_file='' no_required=false
while [ $# -gt 0 ]; do
  case $1 in
    --skill)
      # 名前はスキルの表（下）を読んだ後で確かめる。無いか表に無ければ、呼び方の誤り
      skill=${2-}
      [ $# -lt 2 ] || shift
      shift ;;
    --lines) lines=true; shift ;;
    --setup-pc) setup_pc=true; shift ;;
    --no-required) no_required=true; shift ;;
    --draft)
      [ $# -ge 3 ] || usage '--draft には段（pc か repo）とファイルを渡す'
      case $2 in pc | repo) ;; *) usage '--draft の段は pc か repo' ;; esac
      { [ -f "$3" ] && [ -r "$3" ]; } || usage '下書きのファイルを読めない'
      draft_tier=$2 draft_file=$3
      shift 3 ;;
    --) shift; break ;;
    *) usage '-- の前は --skill・--lines・--setup-pc・--draft・--no-required だけ（スキルの引数は -- の後に書く）' ;;
  esac
done
[ $(($# % 2)) -eq 0 ] || usage '-- の後は、引数の名前と値を2つずつ並べる'

# スキルの表: スキルごとに変わる値（settings.md の冒頭の表）を、1行に1つのスキルで、名前・置き場所のディレクトリの名前・それを
# 大文字小文字を区別せずに拾う glob・環境変数の接頭辞・見出し（行の残り）の順に置く。項目とその形は、下の jq の shapes。
# 今のスキルの値のほかに、すべてのスキルの環境変数の接頭辞（prefixes）を集める: slack-webhook-env には、どのスキルの設定の環境変数の
# 名前も書けない（同じ PC で両方のスキルを動かすとき、片方の Webhook の名前がもう片方の設定の環境変数と重ならないため）
place='' known='' prefixes=''
while IFS=' ' read -r name dir glob start title; do
  known=$known${known:+ か }$name prefixes=$prefixes${prefixes:+ }$start
  if [ "$name" = "$skill" ]; then
    place=$dir twin=$glob prefix=$start heading=$title
  fi
done <<'SKILLS'
task ip-auto [iI][pP]-[aA][uU][tT][oO] AUTO_TASK_ # auto:task の設定
team ip-auto-team [iI][pP]-[aA][uU][tT][oO]-[tT][eE][aA][mM] AUTO_TEAM_ # auto:team の設定
SKILLS
[ -n "$place" ] || usage "--skill は $known"

# jq 1.6 以上（--rawfile・$ARGS）が要る。無いか古ければ、設定の誤りと見分けられる終了コード 11 で終える
HOME=/dev/null jq -n --rawfile t /dev/null '$ARGS' >/dev/null 2>&1 || { printf 'settings.sh: %s\n' 'jq 1.6 以上が要る（無いか、古い）' >&2; exit 11; }

# ---- 置き場所: origin の URL から <host>/<owner>/<repo> を作る ----
# URL の形（scheme://[資格情報@]ホスト[:ポート]/パス か、[ユーザー@]ホスト:パス）から、資格情報・ポート・末尾の / と .git を除き、
# 小文字にそろえる（GitHub は大文字小文字を区別しないので、URL の書き方の違う clone でも同じパスになるように）。ssh.github.com
# （443 番の SSH）は github.com にそろえる。生の URL は引数に置かずパイプで渡し、出さない。形が合わない・複数行なら空
IFS= read -r -d '' origin_program <<'JQ'
rtrimstr("\n")
| if test("\n") then ""
  else
    ((capture("\\A[A-Za-z][A-Za-z0-9+.-]*://(?:[^@/]*@)?(?<host>[^/:]+)(?::[0-9]*)?/(?<path>.*)\\z")
      // (select(test("://") | not) | capture("\\A(?:[^@/:]*@)?(?<host>[^/:]+):/*(?<path>.*)\\z")))
     | "\(.host)/\(.path)" | ascii_downcase | sub("/+\\z"; "") | sub("\\.git\\z"; "") | sub("\\Assh\\.github\\.com/"; "github.com/")
     | select(test("\\A[a-z0-9][a-z0-9.-]*/[a-z0-9](?:[a-z0-9_-]{0,37}[a-z0-9])?/[a-z0-9._-]*[a-z0-9_-][a-z0-9._-]*\\z")))
    // ""
  end
JQ
repository=$(git remote get-url origin 2>/dev/null | HOME=/dev/null jq -Rrs "$origin_program")

# ---- 段ごとの状態 ----
# none: 無い / ok: 読む / draft: 下書きを読む / 読めない段（設定の誤り）: dir・file・others・unsearchable・cased・uncased
# pc_file・repo_file は段の設定ファイル（auto:setup が書く先でもある。パスを作れなければ repo_file は空）
base=$HOME/.config/$place
pc_file=$base/config.md repo_file=''
pc_state=none pc_at='' repo_state=none repo_at=''

# 何かあるのに、入れるディレクトリでない（壊れたリンク・普通のファイル・開けないディレクトリ）。「無い」とはみなさない
blocked() {
  { [ -e "$1" ] || [ -L "$1" ]; } && ! { [ -d "$1" ] && [ -x "$1" ]; }
}

# 段 $1 の状態を、設定ファイル $2 と、その上のディレクトリ（残りの引数）から決める
look() {
  local tier=$1 file=$2 dir
  shift 2
  for dir in "$@"; do
    if blocked "$dir"; then
      printf -v "${tier}_state" '%s' dir
      printf -v "${tier}_at" '%s' "$dir"
      return
    fi
  done
  if [ -f "$file" ] && [ -r "$file" ]; then
    printf -v "${tier}_state" '%s' ok
  elif [ -e "$file" ] || [ -L "$file" ]; then
    printf -v "${tier}_state" '%s' file  # 壊れたリンク・読む権限が無い・ファイルでない
  else
    return
  fi
  printf -v "${tier}_at" '%s' "$file"
}

# 下書きを確かめるときも、まず書く先そのものの状態を決める（下書きに替えるのは下の「下書き」）
look pc "$pc_file" "$HOME/.config" "$base"

if [ -n "$repository" ]; then
  host=${repository%%/*} owner=${repository#*/}
  owner=${owner%%/*}
  repo_file=$base/$repository.md
  look repo "$repo_file" "$HOME/.config" "$base" "$base/$host" "$base/$host/$owner"
elif [ "$draft_tier" = repo ]; then
  usage 'origin から <host>/<owner>/<repo> を作れないので、リポジトリごとの段の下書きは確かめられない'
elif ! $setup_pc; then
  # パスを作れない: 置き場所（~/.config/ip-auto など）の下にリポジトリごとの設定ファイルが1つでもあれば、どれがこのリポジトリのものか分からないので、
  # リポジトリごとの段を読めない段とする（そのリポジトリの設定があるのに、黙って PC 全体の送り先に送らないため）。リンクもたどる
  for dir in "$HOME/.config" "$base"; do
    if blocked "$dir"; then
      repo_state=dir repo_at=$dir
      break
    fi
  done
  # 数えるのは置き場所の形（<host>/<owner>/<repo>.md、3段目の .md）だけ。ほかの深さのファイルはどこからも読まれず、その下もたどらない
  if [ "$repo_state" = none ] && [ -d "$base" ]; then
    if ! found=$(find -L "$base" -mindepth 3 -maxdepth 3 -name '*.md' 2>/dev/null); then
      repo_state=unsearchable
    elif [ -n "$found" ]; then
      repo_state=others
    fi
  fi
fi

# 段のパスと大文字小文字だけが違う設定ファイル（手で書いた Config.md・<Owner>/<Repo>.md、IP-Auto の下のものなど）は、大文字小文字を区別
# しない macOS では読み、区別する Linux では読まずに黙って次の段に戻るので、どちらの段でも、どちらでも読めない段とする。
# ~/.config の中は、名前が大文字小文字を除いて置き場所（ip-auto など）のものだけをシェルの glob（$twin）で拾い（ほかのものを find で
# 開かない）、その下は名前が大文字小文字を除いても合わないディレクトリに入らない（host・owner・repo は [a-z0-9._-] だけなので、find の
# パターンの特殊文字は入らない）
case_twin() {  # $1 段、$2 置き場所からのパス（小文字）
  local tier=$1 want=./$place/$2 rest=$2 at=./$place depth=1 found
  local -a keep=(! -ipath "./$place") starts
  [ -d "$HOME/.config" ] || return 0
  while [ "$rest" != "${rest#*/}" ]; do
    at=$at/${rest%%/*} rest=${rest#*/} depth=$((depth + 1))
    keep+=(! -ipath "$at")
  done
  if ! found=$(cd "$HOME/.config" 2>/dev/null && shopt -s nullglob && starts=(./$twin) \
      && { [ ${#starts[@]} -eq 0 ] || find -L "${starts[@]}" -maxdepth $depth "${keep[@]}" ! -ipath "$want" -prune \
        -o -ipath "$want" ! -path "$want" -print 2>/dev/null; }); then
    printf -v "${tier}_state" '%s' uncased
    printf -v "${tier}_at" '%s' "$base"
  elif [ -n "$found" ]; then
    found=${found%%$'\n'*}
    printf -v "${tier}_state" '%s' cased
    printf -v "${tier}_at" '%s' "$HOME/.config/${found#./}"
  fi
}
case $pc_state in none | ok) case_twin pc config.md ;; esac
if [ -n "$repository" ]; then
  case $repo_state in none | ok) case_twin repo "$repository.md" ;; esac
fi

# ---- 書く先（auto:setup）の状態: 下書きに替える前の、段の設定ファイルそのものの状態（出力の files）----
# 書く先がリンク（dotfiles で置いた設定など）なら linked: auto:setup はリンクを普通のファイルで置き換えず、置いた場所のファイルも
# 書き換えない。読める設定ファイルには、中身を出さない指紋（cksum）を付ける（auto:setup が、書く直前に変わっていないかを比べる）。
# 途中のディレクトリ（~/.config・ip-auto・<host>・<owner>）がリンクか、ファイルのリンクの数が2以上なら redirected: 書くとほかの場所の
# ファイルが変わるので、auto:setup は実際に書く先（real）を見せて聞く
pc_write=$pc_state repo_write=$repo_state pc_print='' repo_print='' pc_real='' repo_real='' pc_hard=false repo_hard=false

# 渡したディレクトリのどれかがリンクか
through_link() {
  local dir
  for dir in "$@"; do [ -L "$dir" ] && return 0; done
  return 1
}

# パス $1 の実際の場所: あるディレクトリまでのリンクをたどり（pwd -P）、まだ無い残りを足す
real_path() {
  local dir=${1%/*} rest=${1##*/} found
  while [ -n "$dir" ] && [ ! -d "$dir" ]; do
    rest=${dir##*/}/$rest dir=${dir%/*}
  done
  found=$(cd -P -- "${dir:-/}" && pwd -P) || return
  printf '%s/%s' "${found%/}" "$rest"
}

for tier in pc repo; do
  write_name=${tier}_write file_name=${tier}_file hard_name=${tier}_hard
  [ -n "${!file_name}" ] || continue
  case ${!write_name} in ok | none) ;; *) continue ;; esac
  if [ "${!write_name}" = ok ]; then
    if [ -L "${!file_name}" ]; then
      printf -v "$write_name" '%s' linked
      continue
    fi
    printf -v "${tier}_print" '%s' "$(cksum < "${!file_name}")"
    [ -z "$(find "${!file_name}" -maxdepth 0 -links +1 2>/dev/null)" ] || printf -v "${tier}_hard" '%s' true
  fi
  if [ "${!hard_name}" = true ] || { [ "$tier" = pc ] && through_link "$HOME/.config" "$base"; } \
      || { [ "$tier" = repo ] && through_link "$HOME/.config" "$base" "$base/$host" "$base/$host/$owner"; }; then
    printf -v "$write_name" '%s' redirected
    printf -v "${tier}_real" '%s' "$(real_path "${!file_name}")"
  fi
done

# ---- 下書き: その段の設定ファイルが無いか読めるときだけ、その代わりに下書きを読む。読めない段は誤りのまま（書けないので）----
if [ -n "$draft_tier" ]; then
  state_name=${draft_tier}_state
  case ${!state_name} in
    none | ok) printf -v "$state_name" '%s' draft; printf -v "${draft_tier}_at" '%s' "$draft_file" ;;
  esac
fi

# ---- 値の確かめ（jq に渡す）----
args=(--arg home "$HOME" --arg repository "$repository" --arg form "$webhook_form" --argjson lines "$lines" --argjson setup_pc "$setup_pc"
  --argjson no_required "$no_required" --argjson count $(($# / 2)) --arg skill "$skill" --arg place "$place" --arg heading "$heading"
  --arg prefix "$prefix" --arg prefixes "$prefixes")
for tier in repo pc; do
  state_name=${tier}_state at_name=${tier}_at file_name=${tier}_file write_name=${tier}_write print_name=${tier}_print
  real_name=${tier}_real hard_name=${tier}_hard
  args+=(--arg "$state_name" "${!state_name}" --arg "$at_name" "${!at_name}" --arg "$file_name" "${!file_name}"
    --arg "$write_name" "${!write_name}" --arg "$print_name" "${!print_name}" --arg "$real_name" "${!real_name}"
    --argjson "$hard_name" "${!hard_name}")
  case ${!state_name} in ok | draft) args+=(--rawfile "${tier}_text" "${!at_name}") ;; esac
done
i=0
while [ $# -gt 0 ]; do
  args+=(--arg "name$i" "$1" --arg "value$i" "$2")
  shift 2
  i=$((i + 1))
done

IFS= read -r -d '' program <<'JQ'
# ---- 値の形（settings.md の「値の確かめ」）。項目はスキルごとにこの順で、各スキルの SKILL.md の引数の表と同じ ----
def login: "[A-Za-z0-9](?:[A-Za-z0-9_-]{0,37}[A-Za-z0-9])?";  # GitHub のログイン名（英数字と、途中の - と _ の39字まで）
# Webhook の環境変数に使えない名前（BASH・ZSH・GIT_ と設定の接頭辞（どのスキルのものも）で始まるものは hook_name の中で別に外す）。
# 外すとシェル・git・gh・push が壊れる名前、zsh で unset が失敗する読み取り専用の名前（ARGC など）、外すと fetch・push の行き先か
# git・gpg の利用者の設定が変わる名前。小文字の http_proxy などは名前の形（大文字）で外れる
def reserved: "(?:PATH|HOME|IFS|PWD|OLDPWD|PPID|UID|EUID|GID|EGID|SHELLOPTS|GH_TOKEN|GITHUB_TOKEN|GH_ENTERPRISE_TOKEN"
  + "|GITHUB_ENTERPRISE_TOKEN|SSH_AUTH_SOCK|ARGC|HISTCMD|LINENO|TTYIDLE|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|NO_PROXY"
  + "|XDG_CONFIG_HOME|GNUPGHOME)";
def sentence: "\\S(?:.*\\S)?";  # 前後に空白の無い文
def channel: "none|webhook|slack:(?:#?[\\p{Ll}\\p{Lo}\\p{Lm}0-9_-]{1,80}|[CDG][0-9A-Z]+)";  # チャンネルは名前か ID
# コマンドに入れる名前なので、シェルに解釈される文字を入れない。外すとシェル・git・gh・push が壊れるか unset が失敗する名前と、
# 設定の環境変数（どのスキルの接頭辞のものも）は使えない（settings.md の「値の確かめ」）
def prefixes: $prefixes | split(" ");  # すべてのスキルの環境変数の接頭辞（スキルの表の順）
def hook_name: "(?!\(reserved)\\z|BASH|ZSH|GIT_|\(prefixes | join("|")))[A-Z_][A-Z0-9_]*";
def bots: "\(login)(?:\\[bot\\])?(?:,\(login)(?:\\[bot\\])?)*";
def positive: "[1-9][0-9]*";
# 受け箱（inbox プラグイン）の URL。秘密でなく課題のコメントにも書くので、inbox の値に限り「URL らしい値」でも使える（下の ok）
def inbox_url: "https://claude\\.ai/artifact/[A-Za-z0-9_-]+";
# 受け箱の名前: 40 字まで、前後と続けての空白・制御などの見えない文字・` < > & を入れない（inbox の通知が変えない文字だけ）
def inbox_name: "(?=.{1,40}\\z)[^\\s`<>&\\p{C}](?:[^\\s`<>&\\p{C}]| (?! ))*(?<! )";
def task_shapes: {
  "pick": sentence,
  "notify": channel,
  "slack-workspace": sentence,
  "slack-webhook-env": hook_name,
  "reviewers": "\(login)(?:,\(login))*",
  "github-account": login,
  "max-new": positive,
  "merge-method": "squash|merge|rebase",
  "trusted-bots": bots
};
def team_shapes: {
  "run": "cloud|local",
  "scope": sentence,
  "notify": channel,
  "slack-workspace": sentence,
  "slack-webhook-env": hook_name,
  "github-account": login,
  "dry-run": "on|off",
  "max-units": positive,
  "max-failures": positive,
  "daily-units": positive,
  "max-waiting": positive,
  "lock-hours": positive,
  "inbox": "\(inbox_url)|\(inbox_name)",
  "trusted-bots": bots
};
def shapes: if $skill == "team" then team_shapes else task_shapes end;

# URL らしい値（settings.md の「URL らしい値」）: :// か hooks.slack.com を含む（大文字小文字を区別しない）。
# 値の形の確かめと、--lines で伏せる行の両方がこの1つの定義を使う
def urlish: test("://|hooks\\.slack\\.com"; "i");

# 「URL らしい値」の例外: inbox の受け箱の URL（項目がある auto:team だけ）
def exempt($item; $value): $item == "inbox" and shapes[$item] != null and ($value | test("\\A\(inbox_url)\\z"));

# 値がその項目の形か（どれも1行）。URL を出力と実行の結果に出さないため、どの項目（pick も）も URL らしい値でない（例外は exempt）
def ok($item; $value): (($value | urlish | not) or exempt($item; $value)) and ($value | test("\\A(?:\(shapes[$item]))\\z"));

# 0.1.0 の --notify の値（me・<チャンネル>）は読み替えずに誤りとし、新しい形を添える（値そのものは書かない）
def hint($item; $value):
  if $item == "notify" and ok("notify"; "slack:" + $value) then "（0.1.0 の `me`・`<チャンネル>` は `slack:me`・`slack:<チャンネル>` と書く）"
  elif $item == "slack-webhook-env" and ($value | test("\\A[A-Z_][A-Z0-9_]*\\z")) then
    "（外すと動かなくなる・振る舞いが変わる名前、外せない名前と \(prefixes | map(. + "…") | join("・")) は使えない）"
  else "" end;

# slack-webhook-env の名前のうち形の合うもの（git.md の「Webhook の環境変数を渡さない」: 使わない段のものも外すため、段ごとに集める）
def names($rows): [$rows[] | select(.item == "slack-webhook-env" and ok(.item; .value)) | .value];

# 項目の環境変数の名前: スキルの接頭辞（AUTO_TASK_ など）と、項目の名前の大文字（- は _）。この決まりはここだけに置く
def variable: $prefix + (ascii_upcase | gsub("-"; "_"));

# ホームの下のパスは ~ で書く
def short: if startswith($home + "/") then "~" + .[($home | length):] else . end;

# ---- 段: {from: 出どころ, explicit: その実行のための明示の指定か, v: 項目ごとの値, e: 誤りの文, bad: 誤りのある項目} ----

# 引数: -- を付けたままの名前と値。名前が項目でなければ知らない引数。同じ引数が2回あれば、その項目の誤り（どちらの値も使わない）
def arguments:
  [range(0; $count) | {name: $ARGS.named["name\(.)"], value: $ARGS.named["value\(.)"]}
   | (.name | ltrimstr("--")) as $item
   | . + {item: (if (.name | startswith("--")) and shapes[$item] != null then $item else null end)}] as $given
  | [shapes | keys_unsorted[] as $item | select([$given[] | select(.item == $item)] | length > 1) | $item] as $twice
  | {from: "引数", explicit: true,
     v: (reduce ($given[] | select(.item)) as $a ({}; if has($a.item) then . else . + {($a.item): $a.value} end)),
     e: ([$given[] | if .item == null then
                     # 引数の名前の形（-- と、英小文字を - でつないだもの）でなければ名前も書かない（値を名前の場所に書いた誤りで、
                     # トークンなどの値を出さないため）
                     "引数 \(.name | if test("\\A--[a-z]+(?:-[a-z]+)*\\z") then . else "（形の崩れた名前）" end) は知らない引数"
                   elif (ok(.item; .value) | not) then "引数 \(.name) の値の形が合わない\(hint(.item; .value))"
                   else empty end]
         + [$twice[] | "引数 --\(.) が2回ある"]),
     bad: ([$given[] | select(.item and (ok(.item; .value) | not)) | .item] + $twice),
     names: names($given)};

# 環境変数: 空の環境変数は無いものとする
def environment:
  (reduce (shapes | keys_unsorted[]) as $item ({};
     ($ENV[$item | variable] // "") as $value | if $value == "" then . else . + {($item): $value} end)) as $v
  | {from: "環境変数", explicit: true, v: $v,
     e: [$v | to_entries[] | select(ok(.key; .value) | not) | "環境変数 \(.key | variable) の値の形が合わない\(hint(.key; .value))"],
     bad: [$v | to_entries[] | select(ok(.key; .value) | not) | .key],
     names: names([$v | to_entries[] | {item: .key, value}])};

# 設定ファイルの中身: 1つ目の空でない行が見出しで、ほかは - <項目>: <値>（値の前後の空白は除く）。
# 空白だけの行は飛ばし、行の番号は保つ。CRLF の \r は除く。誤りには行の番号と項目の名前だけを書く
def parse:
  (split("\n") | to_entries | map({n: (.key + 1), line: (.value | rtrimstr("\r"))}) | map(select(.line | test("\\S")))) as $lines
  | ($lines[1:] | map(. + (.line | [match("\\A- ([a-z][a-z-]*):[ \\t]*(.*?)[ \\t]*\\z").captures[].string]
                                  | if length == 2 then {item: .[0], value: .[1]} else {} end))) as $rows
  | {v: ($rows | map(select(.item) | {(.item): .value}) | add // {}),
     e: ([if ($lines[0].line // "") == $heading then empty else "1つ目の空でない行が見出しでない" end]
         + [$rows[] | if .item == null then "\(.n) 行目の形が崩れている"
                      elif shapes[.item] == null then "\(.n) 行目の \(.item) は知らない項目"
                      elif (ok(.item; .value) | not) then "\(.n) 行目の \(.item) の値の形が合わない\(hint(.item; .value))"
                      else empty end]
         + [$rows | map(select(.item)) | group_by(.item)[] | select(length > 1) | "\(.[0].item) が2回ある"]),
     names: names($rows)};

# 設定ファイルの段。$tier は repo か pc。誤りが1つでもあれば（読めない段も）、そのファイルのすべての項目の誤りとする
def file($tier; $from):
  $ARGS.named["\($tier)_state"] as $state | ($ARGS.named["\($tier)_at"] | short) as $at
  | if $state == "ok" or $state == "draft" then $ARGS.named["\($tier)_text"] | parse
    elif $state == "none" then {v: {}, e: [], names: []}
    elif $state == "dir" then {v: {}, e: ["ディレクトリとして開けない（壊れたリンク・ファイル・開く権限が無い）: \($at)"]}
    elif $state == "file" then {v: {}, e: ["読めない（壊れたリンク・読む権限が無い・ファイルでない）: \($at)"]}
    elif $state == "others" then
      {v: {}, e: ["origin から <host>/<owner>/<repo> を作れないのに ~/.config/\($place) の下にリポジトリごとの設定ファイルがあり、"
                  + "どれがこのリポジトリのものか決められない"]}
    elif $state == "cased" then {v: {}, e: ["大文字小文字だけが違う設定ファイルがある（パスは小文字にする）: \($at)"]}
    elif $state == "uncased" then {v: {}, e: ["大文字小文字だけが違う設定ファイルがあるかを調べられない（開けないディレクトリがある）: \($at)"]}
    else {v: {}, e: ["origin から <host>/<owner>/<repo> を作れず、~/.config/\($place) の下を調べられない"]} end
  | {from: $from, explicit: false, v, e: (.e | map("\($from)の設定ファイル: \(.)")),
     bad: (if .e == [] then [] else (shapes | keys_unsorted) end), names: (.names // [])};

# ---- 使えない通知の設定のうち、コネクタを読まずに分かるもの（notify.md の「使えるかの確かめ」）----
# 通知の組が決まったときだけ見る。Webhook の URL は形を見るだけで、出さない
def unusable($values):
  ($values | map({(.item): .value}) | add // {}) as $group
  | if ($values | any(.item == "notify") | not) then null
    elif $group.notify == "webhook" then
      $group["slack-webhook-env"] as $name
      | if $name == null then "`webhook` で、URL を入れた環境変数の名前（`slack-webhook-env`）が通知の組の中に無い"
        elif ($ENV[$name] // "") == "" then "`webhook` で、環境変数 \($name) が無いか空"
        elif ($ENV[$name] | test("\\A(?:\($form))\\z") | not) then "`webhook` で、環境変数 \($name) の値が Incoming Webhook の URL の形でない"
        else null end
    elif (($group.notify // "") | startswith("slack:")) and $group["slack-workspace"] == null then
      "`slack:…` で、送る先のワークスペースの名前（`slack-workspace`）が通知の組の中に無い"
    else null end;

# 値に使える受け箱の URL を書いた行か（exempt。伏せない）
def kept: (capture("\\A- (?<item>[a-z][a-z-]*):[ \\t]*(?<value>.*?)[ \\t]*\\z") | exempt(.item; .value)) // false;

# URL らしい値を含む行を伏せた行（誤って書いた Webhook の URL を会話に出さないため）。受け箱の URL の行（kept）は伏せない
def masked:
  split("\n") | (if .[-1] == "" then .[:-1] else . end)
  | map(rtrimstr("\r")
        | if urlish and (kept | not) then
            ((capture("\\A(?<head>- [a-z][a-z-]*:)") | "\(.head) <URL らしい値を伏せた>") // "<URL らしい値を含む行を伏せた>")
          else . end);

# 段 $tier の書く先（auto:setup が書くところ）: パスと、下書きに替える前の状態。new: 無い / exists: 読める設定ファイルがある
# （fingerprint にその指紋）/ redirected: 途中のディレクトリがリンクか、ファイルのリンクの数が2以上（real に実際に書く先、ファイルが
# あれば fingerprint、リンクの数が2以上なら hardlink）/ linked: 書く先がリンク / cased: 大文字小文字だけが違う設定ファイルがある
# （found にそのパス）/ blocked: ほかの理由で読めない（理由は errors）。linked・cased・blocked は、書くと元のファイルかリンクを
# 書き換えるか書けないので、書かない
def target($tier):
  $ARGS.named["\($tier)_write"] as $state
  | {path: $ARGS.named["\($tier)_file"],
     state: ({none: "new", ok: "exists", redirected: "redirected", linked: "linked", cased: "cased"}[$state] // "blocked")}
    + (if $state == "redirected" then {real: $ARGS.named["\($tier)_real"]} else {} end)
    + (if $ARGS.named["\($tier)_print"] != "" then {fingerprint: $ARGS.named["\($tier)_print"]} else {} end)
    + (if $ARGS.named["\($tier)_hard"] then {hardlink: true} else {} end)
    + (if $state == "cased" then {found: $ARGS.named["\($tier)_at"]} else {} end);

# 項目 $item の値: 段の並び $ts（上から）のうち、その項目を持つ最初の段から取る。どこにも無ければ既定（value は null）
def take($ts; $item): ([$ts[] | select(.v[$item] != null)] | first) as $t | {item: $item, from: ($t.from // "既定"), value: $t.v[$item]};

# 必須の項目（settings.md の「値の確かめ」）: 既定の無い項目（auto:team の run）が、どの段にも無ければ誤り（--no-required なら見ない）
def required: if $skill == "team" and ($no_required | not) then ["run"] else [] end;
def lacking($rows): [$rows[] | select(.value == null and (.item | IN(required[]))) | "\(.item) がどの段にも無い（必須の項目）"];

# 項目どうしの確かめ（settings.md の「値の確かめ」）: auto:team の run が cloud なら、max-units は既定の 1 か 1 だけ（値は書かない）
def across($rows):
  ($rows | map({(.item): .}) | add // {}) as $r
  | if $r.run.value == "cloud" and (($r["max-units"].value // "1") | test("\\A(?:\(positive))\\z") and . != "1") then
      ["run（\($r.run.from)）が cloud なのに、max-units（\($r["max-units"].from)）が 2 以上（クラウドは1回に1つの作業単位だけ進める）"]
    else [] end;

# ---- 優先順: 引数 > 環境変数 > リポジトリごと > PC 全体 > 既定。項目ごとに最初に見つかった値を使い、段をまたいで混ぜない ----
(shapes | keys_unsorted) as $items
| [arguments, environment, file("repo"; "リポジトリごと"), file("pc"; "PC 全体")] as $tiers  # 上の段から
# ---- 通知の組（settings.md の「通知の組」）: notify・slack-workspace・slack-webhook-env は、1つの段からまとめて取る ----
| ["notify", "slack-workspace", "slack-webhook-env"] as $group_items  # 表の順
# 組の段: 明示の指定（explicit）の続く段（引数と環境変数）は1つの段にまとめ（その中では、項目ごとに上の段の値を使う）、ほかの段はそのまま
| (reduce $tiers[] as $t ([];
     if $t.explicit and (.[length - 1][0].explicit // false) then .[length - 1] += [$t] else . + [[$t]] end)) as $layers
# 組の項目を1つでも持つ一番上の段（どの段にも無ければ null）。その段から3つとも取り、ほかの段の組の値は使わない
| ([range(0; $layers | length) | select([$layers[.][].v[$group_items[]]] | any(. != null))] | first) as $at
| [$group_items[] as $item | take(if $at == null then [] else $layers[$at] end; $item)] as $group
# 組が欠けている: 組を取った段に notify が無い（組の一部だけを置いた段がある）。設定の誤りで、組は決まらない
| (if $at != null and any($group[]; .item == "notify" and .value == null) then
     ["通知の組が欠けている: \($group | map(select(.value != null) | "\(.item)（\(.from)）") | join("・"))があるのに、"
      + "その段に notify が無い（組は1つの段にまとめて書く）"]
   else [] end) as $missing
# 誤りの無い組か（settings.md の「誤りがあるときの通知」）: 組を取った段とそれより上の段（組がどの段にも無ければすべての段）に、
# 組の項目の誤りが無く（設定ファイルの誤りはそのファイルのすべての項目の誤り）、組が欠けていない
| ($missing == [] and ([$layers[:($at // ($layers | length - 1)) + 1][][].bad[] | select(IN($group_items[]))] == [])) as $clean
| [$items[] as $item | if ($item | IN($group_items[])) then $group[] | select(.item == $item) else take($tiers; $item) end] as $rows
| ([$tiers[].e[]] + $missing + lacking($rows) + across($rows)) as $errors
# 誤りがあれば、組が誤りの無い値だけから決まるときだけ、その3つを出す（止めたことを知らせるため）
| (if $errors == [] then $rows elif $clean then $group else [] end) as $values
| {repository: (if $repository == "" then null else $repository end),
   read: [("repo", "pc") as $tier | select($ARGS.named["\($tier)_state"] == "ok") | $ARGS.named["\($tier)_at"] | short],
   # パスを作れないときと、auto:setup が PC 全体の段を書くとき（--setup-pc）は、リポジトリごとの段には書かない
   files: {pc: target("pc"), repo: (if $repository == "" or $setup_pc then null else target("repo") end)},
   errors: $errors,
   values: $values,
   # 組が決まらなければ（誤りがあり、誤りの無い値だけからは決まらない）、宛先が分からないので使えない（null と見分ける）
   unusable: (if $errors == [] or $clean then unusable($values) else "設定の誤りのため、通知の組が決まらない" end),
   # 外す環境変数（git.md）: どの段の slack-webhook-env の名前も、形が合えば1つずつ（使う段のものだけでなく、誤りがあっても）
   unset: (reduce $tiers[].names[] as $name ([]; if any(.[]; . == $name) then . else . + [$name] end))}
  + (if $lines then
       {lines: (reduce (("repo", "pc") as $tier | select($ARGS.named["\($tier)_state"] == "ok")
                        | {($tier): ($ARGS.named["\($tier)_text"] | masked)}) as $file ({}; . + $file))}
     else {} end)
# 設定の誤りは、jq が自分の失敗には使わない終了コード 10 で表す（jq の実行時エラーの 5 などと見分けるため）
| ., (if .errors == [] then empty else "" | halt_error(10) end)
JQ

HOME=/dev/null exec jq -n "${args[@]}" "$program"
