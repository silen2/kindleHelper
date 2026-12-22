# KindleHelper · 项目开发记忆与架构交接文档（PROJECT_MEMORY）

> **用途**：本项目已阶段性归档。今后在任何新对话或新开发环境中，只需先阅读本文档，即可在 1 分钟内恢复完整上下文、架构约束、历史避坑经验与验证命令，零失真继续迭代。
> **归档时间**：2026-12-22
> **当前版本**：`v2.0.0`（DDD 四层架构 + Send-to-Kindle 合规 EPUB 3.0 + 封面保护 + 32 项全量回归通过）
> **开源仓库**：https://github.com/silen2/kindleHelper （Public，`main` 分支）
> **用户手册**：[USER_MANUAL.md](USER_MANUAL.md) · **项目说明**：[README.md](README.md)

---

## 1. 产品定位与核心目标

**KindleHelper** 是一款 Windows 便携免安装桌面应用（PyInstaller 单文件 `KindleHelper.exe` + Edge WebView2 原生窗口 + FastAPI 本地引擎），核心服务于 **Kindle Paperwhite 3（KPW3，6 寸 `1072×1448`，300 PPI，16 级黑白墨水屏，512 MB RAM）** 及全系列 Kindle（Basic / KPW5 / Scribe / Colorsoft）。

### 已跑通的主干业务闭环
1. **杂乱源入库与深度清洗**：支持 `ZIP / CBZ / RAR / CBR / 7Z / CB7 / TAR / TGZ / TAR.GZ / PDF / 散图 / 文件夹` 及最多 3 层嵌套压缩包；基于文件头魔数纠正伪装后缀；修复老式 GBK / Shift-JIS / Big5 压缩包中文乱码；过滤 `__MACOSX`、`Thumbs.db`、广告文本与坏图；按中英文自然序（`第一话 < 第十话`、`cover/封面` 优先、`番外/封底` 置后）排页；PDF 纯扫描页原图直抽、混排页限像素高清渲染。
2. **KPW3 墨水屏优化 + 封面保护通道**：
   * 第 1 张图走**专属彩图封面保护**：保留 3 通道 RGB、绝不跨页拆分/切条、不暴力切白边、整本智能压图时优先保封面清晰度（占预算 ≤ 25% 时免压缩）、尺寸偏小（`< 625×1000`）时温和放大。
   * 第 2 页起正文页：EXIF 自动纠偏、透明 PNG 垫纯白底、智能切白/黑边、双页跨页自动拆分（RTL 先右后左 / LTR 先左后右）、超长条漫空白缝隙切页、缩放至设备分辨率、16 级灰度 + Gamma 1.12 / 反锐化增强 + 低内存 Baseline JPEG（`progressive=False`）。
3. **打包策略**：默认**整本不分卷 + 自适应压图（目标 ≤ 26 MB）**，输出纯净流式 **EPUB 3.0**；同时支持切换为固定画质整本（配合 200 MB 网页传书）、按 25/18 MB 均衡分卷，或输出 **KPW3 300-DPI 瘦身 PDF**。
4. **可视化管理与秒速重打包**：现代极简双栏桌面 UI，支持 KPW3 机身边框大图预览、单击剔除广告页、悬停一键「设为封面」、顶栏「更换封面」「重新打包」、修改书名/格式/翻页方向秒速重打（复用 `pages/` 缓存，不重新解包）。
5. **免亚马逊密码无线推送**：通过用户已加入亚马逊白名单的 QQ / 163 / Gmail / 自定义邮箱 SMTP 推送，授权码由 Windows DPAPI（`CryptProtectData`）绑定当前用户加密保存在便携 `data/config.json`，支持一键「测试登录」「发 1 页测试书」与启动 6 项环境自检。

---

## 2. DDD 四层架构与强制边界规则

