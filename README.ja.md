# MabuSnip

[English](README.md) | [日本語](README.ja.md)

![MabuSnip icon](assets/mabusnip.png)

Windows向けの、範囲選択してその場で編集・保存できるスクリーンショットツールです。
全モニターを凍結して範囲を選び、表示されるツールバーで注釈を付けてから、保存・コピー・ピン留めできます。

![常駐ウィンドウ](docs/images/control-window.png)

![編集ツールバー](docs/images/toolbar.png)

## 特徴

- `F1` で全モニターを凍結して範囲選択（マルチモニター対応）
- 選択直後にツールバーを表示し、その場で編集
- 四角・丸・矢印・線・ペン・蛍光ペン・文字・番号マーカー・モザイク・ぼかし・消しゴム
- 色・太さ変更、Undo / Redo、注釈の全消去
- `Ctrl+S` で名前を付けて保存、`Ctrl+Shift+S` でクイック保存、`Ctrl+C` / `Enter` でコピー
- 編集結果を最前面へピン留め。`F3` でクリップボード画像もピン留め
- ピン留め画像はドラッグ移動、ホイールで拡大縮小、`Ctrl+ホイール` で透明度変更、ダブルクリックで閉じる
- システムトレイ常駐、バックグラウンド起動、二重起動防止
- スタートアップ登録とデスクトップアイコン作成を、常駐ウィンドウとトレイメニューから切り替え
- ホットキーが他アプリと競合した場合は、代替キーへ自動で切り替え
- ネットワーク通信なし。撮影画像や設定を外部へ送信しません

![注釈サンプル](docs/images/annotation-sample.png)

## 使い方

単体exeを使う場合は、`MabuSnip.exe` をダブルクリックするだけです。PythonやPySide6のインストールは不要です。

ソースから起動する場合は、Python 3.12 が入っている環境で `run_windows.bat` をダブルクリックします。
`.venv` を作成し、必要なパッケージを入れます。バックグラウンドで起動する場合は `run_background.bat` を使います。

| 操作 | キー |
| --- | --- |
| 範囲選択して編集 | `F1`（競合時は `Ctrl+Alt+A`） |
| クリップボード画像をピン留め | `F3`（競合時は `Ctrl+Alt+P`） |
| 名前を付けて保存 | `Ctrl+S` |
| クイック保存 | `Ctrl+Shift+S` |
| コピーして終了 | `Ctrl+C` / `Enter` |
| キャンセル | `Esc` |
| 元に戻す / やり直す | `Ctrl+Z` / `Ctrl+Y` |

編集ツールのショートカットは、`V` 選択、`R` 四角、`O` 丸、`A` 矢印、`L` 線、`P` ペン、`H` 蛍光ペン、`T` 文字、`N` 番号、`M` モザイク、`B` ぼかし、`E` 消しゴムです。

コマンドラインからも操作できます。

```text
MabuSnip.exe --background
MabuSnip.exe --capture
MabuSnip.exe --pin
MabuSnip.exe --close-pins
MabuSnip.exe --enable-startup
MabuSnip.exe --create-desktop-shortcut
MabuSnip.exe --quit
```

## 設定

クイック保存先は既定で `ピクチャ\MabuSnip` です。
実行ファイルと同じ場所に `mabusnip.json` を置くと変更できます。`mabusnip.example.json` を参考にしてください。

```json
{
  "quick_save_dir": "C:\\Users\\you\\Pictures\\MabuSnip",
  "capture_hotkey": "Ctrl+Shift+A",
  "pin_hotkey": "Ctrl+Shift+P",
  "start_in_background": false
}
```

## ビルド

単体exeを作る場合は `build_windows.bat` を実行します。
PyInstallerで `dist\MabuSnip.exe` とポータブルZIPを生成します。

Inno Setupが入っている場合は `build_installer.bat` でインストーラーも作れます。
インストール時にデスクトップアイコンとスタートアップ登録を選べます。

GitHub Actionsのワークフロー（`.github/workflows/build-windows.yml`）でも、Windows上で単体exeを自動ビルドできます。
タグを付けるとリリースへexeが添付されます。

## 開発

```text
python -m pip install -r requirements.txt
python src/mabusnip.py
python -m unittest discover -s tests
```

## 未実装

- ウィンドウやUI要素の自動検出
- スクロールキャプチャ
- OCR
- 撮影履歴
- ホットキー設定画面（現在は `mabusnip.json` で変更）

## ライセンス

MIT Licenseです。詳細は [LICENSE](LICENSE) を参照してください。

MabuSnipは独自実装のツールであり、Snipasteとは関係ありません。
