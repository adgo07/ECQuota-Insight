# 上下文实验复现

从审计提交的仓库根目录运行。使用已安装本项目依赖的 Python 3.13、可创建工作树的 Git 和本机 llama.cpp b13043。Git 需配置提交者身份，以便生成精简上下文的提交。数据和日志写入新的 `--lab` 目录。

## 校验输入

| 输入 | 校验值 |
|---|---|
| 产品基线 Git commit | `fc462c74a155e5695da9169c704c36e11bbe9251` |
| A 的 Git tree | `90888d3faceb998d3c75766bd2726955bbaa569d` |
| C 的 Git tree | `664ccc87684044c9e751a4b6bfa365789da1b88a` |
| Qwen2.5-Coder-3B-Instruct Q4_K_M 的 SHA-256 | `724fb256bec1ff062b2f65e4569e871ad2e95ab2a3989723d1769c54294730b7` |
| `qwen2.5-coder-7b-instruct-q4_k_m-00001-of-00002.gguf` 的 SHA-256 | `89f120544682078148c5a86117de9af3a65c339111262f2d3ff01d80d48b14be` |
| `qwen2.5-coder-7b-instruct-q4_k_m-00002-of-00002.gguf` 的 SHA-256 | `0183b3c850cfa96c31082c3af0123115300d3f62798c4448fa8f57bd0eac05e0` |
| `probes.py` 的 SHA-256 | `f53c7d1751090875e116b0dd2b607dddfd02b6cb316e4e71166f8b1f3af10ab3` |

在 PowerShell 中将以下路径替换为本地实际位置。两份 7B 分片放在同一目录。探针的哈希按 Git blob 校验，避免工作树的换行转换干扰比较。

```powershell
$runnerPython = 'python'
$llamaServer = 'D:\models\llama.cpp\llama-server.exe'
$model3 = 'D:\models\qwen2.5-coder-3b-instruct-q4_k_m.gguf'
$model7First = 'D:\models\qwen2.5-coder-7b-instruct-q4_k_m-00001-of-00002.gguf'
$model7Second = 'D:\models\qwen2.5-coder-7b-instruct-q4_k_m-00002-of-00002.gguf'
$audit = 'audit/agent-context'
$probes = Join-Path $audit 'probes.py'
& $llamaServer --version
Get-FileHash -Algorithm SHA256 -LiteralPath $model3,$model7First,$model7Second
& $runnerPython -c "import hashlib, subprocess; print(hashlib.sha256(subprocess.check_output(['git', 'show', 'HEAD:audit/agent-context/probes.py'])).hexdigest())"
git show -s --format='%H %T' fc462c74a155e5695da9169c704c36e11bbe9251
```

## 重放分组

复现原分组时将 `$archiveMap` 指向留存的 `mapping.json`。原分组和起始提交如下。也可用这些条目重建该 JSON，根对象按试验编号索引，每个条目包含 `group` 和 `commit`。

| 编号 | `group` | `commit` |
|---|---|---|
| k31 | A | `fc462c74a155e5695da9169c704c36e11bbe9251` |
| m47 | A | `fc462c74a155e5695da9169c704c36e11bbe9251` |
| r59 | C | `c70a281ba5535906adf0af26850d7b3398086c5d` |
| v83 | C | `2b0cd22c634fc2203f33772534cbf5c427d7f545` |

```powershell
$archiveMap = 'D:\audit-archive\mapping.json'
$replayLab = 'work/context-lab-replay'
& $runnerPython -B (Join-Path $audit 'trial.py') setup --lab $replayLab --replay $archiveMap
foreach ($token in 'k31','m47','r59','v83') {
    git -C (Join-Path $replayLab $token) rev-parse HEAD 'HEAD^{tree}'
}
```

重放从基线重建同组 Git tree，并将本次 commit SHA 写入新的映射。重建 C 的提交时间和提交者会影响 commit SHA，核验内容时比较 Git tree。省略 `--replay` 可做一次新的随机分配。两个运行器都按映射在每组内以编号排序，再按种子 417、829 依次运行 A 和 C。原分配的顺序为 k31、r59、m47、v83。

## 运行与校核

在独立终端按需启动对应服务器。主实验命令列出已核实的启动参数。

```powershell
# 主实验
& $llamaServer -m $model3 -c 24576 -np 1 --threads 4 --host 127.0.0.1 --port 18731 --no-webui

# 补充实验
& $llamaServer -m $model7First -c 12288 -ngl 22 -np 1 --threads 4 --host 127.0.0.1 --port 18732
```

在执行终端运行相应脚本。再次运行同一实验时另建试验目录。两组均使用 temperature 0.3 和成对的种子，具体 HTTP 消息及响应保存在各自的 transcript 文件。

```powershell
& $runnerPython -B (Join-Path $audit 'run_trials.py') --lab $replayLab --endpoint 'http://127.0.0.1:18731/v1/chat/completions'
& $runnerPython -B (Join-Path $audit 'run_supplement.py') --lab $replayLab 'http://127.0.0.1:18732/v1/chat/completions'

# 示例，验证一个主实验工作树和一个补充实验工作树
foreach ($token in 'k31','supp-k31') {
    $checkout = Join-Path $replayLab $token
    & $runnerPython -m compileall -q (Join-Path $checkout 'src')
    if ($LASTEXITCODE -ne 0) { throw "编译失败：$token" }
    & $runnerPython -B $probes --repo $checkout
}
```

探针按预注册次序输出八项布尔结果。未实现分组功能的基线输出 `[false, true, false, true, true, true, true, false]`。将运行记录和判定分开保存，以便复核工作树、实际端点响应和探针输出。判分及剪枝依照[主实验预注册](preregistration.md)、[运行环境修订](amendment.md)和[补充实验预注册](supplement-prereg.md)。