```text
kindle_helper/
├── domain/                          # 纯领域层（AST 测试强制禁止引入外层/框架/I/O）
│   ├── exceptions.py                # DomainError / DomainValidationError / EntityNotFoundError / InvalidJobStateError / MailDeliveryError
│   ├── value_objects.py             # DeviceProfile, DEVICE_PROFILES, SMTP_PRESETS, ProcessOptions, SmtpConfig*, PageItem, VolumeArtifact, CleanReport, JobState, ExtractedImage, Preflight*
│   ├── entities/
│   │   └── manga_job.py             # 聚合根 MangaJob（封装状态机、繁忙态守卫、删页/换封面/提权不变量、分卷选择、崩溃自恢复）
│   ├── services/
│   │   ├── natural_sorting.py       # 中英文自然排序与封面/封底优先级
│   │   ├── book_naming.py           # 书名推断、文件名清洗、纯 ASCII 附件名、邮件主题防 convert 清洗、XML 1.0 控制字符清洗
│   │   └── volume_partitioner.py    # 体积上限均衡分卷算法
│   └── ports/                       # 7 个 Protocol 端口（依赖倒置）
│       ├── config_repository.py     # ConfigRepository
│       ├── job_repository.py        # JobRepository
│       ├── content_ingestor.py      # ContentIngestor
│       ├── image_optimizer.py       # ImageOptimizer
│       ├── book_packager.py         # BookPackager
│       ├── mail_gateway.py          # MailGateway
│       └── preflight_checker.py     # PreflightChecker
│
├── application/                     # 应用层（AST 测试强制仅依赖 domain/）
│   ├── dto.py                       # CreateJobCommand, BatchCreateCommand, RepackJobCommand, SetCustomCoverCommand, SendJobCommand
│   ├── job_service.py               # MangaJobApplicationService（线程池异步清洗/打包/重打/换封面/发送/删任务竞态保护）
│   ├── delivery_service.py          # DeliveryApplicationService（SMTP 配置、登录测试、1 页测试书）
│   └── system_service.py            # SystemApplicationService（元数据、启动自检）
│
├── infrastructure/                  # 基础设施层（各端口的具体实现）
│   ├── paths.py                     # 便携路径解析：RESOURCE_DIR (_MEIPASS) vs APP_DIR (EXE 所在目录)
│   ├── persistence/
│   │   ├── dpapi_cipher.py          # Windows DPAPI 加密/解密与掩码
│   │   ├── json_config_repo.py      # JsonConfigRepository（兼容 data/config.json）
│   │   └── fs_job_repo.py           # FileSystemJobRepository（兼容 data/jobs/<id>/job.json & output/）
│   ├── media/
│   │   ├── archive_pdf_ingestor.py  # ArchivePdfIngestor（含 ZIP/TAR/7Z/RAR 路径越界与符号链接防护）
│   │   ├── pillow_image_optimizer.py# PillowImageOptimizer（含首图彩图封面保护 & 自适应瘦身保封面）
│   │   └── epub_pdf_packager.py     # EpubPdfPackager（纯净 EPUB 3.0 双封面 + KPW3 300-DPI PDF）
│   ├── delivery/
│   │   └── smtp_mail_gateway.py     # SmtpMailGateway（7-bit ASCII MIME、28.5/39.5 MB 硬拦截、重试）
│   └── system/
│       ├── preflight_adapter.py     # WindowsPreflightChecker（6 项预检）
│       └── desktop_adapter.py       # 原生文件/目录对话框、资源管理器定位、外部浏览器打开
│
├── interfaces/                      # 接口层
│   ├── container.py                 # AppContainer 组合根（统一装配所有 Port -> Adapter -> Service）
│   └── http/
│       ├── schemas.py               # FastAPI 请求模型
│       └── app.py                   # 薄路由层 + 领域异常 -> HTTP 400/404 映射
│
└── [薄兼容门面层]                    # models.py, sorting.py, config.py, ingest.py, image_ops.py,
                                     # epub_builder.py, mailer.py, preflight.py, pipeline.py, server.py
                                     # 零业务逻辑重复，仅做重导出以兼容历史调用与外部脚本
```

### 不可破坏的架构红线
* `tests/test_ddd_architecture.py` 通过 Python `ast` 静态扫描强制守卫：
  * `kindle_helper/domain/**` **严禁**导入 `application` / `infrastructure` / `interfaces` 及任何第三方框架或 I/O 库（`fastapi` / `PIL` / `pymupdf` / `py7zr` / `numpy` / `smtplib` / `ctypes` / `subprocess` 等）；
  * `kindle_helper/application/**` **严禁**导入 `infrastructure` / `interfaces` 及具体技术库，一切外部能力必须通过 `domain/ports/` 注入；
  * `JobState` 与 `data/config.json` 的 JSON 字段必须保持向后兼容，不得破坏已有便携用户的 `dist/data/` 历史数据。

