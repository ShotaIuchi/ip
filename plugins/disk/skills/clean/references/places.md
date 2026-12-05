# 調べる場所と消し方

各節は、調べ方（読み取りだけ）・段階・消し方・使用中の見分け方・注意の順に書く。
`<…>` は調べた値（絶対パス・名前・ID）に置き換える。パスは単一引用符で囲む（パスの `'` は `'\''` にする）。

- **ユーザーのシェルの別名と関数を避ける。** 外のコマンドには `command` を付け（`command find …`、`command rm -rf …`）、`cd` は `builtin cd` にする
  （`find` が bfs、`ls` が eza、`rm` がゴミ箱に移す関数、`cd` が zoxide、のように変えられていることがある）。下のコマンドは `command` を省いて書く。
  実行するときと、Step 3 で見せるときは付ける
- パッケージマネージャのコマンドは、ホームで実行する（`builtin cd ~ && …`）。プロジェクトの設定を拾わないためと、
  pnpm が今のディレクトリに書き込んで、ストアと同じボリュームかを確かめるため（`/` のような書き込めない場所だと失敗する）
- 読み取りのコマンドでも、npm はログ（`~/.npm/_logs`）を書き、pnpm は一時ファイルを書いて消す。これは構わない
- JSON は `python3 -c` で読む（下の各節にコマンドがある）

## 測り方

場所ごとに別の `du` で測る（並べて後ろで走らせる）。容量は KiB で出るので、×1024 でバイトにし、1000 進の GB・MB で表に書く
（Docker・Homebrew・Ollama・ランタイムの `sizeBytes` は 1000 進なので、単位がそろう）。worktree も、そのディレクトリをこれで測る。
エラー出力は捨てない。`Operation not permitted` などが出た場所は、中の一部しか測れていない（少なめに出る）ので、「調べられなかったもの」にも書く。

```sh
printf '%s\0' '<パス1>' '<パス2>' | xargs -0 -P 8 -n 1 du -sk | sort -rn
```

## 使用中の調べ方

**開いているプロセスの一覧**を、Step 1 で1回だけ取って一時ファイル（`mktemp` が出力したパス）に書く（20秒ほどかかる。自分のプロセスだけが見える）。
各プロセスの今いるディレクトリ・実行ファイル・開いているファイルが入る。Step 4 の調べ直しでは取り直す。`lsof` が無ければ、使用中は確かめられないと添える。

```sh
lsof -Fpcn 2>/dev/null > '<一時ファイル>'
```

あるパスを使っているプロセス（今いるディレクトリがその中にある、その中のファイルを開いている、その実行ファイルが動いている）は、次で出る。
何か出れば使用中で、出たプロセスを「使用中: …」に書く（下の節に別の決まりがあれば、それに従う）。

```sh
awk -v p='<パス>' '/^p/{i=substr($0,2)} /^c/{c=substr($0,2)} /^n/{n=substr($0,2); if (n==p || index(n,p"/")==1) print i" "c}' '<一時ファイル>' | sort -u
```

- **AI のエージェントのもの**: `ps -o ppid=,comm= -p <PID>` で親をたどり、`claude`・`codex`・`/Applications/Claude.app/…` に行き着くプロセスは、
  AI のエージェント（Claude Code・Codex・Claude デスクトップ）か、それが起動した MCP サーバー。使用中にするかは各節に従い、使用中にしたら
  「<エージェント> のセッション（か MCP サーバー）を閉じるまで消せない」と添える。このスキルを動かしているセッションのものも同じ
- **アプリが動いているか**（macOS）: 上の一覧に出なくても、アプリが動いていれば、あとでそこに書き込むことがある。アプリのパスが分かれば併せて見る。
  `mdfind "kMDItemFSName == '<名前>.app'c"`（大文字小文字を区別しない）か、名前がバンドル ID（`com.microsoft.VSCode.ShipIt` など）なら
  `mdfind "kMDItemCFBundleIdentifier == '<ID>'"`（見つからなければ、末尾の部分を外した ID）で探し、
  `/Applications` か `~/Applications` の下のものを `pgrep -fl -- '<アプリのパス>/'` で見る。見つからなければ上の一覧だけで決める（名前で `pgrep` はしない。別のアプリに当たる）。
  Linux は `pgrep -il -- '<名前>'` で、出たプロセスがそのアプリのものかを見て決める

