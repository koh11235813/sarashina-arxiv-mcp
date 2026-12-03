# sarashina-arxiv-mcp

[sarashina-arxiv-rag](https://github.com/terasakisatoshi/sarashina-arxiv-rag)（`sarashina_client`）を [DeepSeek harness (dsh)](https://github.com/deepseek-ai/deepseek-harness)の tool として使えるようにする stdio の MCP サーバー。sarashina-arxiv-rag のコードは変更せず、path 依存で import して使う。

このプロジェクトは terasakisatoshi 氏の [sarashina-arxiv-rag](https://github.com/terasakisatoshi/sarashina-arxiv-rag) をインスパイア元として作ったもので、翻訳・索引のエンジン（`sarashina_client`）も上流リポジトリのものをそのまま使っている。

![dsh の右ペインに表示した日英対訳ページと、RAG による要約の例](docs/screenshot.png)

## セットアップ

Python 3.14+ と [uv](https://docs.astral.sh/uv/) を使う。上流の sarashina-arxiv-rag をこのリポジトリの隣に clone してから `uv sync` する（`pyproject.toml` の path 依存が `../sarashina-arxiv-rag` を指す）:

```sh
git clone https://github.com/terasakisatoshi/sarashina-arxiv-rag.git
git clone https://github.com/koh11235813/sarashina-arxiv-mcp.git
cd sarashina-arxiv-mcp
uv sync
```

`SARASHINA_API_KEY`（https://chat.sarashina.ai/dashboard/api-keys で発行）をプロジェクト直下の `.env` に置く。サーバーは cwd の `.env` を読むので、dsh からは MCP entry の `cwd` をこのディレクトリに向ける。すでに `.env` がある場合は上書きしない:

```sh
[ -f .env ] || echo 'SARASHINA_API_KEY=your_api_key_here' > .env
```

## skill

`skills/sarashina-arxiv-rag/` に、dsh がこの MCP を使うときの手順書（SKILL.md）とその evals が入っている。`~/.agents/skills/` に symlink すると dsh の skill として読まれる:

```sh
ln -sfn "$PWD/skills/sarashina-arxiv-rag" ~/.agents/skills/sarashina-arxiv-rag
```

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

- 既定は対訳表示で、右ペインの幅が広いと日本語と英語が左右に並ぶ。「日本語」「English」へはボタン、またはキーボードの `b` / `j` / `e` で切り替えられる。
- 右上に現在の段落番号（`¶42 / 221 · p.3`）が表示され、`¶` 欄に番号を入れると移動できる。
- 図と表は PDF から切り抜いた画像として、display 数式は arXiv HTML 版の MathML（取得できない場合は画像）として、翻訳せずに埋め込む。
- 4 語未満の短い断片（図のラベル、表のセル、見出しなど）は翻訳せず、英語のまま表示する。
- 翻訳 API は 30 リクエスト/分（1 段落 2 秒ほど）のため、HTML は開始時、1 分後、その後 5 分ごと、完了時に書き直す。書き直しのたびに先頭へ戻るので、位置は段落番号で戻す。
- 翻訳中に別のページ範囲で `translate_paper` を呼んでも、走っているジョブは止まらない。範囲を変えるときは、完了後に呼び直す。

## キャッシュ

訳と埋め込みは sarashina-arxiv-rag と同じ `~/.cache/sarashina-client`（`$SARASHINA_CACHE_DIR`）に、同じキー（chunk 本文の SHA1）で入る。途中で止まっても、`translate_paper` をもう一度呼べば訳済みの段落は API を呼ばずに再利用される。sarashina-web で訳した段落も共有される。

## 開発

```sh
uv sync
uv run pytest   # ネットワークも API キーも使わない
```
