# -*- coding: utf-8 -*-
"""
PDF 图幅批量检测工具（桌面版）
- 不打开 PDF，解析 MediaBox 元数据获取页面尺寸
- 识别 A0–A5、+1/4、+1/2、+3/4 加长图幅及 ×N 整数倍加长
- 按子文件夹分组：默认收起（点 + 展开复核文件明细）
- 每个文件夹下方显示"底图张数"统计表
  行业口径：+ 表示加长 1/4，++ 表示加长 1/2，+3/4 直接标注；
  ×N 整数倍加长动态追加列（如 A0×2）
- 支持导出 CSV；优先 pypdf 解析（支持压缩对象），失败时 regex 兜底

CLI 测试模式: python app.py --cli <文件夹> <结果输出.txt>
"""
import os
import re
import sys
import csv

try:
    from pypdf import PdfReader
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False

SIZES = [
    ('A0', 841, 1189), ('A1', 594, 841), ('A2', 420, 594),
    ('A3', 297, 420),  ('A4', 210, 297), ('A5', 148, 210),
]
EXT_LABELS = [(1.25, '+1/4'), (1.5, '+1/2'), (1.75, '+3/4')]

# 底图张数统计表标准列（行业口径：+ = +1/4，++ = +1/2）
STAT_COLS = ['A0++', 'A0+', 'A0', 'A1++', 'A1+', 'A1',
             'A2++', 'A2+', 'A2', 'A3', 'A4']

BASES = ['A0', 'A1', 'A2', 'A3', 'A4']


def tol(length):
    return max(3.0, length * 0.005)


def match_size(w, h):
    """w/h 单位 mm，返回图幅名"""
    sw, sh = min(w, h), max(w, h)
    for name, bw, bh in SIZES:
        if abs(sw - bw) <= tol(bw) and abs(sh - bh) <= tol(bh):
            return name
    for name, bw, bh in SIZES:
        if abs(sw - bw) > tol(bw) or sh <= bh:
            continue
        ratio = sh / bh
        for r, label in EXT_LABELS:
            if abs(sh - bh * r) <= tol(bh * r):
                return name + label
        if ratio >= 1.9 and abs(ratio - round(ratio)) < 0.03:
            return '%s×%d' % (name, round(ratio))
    return '自定义'


def size_rank(s):
    names = [n for n, _, _ in SIZES]
    base = s[:2]
    i = names.index(base) if base in names else 99
    return i + (0.5 if len(s) > 2 else 0)


def stat_col_of(size):
    """图幅名 → 底图张数表列名（行业口径）；无法归入的返回 None
    A0      → 'A0'
    A0+1/4  → 'A0+'
    A0+1/2  → 'A0++'
    A0+3/4  → 'A0+3/4'
    A0×2    → 'A0×2'
    """
    m = re.match(r'^(A\d)(.*)$', size)
    if not m:
        return None
    base, ext = m.group(1), m.group(2)
    if base not in BASES:
        return None
    if not ext:
        return base
    if ext == '+1/4':
        return base + '+'
    if ext == '+1/2':
        return base + '++'
    return base + ext   # '+3/4'、'×N' 直接沿用


def col_rank(col):
    """统计列排序：按 A0→A4，同一图幅内加长量大的排前面（与行业表格一致）"""
    m = re.match(r'^(A\d)(.*)$', col)
    if not m:
        return (99, 0)
    base, ext = m.group(1), m.group(2)
    bi = BASES.index(base) if base in BASES else 99
    if ext.startswith('×'):
        amount = float(ext[1:])
    else:
        amount = {'': 0.0, '+': 0.25, '++': 0.5, '+3/4': 0.75}.get(ext, 0.9)
    return (bi, -amount)


