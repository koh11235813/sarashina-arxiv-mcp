# sarashina-arxiv-mcp

[sarashina-arxiv-rag](../sarashina-arxiv-rag)（`sarashina_client`）を DeepSeek harness（dsh）の tool として使えるようにする stdio の MCP サーバー。sarashina-arxiv-rag のコードは変更せず、path 依存で import して使う。

## tools

dsh からは `mcp__sarashina__<名前>` で見える。

| tool | すること |
| --- | --- |
| `translate_paper(paper, pages?)` | arXiv 論文を段落ごとに英→日翻訳し、`/tmp/arxiv.<id>.html` に対訳ページを書く。数秒で返り、翻訳はバックグラウンドで続く |
| `paper_status(paper)` | 翻訳ジョブの進み具合、残り時間、エラー、HTML へのリンク |
| `search_paper(paper, query, pages?)` | Sarashina の埋め込みと rerank で、論文から質問に近い箇所を最大 5 つ返す（ページ番号と、キャッシュ済みなら訳つき）。`query` は英語 |
| `translate_text(text, source_lang, target_lang)` | 任意のテキストの日英翻訳 |

`paper` には `2611.22373`、`https://arxiv.org/abs/2611.22373`、`10.48550/arXiv.2611.22373` のどれでも渡せる。HTML のファイル名は DOI の `arXiv.` 以降を小文字にしたもの（`/tmp/arxiv.2611.22373.html`）。

## 対訳ページ

- 既定は対訳表示で、右ペインの幅が広いと日本語と英語が左右に並ぶ。「日本語」は日本語だけ、「English」は英語だけを出す。キーボードの `b` / `j` / `e` でも切り替わる。
- 右上に今読んでいる段落の番号（`¶42 / 221 · p.3`）が出て、`¶` の欄に番号を入れると移動できる。
- 図と表は PDF から切り抜いて、PNG の data URI としてページに埋め込む。キャプション（`Fig. 1.` / `Figure 1:` / `TABLE I` / `Table 1:`）を手がかりに、図はキャプションの上、表はキャプションの下（キャプションを表の下に付ける論文では上）にある罫線・図形・画像と、それに接する短い文字をまとめて 1 つの範囲にする。表のキャプションが上か下かは、片側にしか表が見つからない表の多数決で論文ごとに決める。範囲の中の文字（軸ラベル、表のセル）は段落から外すが、本文と判定したブロック（10 語以上で 1 行平均 30 字以上）は外さない。2611.22373・1706.03762・1810.04805 の 3 本で切り抜いた 32 個を、全部元のページと見比べた。31 個は正しく、1706.03762 の Figure 3 だけは、すぐ上にある付録の見出し「Attention Visualizations」まで図に取り込んでしまい、本文からはその見出しが消える。ブロックの位置だけでは、この見出しと図のパネルの題名を見分けられない。
- 図表として扱えないもの: 番号の後に「.」「:」が無いキャプション（`Fig 1 shows` と区別できないため）、キャプションが図の上にある図、サブ図ごとのキャプション。どれも図表にならず、中の文字が英語の断片として残る。
- 4 語未満のブロック（図のラベル、表のセル、見出し）は翻訳せず、対訳と English にだけ英語で出す。「日本語」では出さないので、見出しも消える。6 ページの論文で、翻訳回数が 221 回から 105 回に減った。
- 翻訳 API は 6 リクエスト/分なので、1 段落に 10 秒かかる。ページは開始時、1 分後、その後 5 分ごと、完了時に書き直す。dsh の右ペインはファイルが変わると iframe を作り直すので、書き直しのたびに先頭へ戻る。iframe は opaque origin で localStorage も使えないため、位置を持ち越せない。戻るときは段落番号を使う。
- Coding Tools を切った static 表示でも、script なしで対訳が読める作りにしてある（既定の表示を CSS だけで出している）。ただし static 表示での確認はまだしていない。
- 翻訳中に別のページ範囲で `translate_paper` を呼んでも、走っているジョブは止まらない。範囲を変えるのは完了後。

## キャッシュ

訳と埋め込みは sarashina-arxiv-rag と同じ `~/.cache/sarashina-client`（`$SARASHINA_CACHE_DIR`）に、同じキー（chunk 本文の SHA1）で入る。途中で止まっても、`translate_paper` をもう一度呼べば訳済みの段落は API を呼ばずに再利用される。sarashina-web で訳した段落も共有される。

## homelab-arch-lts への配置

```sh
# Mac から（ホストに rsync が無いので tar で送る）
cd ~/Development/github
for d in sarashina-arxiv-rag sarashina-arxiv-mcp; do
  COPYFILE_DISABLE=1 tar --no-xattrs -czf - --exclude .venv --exclude .env --exclude __pycache__ $d \
    | ssh homelab-arch-lts "tar -xzf - -C ~"
done
ssh homelab-arch-lts 'cd ~/sarashina-arxiv-mcp && uv sync'
```

`SARASHINA_API_KEY` は `~/sarashina-arxiv-mcp/.env` に置く。dsh の MCP クライアントは、子プロセスの環境から名前に `KEY` / `TOKEN` / `SECRET` / `PASSWORD` を含む変数を落とすので、`~/.zshenv` の値はサーバーに届かない。

dsh への登録は `~/.dsh/profiles/web/cordis.patch.yml` の `insert`（HMR が拾うので再起動は不要）:

```yaml
- insert:
    - id: sarashina-mcp
      name: "@deepseek-ai/dsh-mcp-client"
      config:
        serverName: sarashina
        transport: stdio
        command: /home/kinoko/sarashina-arxiv-mcp/.venv/bin/sarashina-arxiv-mcp
        args: []
        env:
          HOME: /home/kinoko
        cwd: /home/kinoko/sarashina-arxiv-mcp
        toolCallTimeoutMs: 180000
        failOnStartupError: false
```

コードを更新したあとは、サーバーのプロセスを止めれば dsh が再接続して新しいコードで立ち上げ直す（`pkill -f` はパターンが ssh のコマンド行にも当たるので、`pgrep` で PID を確かめてから `kill` する）。

## 開発

```sh
uv sync
uv run pytest   # ネットワークも API キーも使わない
```
