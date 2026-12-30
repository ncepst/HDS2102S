# OWON HDS ノイズ測定・雑音密度解析

OWON HDS200シリーズの波形をPCに保存し、Pythonで電圧雑音の片側電力スペクトル密度（PSD）および振幅スペクトル密度（ASD）を求めるための使用説明書です。主対象はHDS2102Sです。HDS2012S等の別型番では通信仕様・記録長を個別に確認してください。

## 1. 機能と制約

- USB HID通信による画面波形の繰り返し取得、CSV・JSONへの保存
- CSVからの全長FFT（修正ピリオドグラム）またはWelch法によるPSD推定
- 複数測定のPSD平均化、プリアンプ利得補正、帯域内RMS雑音の算出
- 雑音密度（V/√Hz、nV/√Hz、dBV/√Hz）のCSV・PNG出力

**実機未検証:** 先に提示したPythonコードに対応する説明書です。HDS2102SでのUSB通信、電圧換算、画面データの実効時間軸および独立した波形の取得は検証が必要です。内部8k点をHIDから直接取得する機能は実装されていません。

## 2. 必要環境

- Windows PC、Python 3.10以降を推奨
- OWON HDS、データ通信対応USB Type-Cケーブル
- 必要に応じて低雑音プリアンプ、アンチエイリアスLPF、BNCショート終端

```powershell
python -m pip install numpy scipy pandas matplotlib pyusb libusb-package
```

PyUSB/libusbでWindowsのHIDインターフェースにアクセスできるかはドライバ構成に依存します。通信できない場合は、デバイスマネージャーでVID/PIDとドライバを確認してください。ドライバを変更すると公式PCソフトが使用できなくなる可能性があるため、最初は変更せずに確認します。

## 3. ファイル構成

```text
HDS_Noise/
├── README.md
├── OWON_HDS_Capture.py          # HID波形取得（前回提示コード）
├── OWON_HDS_MSC_Capture.py      # MSC保存CSVコピー（任意）
├── OWON_HDS_NoiseAnalysis.py   # PSD/ASD解析
├── waveforms/
│   ├── wave_0001.csv
│   ├── wave_0001.json
│   └── ...
├── raw_waveforms/              # MSCからコピーした未加工CSV
└── result/
    ├── noise_density.csv
    └── noise_density.png
```

このREADMEは上記スクリプトと同じディレクトリに配置します。スクリプト名・設定値は会話で提示した版に合わせています。今回の配布物はREADMEのみです。

## 4. HDSの設定

| 項目 | 推奨初期設定 |
|---|---|
| USBモード | HID（自動取得時）／MSC（保存済みCSVコピー時） |
| チャンネル | CH1のみON |
| 取得モード | Sample（AverageやPeak Detectは避ける） |
| 記録長 | 8K（設定可能な場合） |
| トリガ | Auto、RUN |
| プローブ | 実際の倍率と本体設定を一致させる。微小雑音では×1を検討 |
| 電圧軸 | 波形が飽和しない最小V/div |
| 時間軸 | 目的帯域と実効サンプルレートに合わせる |
| 結合 | DCを基本とし、DC成分が大きい場合はAC結合または外部AC結合を検討 |

AC結合は低周波雑音を減衰させるため、1/f雑音を評価する場合は低域遮断周波数を確認します。デジタルDC除去はADCの入力飽和を防ぐものではありません。

## 5. USB HIDでの波形取得

HDSのSystemメニューからUSBをHIDに設定します。画面やメニュー名はファームウェアで異なる場合があります。

`OWON_HDS_Capture.py` の主要パラメータ：

| 変数 | 初期値 | 意味 |
|---|---:|---|
| `CHANNEL` | 1 | 取得対象チャンネル |
| `N_CAPTURE` | 100 | 波形取得回数（初回は3を推奨） |
| `INTERVAL` | 1.0 | 最小取得間隔 [s] |
| `SAVE_DIR` | `./waveforms` | CSV保存先 |
| `FS_OVERRIDE` | `None` | 実効サンプルレートの上書き。検証後のみ設定 |
| `H_DIV` | 12 | 横方向のdiv数の仮定。実機確認が必要 |
| `VID`, `PID`, `EP_OUT`, `EP_IN` | コード参照 | USB識別子とエンドポイント。実機確認が必要 |

```powershell
python OWON_HDS_Capture.py
```

主要SCPIコマンド：