def _result_from_boxes(boxes, rot):
    freq = {}
    for w, h in boxes:
        k = (round(w), round(h))
        freq[k] = freq.get(k, 0) + 1
    main_key = max(freq, key=lambda k: freq[k])
    wmm = main_key[0] * 25.4 / 72
    hmm = main_key[1] * 25.4 / 72
    if rot in (90, 270):
        wmm, hmm = hmm, wmm
    return {
        'pages': len(boxes),
        'wmm': wmm,
        'hmm': hmm,
        'size': match_size(wmm, hmm),
        'orient': '横' if wmm > hmm else '纵',
        'variants': len(freq),
        'rot': rot,
    }


def analyze_pypdf(path):
    reader = PdfReader(path, strict=False)
    boxes = []
    rot = 0
    for page in reader.pages:
        mb = page.mediabox
        w = abs(float(mb.right) - float(mb.left))
        h = abs(float(mb.top) - float(mb.bottom))
        if w > 0 and h > 0:
            boxes.append((w, h))
        r = page.get('/Rotate')
        if r:
            rot = int(r)
    if not boxes:
        raise ValueError('无页面')
    return _result_from_boxes(boxes, rot)


def analyze_regex(path):
    with open(path, 'rb') as f:
        text = f.read().decode('latin1', errors='ignore')
    boxes = []
    for m in re.finditer(
            r'/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]', text):
        w = abs(float(m.group(3)) - float(m.group(1)))
        h = abs(float(m.group(4)) - float(m.group(2)))
        if w > 0 and h > 0:
            boxes.append((w, h))
    if not boxes:
        raise ValueError('未找到 MediaBox')
    rot_m = re.search(r'/Rotate\s+(\d+)', text)
    rot = int(rot_m.group(1)) if rot_m else 0
    return _result_from_boxes(boxes, rot)


def analyze(path):
    if HAS_PYPDF:
        try:
            return analyze_pypdf(path)
        except Exception:
            pass
    return analyze_regex(path)


def scan_folder(root):
    """返回 {子文件夹名: [pdf 绝对路径]}，根目录直属文件归入 '(根目录)'"""
    groups = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            if not fn.lower().endswith('.pdf'):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            parts = rel.split(os.sep)
            g = parts[0] if len(parts) >= 2 else '(根目录)'
            groups.setdefault(g, []).append(full)
    return groups


def analyze_groups(groups):
    """分析所有分组，返回 (group_data, all_cols)
    group_data: [(组名, 文件数, 总页数, stats字典, 张数, items列表, rows列表)]
    items: (文件名, 页数, 尺寸, 图幅, 方向, 备注)；错误项页数为 '—'
    """
    group_data = []
    extra_cols = set()
    for g in sorted(groups):
        flist = sorted(groups[g])
        stats = {}
        pages = sheets = 0
        items = []
        rows = []
        for fp in flist:
            name = os.path.basename(fp)
            try:
                r = analyze(fp)
                col = stat_col_of(r['size'])
                if col:
                    stats[col] = stats.get(col, 0) + r['pages']
                    if col not in STAT_COLS:
                        extra_cols.add(col)
                pages += r['pages']
                sheets += r['pages']
                notes = []
                if r['variants'] > 1:
                    notes.append('含%d种尺寸' % r['variants'])
                if r['rot']:
                    notes.append('旋转%d°' % r['rot'])
                dims = '%.1f × %.1f' % (r['wmm'], r['hmm'])
                items.append((name, r['pages'], dims, r['size'],
                              r['orient'], ' '.join(notes)))
                rows.append([g, name, r['pages'], dims, r['size'],
                             r['orient'], ' '.join(notes)])
            except Exception as e:
                items.append((name, '—', '—', '—', '—', '解析失败: %s' % e))
                rows.append([g, name, '', '', '', '', '解析失败: %s' % e])
        group_data.append((g, len(flist), pages, stats, sheets, items, rows))
    all_cols = STAT_COLS + sorted(extra_cols, key=col_rank)
    return group_data, all_cols