## Docker

- まず、手元の Docker か確かめる: `docker context inspect --format '{{.Endpoints.docker.Host}}'` が `unix://`（Windows は `npipe://`）で
  始まらなければ、別のマシンの Docker なので何も消さずに報告する。`docker info` が失敗したら、動いていない（起動を頼んで報告する）
- 全体は `docker system df`、詳しくは `docker system df -v`
- 表の下に、Docker の行の容量は Docker のデータの中の量で、Docker Desktop では消してもすぐにはホストの空きにならないことを書く
- **名前の無いイメージ**（安全）: `docker images -f dangling=true --format '{{.ID}}\t{{.Size}}'` → `docker image prune -f`
- **使われていないイメージ**: `docker system df -v` で CONTAINERS が 0 のもの（名前の無いものを除く）。出どころをイメージごとに
  `docker image inspect -f '{{.Created}} | {{.Metadata.LastTagTime}} | {{index .Config.Labels "com.docker.compose.project"}}' '<名前>:<タグ>'` で見る
  （containerd の保存方式では、手元でビルドしたものにも RepoDigests が付くので、それでは分からない）
  - このマシンでビルドしたもの（危険。作り直すには元のソースと Dockerfile が要り、`docker commit` したものは作り直せない）:
    3つ目に compose のプロジェクト名が出るもの、または1つ目（作った時刻）と2つ目（名前を付けた時刻）の差が10分以内のもの。プロジェクト名を添える
  - それ以外（注意。pull し直せる）。「`docker load` したものは、pull したものと見分けられない」と添える

  空く量は UNIQUE SIZE。まとめて消すと、消すもの同士で共有している層も空くので、合計より多く空くことがある。
  消し方: `docker image rm '<名前>:<タグ>' …`
- **ビルドキャッシュ**（安全）: `docker buildx inspect` の Driver が `docker` か `docker-container`（手元のビルダー）のときだけ扱う。
  空く量は `docker system df` の Build Cache の RECLAIMABLE（`docker buildx du` の `Private`）。`docker buildx du` の `Reclaimable` との差は
  イメージと共有している分で、そのイメージがある限り空かない。消し方: `docker buildx prune -f`。
  使用中: ビルドが走っている（`pgrep -fl 'docker(-buildx)? .*(build|bake)'`。`docker.*build` だと、Docker Desktop に常にいる `com.docker.build` に一致してしまう）
- **止まっているコンテナ**（危険。コンテナの中に書いたもの（ボリューム以外）が消える）:
  `docker ps -a --filter status=exited --filter status=created --filter status=dead --format '{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Size}}'`。コンテナごとに次を枝番に添える
  - イメージ: `docker container inspect -f '{{.Image}}' '<ID>'`（`sha256:` 付きの完全な ID。短い ID は名前として読まれるので使わない）。
    そのイメージを使う動いているコンテナ（`docker ps -q` の各件の同じ値）が無ければ、コンテナを消すとイメージも使われなくなる
    （ほかの止まっているコンテナも使っていれば、それも消すとき）。そのイメージの名前・UNIQUE SIZE・出どころ（上の見分け方）を添え、行の容量に足す
    （コンテナの分が小さくても、イメージの分で大きいことがある）。
    `docker image inspect` が失敗したら、イメージは既に無いので、コンテナの分だけ数える。イメージ同士で共有している層の注意も、上と同じく添える
  - ボリューム: `docker container inspect -f '{{range .Mounts}}{{if .Name}}{{.Name}} {{end}}{{end}}' '<ID>'`。
    `docker container rm` ではボリュームは消えずに残り、次に調べると「使われていないボリューム」に出る、と添える

  消し方: `docker container rm '<ID>' …`。イメージも消すことに同意を得たものは、続けて `docker image rm '<名前>:<タグ>' …`（名前が `<none>` なら完全な ID）。
  消す直前に、見せたあとで起動されていないか（Status が同じか）を確かめる
- **使われていないボリューム**（危険。データベースなどのデータそのもの）: `docker volume ls -f dangling=true`、容量は `docker system df -v` の LINKS が 0 のもの。
  中身として、作った時刻と compose のプロジェクト（`docker volume inspect -f '{{.CreatedAt}} | {{index .Labels "com.docker.compose.project"}}' '<名前>'`）を添える
  → `docker volume rm '<名前>' …`
