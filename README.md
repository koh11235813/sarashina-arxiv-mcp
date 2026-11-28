# sarashina-arxiv-mcp

[sarashina-arxiv-rag](https://github.com/terasakisatoshi/sarashina-arxiv-rag)（`sarashina_client`）を DeepSeek harness（dsh）の tool として使えるようにする stdio の MCP サーバー。sarashina-arxiv-rag のコードは変更せず、path 依存で import して使う。

このプロジェクトは terasakisatoshi 氏の [sarashina-arxiv-rag](https://github.com/terasakisatoshi/sarashina-arxiv-rag) をインスパイア元として作ったもので、翻訳・索引のエンジン（`sarashina_client`）も上流リポジトリのものをそのまま使っている。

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

- 既定は対訳表示で、右ペインの幅が広いと日本語と英語が左右に並ぶ。「日本語」は日本語だけ、「English」は英語だけを出す。キーボードの `b` / `j` / `e` でも切り替わる。
- 右上に今読んでいる段落の番号（`¶42 / 221 · p.3`）が出て、`¶` の欄に番号を入れると移動できる。
- 図と表は PDF から切り抜いて、PNG の data URI としてページに埋め込む。キャプション（`Fig. 1.` / `Figure 1:` / `TABLE I` / `Table 1:`）を手がかりに、図はキャプションの上、表はキャプションの下（キャプションを表の下に付ける論文では上）にある罫線・図形・画像と、それに接する短い文字をまとめて 1 つの範囲にする。表のキャプションが上か下かは、片側にしか表が見つからない表の多数決で論文ごとに決める。範囲の中の文字（軸ラベル、表のセル）は段落から外すが、本文と判定したブロック（10 語以上で 1 行平均 30 字以上）は外さない。2611.22373・1706.03762・1810.04805 の 3 本で切り抜いた 32 個を、全部元のページと見比べた。31 個は正しく、1706.03762 の Figure 3 だけは、すぐ上にある付録の見出し「Attention Visualizations」まで図に取り込んでしまい、本文からはその見出しが消える。ブロックの位置だけでは、この見出しと図のパネルの題名を見分けられない。
- 図表として扱えないもの: 番号の後に「.」「:」が無いキャプション（`Fig 1 shows` と区別できないため）、キャプションが図の上にある図、サブ図ごとのキャプション。どれも図表にならず、中の文字が英語の断片として残る。
- display 数式は、arXiv の HTML 版（`https://arxiv.org/html/<id>`、LaTeXML が生成）の MathML に置き換える。数式は翻訳せず、どのタブでも 1 回だけ出す。番号付きの式には右に `(n)` を添える。
  - 番号付きの式は、段の右端にある `(n)` を目印にする（本文のブロックに混ざった「番号だけの行」も拾う）。目印から上下 6pt 以内でつながる本文以外の行のうち、英数字の 75% 以上が HTML の同じ番号の式の TeX に出てくる行を、式の範囲とする。式の直後の文（「where λ is …」）や隣の式の行はこの照合で外れる。範囲全体と TeX の文字の重なりが 0.5 以上なら置き換え、足りなければ番号の行に触れる行だけで照合し直す。
  - 行単位で扱うので、PyMuPDF が小見出しと式を 1 つのブロックにまとめても、小見出しは本文に残る。丸ごと残るブロックは元の文字列のままなので、翻訳キャッシュのキーは変わらない（2611.22373 を API を呼ばずに作り直して 87/87 になることを確かめた）。
  - 番号の無い式は、本文以外の字下げされた行のまとまりのうち、前後の番号付きの式の間にある HTML の番号無しの式と文字の重なりが 0.8 以上のものだけ置き換える。こちらは位置だけで行を集める。どれにも当たらなければ今まで通り英語の断片として残る。
  - 数式のフォントでは判定しない。本文が Computer Modern の論文や newtx 系の論文で崩れたため（フォント比で判定した試作は、未知の 3 本で丸ごと取れた式が 19/30・0/17・1/8 だった）。今の方式では、6 本（上の 3 本と 1706.03762・2611.22373・1810.04805）の 63 式のうち 62 式を MathML にできた。残る 1 つは 1411.4028 の番号無しの式。ただしこの 6 本（上の 3 本は 1〜8 ページ）は規則の調整に使った範囲なので、数字は甘めに見ること。調整に使っていない 2111.00396 の 9〜32 ページでは、本文の消失は無く、番号無しの差し替え 21 か所はどれも正しい式との対応だった（24 ページの 1 か所は導出の 1 行目が範囲から漏れている可能性がある）。
  - HTML が無い論文と、番号は HTML にあるのに文字が合わない式（版違いの疑い）は、位置だけで集めた範囲を PNG で切り抜く。ページが重くならないよう、それ以外では切り抜かない。HTML が無い論文では番号付きの式が全部画像になる。
  - 取得と範囲決めにかかる時間は、15 ページの論文で約 0.8 秒、32 ページで約 1.3 秒（ホストで計測）。
  - MathML は要素と属性を許可リストで絞り、`annotation` を落とす。Chrome の MathML は `mathvariant` を `normal` しか描かないので、太字・黒板太字・筆記体などは Unicode の数学用文字（𝐱・ℝ・𝒩）に置き換える（LaTeXML が `ltx_mathvariant_bold` などのクラスで書いた字体も読む）。上線の U+00AF は太字斜体の上でほとんど見えないので U+203E にする。複数行の式は、`mtd` に `text-align:-webkit-right` などを付けて揃える（Chrome は MathML の中で `columnalign` を無視し、`text-align:right` も左寄せとして扱うため、`-webkit-` 付きの値しか効かない。Firefox 向けに `columnalign` も残す）。セルが 1 つ少ない続きの行は右の列に寄せる。LaTeXML が 1 行を 1 セルにまとめた式（1706.03762 の PE など）は「=」では揃わず、右端揃えになる。
  - Coding Tools を切った static 表示での MathML は、dsh 上ではまだ確かめていない（`<math>` と `mtd` の `style` が dsh の無害化を通るかによる）。手元で同じ CSP を再現した Chrome では描画できた。
  - 扱わないもの: 文中の数式（`O(n²·d)` など。送る文を変えると訳済みのキャッシュが外れるため）、式番号が左にある論文、Algorithm のブロック、番号の付いた図（1411.4028 の (18)・(31) のように、絵に番号だけが付いたもの）。∑ の上下の添字が横に付く、⟨⟩ が大きく伸びるなど、LaTeXML の MathML の見た目の癖はそのまま。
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