# ---------------- CLI 测试模式 ----------------
def run_cli(root, out_path):
    groups = scan_folder(root)
    group_data, all_cols = analyze_groups(groups)
    lines = []
    total_stats = {}
    total_files = total_pages = grand = 0
    for g, nfiles, pages, stats, sheets, items, _rows in group_data:
        lines.append('== %s ==' % g)
        for it in items:
            lines.append('  ' + ' | '.join(str(x) for x in it))
        total_files += nfiles
        total_pages += pages
        grand += sheets
        for c, v in stats.items():
            total_stats[c] = total_stats.get(c, 0) + v
        lines.append('  底图张数: %s 总%d' % (
            ' '.join('%s=%d' % (c, stats[c]) for c in all_cols if stats.get(c)),
            sheets))
    lines.append('总计: %d文件夹 %d文件 %d页 | %s 总%d' % (
        len(group_data), total_files, total_pages,
        ' '.join('%s=%d' % (c, total_stats[c]) for c in all_cols if total_stats.get(c)),
        grand))
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))


# ---------------- GUI ----------------
def run_gui(selftest=None):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    def display_width(s):
        """显示宽度：中文计 2，ASCII 计 1"""
        return sum(2 if ord(ch) > 127 else 1 for ch in s)

    def build_stat_table(parent, cols, stats, total, font_size=12):
        """底图张数统计表（Text 控件实现，数字可横向拖选复制，粘贴到 Excel 自动成列）"""
        import tkinter.font as tkfont
        labels = list(cols) + ['总张数']
        values = [('' if not stats.get(c, 0) else str(stats[c])) for c in cols] + [str(total)]
        font = tkfont.Font(font=('', font_size))
        bold = tkfont.Font(font=('', font_size, 'bold'))

        # 每列像素宽 = 该列标题与数值的较大显示宽 + 内边距
        widths = []
        for lb, v in zip(labels, values):
            w = max(bold.measure(lb), font.measure(v)) + 24
            widths.append(max(w, 56))
        # 列边界与中心（制表位设在列中心，居中对齐）
        edges = [8]
        for w in widths:
            edges.append(edges[-1] + w)
        centers = [edges[i] + widths[i] // 2 for i in range(len(widths))]
        tabs = []
        for c in centers:
            tabs += [str(c), 'center']

        # 容器 + 分隔线：按像素位置叠 1px 线（不影响文字框选）
        wrap = tk.Frame(parent, bg='white')
        txt = tk.Text(wrap, height=2, wrap='none', font=font,
                      bg='white', relief='solid', bd=1,
                      cursor='arrow', exportselection=True)
        txt.tag_configure('h', font=bold)
        txt.insert('1.0', '\t' + '\t'.join(labels) + '\n', 'h')
        txt.insert('2.0', '\t' + '\t'.join(values))
        txt.config(tabs=tuple(tabs))
        # 宽度换算为字符数（取平均字符宽）
        avg = max(font.measure('0'), 1)
        txt.config(width=sum(widths) // avg + 4)
        txt.config(state='disabled')   # 只读但仍可框选复制
        txt.pack(side='top', anchor='w')
        # 竖线：内部列边界
        for x in edges[1:-1]:
            tk.Frame(wrap, bg='#b0b0b0', width=1).place(
                x=int(x) + 2, y=2, relheight=1.0, height=-4)
        # 横线：表头与数据行之间
        line_h = bold.metrics('linespace')
        tk.Frame(wrap, bg='#b0b0b0', height=1).place(
            x=2, y=line_h + 2, relwidth=1.0, width=-4)
        return wrap

    class FolderSection(tk.Frame):
        """一个文件夹分区：标题行（含 + 按钮）+ 可折叠文件明细（展开时在统计表上方）+ 底图张数表"""

        def __init__(self, parent, name, n_files, n_pages, cols, stats, sheets, items):
            super().__init__(parent, bg='white')
            self.expanded = False

            head = tk.Frame(self, bg='white')
            head.pack(fill='x', pady=(10, 2))
            self.btn = tk.Button(head, text='+', width=2, command=self.toggle,
                                 relief='solid', bd=1)
            self.btn.pack(side='left', padx=(2, 8))
            tk.Label(head, text='📁 %s　（%d 个文件 · %d 页）' % (name, n_files, n_pages),
                     bg='white', font=('', 10, 'bold')).pack(side='left')

            self.detail = ttk.Treeview(
                self, columns=('name', 'pages', 'dims', 'size', 'orient', 'note'),
                show='headings', height=min(len(items), 20))
            for cid, text, w, anc in [
                    ('name', '文件名', 300, 'w'),
                    ('pages', '页数', 50, 'center'),
                    ('dims', '宽 × 高 (mm)', 140, 'center'),
                    ('size', '图幅', 90, 'center'),
                    ('orient', '方向', 50, 'center'),
                    ('note', '备注', 180, 'w')]:
                self.detail.heading(cid, text=text)
                self.detail.column(cid, width=w, anchor=anc)
            self.detail.tag_configure('warn', foreground='#b58900')
            for it in items:
                tags = ('warn',) if str(it[5]).startswith(('含', '解析失败')) else ()
                self.detail.insert('', 'end', values=it, tags=tags)

            # 统计表固定在明细下方（明细展开时 pack 到统计表之前）
            self.tbl = build_stat_table(self, cols, stats, sheets)
            self.tbl.pack(anchor='w', padx=(34, 0), pady=(2, 6))

        def toggle(self):
            self.expanded = not self.expanded
            if self.expanded:
                self.detail.pack(fill='x', padx=(34, 0), pady=(2, 2),
                                 before=self.tbl)
                self.btn.config(text='−')
            else:
                self.detail.pack_forget()
                self.btn.config(text='+')

    class App(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title('PDF 图幅批量检测')
            self.geometry('1000x680')
            self.minsize(820, 500)
            self.rows = []
            self.stat_rows = []
            self.stat_cols = STAT_COLS
            self._build()

        def _build(self):
            top = ttk.Frame(self)
            top.pack(fill='x', padx=10, pady=8)
            ttk.Button(top, text='选择文件夹', command=self.pick_folder).pack(side='left')
            ttk.Button(top, text='选择 PDF 文件', command=self.pick_files).pack(side='left', padx=(8, 0))
            ttk.Button(top, text='导出 TXT', command=self.export_txt).pack(side='left', padx=(16, 0))
            ttk.Button(top, text='清空', command=self.clear).pack(side='left', padx=(8, 0))
            ttk.Label(top, text='文件夹默认收起，点 + 展开复核文件明细',
                      foreground='#888').pack(side='left', padx=(16, 0))
            ttk.Label(top, text='作者：张裕锋  日期：2026-07-29',
                      foreground='#666', anchor='e').pack(side='right', padx=(16, 0))

            wrap = ttk.Frame(self)
            wrap.pack(fill='both', expand=True, padx=10, pady=(0, 4))
            self.canvas = tk.Canvas(wrap, highlightthickness=0, bg='white')
            sb = ttk.Scrollbar(wrap, orient='vertical', command=self.canvas.yview)
            self.canvas.configure(yscrollcommand=sb.set)
            sb.pack(side='right', fill='y')
            self.canvas.pack(side='left', fill='both', expand=True)
            self.inner = tk.Frame(self.canvas, bg='white')
            self._win = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')
            self.inner.bind('<Configure>', lambda e: self.canvas.configure(
                scrollregion=self.canvas.bbox('all')))
            self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfig(
                self._win, width=e.width))
            self.canvas.bind_all('<MouseWheel>', lambda e: self.canvas.yview_scroll(
                int(-e.delta / 120), 'units'))

            self.status = ttk.Label(self, text='就绪 · 解析引擎: %s' %
                                    ('pypdf' if HAS_PYPDF else 'regex'), anchor='w')
            self.status.pack(fill='x', padx=10, pady=(0, 8))

        def _safe_scan(self, **kw):
            try:
                self.run_scan(**kw)
            except Exception as e:
                import traceback
                traceback.print_exc()
                messagebox.showerror('扫描出错', '%s\n\n%s' % (e, traceback.format_exc()))
                self.status.config(text='出错: %s' % e)

        def pick_folder(self):
            d = filedialog.askdirectory(title='选择总文件夹')
            if d:
                self._safe_scan(folder=d)

        def pick_files(self):
            fs = filedialog.askopenfilenames(
                title='选择 PDF 文件', filetypes=[('PDF 文件', '*.pdf')])
            if fs:
                self._safe_scan(files=list(fs))

        def clear(self):
            for w in self.inner.winfo_children():
                w.destroy()
            self.rows = []
            self.stat_rows = []
            self.stat_cols = STAT_COLS
            self.status.config(text='就绪')

        def run_scan(self, folder=None, files=None):
            self.clear()
            self.status.config(text='扫描中…')
            self.update_idletasks()
            if folder:
                groups = scan_folder(folder)
            else:
                groups = {'所选文件': list(files)}
            if not groups:
                messagebox.showinfo('提示', '未发现 PDF 文件')
                self.status.config(text='就绪')
                return

            group_data, all_cols = analyze_groups(groups)
            self.stat_cols = all_cols

            total_stats = {}
            total_files = total_pages = grand = 0

            for g, nfiles, pages, stats, sheets, items, rows in group_data:
                self.rows.extend(rows)
                total_files += nfiles
                total_pages += pages
                grand += sheets
                for c, v in stats.items():
                    total_stats[c] = total_stats.get(c, 0) + v
                self.stat_rows.append([g] + [stats.get(c, 0) for c in all_cols] + [sheets])

                sec = FolderSection(self.inner, g, nfiles, pages,
                                    all_cols, stats, sheets, items)
                sec.pack(fill='x', anchor='w')

            if len(group_data) > 1:
                bar = tk.Frame(self.inner, bg='white')
                bar.pack(fill='x', pady=(14, 4))
                tk.Label(bar, text='总计（%d 个文件夹 · %d 个 PDF · %d 页）'
                         % (len(group_data), total_files, total_pages),
                         bg='white', font=('', 10, 'bold')).pack(anchor='w', pady=(0, 2))
                build_stat_table(bar, all_cols, total_stats, grand).pack(
                    anchor='w', padx=(34, 0))
                self.stat_rows.append(['总计'] + [total_stats.get(c, 0) for c in all_cols]
                                      + [grand])

            self.status.config(text='完成：%d 个文件夹 · %d 个 PDF · %d 页' %
                               (len(group_data), total_files, total_pages))

        def export_txt(self):
            if not self.rows:
                messagebox.showinfo('提示', '没有可导出的数据')
                return
            p = filedialog.asksaveasfilename(
                title='导出 TXT', defaultextension='.txt',
                filetypes=[('文本文件', '*.txt')],
                initialfile='图幅统计.txt')
            if not p:
                return
            cols = self.stat_cols
            with open(p, 'w', encoding='utf-8-sig') as f:
                f.write('【底图张数统计】\n')
                f.write('文件夹\t' + '\t'.join(cols) + '\t总张数\n')
                for row in self.stat_rows:
                    f.write('\t'.join(str(x) if x else '' for x in row) + '\n')
            self.status.config(text='已导出: %s' % p)

    app = App()
    if selftest:
        folder, out = selftest

        def _do():
            try:
                app.run_scan(folder=folder)
                n = len(app.inner.winfo_children())
                msg = 'SELFTEST_OK sections=%d' % n
            except Exception:
                import traceback
                msg = 'SELFTEST_FAIL\n' + traceback.format_exc()
            with open(out, 'w', encoding='utf-8') as f:
                f.write(msg)
            app.destroy()

        app.after(200, _do)
    app.mainloop()


if __name__ == '__main__':
    if len(sys.argv) >= 4 and sys.argv[1] == '--cli':
        run_cli(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 4 and sys.argv[1] == '--selftest':
        run_gui(selftest=(sys.argv[2], sys.argv[3]))
    else:
        run_gui()