---

## 3. 历史实测踩坑与不可回退的硬约束（极重要）

> 以下均为真机 KPW3 + QQ 邮箱 + 亚马逊美东网关实测总结，后续修改切勿回退！

### 3.1 Amazon Send-to-Kindle EPUB 规范
1. **禁止写死固定版式标签**：`rendition:layout=pre-paginated`、`fixed-layout=true`、`book-type=comic` 会触发亚马逊直接拒收（`E999` / `您向 Kindle 发送的文档出现问题`）。
2. **不要退回旧式 EPUB 2.0 + XHTML 1.1 DTD**：
   * 实测旧版 `EPUB 2.0` + `XHTML 1.1` 外部 DTD + `<svg>` 封面 + 在 `version="2.0"` `<spine>` 中混入 `page-progression-direction="rtl"` 会导致 `E016` 降级为无封面 PDF 图标，甚至在 KPW3 上静默不显示。
   * 实测**纯净流式 EPUB 3.0**（`version="3.0"`、HTML5 `<!DOCTYPE html>`、必需的 `OEBPS/nav.xhtml` 含 `toc` + `landmarks`、无外部 DTD 的 `toc.ncx`、**双封面声明** `properties="cover-image"` + `<meta name="cover" content="cover-img"/>`、纯 `<img>` 封面页、规范 `@page { margin: 0; }`、无 `background-color`/`color`/`max-height: 100%`、末尾附真实 UTF-8 文本 `colophon.xhtml`）结构最稳妥。
3. **OCF 字节级要求**：`mimetype` 必须位于 ZIP 第 1 项、`ZIP_STORED` 无压缩、`extra=b""`、`flag_bits=0`（原始字节 `[30:58] == b"mimetypeapplication/epub+zip"`）。
4. **图像编码要求**：禁止 CMYK、禁止渐进式 JPEG（`progressive=False`，不含 `0xFFC2` SOF2 标记，防止 KPW3 512 MB 内存爆掉）；封面强制 3 通道 Baseline RGB JPEG。

### 3.2 SMTP / MIME / AWS SES 规则
1. **体积上限**：AWS SES 入站邮件总硬上限为 **40 MB**；Base64 + 76 字符 CRLF 实际膨胀约 **`1.37×`**。QQ 邮箱「2 GB 超大附件」是腾讯微云链接，Kindle 机器人不认。因此单本自适应目标默认为 **26 MB**，发信硬拦截线为 **原文 > 28.5 MB 或编码后 > 39.5 MB**。
2. **附件名必须纯 7-bit ASCII**：绝对禁止生成 RFC 2231 `filename*=utf-8''...`（亚马逊老旧解析器会丢件），附件头统一用 `Content-Disposition: attachment; filename="KindleHelper_Manga_<hash6>.epub"`，Kindle 书架中文名取自 EPUB 内部 `<dc:title>`。
3. **邮件头细节**：`From`/`To` 必须全小写与白名单精确匹配；`Subject` 清洗为纯 ASCII、禁止悬空冒号、必须过滤 `\bconvert\b`（防止亚马逊对 PDF 执行 OCR 重排毁掉漫画）。
4. **静默成功机制**：亚马逊 Send to Kindle 只有在报错或降级时才发邮件通知，正常转换入库时不发回执邮件。
5. **`@kindle.cn` vs `@kindle.com`**：美区账号若地区仍为中国会分配 `@kindle.cn` 并被美东网关 `550 5.1.1` 拒收，需在 `amazon.com/mycd` 切地区激活 `@kindle.com`；UI 仅做温和提示，不硬拦截。

