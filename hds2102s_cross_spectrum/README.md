# HDS2102S 相互スペクトル解析

## 準備（Windows PowerShell）
Python 3.10 以降を推奨。ZIP を展開してそのディレクトリで実行する。

```powershell
py -m pip install -r requirements.txt
py hds2102s_capture.py --probe-only
```

本体をオシロモード、System → USB → HID（制御モード）、CH1/CH2 ON、Sample、AUTO trigger、固定レンジ、非ロールにする。純正ソフトを閉じる。HIDという本体表示でも公開実装はUSB bulk SCPIを使用するため、hidapi/PyVISAではなくPyUSBを使用。WindowsでNoBackendErrorの場合はlibusb-1.0の適切なアーキテクチャのDLLを用意し `--libusb "C:\path\libusb-1.0.dll"` を追加。Access deniedの場合はOWONデバイスに対応するWinUSB/libusbドライバを確認。Zadigで変更する場合はVID/PIDと機器を必ず確認し、既存純正ドライバとの互換性や戻し方を確認する。PCのUSB GND接続にも注意。

## 校正（必須）
1. 同じ既知の正弦波（例えば1 kHz）を両CHに入力。プローブ×1、入力範囲内の振幅、1 ms/divなどで1回取得。出力フォルダは毎回新しい名前を使用。
2. `py hds2102s_capture.py --count 1 --out cal1`。CSVの時間軸、CH1/CH2振幅、FFTピーク、位相差、波形形状を確認。初期値は画面12div、2バイトの符号付き8bit値を平均するpairmean、25 codes/div、ヘッダscaleにprobe倍率を乗算する方式。HDS2102S実機報告に基づく候補であり、この環境で実機試験はしていない。ファームによって異なる場合は `--encoding i8` / `--encoding i16`（必要に応じ `--codes-per-div 6400` 等を校正して指定）、`--divisions`、`--fs`、`--header-scale displayed` を変更する。生ペイロードはNPZに保存する。サンプルレートは画面点の間隔から求め、内部ADCのサンプルレートを流用しない。
3. 正弦波のピーク周波数とVppが既知値に一致し、両CHの位相差が小さいか確認。解析結果は画面波形の間引き特性の影響を受ける。帯域内で複数の周波数を用いて再確認。
4. 両入力を適切に短絡/終端して相関雑音の残留を測定する。DUTの出力インピーダンスと同等の終端での測定も有益。

## 自動取得・解析
```powershell
py hds2102s_capture.py --count 100 --out captures
py cross_spectrum.py captures --out result --fmax 10000
```
取得はRUN→状態確認→待機→STOP→状態確認→両CH読み出し→再読して同じデータであることを確認→保存。完全一致したレコードを重複として拒否。停止中の2CHが同一取得であることは実機校正で検証する必要がある。RUN/STOPが利用できないファームでは `--manual` に切り替え、各取得ごとに本体でRUN→新規取得→STOP→Enterを押す。自動モードは測定後STOPのまま終了する。新規記録がないとき、量子化で同じ値になったとき、設定変更などは停止し、既に保存済みの記録は残る。

独立した記録を連結せず、各レコードに対してCSD/PSDを求め、複素数のまま平均する。既定は全長Hann窓、DC除去、片側PSD。`--nperseg 128 --overlap 0.5` でレコード内Welch平均（周波数分解能は低下）。負の実部はCSVに保存し、ASDはNaNにする。絶対値平均はしない。標準誤差はレコード間の独立性を仮定した概算。`--gain1 100 --gain2 100` は各プリアンプの電圧利得を補正。`--delay2` はCH2相対遅延を秒単位で補正（y(t)=s(t-delay2)）。`--transimpedance 29000` はフラット帯域でV/AをA/√Hz換算する例（実際の総合伝達利得を指定）。

出力: spectrum.csv（周波数、CH1/CH2 PSD/ASD、複素CPSD、位相、コヒーレンス、CPSD実部の標準誤差・近似95%範囲、入力換算電流ASD）、noise_asd.png、coherence.png、convergence.png、signed_cpsd.png、analysis.json。

## MSC CSVでの解析
本体で両チャネルを同一停止取得から保存しMSCに切り替え、時刻と電圧が同じ行にあるCSVを用意する。元のCSV形式はファーム依存のため、列・単位・ヘッダ行数を確認。例：1列目が秒、2列目/3列目がV、先頭2行がヘッダの場合:
```powershell
py cross_spectrum.py msc --glob "*.csv" --skiprows 2 --columns 0 1 2 --out msc_result
```
時刻がmsの場合 `--time-scale 0.001`、電圧がmVの場合 `--voltage-scale 0.001`。別CHファイルを組み合わせる場合は同一取得の同一時間軸と確認したものだけを行単位で結合する。MSCの書き出し形式や内部全点の保存可否は実機で確認する。USB制御によるMSCファイルの自動連続保存は未実装。

## 実機不要の解析テスト
```powershell
py demo_data.py --out demo --count 500
py cross_spectrum.py demo --out demo_result
```
理論値：共通1 µV/√Hz、各CH固有5 µV/√Hz、自己ASD約5.10 µV/√Hz。500回のテストで1–40 kHzの帯域平均PSDから共通1.0044 µV/√Hz、CH1自己5.0921 µV/√Hz。各周波数ビンは有限平均のばらつきがある。約11%のビンで実部負、NaN表示は正常。ソースの構文チェックとこの模擬解析のみ実施、実機通信は未試験。

## 参考
- https://www.owon.co.jp/products/hds200/
- https://linux4life798.github.io/owon-hds200-capture/HDS200_Series_SCPI_Protocol.html
- https://github.com/seritools/owowon
- https://github.com/darekxan/owon-mcp/blob/main/docs/hardware.md
- https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.csd.html
