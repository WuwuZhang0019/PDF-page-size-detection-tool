# PDF 图幅检测工具

一个用于批量检测 PDF 页面图幅尺寸的本地工具。适合工程图纸、施工图、设计图等 PDF 文件的图幅统计场景，可以按子文件夹自然排序分组汇总 A0–A5、国标加长图幅和自定义尺寸。

## 功能特点

- 批量扫描文件夹中的 PDF 文件，按一级子文件夹自动分组并自然排序（`1, 2, 10`）。
- 直接读取 PDF 页面元数据，无需打开 PDF；优先使用 `pypdf` 解析（支持压缩对象流、可见裁切框 `CropBox`、`/UserUnit` 缩放系数、继承旋转与空密码权限加密），失败时使用 `mmap` 字节正则低内存兜底。
- 识别标准图幅：A0、A1、A2、A3、A4、A5。
- 识别加长图幅：`+1/4`、`+1/2`、`+3/4`、A0 国标 1/8 步进（`+1/8`、`+3/8`、`+5/8`、`+7/8`）、`×N` 整数倍及超 2 倍 1/4 步进加长（如 `A1×2+1/4`）。
- **逐页归类统计底图张数**：合订本 PDF 含多种图幅时按实际页数分别计入对应列，并在备注列出各图幅明细；出现 `A5`、`自定义` 或加长列时自动按行业顺序插入，保证「各列之和 = 总张数」。
- 桌面版采用后台线程扫描与进度条，不卡界面且支持取消；支持一键复制统计表（直接粘贴到 Excel 不错列）、导出 TXT 统计表、导出逐文件明细 CSV（UTF-8 BOM）。
- 浏览器版单文件工具（`pdf-size-checker.html`）与桌面版统计口径完全一致，纯本地离线运行，支持拖入总文件夹或多个平行子文件夹、复制/导出统计表与明细，并尝试用原生 `DecompressionStream` 解压压缩对象流。

## 项目文件

```text
.
├── pdf_core.py             # 核心解析、图幅匹配、逐页统计与自然排序模块
├── app.py                  # 桌面版主程序，支持 GUI、CLI 与自测模式
├── pdf-size-checker.html   # 浏览器版单文件工具（与桌面版口径一致）
├── make_test_pdf.py        # 测试 PDF 生成脚本
├── test_pdf_checker.py     # 自动化单元测试套件
├── requirements.txt        # Python 依赖声明
├── PDF图幅检测工具.spec     # PyInstaller 打包配置（含图标）
├── assets/                 # 图标资源
└── .gitignore              # Git 忽略规则
```

## 环境要求

- Python 3.9 或更高版本。
- `tkinter`（通常随 Python 一起安装）。
- 推荐安装 `pypdf`，用于解析压缩对象流、加密或复杂 PDF：

```bash
pip install -r requirements.txt
```

- 如需在桌面版中直接拖入文件夹/PDF，可额外安装可选依赖 `tkinterdnd2`：

```bash
pip install tkinterdnd2
```

## 使用桌面版

```bash
python app.py
```

打开后点击「选择文件夹」或「选择 PDF 文件」（若安装了 `tkinterdnd2` 也可直接拖入），程序会递归查找 PDF 并按一级子文件夹分组统计。

常见目录结构：

```text
图纸总目录/
├── 1/
│   ├── 总平面图-A0.pdf
│   └── 一层平面-A1.pdf
├── 2/
│   ├── 立面图-A1加长.pdf
│   └── 剖面图-A1.pdf
└── 3/
    ├── 目录-A4.pdf
    └── 说明-A4.pdf
```

## 使用 CLI

CLI 模式适合自动化测试或批处理：

```bash
# 输出到指定文本文件
python app.py --cli test-folders result.txt

# 省略输出路径（或传 -）直接打印到控制台
python app.py --cli test-folders

# 同时导出逐文件明细 CSV
python app.py --cli test-folders result.txt --csv detail.csv

# 强制按 MediaBox 统计（默认优先按可见 CropBox 统计）
python app.py --cli test-folders result.txt --mediabox
```

## 测试与自测

运行单元测试：

```bash
python -m unittest discover -v
```

生成示例测试目录：

```bash
python make_test_pdf.py
```

GUI 自测模式：

```bash
python app.py --selftest test-folders selftest.txt
```

## 使用浏览器版

直接用现代浏览器打开 [pdf-size-checker.html](pdf-size-checker.html) 即可纯本地使用，支持拖入总文件夹、多个平级子文件夹或多个 PDF 文件，并提供一键复制统计表、导出 TXT / 明细 CSV。遇到高强度加密或复杂结构的 PDF 时，建议使用 Python 桌面版。

## 打包为 Windows 可执行文件

项目已提供带图标配置的 PyInstaller spec 文件：

```bash
pip install pyinstaller
pyinstaller PDF图幅检测工具.spec
```

打包完成后，可执行文件位于 `dist/PDF图幅检测工具.exe`。

## 统计口径

- 页面尺寸单位换算：`1 point = 25.4 / 72 mm`，若页面存在 `/UserUnit` 则自动乘以缩放系数。
- 默认按页面实际可见尺寸（`CropBox` 与 `MediaBox` 的交集）统计；CLI 模式支持 `--mediabox` 切换为仅按原始 `MediaBox` 统计。
- 每页独立读取（含继承的）`/Rotate` 并归一化到 `0°/90°/180°/270°` 后判断横/纵向。
- 同一 PDF 包含多种页面尺寸时，明细行展示出现次数最多的主图幅并在备注中列出完整分布，底图张数统计表则按每页实际图幅逐页累加。
- 无法匹配标准图幅或加长规则的页面记入 `自定义` 列，确保各列之和始终等于总张数。
