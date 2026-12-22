---
name: team-setup
description: >
  `auto:team` を始める前の用意をするスキル。質問を出す判断の受け箱と通知先を用意し（無ければ `inbox:setup` で作る）、トラッカーにつながるかを確かめ、ラベル `auto-team`・`auto-team-running` を用意する。
  許可・実行場所・定期実行など、動かす環境の設定はしない。
  「auto:team の設定をして」「チームの自動開発を用意して」「auto team setup」等で起動する。
  チケットを進めるのは auto:team、任せるチケットを選ぶのは auto:team-pick。
---

# team-setup: `auto:team` の受け箱・通知先・接続を用意する

人が実行する対話のスキル。用意するのは次の3つだけにする。許可の設定・実行場所・定期実行の作り方は、動かす環境のほうで決める。
設定ファイルは持たない（受け箱と通知先は `inbox` の設定、トラッカーは `TRACKER.md` にある）。

## 1. 受け箱と通知先

`~/.config/ip-inbox/config.json` を読む（書かない）。`auto:team` は、`default` の受け箱を使う。

- `default` の受け箱があれば、名前・URL・通知先（`notify`）を見せて、これでよいか聞く。別のものにする・通知先を変えるなら、設定の直す所（`default`・`notify`）を伝える
- 無ければ `inbox:setup` を呼んで作る（名前・通知先は `inbox:setup` が聞く）

## 2. トラッカーの接続

`tracker:issue` で未完了のチケットを1件探し、読めるかを確かめる。読めなければ、理由（接続・認証・運用ファイル `TRACKER.md`）と直し方を伝える。運用ファイルを作るなら `tracker:setup` を案内する。

## 3. ラベル

GitHub では `auto-team`（任せる印）と `auto-team-running`（ロック）がリポジトリにあるかを見て、無いものを、確認を取ってから `gh label create` で作る。Jira のラベルは、付けたときにできるので作らない。

## まとめ

受け箱（名前・URL・通知先）・トラッカー・ラベルの状態を並べ、次にすることを伝える: `/auto:team-pick` で任せるチケットを選び、`/auto:team` を1回試してから、定期実行か `/loop <間隔> /auto:team` で回す。
ロックはラベル1つで、ほぼ同時に始まった2つの実行は防げないので、1つのリポジトリでは動かす所を1つにすることも伝える。
