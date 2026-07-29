# PDF 图幅检测工具
日期：2026-07-29
状态：已完成

一个用于批量检测 PDF 页面图幅尺寸的本地工具。适合工程图纸、施工图、设计图等 PDF 文件的图幅统计场景，可以按子文件夹分组汇总 A0-A5、加长图幅和自定义尺寸。

## 功能特点

- 批量扫描文件夹中的 PDF 文件。
- 按一级子文件夹自动分组统计。
- 读取 PDF `MediaBox` 元数据获取页面尺寸，不需要人工打开 PDF。
- 识别常见图幅：A0、A1、A2、A3、A4、A5。
- 识别加长图幅：`+1/4`、`+1/2`、`+3/4`、`xN` 整数倍加长。
- 统计每个分组的 PDF 数量、页数、底图张数和图幅分布。
- 桌面版支持导出 TXT 统计表，方便复制到 Excel。
- 提供浏览器版 HTML 工具，可直接在本地浏览器中使用。
- Python 版优先使用 `pypdf` 解析，失败时使用正则方式读取 `MediaBox` 兜底。

## 项目文件

```text
.
├── app.py                  # 桌面版主程序，支持 GUI、CLI 和自测模式
├── pdf-size-checker.html   # 浏览器版单文件工具
├── make_test_pdf.py        # 测试 PDF 生成脚本
└── .gitignore              # Git 忽略规则
```

## 环境要求

- Python 3.9 或更高版本。
- `tkinter`，通常随 Python 一起安装。
- 可选依赖：`pypdf`，用于更稳健地解析压缩对象或复杂 PDF。

安装可选依赖：

```bash
pip install pypdf
```

## 使用桌面版

运行：

```bash
python app.py
```

打开后选择或拖入总文件夹，程序会递归查找 PDF，并按一级子文件夹分组统计。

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
python app.py --cli <PDF文件夹> <结果输出.txt>
```

示例：

```bash
python app.py --cli test-folders result.txt
```

## 自测模式

程序包含一个 GUI 自测入口：

```bash
python app.py --selftest <PDF文件夹> <自测结果.txt>
```

也可以使用 `make_test_pdf.py` 生成测试文件，但脚本中的测试目录需要按本机路径调整后再运行。

## 使用浏览器版

直接用浏览器打开：

```text
pdf-size-checker.html
```

浏览器版完全在本地运行，可拖入文件夹或多个 PDF 文件进行统计。由于浏览器版主要通过文本方式查找 `MediaBox`，遇到对象压缩或结构复杂的 PDF 时，建议使用 Python 桌面版。

## 打包为 Windows 可执行文件

可使用 PyInstaller 打包：

```bash
pip install pyinstaller
pyinstaller --onefile --windowed app.py
```

打包完成后，可执行文件通常位于：

```text
dist/app.exe
```

## 统计口径

- 页面尺寸单位从 PDF point 转换为毫米，换算关系为 `1 point = 25.4 / 72 mm`。
- 同一 PDF 内如果出现多个页面尺寸，程序会以出现次数最多的页面尺寸作为该文件的主图幅，并在备注中提示存在多种尺寸。
- 如果页面设置了 `Rotate`，程序会根据旋转角度修正横向、纵向判断。
- 无法匹配到标准图幅或加长规则时，会标记为自定义。

## 注意事项

- 本工具只读取 PDF 页面尺寸元数据，不校验图纸内容比例和标题栏信息。
- 扫描结果依赖 PDF 文件本身的 `MediaBox` 设置；如果 PDF 生成时页面尺寸设置不规范，统计结果也会受影响。
- 建议在提交代码时不要提交 `build/`、`dist/`、日志、缓存和测试输出文件，这些内容已在 `.gitignore` 中排除。
