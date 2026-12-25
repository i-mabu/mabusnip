# Contributing

[English](CONTRIBUTING.md) | [日本語](CONTRIBUTING.ja.md)

バグ報告や機能提案はGitHub Issuesへお願いします。再現手順、Windowsのバージョン、モニター構成、使ったホットキーを書いてもらえると助かります。

Pull Requestを送る場合は、変更内容を小さく分け、テストが通ることを確認してください。

```text
python -m unittest discover -s tests
```

コード内のコメント見出しは、絵文字付き1行形式（例: `# 📌 ○○`）にし、コメント本文は基本的に日本語で書いてください。

## イシューとプルリクエスト

- イシューは小さい話題ごとに一つ作成してください。大きな作業は
  小さい話題へ分けてイシューを切り、親イシューには子イシューへの
  リンクと全体像だけを残してください。
- 作業の節目ごとに、進捗・判断と理由・検証結果・残件をメモとして
  イシューへコメントでまとめて追加してください。イシューを閉じる前に
  結果（コミット、テスト・CI、未確認事項）をコメントし、イシューだけ
  読めば経緯が追える形にしてください。
- イシューテンプレート（バグ報告 / 機能要望 / 作業）を使ってください。
  ラベルは種類 `bug` / `enhancement` / `task` / `documentation`、
  優先度 `priority: high` / `priority: low`、
  状態 `blocked` / `needs decision` です。
- Pull Request は小さく、1イシューの範囲に絞り、`Closes #<番号>` で
  イシューと連携してください。検証結果を書き、CI が緑のときだけ
  マージしてください。
- コミットメッセージは英語の
  [Conventional Commits](https://www.conventionalcommits.org/) 形式で、
  コミットには GPG 署名を付けてください。
- 秘密情報や個人情報をイシュー・Pull Request に書かないでください。
  伏せてから貼ってください。

## 依存関係の更新

- 直接依存は宣言ファイル（`pyproject.toml` / `requirements.txt` 等）で
  版を固定し、推移的依存は `requirements.lock.txt` で固定します。
  範囲指定へ戻さないでください。導入はロックを制約に使います
  （例: `pip install . -c requirements.lock.txt`）。
- 更新は Dependabot の PR（週次、minor/patch はグループ化、major は
  個別、GitHub Actions も対象）で提案されます。CI（テスト・ロック一致
  検査 `scripts/check_dependencies.py`・依存監査 `pip-audit`）が緑の
  ものだけ取り込んでください。major 更新は変更内容と影響範囲を確認
  してから取り込んでください。
- 手で上げる場合は、宣言の固定と `requirements.lock.txt` を同じ変更で
  更新し、`python scripts/check_dependencies.py --installed` と
  `pip-audit -r requirements.lock.txt --no-deps --disable-pip` を
  通してください。片方だけの更新は CI の一致検査で止まります。
- 監査の除外は、修正版が無い場合だけ理由と確認日を添えて1件ずつ
  入れてください。修正版が出たら除外を外して版を上げてください。
- 戻す場合は、更新コミットを revert するだけで宣言とロックが一緒に
  戻ります。ロックだけ・宣言だけを戻さないでください。
