# 架构与开发

PBCIO 沿用 TSP 的前后端架构与扩展机制。改动从数据提供者、已有服务和页面入口开始，使用现有登记、路由和任务契约。

## 数据如何到达研究页面

1. 来源设置保存连接及凭据引用。各数据用途通过已有能力路由或研究来源规则选择提供者。
2. 提供者取数后，任务负责校验标识、日期、单位、币种、复权口径和数据范围。原 TSP 数据继续使用已有存储和索引；研究适配保留来源、快照及发布回执。
3. 数据通过校验后发布，页面和 AI 访问同一服务。版本变化时让使用该数据的缓存失效。
4. 调度、重试和恢复由后台处理。Mac 窗口与浏览器共用进程和数据根，应用分别保留产品版本、TSP 基线及构建身份。

## 扩展时先查契约

| 要改什么 | 从哪里读 |
| :--- | :--- |
| 上游分层、缓存、数据和任务规范 | [TSP 官方架构](https://tsp.shy313.com/architecture) · [仓库贡献指南](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/CONTRIBUTING.md) |
| 前端插槽与后端登记 | [二次开发指南](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/docs/secondary-development.md) |
| 来源卡片和详情 | [数据源设置扩展契约](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/docs/data-source-settings-contributions.md) |
| 来源适配与数据口径 | [数据源插件](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/docs/plugin-development.md) · [研究适配器](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/backend/app/data_providers/pbcio/README.md) |
| 标准数据与兼容迁移 | [PBCIO 数据架构](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/docs/pbcio-data-architecture.md) |
| 本机策略和模型接口 | [本机策略契约](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/backend/app/custom/pbcio_quant/README.md) |

新增数据集需要明确主键、日期角色、单位、币种、口径及修订。基金经理任期、收益率期限和基金持仓属于多维关系。迁移应先写兼容副本，逐值核对后再切读。技术文档会分别记录已有契约、待实现项和回读方式。

## 构建和验证

按[首次运行](./quick-start.md)准备前后端依赖。针对改动运行相应测试：

```bash
# 在 frontend 目录
pnpm exec vitest run
pnpm build

# 在 backend 目录
uv sync --frozen --extra dev
uv run --no-sync pytest tests -q
```

涉及数据更新、权限、重启或桌面一致性的变更，还需隔离实机验证并保留结果。提交前核对新增文件，公开测试使用合成样本。

桌面发布工作流读取 `PBCIO_VERSION`，默认只构建和验证。正式发布从 `main` 执行，所选平台全部通过测试后，再生成安装包清单、校验值与下载地址。当前仍含待核验的 Tivelo 发行组件，正式发布检查会阻止将此构建作为银行工作版本发行。系统内保留的 TSP 基线版本单独记录。

## 维护说明网站

Markdown 正文位于 `docs/guide/`。README 链接这些文件，站点从同一目录生成页面。站点依赖锁定在 `docs/pnpm-lock.yaml`。在源码根目录运行以下命令。

```bash
cd docs
pnpm install --frozen-lockfile
pnpm build
pnpm check
pnpm preview
```

预览地址为 [http://127.0.0.1:4173/pbcio-panel/](http://127.0.0.1:4173/pbcio-panel/)。新页面加入主导航或目录后，检查链接、标题锚点、移动端排版和搜索。GitHub Actions 为变更构建并检查站点。正式软件发布后，在 `main` 对应提交手动运行「PBCIO 说明网站」，勾选发布。工作流确认版本与正式标签指向同一提交，再向 GitHub Pages 上传静态产物。发布源选择 GitHub Actions。见 [GitHub Pages 官方说明](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)。