### 3.3 Windows 单文件 EXE 与 PyInstaller 避坑
1. **只读资源 vs 便携数据分离**：`RESOURCE_DIR` 指向 `sys._MEIPASS`（读 `web/`、`assets/`），`APP_DIR` 指向 `Path(sys.executable).parent`（读写 `data/`、`output/`）。
2. **无控制台窗口（`console=False`）**：必须给 `uvicorn.Config(..., log_config=None, access_log=False)`，否则 `sys.stderr is None` 会导致 Uvicorn 日志初始化崩溃。
3. **禁止 `sys.executable -c` 弹文件框**：在打包后的 EXE 里会递归拉起软件自身；统一通过 `pywebview.FileDialog` + PowerShell WinForms 兜底。
4. **防止 WebView2 僵尸进程**：`run.py` 在 `webview.start()` 退出后需 `server_thread.join(timeout=0.8)` 并调用 `os._exit(0)`，彻底释放 .NET/WebView2 后台线程。
5. **打包配置**：`KindleHelper.spec` 中已配置 `collect_submodules("kindle_helper")` 并排除了 PyMuPDF 2.2 拉入的重型无关依赖（`onnxruntime`、`pymupdf_layout`、`pymupdf4llm`、`networkx` 等）；若当前 EXE 正运行，可先 `--distpath dist_stage` 编译再检测进程替换。

### 3.4 隐私与 Git 红线
* `.gitignore` 严格排除 `data/`、`output/`、`dist/`、`dist_stage/`、`build/`、`.venv/`、`*.log`、`*.tmp`。
* 仓库为 **Public 公开开源**，任何代码、测试、文档中均**严禁**写入真实邮箱、授权码、DPAPI 密文、Token 或个人隐私书名；本地提交作者已配置为 GitHub noreply 隐私邮箱。

---

## 4. 环境与常用命令速查

* **开发环境**：Windows 11 + Python 3.13.5（`.venv` 位于项目根目录）+ Node.js（用于校验前端 JS 语法）+ GitHub CLI（`gh`，已登录 `silen2`）。

```powershell
# 1. 运行全量回归测试（当前 32 项全部通过，含 DDD AST 边界与端到端回归）
.venv\Scripts\pytest.exe -v

# 2. 校验前端 JS 语法
node --check web/app.js

# 3. 源码开发启动（桌面窗口 / 浏览器 / 纯后端）
.venv\Scripts\python.exe run.py
.venv\Scripts\python.exe run.py --browser
.venv\Scripts\python.exe run.py --no-browser --port 8765

# 4. 打包便携单文件 EXE（输出 dist\KindleHelper.exe，注意不要删除 dist\data 和 dist\output）
.venv\Scripts\pyinstaller.exe --noconfirm --clean --distpath dist_stage KindleHelper.spec
# 或直接双击 build_exe.bat
```

---

## 5. 当前状态与后续迭代 Backlog（供重新启用时参考）

### 已完成并验证的基线
- [x] DDD 四层架构重构完成，AST 边界守护测试通过（`tests/test_ddd_architecture.py`）
- [x] 全量回归测试 **32/32 通过**，`web/app.js` 零语法错误
- [x] `dist/KindleHelper.exe` 最新编译（2026-12-19 20:13）并通过独立隔离目录实机冒烟测试（EPUB 3.0 + 一键重打 PDF）
- [x] 已开源推送至 https://github.com/silen2/kindleHelper （含完整中文使用手册 [USER_MANUAL.md](USER_MANUAL.md)），全历史敏感信息扫描 0 泄露

### 后续重新激活开发时可考虑的方向
1. **真机 KPW3 最终验收**：拿新版纯净流式 EPUB 3.0（双封面标签）实测一轮 ZIP 漫画推送，对比 KPW3 书架真实封面缩略图与中文书名显示效果；如仍有特殊设备差异，可考虑提供「Calibre 风格 EPUB 2 / EPUB 3」可切换选项或集成 `epubcheck`（本机已装 Java）做本地打包校验。
2. **开源完善**：补充标准 `LICENSE`（如 MIT），并增加 GitHub Actions 工作流（自动跑 `pytest` + Windows runner 自动打包上传 GitHub Releases 里的 `KindleHelper.exe`）。
3. **阅读与编辑体验增强**：页面预览区支持拖拽调整页序、框选批量删页、多章节目录自定义编辑、历史任务一键清理页面缓存释放磁盘。
4. **传输通道扩展**：除 SMTP 与网页传书外，可增加 USB 直连自动探测 Kindle 盘符复制（MTP/盘符模式），解决大体积漫画离线拷贝需求。

---

## 6. 下次在新对话恢复开发的开场白模板

将来想继续开发这个项目时，直接把下面这句话发给助手即可秒恢复上下文：

> 请先阅读 `d:\aiProject\kindleHelper\PROJECT_MEMORY.md` 了解当前 DDD 架构、历史避坑红线与测试命令，然后帮我继续实现：<这里写你的新需求>。
