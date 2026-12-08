# 安装与首次运行

首次运行先确认代码版本和数据目录，再启动工具、配置来源并同步第一批历史。正式版本安装包见[版本与下载](./releases.md)；未发布时可按下列源码步骤验证。使用前请按实际用途核对[许可与数据权益](./licenses.md)。

## 1. 准备环境与代码

源码运行需要 Python 3.11 或以上、Node.js 20 或以上、uv 和 pnpm 9。依赖说明见 [uv 安装](https://docs.astral.sh/uv/getting-started/installation/)和 [pnpm 安装](https://pnpm.io/installation)。

```bash
git clone --branch custom/quant-workbench https://github.com/cliubg/pbcio-panel.git
cd pbcio-panel
git rev-parse --short HEAD
cat PBCIO_VERSION
```

Git 克隆遇到网络错误时，可[下载同一开发分支的源码 ZIP](https://codeload.github.com/cliubg/pbcio-panel/zip/refs/heads/custom/quant-workbench)。解压后从第 2 步开始，根目录的 `PBCIO_VERSION` 可用来核对版本。

正式版发布后，可在[本仓库 Releases](https://github.com/cliubg/pbcio-panel/releases)选择经验证的版本。不要从上游 TSP 的下载地址安装后期待出现 PBCIO 定制功能。

## 2. 安装依赖并构建界面

在仓库目录依次运行：

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm build
cd ../backend
uv sync --frozen --no-default-groups
```

后端托管刚构建的界面，浏览器只需访问一个地址。这里从锁文件安装工作台依赖，密钥在启动后按来源配置。macOS 候选镜像可按[构建和验证](./development.md#构建和验证)从同一源码生成。

## 3. 指定独立数据目录并启动

macOS 或 Linux 在 `backend` 目录运行：

```bash
DATA_DIR="$HOME/pbcio-data" uv run --no-sync python -m uvicorn app.main:app --host 127.0.0.1 --port 3018
```

Windows PowerShell 在 `backend` 目录运行：

```powershell
$env:DATA_DIR = Join-Path $env:USERPROFILE 'pbcio-data'
uv run --no-sync python -m uvicorn app.main:app --host 127.0.0.1 --port 3018
```

打开 [http://127.0.0.1:3018](http://127.0.0.1:3018)。终端关闭前按 Ctrl-C 可结束此次源码服务。端口已占用时先核对已有实例；改用空闲端口即可，避免结束正在使用的工具。开发调试的前后端双端口方式见[运行配置](./configuration.md)。

空数据目录会打开首次配置向导。阅读使用须知及各组件许可后，点击「我已了解，继续」。如果先体验下方美国国债示例，在下一步点「稍后再说」，然后从总览进入数据源设置。

已有桌面版的用户先到「设置 → 关于」核对实际后台和数据根，再决定是否升级。不要用空目录覆盖已有目录。桌面与浏览器共用的步骤见[升级、备份与恢复](./maintenance.md)。

## 4. 配置来源并看到第一批结果

1. 打开「设置 → 数据源」。首次体验可选「美国财政部」，启用后点击「保存配置」，再点击「测试连接」。该来源取这段数据无需 Key。
2. 在「同步数据」选择「债券收益率」，指定代码 `UST.US`，勾选「补齐指定历史区间」，填入 `2026-12-01` 至 `2026-12-03`。提交后检查结果。这段示例应包含三个观察日的收益率曲线。数据来自[美国财政部每日国债平价收益率](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView)。
3. 数据发布后点「套用」，选债券收益率和 `UST.US`，预览并确认。已有可用历史的来源，也可以直接从这一步开始。
4. 到「资产研究 → 债券」选美国国债，查看同一日期区间及十年期，核对来源和图表。确认结果后，可按需要设置日常更新计划。

连接测试只验证一个有限请求，不会自动发布全市场数据。空数据目录首次显示暂无历史是正常状态；完整操作见[配置与管理数据源](./data-sources.md)。

## 5. 验证运行的是预期系统

「设置 → 关于」应显示产品版本、上游基线和构建信息。也可以打开 [运行身份接口](http://127.0.0.1:3018/api/custom/pbcio/runtime)核对。浏览器刷新后应仍能看到刚保存的配置和已同步历史。

安装遇到问题时，先保留终端错误和所用版本，再按[常见问题](./faq.md)排查。公开提问前隐藏 Key、账户、实际持仓和私有路径。