- 注意: Docker のデータのファイル（下の「報告だけ」）を直接消さない。Linux では、データの場所（`docker info -f '{{.DockerRootDir}}'`）の空きも前後で測る

## リポジトリ（worktree・依存・ビルドの出力）

- 探すリポジトリ: `ghq list -p` と、ホームの `find ~ -maxdepth 6 \( -path ~/Library -o -path ~/'.*' -o -path '<ghq root --all の各行>' -o -name node_modules \) -prune -o -name .git -prune -print 2>'<一時ファイル>'`
  の親（ghq の root が複数あれば `-o -path '<root>'` を並べる。ホームの直下の隠しディレクトリはツールのデータで、上の節で扱う）。
  引数で場所が渡されたら、`~` の代わりにその場所だけを探す。エラー出力に出た読めない場所は、「調べられなかったもの」に書く（その下のリポジトリは探せていない）。
  親ごとに `git -C '<親>' rev-parse --show-toplevel` が親そのものを出すことを確かめ、失敗したもの（zip の残骸の `.git` など）は除く。
  `.git` がファイルのものは worktree なので、`git -C '<親>' worktree list --porcelain` の1件目（本体）を探すリポジトリに足し、本体の worktree として扱う
- **worktree**: SKILL.md の「worktree の確かめ方」。worktree の中の依存とビルドの出力は、その worktree の中身として扱い、別の項目にしない
- **依存とビルドの出力**: `git -C '<リポジトリ>' ls-files -o -i --exclude-standard --directory | grep '/$'`（git が無視しているディレクトリ。
  追跡しているものは出ず、中の worktree や入れ子のリポジトリの中身も出ない）のうち、最後の名前が下の表にあるもの。
  見つけたものの中にあるものは外側に含め、二重に数えない。段階と消し方は、出たディレクトリの最後の名前で決める
  （`cdk.out/…/node_modules/` だけが出たときは、`cdk.out` の全部は無視されていないので、`node_modules` として扱い、外側は消さない）。消し方: `rm -rf '<パス>'`。
  使用中は、「開いているプロセスの一覧」をリポジトリのパスで調べ、表の「使用中」の名前のプロセスが出たら使用中にする
  （開発サーバーやビルドは、リポジトリの直下にいて、依存のファイルを開いたままにしないことが多いため）。AI のエージェントとその MCP サーバーは数えない

| 名前 | 段階 | 消すと | 使用中 |
|---|---|---|---|
| `node_modules`、`Pods` | 注意 | install し直すまで動かない。`node_modules/.pnpm` があれば pnpm のストアとハードリンクで共有しているので、空くのは少ない | `node`・`bun`・`deno` |
| `.venv`、`venv`（中に `pyvenv.cfg` があるもの） | 注意 | 作り直すまで動かない（uv が中に `CACHEDIR.TAG` を置くが、キャッシュではない） | `pgrep -fl -- '<パス>/'` が何か出す（AI のエージェントの MCP サーバーでも使用中） |
| `build`、`dist`、`target`、`.gradle`、`.kotlin`、`.next`、`.nuxt`、`.turbo`、`.parcel-cache`、`DerivedData`、`cdk.out`、`__pycache__`、`.pytest_cache`、`.mypy_cache`、`.ruff_cache`、`coverage`、`test-results`、`playwright-report`、名前が `.egg-info` で終わるもの、中に `CACHEDIR.TAG`（`Signature: 8a477f597d28d172789f06886806bc55` で始まる）があるもの | 安全 | 次のビルド・テストが遅くなる | `node`・`java`・`cargo`・`rustc`・`go`・`xcodebuild`・`swift-build` |

この表の名前のディレクトリと、`.DS_Store`・`*.tsbuildinfo`・`*.pyc` のファイルを「ツールが作り直すもの」と呼ぶ（worktree の確かめ方でも使う）。
これで全部で、ほかの名前は SKILL.md の「ホームを掘る」の決まりで扱う。

## パッケージマネージャ

- **npm**: `npm config get cache` の `_cacache`（安全）→ `npm cache clean --force`（`_cacache` だけを消す）。
  `_npx`（注意。npx で使ったパッケージ）→ `npm cache npx ls` で見て `npm cache npx rm`（npm 11.2 以上。古ければ報告だけ）。
  使用中: npx で動いているもの（MCP サーバーなど。`pgrep -fl 'npm exec|npx'`）があれば `_npx` は消さない
