# ALIENTEK DP100 Python制御ガイド

USB HID経由でDP100（ATK-MDP100）を制御し、電源設定・測定・CSV記録・電圧掃引を行うための説明書です。

## 1. ファイル構成

| ファイル | 用途 | 出力 |
| --- | --- | --- |
| `DP100_basic.py` | 基本制御（3.3 V、100 mA制限） | コンソール表示 |
| `DP100_logging.py` | 連続測定（30秒、待機0.5秒） | `DP100_log.csv` |
| `DP100_voltage_sweep.py` | 2.7～3.6 V、10点の電圧掃引 | `VoltageSweep.csv` |

## 2. 環境構築

WindowsのPowerShellで、Python 3.9以上（HIDライブラリの互換性を考慮すると3.12など）を使用します。

```powershell
python -m pip install dp100-cli numpy
```

`dp100-cli` は非公式のUSB HID制御ライブラリです。`numpy` は電圧掃引コードで使用します。`time` と `csv` はPython標準ライブラリです。公開情報ではmacOSで実機検証済みですが、Windows/Linuxでの実機検証は未実施とされています（本資料作成時点）。

## 3. 接続と通信確認

1. DP100を対応するUSB電源で起動し、取扱説明書に従ってPCとデータ通信できる構成にする。
2. USBデバイスモード（USBD）を選択する。USBホストモード（USBH）と区別する。
3. 純正制御ソフトなど、同じHIDデバイスを利用する他のアプリを終了する。
4. DUTを未接続の状態で、以下を実行する。

```powershell
dp100 info
dp100 get
```

`info` は実測情報、`get` は設定値を確認するコマンドです。前回答のUSB A-A接続案は、機種の端子構成やモードにより異なる可能性があるため、一律には推奨しません。公開ライブラリの説明ではUSB-Cデータ接続に言及しています。付属説明書と実機表示を優先し、給電用ホスト端子同士を不用意につながないでください。

## 4. 実行方法

3つのPythonファイルを同じフォルダに保存し、PowerShellでそのフォルダに移動して実行します。

```powershell
python DP100_basic.py
python DP100_logging.py
python DP100_voltage_sweep.py
```

各スクリプトは個別に実行してください。CSVファイルは実行時のカレントディレクトリに作成され、同名の既存ファイルは上書きされます。

## 5. 主なAPI

| API | 意味 |
| --- | --- |
| `with DP100() as psu:` | 接続と通信リソースの管理 |
| `psu.apply(v=3.3, i=0.1)` | 電圧3.3 V、電流制限0.1 Aを設定 |
| `psu.apply(v=2.7)` | 電圧のみ変更（他の設定は維持） |
| `psu.output(True)` | 出力ON |
| `psu.output(False)` | 出力OFF |
| `psu.info()` | 実測情報を辞書で取得 |
| `psu.read_info().power_w` | 出力電力（W）を取得 |

電流設定は定電圧動作時の電流制限値であり、常にその電流を流す設定ではありません。実測電流は負荷と動作モードに依存します。設定値がOVP/OCPを超える場合はライブラリが設定を拒否することがあります。

## 6. 基本制御

出力をOFFにしてから設定値を書き込み、出力ON後に1秒待って測定値を表示します。最後に出力OFFを試みます。

```python
from dp100 import DP100
import time

with DP100() as psu:
    try:
        psu.output(False)
        psu.apply(v=3.3, i=0.1)
        psu.output(True)
        time.sleep(1)
        print(psu.info())
    finally:
        psu.output(False)
```

## 7. 連続測定・CSV保存

設定はファイル冒頭で変更できます。

| 変数 | 初期値 | 意味 |
| --- | --- | --- |
| `VOLTAGE` | 3.3 | 設定電圧 [V] |
| `CURRENT` | 0.1 | 電流制限 [A] |
| `INTERVAL` | 0.5 | 測定後の待機時間 [s] |
| `DURATION` | 30 | 記録時間 [s] |
| `CSV_PATH` | `DP100_log.csv` | 保存先 |

