# 踩坑实录 · PITFALLS

> 这份文档记录的是**我们真实踩过的坑**，不是"可能遇到的问题"清单。
> 每一条都可以直接对照你的现象定位。
>
> **怎么用**：先在末尾的 [`Quick self-check`](#quick-self-check) 里找到你的症状，
> 再跳到对应编号。每条都给出**报错原文**和**可复制的命令**。
>
> **约定**：
> * `$WORK` / `<workdir>` = 纯 ASCII 工作目录（Windows 默认 `C:\hardsub`，Linux/macOS 默认 `~/.hardsub`）
> * `$REPO` = `$WORK/video-subtitle-extractor`（OCR 引擎所在目录）
> * `$PY` = `$WORK/venv/Scripts/python.exe`（POSIX 下为 `$WORK/venv/bin/python`）
> * 报错信息一律保留英文原文，不做翻译。
>
> 真实背景：5 个 960×544 / 30fps 的中英双语硬字幕短片，总长约 19 分钟，
> 在**纯 CPU**（i5-14600K / 64GB / 无 NVIDIA 独显）的 Windows 上跑通。

---

## 目录

| # | 坑 | 症状关键词 |
|---|---|---|
| [1](#1-引擎-cli-缺-self) | 引擎 CLI 缺 `self` | `TypeError: manage_process() takes 1 positional argument` |
| [2](#2-paddlepaddle-331-在-cpu-上的-onednn-崩溃) | PaddlePaddle 3.3.1 oneDNN 崩溃 | `ConvertPirAttribute2RuntimeAttribute not support` |
| [3](#3-异常被吞掉导致假死) | 异常被吞掉 → 假死 | 进度条不动、`raw.txt` 0 字节 |
| [4](#4-stdin-的-bom-让视频读不出来) | stdin 的 BOM | `帧数：0.0  |  帧率：0.0` |
| [5](#5-路径不能含中文和空格) | 路径含中文/空格 | 各种"未知错误" |
| [6](#6-opencv-双包版本冲突) | OpenCV 双包冲突 | `cv2.__version__` 与预期不符 |
| [7](#7-github-网络与限流) | GitHub 网络与限流 | `Recv failure` / `403` |
| [8](#8-codeload-的-zip-没有-content-length) | 截断的 zip 伪装成功 | `End of Central Directory record could not be found` |
| [9](#9-paddleocr-模型名不匹配) | 模型名不匹配 | `AssertionError: Model name mismatch` |
| [10](#10-paddlex-启动联网自检) | PaddleX 联网自检 | `Checking connectivity to the model hosters` |
| [11](#11-spawn-子进程的导入路径) | spawn 子进程导入失败 | 子进程里 `ModuleNotFoundError: backend` |
| [12](#12-孤儿进程与看门狗) | 孤儿进程 | 多个高 CPU `python.exe` |

---

## 1. 引擎 CLI 缺 `self`

**症状**

引擎 CLI（`python backend/main.py`）在帧提取刚开始时立刻崩溃：

```
Traceback (most recent call last):
  File "backend/main.py", line 1114, in <module>
    se.run()
  File "backend/main.py", line 137, in run
    subtitle_ocr_process = self.start_subtitle_ocr_async()
  File "backend/main.py", line 1044, in start_subtitle_ocr_async
    self.manage_process(process.pid)
TypeError: SubtitleExtractor.manage_process() takes 1 positional argument but 2 were given
```

**根因**

在 `class SubtitleExtractor` 里，引擎把方法定义写成了**没有 `self`** 的普通函数：

```python
def manage_process(pid):
    pass
```

以绑定方法调用时，`self` 与 `pid` 会一起传进去，所以这个调用**永远不可能成功**。
GUI 路径不会走到这里，因此这个 bug 在引擎长期存活——**只有 CLI 是坏的**。

**解法**

改成带 `self` 的形式（方法体是 `pass`，属于行为等价的修复）：

```python
def manage_process(self, pid):
    pass
```

**可复制的命令**（幂等补丁，setup 时执行一次即可）

```powershell
$MainPy = Join-Path $REPO 'backend\main.py'
$src = Get-Content $MainPy -Raw -Encoding UTF8

# 只替换「类内、无 self」的那一处；已修补过则跳过
if ($src -match '(?m)^(\s*)def manage_process\(pid\):') {
    $src = $src -replace '(?m)^(\s*)def manage_process\(pid\):', '$1def manage_process(self, pid):'
    [System.IO.File]::WriteAllText($MainPy, $src, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "patched: manage_process(self, pid)"
} else {
    Write-Host "already patched or engine layer changed - skipped"
}
```

> **注意**：这是对引擎源码的修改。如果 `setup --force` 重新下载了引擎代码，补丁必须**重新应用**。
> 本项目把它放在 `hardsublib/engine.py` 的 setup 流程里，并且做成幂等的。

---

## 2. PaddlePaddle 3.3.1 在 CPU 上的 oneDNN 崩溃

**这是我们花时间最多的一个坑，也是最容易被误判成"模型坏了"的一个。**

**症状**

任何一次 OCR 调用都失败：

```
NotImplementedError: (Unimplemented) ConvertPirAttribute2RuntimeAttribute not support
[pir::ArrayAttribute<pir::DoubleAttribute>]
  (at ..\paddle\fluid\framework\new_executor\instruction\onednn\onednn_instruction.cc:118)
```

完整调用栈（节选，帮助确认是同一个坑）：

```
File ".../paddleocr/_pipelines/ocr.py", line 163, in __init__
File ".../paddlex/inference/pipelines/_parallel.py", line 139, in predict
File ".../paddlex/inference/pipelines/ocr/pipeline.py", line 357, in predict
    det_results = list(
File ".../paddlex/inference/models/text_detection/predictor.py", line 133, in process
    batch_preds = self.infer(x=x)
File ".../paddlex/inference/models/common/static_infer.py", line 261, in __call__
    self.predictor.run()
NotImplementedError: (Unimplemented) ConvertPirAttribute2RuntimeAttribute not support [...]
```

注意它挂在 **`text_detection`（检测）** 上，不是识别。

**根因**

PaddlePaddle 3.3.1 的新 PIR 执行器，在走 **oneDNN（MKLDNN）** 后端时，
无法把某个包含「双精度浮点数组」的算子属性 lowering 下去。

而 PaddleX 在 CPU 上**默认就开 MKLDNN**。见 `paddlex/inference/utils/pp_option.py`：

```python
def get_default_run_mode(model_name, device_type):
    if device_type != "cpu":
        return "paddle"
    if (ENABLE_MKLDNN_BYDEFAULT
        and is_mkldnn_available()
        and model_name not in MKLDNN_BLOCKLIST):
        return "mkldnn"        # ← CPU 上默认走这里
    else:
        return "paddle"
```

而 `ENABLE_MKLDNN_BYDEFAULT` 定义在 `paddlex/utils/flags.py`：

```python
ENABLE_MKLDNN_BYDEFAULT = get_flag_from_env_var(
    "PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", True)     # ← 默认 True，且可由环境变量覆盖
```

**解法**

关掉 MKLDNN。必须用 **`PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT`** 这个变量：

```bash
export PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False
```

```powershell
$env:PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT = "False"
```

> ⚠️ **`FLAGS_use_mkldnn=0` 是无效的。** 我们实测过：设了它，报错一模一样。
> 因为它影响不到 PaddleX 选择 run_mode 的那条路径。**别在它上面浪费时间。**
>
> 我们也试过给 `PaddleOCR(enable_mkldnn=False)` 传参——它不在 PaddleOCR 的公开参数面上
> （`PaddleOCR.__init__` 的参数里没有它），不可靠。

**代价**：关掉 MKLDNN 后 CPU 上大约慢 2–4 倍。可以接受：
在 20 线程的 i5-14600K 上，PP-OCRv5 mobile 模型对整帧 960×544 约 **1 秒/帧**。

**注意作用范围**：这个变量必须在 **PaddleX 被 import 之前**就设好，
而且要在**每一个**会跑 OCR 的进程里都设（子进程不继承你后来才设的变量）。
本项目的做法是在 `hardsublib/env.py` 里统一注入给所有子进程。

**验证修复是否生效**（应该能跑出文本，而不是抛异常）：

```powershell
$env:PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT = "False"
$env:PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK = "True"
$env:PYTHONPATH = $REPO
& $PY -c @"
import sys; sys.path.insert(0, r'$REPO')
import cv2
from backend.tools.ocr import OcrRecogniser
r = OcrRecogniser()
img = cv2.imread(r'$WORK\output\1\RGBImages\0001.jpeg') if False else None
import glob
f = sorted(glob.glob(r'$WORK\output\1\RGBImages\*.jpeg'))[0]
box, res = r.predict(cv2.imread(f))
print('OK', [t for t, _ in res])
"@
```

---

## 3. 异常被吞掉导致"假死"

**这是最具欺骗性的一个现象：看起来像"跑得慢"，实际上第一帧就崩了。**

**症状**

* 进度条推进到某个百分比（例如 `25%`）后**再也不动**。
* 主进程 `python.exe` 一直活着，但 **CPU 时间几乎不涨**（例如 9 分钟只累计了 8 秒 CPU）。
* 第二个 `python.exe` 占着约 500MB 内存，同样几乎不吃 CPU。
* 控制台**没有任何报错**。

**根因**

两个引擎设计缺陷叠加：

1. `backend/tools/subtitle_ocr.py` 的消费者循环把异常吞掉了：

```python
try:
    while True:
        frame_no, frame, dt_box, rec_res = ocr_queue.get(block=True)
        ...
        extract_subtitles(...)
        ...
except Exception as e:
    print(e)                 # ← 打在子进程 stdout 上，父进程根本看不到
    progress_queue.put(-1)
    break                    # ← 循环退出，但下面生产者线程还在
```

于是第 2 节那个 oneDNN 异常发生时，消费者**静默退出**。

2. 同一进程里的 `subtitle_extract_handler` 会 `join()` 生产者线程，
   而生产者**阻塞在 `ocr_queue.put(...)`** 上——队列容量只有 20，消费者没了，队列满了就永久阻塞：

```python
p = Process(target=subtitle_extract_handler, ...)   # 子进程永远不退出
...
subtitle_ocr_process.join()                          # ← 父进程永远等在这里
```

**净效果：一个异常变成了无限挂起，而且真实报错信息不可见。**

**排查方法**（照这个顺序看，30 秒内能确诊）

```powershell
# ① 看 CPU 时间，不要看墙钟时间。CPU 几乎不涨 = 死锁，不是慢。
Get-Process python -ErrorAction SilentlyContinue |
    Select-Object Id, CPU, @{n='WS_MB';e={[int]($_.WorkingSet64/1MB)}}, StartTime

# ② 看 raw.txt 是不是 0 字节。这是最直接的证据：
#    消费者一旦 break，finally 会写出 raw.txt；0 字节 = 一帧都没成功识别过。
Get-ChildItem "$WORK\output\*\subtitle\raw.txt" |
    Select-Object FullName, Length, LastWriteTime

# ③ 看日志里有没有那行被吞掉的异常
Select-String -Path "$WORK\cache\*.err.txt" -Pattern 'Error|Exception|NotImplementedError'
```

**防御（必须做，不能只靠"等"）**

* 给**每个视频**单独的墙钟预算（本项目 `extract --timeout`，默认 1800 秒）。
* 超时后杀**整棵进程树**——只杀父进程会留下孤儿子进程继续占 CPU：

```powershell
taskkill /PID $pid /T /F
```

* 把子进程的 stdout / stderr **落盘**，失败时打印尾部若干行。
* **按视频隔离**：一个视频挂掉不能拖垮整批。

**可复制的最小看门狗模板**

```powershell
$env:PYTHONPATH = $REPO
$env:PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT   = "False"
$env:PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK = "True"

$stdin = Join-Path $WORK "cache\stdin_1.txt"
$log   = Join-Path $WORK "cache\log_1.txt"
$err   = Join-Path $WORK "cache\log_1.err.txt"
New-Item -ItemType Directory -Force (Split-Path $stdin) | Out-Null

# 见第 4 节：必须是无 BOM 的 UTF-8
[System.IO.File]::WriteAllText($stdin, "$WORK\work\1.mp4`n445 544 0 960`n",
    (New-Object System.Text.UTF8Encoding($false)))

Set-Location $REPO
$p = Start-Process -FilePath "cmd.exe" `
     -ArgumentList "/c `"`"$PY`" backend\main.py < `"$stdin`"`"" `
     -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError $err

if (-not $p.WaitForExit(1800 * 1000)) {
    Write-Warning "timeout, killing process tree"
    taskkill /PID $p.Id /T /F
    Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}
```

---

## 4. stdin 的 BOM 让视频读不出来

**症状**

提取器正常启动、打印横幅，然后：

```
  识别字幕语言：ch  |  识别模式：fast
  帧数：0.0  |  帧率：0.0
```

`cv2.VideoCapture` 报告 **0 帧、0 fps**。后续阶段还会因为 `frame_height = 0` 而除零。

**这个症状极易被误判成"视频文件损坏了"**——我们就是这么怀疑过的。其实文件完好。

**根因**

引擎 CLI 用 `input()` 收参数：

```python
video_path = input(f"{tr['Main']['InputVideo']}").strip()
y_min, y_max, x_min, x_max = map(int, input(...).split())
```

如果 stdin 以 UTF-8 BOM 开头，`input()` 返回的是：

```python
'\ufeffC:\\vse\\work\\1.mp4'
```

`strip()` **不会**去掉 `\ufeff`（它不是空白字符）。
`cv2.VideoCapture` 打开一个首字符是 U+FEFF 的路径会失败——**而且是静默失败**。

**复现（值得亲手跑一次，能省几小时）**

```python
>>> repr(input())
'\ufeffC:\\vse\\work\\1.mp4'
>>> cap = cv2.VideoCapture('\ufeffC:\\vse\\work\\1.mp4')
>>> cap.isOpened(), cap.get(cv2.CAP_PROP_FRAME_COUNT)
(False, 0.0)
```

**为什么 PowerShell 管道会带 BOM**

Windows PowerShell 5.1 往原生进程 stdin 写数据时用的是 `$OutputEncoding`，
它**不是**无 BOM 的 UTF-8：

```powershell
# ❌ 会带上 BOM
"$WORK\work\1.mp4`n445 544 0 960`n" | & $PY backend\main.py
```

**解法一（推荐）：写无 BOM 文件 + 重定向**

```powershell
$stdin = Join-Path $WORK "cache\stdin_1.txt"
[System.IO.File]::WriteAllText($stdin, "$WORK\work\1.mp4`n445 544 0 960`n",
    (New-Object System.Text.UTF8Encoding($false)))     # ← $false = 不带 BOM
cmd /c "`"$PY`" backend\main.py < `"$stdin`""
```

> 特别注意：Windows PowerShell 5.1 的 `Out-File -Encoding utf8` **会写 BOM**，不要用它。
> Python 侧则相反：`open(..., encoding='utf-8')` 默认不写 BOM，是安全的；
> 千万别用 `encoding='utf-8-sig'`。

**解法二：强制管道编码**

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
"$WORK\work\1.mp4`n445 544 0 960`n" | & $PY backend\main.py
```

**解法三：干脆不用 stdin**

由 Python 自己构造 stdin 并控制编码（本项目 `hardsublib/extract.py` 就是这么做的）：

```python
subprocess.run([sys.executable, "backend/main.py"],
               cwd=repo, input=text.encode("utf-8"),   # ← 不是 utf-8-sig
               env=env, capture_output=True)
```

---

## 5. 路径不能含中文和空格

**症状**

各种**说不清原因**的失败，而且不会明确报错。我们遇到和听说过的表现包括：

* 视频"能打开"但帧数、帧率读成 0
* 模型加载失败，只打印一行看不懂的日志
* 输出文件写了一半
* 中间产物目录建在奇怪的位置

引擎 README 自己有明确警告：

> 视频以及程序路径请**不要带中文和空格**，否则可能出现未知错误！！！

**根因**

引擎内部对路径的处理（拼接、传给 VideoSubFinder 子进程、写 `config/config.json`）
没有做非 ASCII / 空格的安全处理。这是个**已知且不会修**的限制。

**解法**

不要对抗它。把所有**引擎要碰的东西**都放进一个纯 ASCII 工作目录：

| 内容 | 位置 |
|---|---|
| 引擎源码 | `$WORK/video-subtitle-extractor` |
| Python 虚拟环境 | `$WORK/venv` |
| 待处理视频 | `$WORK/work` |
| 中间产物 | `$WORK/output` |
| 日志 | `$WORK/cache` |

**非 ASCII 视频怎么办**：透明地复制进工作区再处理，结果再复制回去。
本项目的 `hardsublib/paths.py` 负责这件事，并且在入口就**校验并拒绝**非法工作目录。

**校验命令**

```powershell
# 检查路径是否含非 ASCII 或空格
$p = $WORK
if ($p -match '[^\x00-\x7F]') { Write-Warning "含非 ASCII 字符: $p" }
if ($p -match '\s')           { Write-Warning "含空格: $p" }
```

**另一个相关的坑：引擎的 config 路径是相对路径**

`backend/config.py` 里：

```python
CONFIG_FILE = 'config/config.json'      # ← 相对路径
config = Config()
qconfig.load(CONFIG_FILE, config)
```

它是相对**当前工作目录**解析的，不是相对包目录。
所以必须 **`cwd=$REPO`** 启动引擎 CLI，否则配置会被静默忽略、
甚至在一个意外的地方新建一份 `config/config.json`。

---

## 6. OpenCV 双包版本冲突

**症状**

`cv2.__version__` 与预期不符，`cv2` 的行为诡异（例如 FFmpeg 后端能力与版本对不上）。

**根因**

`opencv-python` 与 `opencv-contrib-python` **都会提供 `cv2` 模块**，
同时装在一个环境里会互相覆盖文件。我们那次环境里同时存在：

```
opencv-contrib-python      4.10.0.84
opencv-python              4.14.0.94
```

而实际 import 到的 `cv2.__version__` 是 `4.10.0`。

**解法**

只留一个。引擎 pin 的是 `opencv-python~=4.11`，跟它保持一致：

```bash
pip uninstall -y opencv-contrib-python opencv-python
pip install "opencv-python~=4.11"
```

**⚠️ 诚实说明：这个坑当时并不是我们 `帧数=0` 的真正原因。**

我们一度怀疑是双包冲突导致 `VideoCapture` 不工作。**最后定位到的是第 4 节的 BOM 问题**——
`cv2` 本身完全正常（单独测同一个 mp4，能读出 `frames=6249, fps=30, 960x544`）。

把它写在这里，是因为**双包共存本身是真实隐患**，值得避免；
但**不要**把它当成"视频读不出来"的必然原因去排查。先查 BOM。

顺带一提：`imageio-ffmpeg` 自带的那个 ffmpeg 二进制和 `cv2` 自带的 FFmpeg **不冲突**，
用它来抽帧是很省事的零安装方案。

---

## 7. GitHub 网络与限流

**症状**

三种，都会遇到：

```
# ① git clone 被重置
fatal: unable to access 'https://github.com/.../video-subtitle-extractor.git/':
Recv failure: Connection was reset

# ② PowerShell 的 Invoke-* 拿到 403，但同一个 URL 用 curl 正常
ERR: 远程服务器返回错误: (403) 已禁止。
HTTP: 403

# ③ 匿名 API 限流，导致列不出文件树
HTTP Error 403: rate limit exceeded
```

**根因**

* ① `git://` / https 的 git 传输在这个网络下会被 reset。
* ② PowerShell 的 `Invoke-WebRequest` / `Invoke-RestMethod` 在这个环境下访问 `api.github.com` 被挡，
  而 `curl.exe`（Windows 10+ 自带）带同样 header 却能拿到 200。**这是个环境特性，不是我们代码的问题。**
* ③ GitHub 匿名 API 配额是 **60 次/小时**。我们用 API 递归列仓库文件树，很快就撞上了。

**解法**

* **用 `curl.exe` 代替 `Invoke-*`**：

```powershell
$raw = curl.exe -s -m 30 -H "Accept: application/vnd.github+json" -H "User-Agent: dsh-agent" `
       "https://api.github.com/repos/$Owner/$Repo/git/trees/$Branch?recursive=1"
$tree = $raw | ConvertFrom-Json
```

* **不要每次运行都去列文件树**。要么缓存一次，要么（更好）**内置一份文件清单**：
  路径 + 期望字节数。这样 setup 是确定性的，而且**每个文件都能校验**。
  清单还有一个好处：可以只下载真正需要的部分。

* **准备多个镜像前缀兜底**（按顺序试）：

```powershell
$mirrors = @(
  "https://raw.githubusercontent.com/{0}/{1}/{2}",            # 官方的 raw，按文件下载很稳
  "https://ghfast.top/https://github.com/{0}/{1}/archive/refs/heads/{2}.zip",
  "https://ghproxy.net/https://github.com/{0}/{1}/archive/refs/heads/{2}.zip",
  "https://gh-proxy.com/https://github.com/{0}/{1}/archive/refs/heads/{2}.zip"
)
```

* **优先按文件下载而不是下整包**（见第 8 节）。

**可复制：带字节数校验的按文件下载**

```python
# 每个文件单独下载并校验大小；失败重试；支持断点续传（跳过已正确的文件）
def fetch(path, expect_bytes, dest_root):
    dst = os.path.join(dest_root, path.replace('/', os.sep))
    if os.path.exists(dst) and os.path.getsize(dst) == expect_bytes:
        return 'skip'                                  # 已存在且大小正确
    url = f'https://raw.githubusercontent.com/{OWNER}/{REPO}/{BRANCH}/{path}'
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'hardsub'})
            with urllib.request.urlopen(req, timeout=240) as r:
                data = r.read()
            if len(data) != expect_bytes:
                raise IOError(f'got {len(data)} expected {expect_bytes}')
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + '.part'
            with open(tmp, 'wb') as f:
                f.write(data)
            os.replace(tmp, dst)
            return 'ok'
        except Exception:
            time.sleep(2 + attempt * 4)
    return 'FAIL'
```

> 实测效果：**只下运行所需的 88 个文件，219.5 MB，70 秒，0 失败**，
> 对比下载整包（约 1 GB，且见第 8 节）要可靠得多。

---

## 8. codeload 的 zip 没有 Content-Length

**症状**

下载"看起来成功了"（文件有 185 MB，很长一段时间没报错），但解压时：

```
End of Central Directory record could not be found.
```

用 .NET 打开也一样：

```
New-Object : Exception calling ".ctor" with "3" argument(s):
"End of Central Directory record could not be found."
```

**根因**

* `codeload.github.com` 提供的仓库压缩包是 **chunked transfer encoding**，
  **没有 `Content-Length`**，所以无法用"大小对不对"判断完整性。
* 我们的第一次下载被 120 秒的超时**中途掐断**，留下一个大小看起来很合理的残包。
* 随后 `curl -C -` 续传**报告成功，但文件字节数一模一样**——服务端没有真正处理 Range 请求。
  也就是说：**它骗过了我们。**

**解法**

1. **永远不要只信文件大小**。要么校验压缩包本身，要么按文件清单下载（第 7 节）。

```powershell
# 校验 zip 是否完整（能打开、能列出条目）
Add-Type -AssemblyName System.IO.Compression.FileSystem
try {
    $z = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
    "zip ok, entries = $($z.Entries.Count)"
    $z.Dispose()
} catch { "zip BAD: $($_.Exception.Message)" }
```

```python
import zipfile
try:
    with zipfile.ZipFile(path) as z:
        print("zip ok,", len(z.namelist()), "entries")
except zipfile.BadZipFile as e:
    print("zip BAD:", e)
```

2. 下载**放到后台任务**里跑，不要用激进的超时。

**⚠️ 附带的 PowerShell 陷阱（我们因此误判过一次"下载成功"）**

不要在函数里**同时** `Write-Output` 诊断字符串和 `return $true/$false`——
返回值会变成**数组**，而 PowerShell 里**非空数组恒为真**：

```powershell
function Test-Zip($p) {
    try   { $n = 1; Write-Output "  [zip ok] $n entries"; return $true }
    catch { Write-Output "  [zip bad] $($_.Exception.Message)"; return $false }
}
if (Test-Zip $zip) { ... }     # ← 恒为真！数组 @("  [zip bad] ...", $false) 也是真值
```

我们就这样对着一个**损坏的 zip** 打印了「方案1 成功」，然后在解压时才炸。

修法（任选其一）：

```powershell
# 写法 A：诊断信息走 Write-Host（不进输出流）
function Test-Zip($p) {
    try   { $z=[IO.Compression.ZipFile]::OpenRead($p); $n=$z.Entries.Count; $z.Dispose()
            Write-Host "  [zip ok] $n entries"; return $true }
    catch { Write-Host "  [zip bad] $($_.Exception.Message)"; return $false }
}

# 写法 B：用逗号抑制数组展开
return ,$false
```

---

## 9. PaddleOCR 模型名不匹配

**症状**

自己写代码加载本地模型目录时：

```
AssertionError: Model name mismatch，please input the correct model dir.
  File ".../paddlex/inference/models/__init__.py", line 78, in create_predictor
    model_name == config["Global"]["model_name"]
```

**根因**

PaddleX 会拿你给的目录和模型 `inference.yml` 里的 `Global.model_name` 做校验。
**只传目录、不传名字**就会挂。

**解法**

从模型的 `inference.yml` 里读出 `model_name`，和目录一起传：

```python
import os, yaml   # 或手工逐行解析，避免额外依赖
from paddleocr import PaddleOCR

def read_model_name(model_dir):
    yml = os.path.join(model_dir, 'inference.yml')
    if not os.path.exists(yml):
        return None
    text = open(yml, encoding='utf-8').read()
    # 简单起见逐行找 Global 段里的 model_name
    in_global = False
    for line in text.splitlines():
        s = line.strip()
        if s == 'Global:':
            in_global = True
            continue
        if in_global and s.startswith('model_name:'):
            return s.split(':', 1)[1].strip().strip('"').strip("'")
    return None

kwargs = dict(
    text_detection_model_dir = DET_DIR,
    text_recognition_model_dir = REC_DIR,
    use_doc_orientation_classify = False,
    use_doc_unwarping = False,
    use_textline_orientation = False,
    text_rec_score_thresh = 0,
    device = 'cpu',
)
if (n := read_model_name(DET_DIR)): kwargs['text_detection_model_name'] = n
if (n := read_model_name(REC_DIR)): kwargs['text_recognition_model_name'] = n

ocr = PaddleOCR(**kwargs)
```

> **更省事的做法**：不要自己构造 `PaddleOCR`，直接复用引擎已经封装好的
> `backend/tools/ocr.py::OcrRecogniser`——它把这些都处理好了。
> 本项目的 `area` 测量需要自己起 OCR 时才自己构造，所以踩到了这个坑。

---

## 10. PaddleX 启动联网自检

**症状**

进程起来后先卡一段时间，打印：

```
Checking connectivity to the model hosters, this may take a while.
To bypass this check, set `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` to `True`.
```

网络不通的环境下可能卡很久甚至直接失败。

**根因**

PaddleX 启动时会去探测模型托管站点。**即使你完全用本地模型目录，它也会探测。**

**解法**

```bash
export PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
```

```powershell
$env:PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK = "True"
```

设了之后日志变成：

```
Connectivity check to the model hoster has been skipped because
`PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK` is enabled.
```

**这是纯收益的一个开关，建议无条件打开**（我们用本地 PP-OCRv5 模型，根本不需要联网）。

---

## 11. spawn 子进程的导入路径

**症状**

子进程（`multiprocessing` spawn 出来的 OCR worker）里：

```
ModuleNotFoundError: No module named 'backend'
```

或者更隐蔽的：子进程什么都没干就退了，父进程在 `join()` 上等（回到第 3 节）。

**根因**

引擎 `backend/main.py` 里：

```python
sys.path.insert(0, os.path.dirname(__file__))   # ← 插入的是 backend/ 本身
from backend.config import *
```

以 `python backend/main.py` 启动时，`sys.path[0]` 是**脚本所在目录**（`backend/`），
**不是仓库根**。父进程能 import 成功，是因为还有别的路径兜着；
但 `multiprocessing.set_start_method("spawn")` 的子进程会**重新 import 入口模块**，
它的 `sys.path` 里没有仓库根，于是 `import backend.*` 失败。

**解法**

显式设置 `PYTHONPATH` 指向**仓库根**（不是 `backend/`）：

```powershell
$env:PYTHONPATH = $REPO      # $REPO = <workdir>/video-subtitle-extractor
```

这样父进程和所有 spawn 出来的子进程都能 import 到 `backend` 包。

**顺带两个相关的点**

* `multiprocessing.set_start_method("spawn")` 下，子进程会重新执行入口模块。
  引擎的 `if __name__ == '__main__':` 保护是有的，所以 spawn 的子进程不会
  再去跑那段交互式 `input()`——这一点是安全的。
* 如果你把管道接到子进程 stdout，注意 `subprocess` 在 Windows 上
  不支持行缓冲，会出现 `RuntimeWarning: line buffering (buffering=1) isn't supported in binary mode`。
  这**只是警告**，不是错误，不要被它带偏。

---

## 12. 孤儿进程与看门狗

**症状**

跑崩几次之后，系统里堆着一批 `python.exe`，每个都占着几百 MB 内存和可观的 CPU：

```
  62228 cpu=       0s ws=  20MB
  56484 cpu=   1,156s ws= 583MB
  29536 cpu=     529s ws= 596MB
  46260 cpu=     515s ws= 614MB
  62032 cpu=     532s ws= 592MB
  44260 cpu=     520s ws= 597MB
```

它们会**抢 CPU、拖慢后续所有任务**，而且因为是孤儿，不会自己退出。

**根因**

* 第 3 节的"假死"状态下，子进程虽然不干活但也不会退出。
* 父进程被强杀（`Stop-Process`）时，**不会**连带杀掉它 spawn 出来的子进程。
* VideoSubFinder（引擎调用的外部 exe）也可能被留下。

**解法**

1. **杀进程树，不是杀进程**：

```powershell
taskkill /PID $pid /T /F          # /T = 连同子进程
```

2. **定期清理**（一条视频跑完/超时后都可以执行）：

```powershell
Get-Process python, VideoSubFinderWXW -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
```

3. **进程组**：POSIX 下用 `start_new_session=True`（或 `preexec_fn=os.setsid`），
   超时时对进程组发信号，避免只杀到父进程：

```python
p = subprocess.Popen(cmd, start_new_session=True, stdout=..., stderr=...)
# 超时
os.killpg(os.getpgid(p.pid), signal.SIGKILL)
```

Windows 下对应的做法是创建时带 `CREATE_NEW_PROCESS_GROUP`，
然后用 `taskkill /T` 收尾。

4. **统计 CPU 时间**是判断"有没有孤儿在空转"的最快手段：

```powershell
Get-Process python -ErrorAction SilentlyContinue |
    Select-Object Id, CPU, @{n='WS_MB';e={[int]($_.WorkingSet64/1MB)}}, StartTime |
    Sort-Object StartTime
```

**注意**：同一时间**应该只有 1 个父进程 + 1 个 OCR 子进程**（外加零星的短命进程）。
如果你看到 5 个都占着 500MB 且 CPU 时间很高，那就是历史遗留的孤儿，清掉即可。

---

## Quick self-check

按**从上到下**的顺序判断；命中第一条就停。

| 你看到的 | 最可能是什么 | 去看 |
|---|---|---|
| 日志里 `帧数：0.0` 或 `帧率：0.0` | **stdin 带了 UTF-8 BOM**（不是视频坏了！） | [第 4 节](#4-stdin-的-bom-让视频读不出来) |
| `TypeError: ... manage_process() takes 1 positional argument but 2 were given` | 引擎 CLI 缺 `self` 的 bug | [第 1 节](#1-引擎-cli-缺-self) |
| `NotImplementedError: ... ConvertPirAttribute2RuntimeAttribute not support` | PaddlePaddle 3.3.1 的 oneDNN 崩溃 | [第 2 节](#2-paddlepaddle-331-在-cpu-上的-onednn-崩溃) |
| 进度条**不动**、控制台**无报错**、`raw.txt` 是 **0 字节** | 异常被吞 + 队列阻塞造成的假死 | [第 3 节](#3-异常被吞掉导致假死) |
| 进程活着但 **CPU 时间几乎不涨** | 同上（这就是判据） | [第 3 节](#3-异常被吞掉导致假死) |
| 一堆高 CPU 的 `python.exe` 清不掉 | 孤儿进程，需要 `/T` 杀进程树 | [第 12 节](#12-孤儿进程与看门狗) |
| `AssertionError: Model name mismatch` | 只传了模型目录，没传模型名 | [第 9 节](#9-paddleocr-模型名不匹配) |
| 启动后卡在 `Checking connectivity to the model hosters` | PaddleX 联网自检 | [第 10 节](#10-paddlex-启动联网自检) |
| 子进程 `ModuleNotFoundError: No module named 'backend'` | 没设 `PYTHONPATH=<仓库根>` | [第 11 节](#11-spawn-子进程的导入路径) |
| 各种说不清的失败，且路径里有中文或空格 | 引擎不支持非 ASCII 路径 | [第 5 节](#5-路径不能含中文和空格) |
| 配置项不生效 / 冒出意外的 `config/config.json` | 引擎配置是**相对 CWD** 的 | [第 5 节](#5-路径不能含中文和空格) |
| `End of Central Directory record could not be found` | 是 chunked 传输 + 截断，没法用大小判断 | [第 8 节](#8-codeload-的-zip-没有-content-length) |
| `git clone` 报 `Recv failure: Connection was reset` | 网络/镜像问题 | [第 7 节](#7-github-网络与限流) |
| `Invoke-RestMethod` 拿 403，但 `curl.exe` 正常 | 环境特性，换 curl | [第 7 节](#7-github-网络与限流) |
| `HTTP Error 403: rate limit exceeded` | 匿名 GitHub API 60 次/小时 | [第 7 节](#7-github-网络与限流) |
| `cv2.__version__` 和预期不一致 | 双包装在一个环境里 | [第 6 节](#6-opencv-双包版本冲突) |

### 三条一句话经验

1. **看 CPU 时间，不要看墙钟时间。** CPU 不涨就是死锁，不是慢。（[第 3 节](#3-异常被吞掉导致假死)）
2. **`帧数=0` 先查 BOM，不要先怀疑视频。**（[第 4 节](#4-stdin-的-bom-让视频读不出来)）
3. **杀进程要 `/T`。** 只杀父进程会留下一屋子孤儿。（[第 12 节](#12-孤儿进程与看门狗)）

### 一条 PowerShell 经验

诊断字符串**不要**和返回值混在同一个输出流里，否则 `if (函数)` 恒为真。
（[第 8 节](#8-codeload-的-zip-没有-content-length)）