- **pnpm**: `builtin cd ~ && pnpm store path`（安全）→ `builtin cd ~ && pnpm store prune`（どのプロジェクトからも使われていない分だけ消すので、空く量は前もって分からない）。
  ストアの親ディレクトリにある、今の版以外のディレクトリ（`v3`、`v10` など）は古い pnpm のストア（注意）→ `rm -rf '<パス>'`。
  メタデータのキャッシュ（安全。次の install で取り直す）: macOS は `~/Library/Caches/pnpm`、Linux は `${XDG_CACHE_HOME:-~/.cache}/pnpm` → `rm -rf '<パス>'`
- **yarn**: Yarn 1 は `yarn cache dir`（安全）→ `yarn cache clean`。Yarn 2 以降には `yarn cache dir` が無く、
  共有キャッシュは `${YARN_GLOBAL_FOLDER:-~/.yarn/berry}/cache`（安全）→ `rm -rf '<パス>'`
- **bun**: `~/.bun/install/cache`（安全）→ `bun pm cache rm`
- **pip**: `python3 -m pip cache dir`（安全）→ `python3 -m pip cache purge`
- **uv**: `uv cache dir`（安全）→ `uv cache clean`。使用中: uv のプロセス（`pgrep -x uv`。uvx で動く MCP サーバーもプロセス名は `uv`）があると、
  キャッシュのロックを待って5分止まり、そのあと失敗する。止めてもらうか、この項目を外す（AI のエージェントの MCP サーバーなら、そのセッションかアプリを閉じるまで消せない）。`--force` は付けない
- **Go**: `GOTOOLCHAIN=local go env GOCACHE GOMODCACHE`。ビルドキャッシュ（安全）→ `GOTOOLCHAIN=local go clean -cache`。
  モジュールキャッシュ（注意）→ `GOTOOLCHAIN=local go clean -modcache`（中が読み取り専用なので `rm` では消せない）
- **Cargo**: `${CARGO_HOME:-~/.cargo}` の `registry/cache`・`registry/src`・`git/checkouts` のうち、あるものを1項目にする（注意。次のビルドでダウンロードし直す）
  → `rm -rf '<パス>' …`（掃除のコマンドが無い）。使用中: `pgrep -x cargo`
- **Rust のツールチェーン**（注意。使うときに入れ直す）: `rustup toolchain list` のうち、`(default)`・`(active)` の付かないもの。
  容量は `${RUSTUP_HOME:-~/.rustup}/toolchains/<名前>` を測る。探したリポジトリの `rust-toolchain.toml`（か `rust-toolchain`）がそれを指していれば添える
  → `rustup toolchain uninstall '<名前>'`。使用中: `pgrep -x cargo`、`pgrep -x rustc`
- **Homebrew**（安全。古い版の本体も消え、今の版は残る）: `brew --cache` もこの項目に入る。空く量は、`brew --cache` の大きさではなく、
  `HOMEBREW_NO_AUTOREMOVE=1 brew cleanup --prune=all --dry-run` の最後の行（`This operation would free approximately …`）で測る（試しの実行なので何も消さない）。
  消し方: `HOMEBREW_NO_AUTOREMOVE=1 brew cleanup --prune=all`（`HOMEBREW_NO_AUTOREMOVE=1` が無いと、使っていない依存まで消す）
- **CocoaPods**: `~/Library/Caches/CocoaPods`（安全）→ `pod cache clean --all`
- **Playwright・Puppeteer のブラウザ**（注意。使うプロジェクトで入れ直す: `npx playwright install`、`npx puppeteer browsers install chrome`）:
  Playwright は `~/Library/Caches/ms-playwright/<名前>-<番号>`（Linux は `~/.cache/ms-playwright`）、Puppeteer は `~/.cache/puppeteer/<ブラウザ>/<環境>-<版>`。
  版ごとに枝番にし、名前ごとの一番新しい版に「一番新しい版」と添える → `rm -rf '<パス>'`。使用中: 「開いているプロセスの一覧」

## Xcode（macOS）

- **DerivedData** `~/Library/Developer/Xcode/DerivedData`（安全）→ `rm -rf '<パス>'`。使用中: `pgrep -x Xcode`
- **Archives** `~/Library/Developer/Xcode/Archives/<日付>/<名前>.xcarchive`（危険。審査への再提出や、クラッシュの解析（dSYM）に要る）
  → 1件ずつ並べて `rm -rf '<….xcarchive>'`
