# KindleHelper · KPW3 漫画清洗与 QQ 邮箱推送助手

专为 **Kindle Paperwhite 3（6 寸 1072×1448 墨水屏）** 及多款 Kindle 设备打造的本地漫画清洗、封面保护、Send-to-Kindle 合规 EPUB 3.0 / 瘦身 PDF 打包与 QQ 邮箱直推桌面应用，采用标准 **DDD 四层架构（Domain / Application / Infrastructure / Interfaces）**。

> 📖 **完整使用手册**：请阅读 [**USER_MANUAL.md**](USER_MANUAL.md)（包含 QQ 邮箱授权码与亚马逊白名单配置、参数详解、封面与删页教程、网页传书指南及完整 FAQ 排障）。

## 核心能力

- **杂乱文件深度清洗**：支持 `ZIP / CBZ / RAR / CBR / 7Z / CB7 / TAR / PDF / 散图 / 嵌套压缩包`；基于魔数识别伪装后缀，自动修复 GBK/Shift-JIS 中文压缩包乱码，剔除 `__MACOSX`、`Thumbs.db`、`.txt/.url` 等垃圾文件，并按中英文自然序 + 封面/封底优先级准确排页。
- **第 1 张图彩图封面保护 & 灵活换封面**：默认将压缩包/文件夹首张图保留为完整 3 通道彩图 RGB 封面（不拆分、不暴力切边、自适应瘦身免降分辨率、小图自动补足尺寸）；界面支持悬停一键「设为封面」或直接「更换封面」。
- **KPW3 墨水屏专属优化**：透明 PNG 垫白底、智能切白边、日漫跨页自动拆分（RTL/LTR）、长条漫空白缝隙切页、16 级灰度 + 对比度/锐化增强 + 低内存 Baseline JPEG。
- **合规 EPUB 3.0 与整本不分卷**：生成纯净流式 **EPUB 3.0**（标准 `nav.xhtml` + 双封面声明 `properties="cover-image"` & `<meta name="cover">` + `toc.ncx`），默认整本不分卷自适应压图（≤ 26 MB，安全低于 AWS SES 40 MB MIME 上限），也支持切换为 **KPW3 300-DPI 瘦身 PDF** 或按体积分卷。
- **安全免密直推**：无需亚马逊账号密码，QQ/163/Gmail SMTP 授权码经 Windows DPAPI 本机加密存储，内置「测试登录」「发 1 页测试书」与启动 6 项环境自检。

## DDD 架构目录

```text
kindle_helper/
├── domain/          # 纯领域层（零框架/I/O 依赖）：MangaJob 聚合根、值对象、自然排序/命名/分卷领域服务、7 个端口 Protocol
├── application/     # 应用层（仅依赖 Domain）：MangaJob / Delivery / System 用例服务与命令 DTO
├── infrastructure/  # 基础设施层：DPAPI + JSON 仓储、文件系统任务仓储、归档/PDF 清洗、Pillow 优化、EPUB 3.0/PDF 打包、SMTP 网关、系统预检
└── interfaces/      # 接口层：AppContainer 组合根 + FastAPI HTTP 路由与前后端静态资源（web/）
```

## 快速启动与打包

- **开发模式**：双击 `start.bat` 或运行 `.venv\Scripts\python.exe run.py`（加 `--browser` 使用浏览器打开，`--no-browser` 仅启动后端）。
- **免安装单文件 EXE 打包**：双击 `build_exe.bat` 即可生成 `dist\KindleHelper.exe`（便携 `data/` 与 `output/` 目录位于 EXE 同级目录，不依赖本机 Python）。
- **运行全量回归测试**：
  ```powershell
  .venv\Scripts\pytest.exe -v
  ```