```text
*IDN?
:ACQ:DEPMEM?
:DATA:WAVE:SCREEN:HEAD?
:DATA:WAVE:SCREEN:CH1?
:TRIG:STATUS?
```

公開解析資料にはHDS272Sで内部8K・転送600点の例があります。`SAMPLE.DATALEN`、`FULLSCREEN`、`SAMPLERATE`、`DEPMEM` を確認してください。画面データの600点は液晶画素数そのものではありません（HDS2102Sの液晶は320×240画素）。

`SAMPLERATE` は内部の取得レートを示す場合があり、画面波形のレートと同一とは限りません。画面全体に均等にN点が配置される場合の仮定は次のとおりです。

$$
f_{s,\mathrm{screen}} \approx \frac{N}{D T_{\mathrm{div}}}
$$

Dは横方向div数、T_divは秒/divです。端点の定義や表示範囲も含め、既知の正弦波で実効時間軸を検証してください。公開実装に由来する符号付き8 bit、25 code/div、オフセット・プローブ倍率の換算も実機で確認が必要です。倍率の二重適用に注意します。

CSVの形式（説明用の数値）：

```csv
Time,Voltage,Raw
0.000000e+00,4.000000e-04,1
1.000000e-05,-4.000000e-04,-1
2.000000e-05,0.000000e+00,0
```

単位は秒、V、raw codeです。同名JSONに取得条件が保存されます。既存CSVがあると取得コードは停止するため、測定ごとに別フォルダを使用します。同一波形の警告が出た場合、平均化回数に含めてよいか検討してください。待ち時間やrawの一致判定だけでは独立性は保証できません。

## 6. MSCで内部メモリ波形を取得する場合

MSC（Mass Storage Class）はUSBストレージとして接続するモードです。HDS本体で波形をCSV保存し、MSCに切り替えてPCへコピーします。1ch時8kpts、2ch時4kptsという仕様が公開されていますが、CSVの実点数は本体設定とファームウェアで確認します。

`OWON_HDS_MSC_Capture.py` の `USB_DIR` を実際のドライブ、`SAVE_DIR` を保存先に設定します。

```powershell
python OWON_HDS_MSC_Capture.py
```

このスクリプトはファイルの更新を監視してコピーするだけであり、測定や本体の保存操作を自動化するものではありません。MSC接続中に本体から更新が見える保証もありません。必要に応じ安全な取り外しと再接続を行ってください。起動時に既存ファイルもコピーされます。

MSCのCSVは実際のヘッダー・列・単位を確認し、解析用 `waveforms/` に変換または配置します。既存のHID CSVと混在させないでください。

## 7. 雑音解析の実行

`OWON_HDS_NoiseAnalysis.py` の設定：

| 変数 | 初期値 | 説明 |
|---|---|---|
| `DATA_DIR` | `./waveforms` | 入力CSVフォルダ |
| `OUTPUT_DIR` | `./result` | 結果の保存先 |
| `METHOD` | `"full"` | 全長FFT平均。`"welch"` は波形を分割 |
| `WINDOW` | `"hamming"` | 窓関数。`"hann"` 等も使用可能 |
| `NPERSEG` | 2048 | Welchセグメント長（実点数以下にする） |
| `OVERLAP` | 0.5 | Welchのオーバーラップ率 |
| `SKIP_ROWS` | 1 | CSVのヘッダー行数 |
| `TIME_COL`, `VOLT_COL` | 0, 1 | 時間・電圧の列番号（0始まり） |
| `TIME_SCALE`, `VOLT_SCALE` | 1.0, 1.0 | 秒・Vへの換算係数 |
| `GAIN_DB` | 0 | 外部プリアンプの電圧利得 [dB] |
| `F_MIN`, `F_MAX` | 100, 10000 | 積分帯域 [Hz] |

```powershell
python OWON_HDS_NoiseAnalysis.py
```

同一取得条件・同一サンプルレート・同一FFT長の波形を使用してください。600点の場合 `NPERSEG=2048` では実質1セグメントとなるので、分割したい場合は256などに下げます。低周波分解能を優先する場合は `METHOD="full"` が適しています。

出力CSV：