- **DeviceSupport** `~/Library/Developer/Xcode/*DeviceSupport/<版>`（注意。実機をつないだときに作り直す（時間がかかる））→ `rm -rf '<パス>'`
- **シミュレータ**（危険。中のアプリとデータ）: 使えなくなったもの（`xcrun simctl list devices unavailable`）と、使えるもので止まっているもの
  （`xcrun simctl list devices available` の `(Shutdown)`）を、別の行にする。容量は `~/Library/Developer/CoreSimulator/Devices/<UDID>` を測る。
  中身として、入っているアプリ（`find '<…/Devices/UDID>/data/Containers/Bundle/Application' -maxdepth 2 -name '*.app'`）を添える
  → `xcrun simctl delete '<UDID>' …`（`unavailable` の指定ではなく、見せた UDID を並べる）。起動しているもの（`(Booted)`）は使用中
- **シミュレータのランタイム**（注意。Xcode から入れ直せる（数GBのダウンロード））:
  `xcrun simctl runtime list -j | python3 -c 'import json,sys; [print(r["identifier"], r["runtimeIdentifier"], r["state"], r["deletable"], r["sizeBytes"]) for r in json.load(sys.stdin).values()]'`。
  `deletable` が False のもの（Xcode に入っている）と、`state` が `Ready` でないものは扱わない。容量は `sizeBytes`。
  消すと、そのランタイムのシミュレータが使えなくなる（中のデータは残り、使えなくなったシミュレータになる）ので、台数を添える
  （`xcrun simctl list devices -j | python3 -c 'import json,sys; [print(k, len(v)) for k, v in json.load(sys.stdin)["devices"].items()]'` の、`runtimeIdentifier` が同じ行）。
  `xcrun simctl runtime delete '<identifier>' --dry-run` で見せてから `xcrun simctl runtime delete '<identifier>'`。
  使用中: そのランタイムのシミュレータが起動している（`xcrun simctl list devices booted`。消すと黙って止まる）。
  消すのは後ろで進むので、しばらくして `xcrun simctl runtime list` で消えたか確かめる（Deleting のまま残る・再起動で戻る、という報告がある）
- **CoreSimulator のキャッシュ** `~/Library/Developer/CoreSimulator/Caches`（安全）→ `rm -rf '<パス>'`。使用中: `pgrep -x Simulator`
- **テストと Playground のシミュレータ** `~/Library/Developer/XCTestDevices`（並列テストで作るシミュレータの複製）、`~/Library/Developer/XCPGDevices`
  （Playground 用）（安全。Xcode が必要なときに作り直す）→ `rm -rf '<パス>'`。使用中: `pgrep -x xcodebuild`、`pgrep -x Xcode`

## Android

- SDK は `$ANDROID_HOME`、`$ANDROID_SDK_ROOT`、`~/Library/Android/sdk`（macOS）、`~/Android/Sdk`（Linux）の順に探す
- **エミュレータ**（AVD。危険。中のアプリとデータ）: `$ANDROID_AVD_HOME`、`$ANDROID_EMULATOR_HOME/avd`、`$ANDROID_USER_HOME/avd`、
  `~/.android/avd` の順に探す。`<名前>.ini` と、その中の `path=` が指す `.avd` を組にする（名前が違うことがある。例: `Medium_Phone_API_36.ini` と `Medium_Phone.avd`）。
  中身として、使う OS イメージ（`config.ini` の `image.sysdir.1`）と、最後に使った日（`.avd` の中で一番新しいファイルの更新日。`ls -lt '<….avd>' | sed -n 2p`。
  データは `userdata-qemu.img.qcow2` などに書かれるので、`userdata-qemu.img` だけを見ると古い日になる）を添える。
  消し方: `avdmanager delete avd -n '<.ini の名前>'`（あれば）、無ければ `rm -rf '<….avd>' '<….ini>'`。
  使用中: `.avd` の中の `*.lock` に、作ったエミュレータの PID が入っている。`ps -p <PID> -o comm=` が何か出せば使用中。
  何も出なければ、落ちたときに残ったロックなので使用中ではない（エミュレータ自身も、そう扱って消す）。
  PID の入っていないロックは、1分以内にできたものだけ使用中とみなす