`Time_s` は単調増加時計を用いた経過時間です。他の列は `psu.info()` の辞書に依存します。通信と保存に要する時間が加算されるため、厳密な0.5秒周期や60点の取得は保証しません。`flush()` により各行をPythonのバッファから書き出します。UTF-8 BOM付きCSVなのでExcelでも開きやすい形式です。

```python
from dp100 import DP100
import time
import csv

VOLTAGE = 3.3       # V
CURRENT = 0.1       # A
INTERVAL = 0.5      # s
DURATION = 30       # s
CSV_PATH = "DP100_log.csv"


def measure(psu, duration, interval, csv_path):
    start = time.monotonic()
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = None
        while True:
            elapsed = time.monotonic() - start
            if elapsed >= duration:
                break
            data = psu.info()
            row = {"Time_s": elapsed, **data}
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                writer.writeheader()
            writer.writerow(row)
            f.flush()
            print(row)
            time.sleep(interval)


def main():
    with DP100() as psu:
        try:
            psu.output(False)
            psu.apply(v=VOLTAGE, i=CURRENT)
            psu.output(True)
            time.sleep(1)
            measure(psu, DURATION, INTERVAL, CSV_PATH)
        finally:
            psu.output(False)


if __name__ == "__main__":
    main()
```

## 8. 電圧掃引

`np.linspace(2.7, 3.6, 10)` により両端を含む10点（0.1 V刻み）を生成します。各設定値で1秒待機して測定し、`Vset_V` と実測情報をCSVに保存します。待機時間はDUTの応答に応じて変更してください。出力は掃引中ONのままです。

```python
from dp100 import DP100
import numpy as np
import time
import csv

voltages = np.linspace(2.7, 3.6, 10)

with DP100() as psu:
    try:
        psu.output(False)
        psu.apply(v=2.7, i=0.1)
        psu.output(True)
        with open("VoltageSweep.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = None
            for voltage in voltages:
                psu.apply(v=float(voltage))
                time.sleep(1)
                row = {"Vset_V": voltage, **psu.info()}
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                    writer.writeheader()
                writer.writerow(row)
                f.flush()
                print(row)
    finally:
        psu.output(False)
```

## 9. エラー対処

| 症状 | 確認事項 |
| --- | --- |
| `ModuleNotFoundError: No module named 'dp100'` | 実行に使用するPythonで `python -m pip install dp100-cli` を実施 |
| HIDデバイスが見つからない | USBDモード、データ対応ケーブル、PCでのUSB認識、他アプリの占有を確認 |
| 設定変更が拒否される | 電圧・電流の設定可能範囲とOVP/OCPを確認 |
| 設定電圧まで上がらない | 入力電源の能力、負荷、電流制限、CV/CC状態を確認 |
| CSVが開けない | Excel等で開いたままになっていないか、保存先の権限を確認 |

## 10. 安全上の注意・制約

- 3.3 Vや100 mAはサンプル値であり、DUTの定格に合わせて変更すること。掃引上限3.6 Vが許容範囲内であることを確認すること。
- OVP/OCPは本体側で適切に設定し、接続前に設定値と無負荷出力を確認すること。
- `try/finally` は通常終了・例外・Ctrl+C時の出力OFFを試みるが、USB切断、プロセス強制終了、通信障害時にはOFFを保証できない。必要なら物理的な遮断手段を用意すること。
- DP100の内部測定値は低速の電源監視向け。高速過渡応答や雑音密度の測定には、別途オシロスコープやスペクトラムアナライザ等を使用すること。
- 収録コードは既存の3ファイルを変更せず掲載したもの。Pythonの構文確認は可能だが、実機通信・CSV列名・測定精度は未検証。

## 11. 参考資料

- [PyPI: dp100-cli](https://pypi.org/project/dp100-cli/) — インストール、API、対応環境
- [GitHub: AndySze/dp100-cli](https://github.com/AndySze/dp100-cli) — ソースコード、USB HIDプロトコル
- [DP100 Manipulator](https://www.weigu.lu/other_projects/python_coding/dp100_manipulator/index.html) — USB通信解析の参考資料

