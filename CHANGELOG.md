# Changelog

## [Unreleased]

- 構成最適化: 巨大化した `src/mabusnip.py`（約74KB）を `mabusnip_core`（データモデル・描画、Qt非依存）/ `mabusnip_theme` / `mabusnip_windows` / `mabusnip_widgets` へ分割し、本体は常駐ウィンドウ・アプリ本体と従来の名前の再公開だけにした。PyInstallerの `pathex` に `src` を明示した。描画の検証はQt非依存のコアに対して実施した（この環境にPySide6が無く、従来テストは分割前からimportで失敗する）。

- CONTRIBUTING・SECURITYを日本語正本化し（日本語 `*.md`／英語 `*.en.md`）、言語切替リンクと参照を更新した。

- 文書: 日本語READMEを正本の `README.md` とし、英語READMEを `README.en.md` へ移して、言語切替リンクと参照を更新した。

- CIのtestジョブを仮想環境へ隔離した（ランナー同梱の
  パッケージが導入済み検査に混ざる問題の対策。あわせて
  テスト失敗時に末尾をannotationへ出すようにした）
- DependabotにPySide6系（pyside6 / pyside6-addons /
  pyside6-essentials / shiboken6）のignoreを追加した。
  新しいQtのWindows icuuc.dll依存等を避けるため6.8.3へ
  意図的に固定しており、固定を外す判断が出るまで
  6.8.4以上の更新提案を止める

- 依存関係の不安定化を防ぐ機構をそろえた（直接依存を固定しPillowは脆弱性修正版13.0.0へ更新、PyInstallerは `requirements-build.txt` へ分離して固定、`requirements.lock.txt`・ロック一致検査・CI依存監査 `pip-audit`、Dependabotのminor/patchグループ化・major分離、更新・戻し手順の文書化）。Pillow 13.0.0のCVE-2026-137940は修正版が無いため監査で1件だけ除外（2026-12-25確認）

- 参考プロジェクト比較による改善（#1）: 自動採番の番号マーカー注釈、ピン留め一括終了（トレイ・`--close-pins`）を追加し、バージョンを0.5.0へ更新

- イシューフォーム・PRテンプレートの表記を英日併記の統一形へそろえた。あわせて空イシューを無効化した（リポジトリ固有項目は保持）

- イシュー・プルリクエスト運用を全リポジトリ共通の形へ統一した（小さい話題ごとにイシューを一つ作成し、節目ごとにメモコメントを残す。イシューテンプレート3種、PRテンプレート、ラベル体系、CONTRIBUTINGの明記）。

- CI: PySide6/Pillowに上限を設定。Python 3.11/3.12のテストマトリクス、テスト0件ガード、タグとバージョン・CHANGELOG節の一致検証、成果物欠落時のエラー化、キャンセルはPRのみに変更。

- Documentation: added English and Japanese READMEs (README.md / README.ja.md) and bilingual CONTRIBUTING / SECURITY docs.

## 0.4.2 - 2026-12-16

- デスクトップアイコン作成ON/OFFを追加

## 0.4.1 - 2026-12-16

- スタートアップ登録を強化（レジストリRunキーとスタートアップフォルダーの両方へ登録）

## 0.4.0 - 2026-12-16

- バックグラウンド実行、二重起動防止、自作アイコンを追加

## 0.3.2 - 2026-12-16

- ホットキー競合時の代替キーと `mabusnip.json` での変更に対応

## 0.3.0 - 2026-12-16

- PySide6化し、UIをSnipaste風に刷新

## 0.1.0 - 2026-12-16

- 初版。範囲選択、注釈編集、保存、コピー、ピン留めに対応