- **OS イメージ** `<SDK>/system-images/<API>/<種類>/<ABI>`（注意。SDK Manager から入れ直せる）。
  それを使う AVD（`config.ini` の `image.sysdir.1`）があれば、その AVD が起動しなくなることを添える。使用中: それを使うエミュレータが動いている。
  消し方: `sdkmanager --uninstall 'system-images;<API>;<種類>;<ABI>'`（あれば）、無ければ `rm -rf '<パス>'`
- **SDK のほかの版**（注意。その版を使うプロジェクトのビルドで入れ直しが要る）: `<SDK>/ndk/<版>`、`<SDK>/build-tools/<版>`、`<SDK>/cmake/<版>`、
  `<SDK>/platforms/android-<API>`、`<SDK>/sources/android-<API>`。版ごとに枝番にし、それぞれの一番新しい版に「一番新しい版」と添える。
  消し方: `sdkmanager --uninstall 'ndk;<版>'`（`'build-tools;<版>'`、`'cmake;<版>'`、`'platforms;android-<API>'`、`'sources;android-<API>'`）があればそれ、無ければ `rm -rf '<パス>'`
- **エミュレータの本体** `<SDK>/emulator`（注意）: AVD が1つも無いときだけ扱う → `sdkmanager --uninstall emulator` か `rm -rf '<パス>'`
- **Gradle**（注意。次のビルドでダウンロードし直す）: `${GRADLE_USER_HOME:-~/.gradle}` の中のディレクトリのうち、`init.d` を除くもの
  （`caches`・`wrapper/dists`・`daemon`・`native`・`nodejs`・`.tmp` など）を1行にする。ファイル（`gradle.properties` など）は設定なので扱わない
  → `rm -rf '<パス>'`。使用中: `pgrep -fl GradleDaemon`（プロジェクトで `./gradlew --stop` を実行してもらう）
- **Android のキャッシュ** `~/.android/cache`（安全）→ `rm -rf '<パス>'`

## そのほかの、よく見つかるもの

- **VS Code の古い拡張**（安全。更新・削除で VS Code が要らないと印を付けた版）:
  `python3 -c 'import json,sys; [print(k) for k, v in json.load(open(sys.argv[1])).items() if v]' ~/.vscode/extensions/.obsolete` の名前のうち、
  `~/.vscode/extensions/<名前>` が残っているもの → `rm -rf '<パス>' …`
- **VS Code の拡張のダウンロード**（安全）: `~/Library/Application Support/Code/CachedExtensionVSIXs`（Linux は `~/.config/Code/CachedExtensionVSIXs`）→ `rm -rf '<パス>'`
- 上の2つの使用中: VS Code が動いている（「アプリが動いているか」の、バンドル ID `com.microsoft.VSCode`。Linux は `pgrep -x code`）
- **Chromium の HTTP キャッシュ**（注意。アプリが作り直す）: Electron のアプリや、Chromium を埋め込んだアプリ（CEF など）の、
  `find ~/Library/'Application Support' ~/Library/Containers -maxdepth 8 -type d \( -name Cache -o -name 'Code Cache' -o -name GPUCache \) -prune -print`
  （Linux は `~/.config` を探す）のうち、親に `Local Storage`・`Preferences`・`IndexedDB` のどれかがあるもの。アプリごとに1件の枝番にする。
  読めない場所（`Operation not permitted`。多くは macOS のもの）は、件数を「調べられなかったもの」に書く。
  ほかの子（`Local Storage`・`IndexedDB`・`Cookies` など）はログインやデータなので扱わない → `rm -rf '<パス>'`。
  使用中: 「開いているプロセスの一覧」と、そのアプリが動いているか
- **Chrome と Google の更新のダウンロード**（注意。次の更新で取り直す）: `~/Library/Application Support/Google/Chrome/component_crx_cache`
  （使用中: Chrome が動いている）、`~/Library/Application Support/Google/GoogleUpdater/crx_cache`（使用中: `pgrep -fl GoogleUpdater`）→ `rm -rf '<パス>'`