| 列名 | 内容 |
|---|---|
| `Frequency_Hz` | 周波数 [Hz] |
| `PSD_V2_per_Hz` | 片側PSD [V²/Hz] |
| `ASD_V_per_sqrtHz` | 雑音密度 [V/√Hz] |
| `ASD_nV_per_sqrtHz` | 雑音密度 [nV/√Hz] |
| `ASD_dBV_per_sqrtHz` | 雑音密度 [dBV/√Hz] |

## 8. 解析原理

サンプリング間隔 Δt、セグメント点数 L、サンプルレート fs に対し、

$$
f_s=1/\Delta t,\quad \Delta f=f_s/L,\quad f_{\mathrm{Nyquist}}=f_s/2
$$

窓 w[n] を用いた片側PSDは、DCと（偶数長の）Nyquistビンを除き、

$$
P_i[k]=\frac{2|\mathrm{FFT}(w[n](v_i[n]-\bar v_i))[k]|^2}{f_s\sum_n w[n]^2}
$$

Welch法ではセグメントごとのPSDを平均します。全長FFT方式では1波形につき1つのPSDを計算します。いずれもM回の測定を平均すると、

$$
\bar P(f)=\frac{1}{M}\sum_{i=1}^{M}P_i(f),\quad e_n(f)=\sqrt{\bar P(f)}
$$

振幅やdBではなく、PSDを線形値で平均してから平方根を取ります。独立した同条件のピリオドグラムM回の平均は、白色ガウス雑音などの条件でPSDの相対標準偏差が概ね1/√Mとなります。Welch法の重複区間は相関するため、単純に平均回数を掛けた値が独立平均回数にはなりません。

等価雑音帯域（ENBW）：

$$
\mathrm{ENBW}=f_s\frac{\sum_n w[n]^2}{(\sum_n w[n])^2}
$$

周期的Hamming窓は約1.363ビン、Hann窓は1.5ビンです。SciPy `welch(..., scaling="density", return_onesided=True)` は窓の電力補正と片側化を行うため、ENBWによる追加除算は不要です。

| fs=100 kSa/sの仮定 | 画面600点 | 内部8000点 |
|---|---:|---:|
| 記録時間 N/fs | 6 ms | 80 ms |
| FFTビン幅 | 166.67 Hz | 12.50 Hz |
| Hamming ENBW | 227.14 Hz | 17.04 Hz |
| Nyquist周波数 | 50 kHz | 50 kHz |

実際には両者の実効fsが異なる場合があります。点数だけでは周波数分解能は比較できません。また100回平均してもFFTビン幅は変化しません。

帯域内RMS雑音の計算：

$$
V_{n,\mathrm{rms}}=\sqrt{\int_{f_1}^{f_2}\bar P(f)\,df}\approx\sqrt{\sum_{k\in B}\bar P[k]\Delta f}
$$

現コードは帯域に入るビンの矩形和を使用します。狭い帯域や端点付近の積分は近似誤差に注意してください。離散的な50/100 Hzスプリアスを含めるかは測定目的で決めます。

## 9. HDSで微小雑音測定は可能か

HDS2102Sの公称仕様は100 MHz帯域、8 bit、最小10 mV/div、記録長8kpts（1ch）です。画面データが25 code/divであると仮定すると、×1、10 mV/div時のコード幅qは400 µVとなります。

量子化誤差が一様・無相関・白色であれば、片側量子化雑音密度の理想値は

$$
e_q=\frac{q}{\sqrt{6f_s}}
$$

| fs | 理想量子化雑音密度（q=400 µV） |
|---:|---:|
| 10 kSa/s | 1.63 µV/√Hz |
| 50 kSa/s | 730 nV/√Hz |
| 100 kSa/s | 516 nV/√Hz |
| 1 MSa/s | 163 nV/√Hz |

これは**実測ノイズフロアではありません**。低振幅・相関した量子化誤差や表示用の平均・間引きでは、このモデルは成立しない場合があります。実際にはアナログフロントエンド、ADC、電源、USB接続、画面波形生成等が影響します。

例えばDUT雑音が白色7.4 µV/√Hz、理想的な10 kHz帯域なら740 µVrmsになります。直接測定の可否はHDSの実測雑音フロアで判断します。nV/√Hz級の直接測定には一般に不向きで、プリアンプが必要となる可能性が高いです。

## 10. 推奨測定構成

```text
DUT/TIA ── [必要に応じAC結合] ── 低雑音AMP ── LPF ── HDS ── USB ── PC
                                  10～100倍   AA対策
```

