# Changelog

## [Unreleased]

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