- **Claude Code の古い版**（注意。前の版に戻すときはダウンロードし直す）: `~/.local/share/claude/versions/<版>` のうち、`readlink ~/.local/bin/claude` が指す版を除くもの。
  `~/Library/Application Support/Claude/claude-code/<版>` と `claude-code-vm/<版>`（デスクトップアプリが使う）のうち、それぞれ一番新しい版を除くもの → `rm -rf '<パス>'`。
  使用中: 「開いているプロセスの一覧」（その版が動いていれば出る。セッションを閉じるまで消せない）
- **Ollama のモデル**（注意。`ollama pull` で数GBをダウンロードし直す）: `ollama list`（容量は SIZE）→ `ollama rm '<名前>'`。使用中: `ollama ps` に出ている
- **Kotlin/Native**（注意。その版を使うプロジェクトのビルドでダウンロードし直す）: `~/.konan/kotlin-native-prebuilt-<OS>-<CPU>-<版>`。
  版ごとに枝番にし、一番新しい版に「一番新しい版」と添える → `rm -rf '<パス>'`。使用中: `pgrep -fl GradleDaemon`
- **ログ**（危険。作り直せないが、多くは要らない）: `~/Library/Logs/<名前>`（macOS）。名前ごとに枝番にする → `rm -rf '<パス>'`

## アプリのキャッシュ

- `~/Library/Caches/<名前>`（macOS）と `${XDG_CACHE_HOME:-~/.cache}/<名前>`（注意。アプリが作り直す。ログインし直しや、最初の起動が遅くなることがある）。
  上の節で項目にしたパス（Homebrew の `brew --cache`、pnpm のメタデータ、Playwright など）と、それを含むディレクトリは除く
  （上の節のツールが入っていないなどで項目にしなかったものは、ここで扱う）。読めないもの（macOS の保護）は飛ばし、件数を報告する
- 名前が `.ShipIt` で終わるもの（アプリの自動更新がダウンロードしたもの）は安全（次の更新で取り直す）
- 中がアプリや版ごとのディレクトリになっているもの（`Google`、`JetBrains` など）は、いつも1段下で分け、アプリや版ごとに1件の枝番にする。
  版ごとのものは、一番新しい版に「一番新しい版」と添える
- 残すもの: `huggingface/token`・`huggingface/stored_tokens`（ログイン情報）、`JetBrains/*/LocalHistory`・`Google/AndroidStudio*/LocalHistory`
  （IDE のローカル履歴）。これを含む枝番は、残すもの以外の子の合計で1件にし、消すときは残すもの以外の子を並べる
- 使用中: 「開いているプロセスの一覧」は全件で調べる。「アプリが動いているか」は、Step 1 では表に出す枝番（大きい順の20件）だけを調べ、
  残りは選ばれたときに Step 4 の調べ直しで調べる
- 消し方: `rm -rf '<パス>'`

## ゴミ箱（危険）

- macOS: `~/.Trash`。読めない（Operation not permitted）ときは、ターミナルにフルディスクアクセスが無い。与えてもらうか、Finder で空にしてもらう。
  中身を並べて `rm -rf '<…/.Trash/名前>'`（見せたものだけ）。ほかのボリュームのゴミ箱は Finder で空にしてもらう
- Linux: `${XDG_DATA_HOME:-~/.local/share}/Trash` の `files/<名前>` と `info/<名前>.trashinfo` を組にして消す

## 報告だけ（消す候補にしない）

- ローカルスナップショット: `tmutil listlocalsnapshots /`。名前が `com.apple.TimeMachine.` で始まるものは Time Machine、
  `com.apple.os.update-` で始まるものは OS の更新のもの。どちらもシステムが空きに応じて消し、手で消すには管理者の権限が要るので、ユーザーに任せる
- iPhone・iPad のバックアップ: `~/Library/Application Support/MobileSync/Backup`（Finder の「バックアップを管理」で消してもらう）
- ユーザーのデータ（Documents・Desktop・Downloads・Pictures・Movies・Music、プロジェクトのソース）と、正体の分からない大きいもの
- AI のエージェントの会話の履歴（`~/.claude/projects`、`~/.codex/sessions`）と、Claude デスクトップの仮想マシン
  （`~/Library/Application Support/Claude/vm_bundles`。セッションのデータを含む）
- `~/.konan/dependencies`（Kotlin/Native の版をまたいで使う）
- Docker のデータのファイル: macOS の Docker Desktop は `~/Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw`。
  中身の薄いファイルなので `ls` では大きく（1TB など）見える。`du -h` で測る。Docker のコマンドで減らす