初めは10倍を検討し、利得・帯域・入力換算雑音・出力飽和を確認します。`GAIN_DB=20` は10倍、`GAIN_DB=40` は100倍です。

単一の利得補正は測定帯域内で利得がほぼ一定の場合に有効です。周波数依存の伝達特性H(f)を補正する場合、PSDを|H(f)|²で割ります。TIAのトランスインピーダンスZt(f) [V/A] が分かれば、電流雑音密度は `i_n(f) = e_n(f) / abs(Zt(f))` で求められます（現コードの追加処理が必要）。

LPFは実効サンプリングレートに対して十分な阻止帯域減衰が得られるよう設計します。10 kHz一次RCを付けるだけで折り返しが十分に抑制されるとは限りません。カットオフ付近ではDUTの雑音も減衰するので必要に応じ伝達関数を補正します。

PCとUSB接続するとGND経路が形成される場合があります。バッテリー駆動だけで絶縁が保証されるわけではありません。安全な低電圧回路で測定し、接地・入力定格を確認してください。

## 11. 実機検証チェックリスト

- [ ] `*IDN?` が正しい型番を返す。
- [ ] 既知の正弦波（例：1 kHz、100 mVpp）で時間軸とVppが一致する。信号源の負荷設定にも注意する。
- [ ] CSV点数とJSONのDATALENが一致する。
- [ ] 1ch/2chおよび時間軸変更時の実効fsを記録する。
- [ ] 入力をショートし、DUT測定と同条件でHDSの雑音フロアを測定する。
- [ ] プリアンプを使用する場合はプリアンプ込みの基準雑音を測定する。DUTと等価なソースインピーダンスも考慮する。
- [ ] 繰り返し測定に同一取得波形が混ざっていないか確認する。
- [ ] 取得波形のクリッピングやドリフトを確認する。
- [ ] 時間軸、サンプルレート、LPFを変更して共通周波数範囲のASDを比較する。
- [ ] 可能ならMSCの全長波形または別の校正済み測定器と比較する。

測定系の雑音PSDがDUTと無相関で、測定条件が等しい場合のみ、測定PSDから基準PSDを引いて補正できます。

$$
 e_{\mathrm{DUT}}(f)=\sqrt{P_{\mathrm{meas}}(f)-P_{\mathrm{floor}}(f)}
$$

両PSDは同じ基準面・利得換算で比較します。差が負の場合はゼロと断定せず、測定限界以下または不確かとして扱います。この補正は現コードでは自動実装されていません。目安としてDUTのASDが測定系のASDの3倍以上なら、無補正時の上振れは約5.4%以下です（無相関の仮定）。

## 12. トラブルシューティング

| 症状 | 確認事項 |
|---|---|
| USB device not found | HID設定、データケーブル、VID/PID、ドライバ、権限 |
| Timeout / Invalid data length | エンドポイント、パケット形式、ファームウェア、他ソフトの占有 |
| 周波数が合わない | 実効fs、H_DIV、時刻単位、画面点数・表示幅の仮定 |
| 振幅が合わない | ×1/×10、scale、offset、25 code/div、符号形式 |
| sampling mismatch | 全ファイルの取得条件、点数、サンプル間隔を統一 |
| ASDが異常に低い | Averageモード、画面処理、単位換算、利得の二重補正 |
| ASDが異常に高い | GNDループ、折り返し、入力ショートでの基準雑音、飽和 |
| 低周波が見えない | 記録時間、FFTビン幅、DC除去、AC結合のHPF |

## 13. 参考資料

- [OWON Japan HDS200シリーズ（仕様、マニュアル、PCソフト）](https://www.owon.co.jp/products/hds200/)
- [秋月電子通商 HDS2102S](https://akizukidenshi.com/catalog/g/g117233)
- [OWON UK HDS2102S（1ch/2chの記録長）](https://www.owon.co.uk/product-page/hds2102s-100-mhz-2-channel-handheld-digital-oscilloscope)
- [HDS200 SCPI Protocol Reference（非公式、公開通信解析）](https://linux4life798.github.io/owon-hds200-capture/HDS200_Series_SCPI_Protocol.html)
- [SciPy signal.welch（公式）](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.welch.html)

---

HDSを簡易雑音測定システムとして使用する際は、画面波形による相対比較から始め、既知信号・基準雑音・サンプルレート変更による検証を経て絶対雑音密度を評価してください。内部8k点の完全自動取得は未解決です。
