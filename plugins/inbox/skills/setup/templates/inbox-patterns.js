/*
 * 認証の値によくある形の写し。inbox:setup が inbox.html・inbox.css・inbox.js・inbox-data.js と一緒に公開する。
 * inbox.html から inbox-data.js より先に読み込まれ、window.ipInboxPatterns（凍らせた [{ name, source }]）だけを置く。
 * 正本は ../../ask/references/secret-patterns.txt で、名前と式は1字も変えずに同じ順に写す（テストで確かめる）。
 * 式は String.raw のテンプレートにそのまま書き、長い式は String.raw をつないで分ける。
 * 受け持ち: 形を置くことだけ。形に当てるのは inbox-data.js（送る前の補足の確かめと、形の合う答えの判定）で、
 * 書かれた答えの正しい判定は check が scripts/record.py で行う（形の当て方は scripts/scan.py と同じ）。
 * ページの確かめは書き直してもらうための知らせである。
 */
(function () {
  'use strict';
  const SHAPES = [
    ['github-token', String.raw`gh[pousr]_[A-Za-z0-9]{30,}`],
    ['github-pat', String.raw`github_pat_[A-Za-z0-9_]{20,}`],
    ['gitlab-token', String.raw`gl(?:pat|dt|ptt|rt|oas|soat|ft|cbt|imt|agent)-[A-Za-z0-9_-]{20,}`],
    ['service-token', String.raw`(?<![A-Za-z0-9_-])(?:ATATT[A-Za-z0-9_=-]{20,}|hf_[A-Za-z0-9]{30,}|pypi-AgE`
      + String.raw`[A-Za-z0-9_-]{20,}|SG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}|hv[sb]\.[A-Za-z0-9_-]{24,}|do`
      + String.raw`[opr]_v1_[a-f0-9]{64}|glsa_[A-Za-z0-9]{32}_[A-Fa-f0-9]{8}|glc_[A-Za-z0-9+/]{32,})`],
    ['slack-token', String.raw`xox[abcdeprs](?:\.xox[a-z])?-[A-Za-z0-9-]{10,}`],
    ['slack-app-token', String.raw`xapp-[0-9]+-[A-Za-z0-9-]{10,}`],
    ['aws-access-key', String.raw`(?:AKIA|ASIA)[A-Z0-9]{16}`],
    ['private-key', String.raw`-----BEGIN [A-Z ]{0,32}PRIVATE KEY(?: BLOCK)?-----`],
    ['api-key', String.raw`(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}`],
    ['stripe-key', String.raw`(?<![A-Za-z0-9])[rs]k_(?:live|test)_[A-Za-z0-9]{16,}`],
    ['npm-token', String.raw`(?<![A-Za-z0-9_])npm_[A-Za-z0-9]{30,}`],
    ['google-api-key', String.raw`AIza[0-9A-Za-z_-]{35}`],
    ['google-oauth-token', String.raw`ya29\.[0-9A-Za-z_-]{20,}`],
    ['jwt', String.raw`(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.`],
    ['bearer-token', String.raw`(?<![A-Za-z0-9_])[Bb][Ee][Aa][Rr][Ee][Rr][ \t]{1,16}`
      + String.raw`(?=[A-Za-z0-9._~+/=-]{0,63}[A-Za-z])(?=[A-Za-z0-9._~+/=-]{0,63}[0-9+=~])[A-Za-z0-9._~+/=-]{16,}`],
    ['auth-header', String.raw`[Aa][Uu][Tt][Hh][Oo][Rr][Ii][Zz][Aa][Tt][Ii][Oo][Nn]["']?[ \t]{0,16}[:=][ \t]{0,16}`
      + String.raw`["']?(?:[Bb][Aa][Ss][Ii][Cc]|[Tt][Oo][Kk][Ee][Nn])[ \t]{1,16}[A-Za-z0-9._~+/=-]{8}`],
    ['url-credentials', String.raw`[A-Za-z][A-Za-z0-9+.-]{0,31}://[^/ \t:@]+:[^/ \t@]+@`],
    ['signed-url', String.raw`[?&](?:X-Amz-Signature|X-Amz-Credential|X-Goog-Signature|X-Goog-Credential`
      + String.raw`|AWSAccessKeyId|Signature|sig)=`],
    ['url-token', String.raw`[?&#](?:access_token|refresh_token|id_token|client_secret|api_key|apikey)=[^&# \t]{8,}`],
    ['slack-webhook', String.raw`hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9/_-]{10,}`],
    ['password', String.raw`(?:[Pp][Aa][Ss][Ss](?:[Ww][Oo][Rr][Dd]|[Ww][Dd])|[Ss][Ee][Cc][Rr][Ee][Tt])`
      + String.raw`[A-Za-z0-9_-]{0,64}["']?[ \t]{0,16}[:=][ \t]{0,16}["']?`
      + String.raw`(?=[!#$%&+*./0-9:=?@A-Z^_a-z|~-]{0,63}[A-Za-z]|[0-9]{8})`
      + String.raw`(?=[!#$%&+*./0-9:=?@A-Z^_a-z|~-]{0,63}(?:[0-9#%&+*=@^|~]|![A-Za-z0-9])`
      + String.raw`|[!#$%&+*./0-9:=?@A-Z^_a-z|~-]{1,63}\$)[!#$%&+*./0-9:=?@A-Z^_a-z|~-]{8}`],
    ['key-assignment', String.raw`(?:[Tt][Oo][Kk][Ee][Nn]|[Aa][Pp][Ii][_-]?[Kk][Ee][Yy]|[Aa][Cc][Cc][Ee][Ss][Ss]`
      + String.raw`[_-]?[Kk][Ee][Yy]|[Pp][Rr][Ii][Vv][Aa][Tt][Ee][_-]?[Kk][Ee][Yy]|[Cc][Rr][Ee][Dd][Ee][Nn][Tt][Ii]`
      + String.raw`[Aa][Ll])[A-Za-z0-9_-]{0,64}["']?[ \t]{0,16}[:=][ \t]{0,16}["']?`
      + String.raw`(?=[A-Za-z0-9._~+/=$!-]{0,63}[A-Za-z])(?=[A-Za-z0-9._~+/=$!-]{0,63}(?:[0-9+=~$]|![A-Za-z0-9]))`
      + String.raw`[A-Za-z0-9][A-Za-z0-9._~+/=$!-]{15}`],
  ];
  window.ipInboxPatterns = Object.freeze(SHAPES.map(([name, source]) => Object.freeze({ name, source })));
})();
