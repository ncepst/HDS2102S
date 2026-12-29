# HDS2102S ボード線図測定

## 構成
- `hds2102s_bode.py`: USB通信、SCPI、周波数掃引、解析、校正、保存を一つにしたコード。Python 3.10以上。
- `requirements.txt`: 必要なライブラリ。
- `test_analysis.py`: 波形復号と解析の模擬テスト（実機不要）。
- `demo_rc/`: 模擬RC LPF（fc=1 kHz）の出力例。実測ではありません。

## 1. インストール（Windows PowerShell）
ZIPを展開し、展開先で次を実行します。

```powershell
py -m pip install -r requirements.txt
py hds2102s_bode.py demo --start 100 --stop 100000 --ppd 5 --out demo_test
py test_analysis.py
```

1. HDS2102Sをオシロモードにし、System → 次ページ（F4）→ USB → HID（MSCではない）を選ぶ。メニューの位置はFWによって異なる可能性があります。
2. USBデータケーブルでPCに接続。DS-Wave/HOSなどの純正ソフトは終了する。
3. `py hds2102s_bode.py check` を実行。IDN、USB endpoint、波形ヘッダが出れば通信確認完了。このモードは発生器を操作しません。
4. WindowsでUSBデバイスが見えない・アクセス拒否の場合は、デバイスマネージャーで対象を確認。必要時のみ Zadig (https://zadig.akeo.ie/) で HDS2102S（通常 VID:PID=5345:1234）に WinUSB を割り当てる。ほかのデバイスや同一IDの別機器を変更しないこと。純正アプリが使えなくなる可能性があるため、元のドライバを記録してください。既にPyUSBで通信できるなら変更不要。
5. Linuxは libusb とユーザーアクセス権（udev）が必要です。WSLはUSBパススルーの準備が必要なため、WindowsネイティブPythonが簡単です。

## 2. 実機測定前の確認
GEN OUT→DUT入力、CH1→DUT入力、CH2→DUT出力、全GND→同一のDUT GND。最初は電源不要の受動RC回路で確認。CH1/CH2を同一ノードにつなぐ場合はスプリッタ/プローブを使用し、別々の出力を短絡しないでください。GEN OUTには外部電源を逆印加しないこと。USB接続時にPCを経由してGNDが接地される可能性があります。

- 両プローブの物理スイッチと `--probe1`、`--probe2` を一致させ、プローブ補償を行う。
- 発生器の負荷表示をHi-Zに設定（SCPI LOADの意味・実装差を避けるため、コードからは変更しない）。
- DC結合、CH1の0 V立上がりトリガを使用するので、入力はGND中心の正弦波が前提。バイアス付きIC、単電源回路の入力などへは直接適用せず、適切なバイアス回路やトリガ構成に変更する。
- オシロはRUN状態、両CH有効、メニュー閉鎖、反転OFF。GEN OUTは開始前にOFF。出力設定値と負荷による実電圧の差に注意。
- 既定値0.2 VppがDUTに安全か確認。コードは2 Vpp以下に制限しているが、全DUTへの安全を保証しない。`YES`入力後に発生器を有効化する。
- 正常終了・例外・Ctrl+Cでは可能な限り出力OFFを送信する。通信断、強制終了、機器フリーズ時は手動でOFFを確認する。

## 3. コマンド
まず直結確認（CH1/CH2ともGEN OUT）:

```powershell
py hds2102s_bode.py calibrate --start 100 --stop 100000 --ppd 10 --vpp 0.2 --out thru
```

`thru/bode.csv` を確認し、補正前のゲインが約0 dB、位相が約0度、入力/出力Vppが一致することを確認。特に各周波数で位相が安定することが必要です。異常なら補正で隠さず、通信・時間軸・トリガ・波形復号を確認。

続いてDUTを接続し、同じ周波数、同じプローブ、同じ振幅で測定:

```powershell
py hds2102s_bode.py measure --start 100 --stop 100000 --ppd 10 --vpp 0.2 --cal thru/bode.csv --out dut --save-waveforms --show
```

校正は任意。`--cal` なしなら生の複素比を表示します。校正CSVは測定と完全に同じ周波数列が必要。自動レンジの設定差による誤差は残ります。振幅に余裕があれば、両測定で同じ `--fixed-scale --scale1 ... --scale2 ...` を使うと比較しやすくなります。

高周波で10xプローブを使う例:

```powershell
py hds2102s_bode.py measure --start 1000 --stop 1000000 --ppd 20 --vpp 0.5 --probe1 10 --probe2 10 --scale1 0.2 --scale2 0.2 --out hf
```

`--help` に全設定。既存出力ディレクトリは上書きしません。

## 4. 計算
画面サンプルの時間は t[n]=n*12*t_div/N（12 divは既定の仮定、変更可）。CH1から周波数を狭い範囲で推定し、設定周波数に対して6%を超える点は無効とします。

各波形を a*cos(2*pi*f*t)+b*sin(2*pi*f*t)+c に最小二乗フィットし、複素ピーク値 A=a-j*b を得ます。入力基準はCH2取得前後のCH1複素値の平均。H=Aout/Ain、gain=20*log10(abs(H))、phase=angle(H)。Vpp=2*abs(A)。5回のHを複素平均（既定）、位相を連続な有効区間内でunwrap。校正はH_DUT/H_THRU。

CH1→CH2→CH1の順に読むので厳密な同一収録フレームの保証はありません。CH1位相・振幅の変化、正弦波フィット残差、位相再現性、クリップ、点数をチェックします。安定トリガの下での近似です。CH2だけ別フレームの位相がずれるケースを完全に検出することはできません。

## 5. データ
- `bode_raw.csv`: 1周波数ごとに保存される補正前データ。途中停止時にも残る。
- `bode.csv`: 生データ＋補正・アンラップ結果。無効点はstatusに理由を記録し、グラフから除外。
- `bode.png` / `bode.svg`: 振幅・位相のグラフ。
- `settings.json`: 条件と機器ID（実機接続時）。hardware_verified=false はこの配布コードの作者側で未検証という意味。
- `wave_*.csv`: `--save-waveforms` 時の各有効キャプチャの時間、CH1、CH2、再取得CH1。

主要CSV列: frequency_hz、fit_frequency_hz、vin_vpp、vout_vpp、gain_db、phase_deg、h_real/h_imag、gain_std_db、phase_std_deg、fit_snr_db（フィット残差に対する比であり、校正された雑音測定ではない）、ch1_drift_deg、valid_count、status、corrected_gain_db、corrected_phase_deg、phase_unwrapped_deg。

## 6. 実機互換性と調整
メーカーSCPI資料には画面波形の格納形式に曖昧な記述があります。既定は600バイトを隣接するsigned int8のペア平均で300画面点とみなす実装例に基づきます。ヘッダDATALENとバイト数の関係も確認します。FWにより `--encoding int8`（各バイトを1点）または `--encoding int16`（signed little-endian 2バイト1点）を試す余地があります。ヘッダSCALEがプローブ倍率込みの場合は `--header-scale display`。既定 `base` はヘッダの値にプローブ倍率を掛けます。`--divisions 12` は画面時間軸の仮定です。波形周期・振幅・直結特性が合わない場合は、既知信号で実際の形式を確認してください。測定結果が良く見える設定を恣意的に選ぶのではなく、既知波形で検証すること。

USB通信が通ってもファームウェアによってコマンドの実装差があり得ます。既知例では発生器の周波数/振幅のクエリ値に単位倍率バグが報告されているため、コードではそれらをフィードバックに使わず、CH1波形を検査しています。異常な応答やUSBタイムアウトで測定を打ち切ります。機器が停止したらGEN OUTを確認し、再起動して check からやり直してください。

25 MHzは信号発生器の公称上限。入力容量、プローブ、配線、画面データの間引き、8 bit分解能、CH間位相差が実用上の制約です。特に小振幅・高周波では無効点が増えます。本コードはメーカー純正FRAやVNAの精度を保証しません。50Ω Sパラメータ測定ではなく、実際の負荷条件での電圧伝達比です。

## 参考資料
- メーカー: https://owonna.com/products_owon_hds200_series_digital_oscilloscope
- メーカーSCPI: https://owonna.com/software/Application/HDS200_Series_SCPI_Protocol.pdf
- 国内販売元: https://tm-co.co.jp/series/owon/hds200/
- 画面データ復号とUSBの実装調査: https://linux4life798.github.io/owon-hds200-capture/HDS200_Series_SCPI_Protocol.html
- HDS2102S FW 1.5.1の既知問題: https://github.com/seritools/owowon
