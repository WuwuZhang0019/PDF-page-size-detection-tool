# -*- coding: utf-8 -*-
"""
PDF 图幅批量检测工具（桌面版）
- 不打开 PDF，解析页面元数据获取页面尺寸（优先 CropBox，兼容 UserUnit、继承旋转、权限加密）
- 识别 A0–A5、+1/4、+1/2、+3/4、A0 1/8 步进、×N 整数倍及超 2 倍加长图幅
- 逐页归类统计底图张数，按子文件夹自然排序分组（默认收起，点 + 展开复核明细）
- 支持后台多线程扫描与进度条、一键复制统计表（Excel 直接粘贴）、导出 TXT 与明细 CSV
- 优先 pypdf 解析（支持压缩对象流），失败时 mmap 正则兜底

CLI 模式: python app.py --cli <文件夹> [结果输出.txt] [--csv 明细.csv] [--mediabox]
自测模式: python app.py --selftest <文件夹> <自测结果.txt>
"""
import argparse
import csv
import os
import queue
import sys
import threading

from pdf_core import (
    BASES,
    HAS_PYPDF,
    SIZES,
    STAT_COLS,
    analyze,
    analyze_groups,
    analyze_pypdf,
    analyze_regex,
    col_rank,
    format_notes,
    match_size,
    natural_key,
    scan_folder,
    sort_cols,
    stat_col_of,
    tol,
)


def _format_stat_row(row):
    """格式化统计表行：中间图幅列 0 留空，首列名称与末列总张数始终保留"""
    return [str(row[0])] + [str(x) if x else '' for x in row[1:-1]] + [str(row[-1])]


def _build_stat_tsv(cols, stat_rows):
    """生成可直接粘贴进 Excel 的干净制表符表格（无前导制表符）"""
    lines = ['文件夹\t' + '\t'.join(cols) + '\t总张数']
    for row in stat_rows:
        lines.append('\t'.join(_format_stat_row(row)))
    return '\n'.join(lines)


def _write_detail_csv(path, rows):
    """导出文件明细 CSV（UTF-8 BOM，Excel 直接打开不乱码）"""
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['文件夹', '文件名', '页数', '宽 × 高 (mm)', '图幅', '方向', '备注'])
        writer.writerows(rows)


# ---------------- CLI 模式 ----------------
def run_cli(root, out_path=None, csv_path=None, use_cropbox=True):
    if not os.path.isdir(root):
        print('错误：目录不存在 -> %s' % root, file=sys.stderr)
        sys.exit(2)

    groups = scan_folder(root)
    group_data, all_cols, _cancelled = analyze_groups(groups, use_cropbox=use_cropbox)

    lines = []
    all_rows = []
    total_stats = {}
    total_files = total_pages = grand = 0

    for g, nfiles, pages, stats, sheets, items, rows in group_data:
        all_rows.extend(rows)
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

    content = '\n'.join(lines)
    if out_path and out_path != '-':
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(content)
    else:
        print(content)

    if csv_path:
        _write_detail_csv(csv_path, all_rows)


# ---------------- GUI ----------------
def _enable_windows_dpi_awareness():
    if sys.platform == 'win32':
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def run_gui(selftest=None):
    _enable_windows_dpi_awareness()

    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox, ttk

    # 可选拖放支持：安装了 tkinterdnd2 时自动启用
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD
        BaseTk = TkinterDnD.Tk
        HAS_DND = True
    except ImportError:
        BaseTk = tk.Tk
        DND_FILES = None
        HAS_DND = False

    def build_stat_table(parent, cols, stats, total, font_size=11):
        """底图张数统计表（Text 控件实现，支持框选复制且自动去掉前导制表符，粘贴到 Excel 自动对齐）"""
        labels = list(cols) + ['总张数']
        values = [('' if not stats.get(c, 0) else str(stats[c])) for c in cols] + [str(total)]
        font = tkfont.Font(font=('', font_size))
        bold = tkfont.Font(font=('', font_size, 'bold'))

        widths = []
        for lb, v in zip(labels, values):
            w = max(bold.measure(lb), font.measure(v)) + 24
            widths.append(max(w, 56))

        edges = [8]
        for w in widths:
            edges.append(edges[-1] + w)
        centers = [edges[i] + widths[i] // 2 for i in range(len(widths))]
        tabs = []
        for c in centers:
            tabs += [str(c), 'center']

        wrap = tk.Frame(parent, bg='white')
        txt = tk.Text(
            wrap, height=2, wrap='none', font=font,
            bg='white', relief='solid', bd=1,
            cursor='arrow', exportselection=True,
        )
        txt.tag_configure('h', font=bold)
        txt.insert('1.0', '\t' + '\t'.join(labels) + '\n', 'h')
        txt.insert('2.0', '\t' + '\t'.join(values))
        txt.config(tabs=tuple(tabs))

        avg = max(font.measure('0'), 1)
        txt.config(width=max(sum(widths) // avg + 4, 20))
        txt.config(state='disabled')
        txt.pack(side='top', anchor='w')

        # 拦截复制事件，去掉用于居中对齐的前导 \t，防止粘贴进 Excel 右偏一列
        def _clean_copy(_event=None):
            try:
                sel = txt.get('sel.first', 'sel.last')
            except tk.TclError:
                return 'break'
            cleaned = '\n'.join(
                line[1:] if line.startswith('\t') else line
                for line in sel.splitlines()
            )
            txt.clipboard_clear()
            txt.clipboard_append(cleaned)
            return 'break'

        txt.bind('<<Copy>>', _clean_copy)
        txt.bind('<Control-c>', _clean_copy)
        txt.bind('<Control-C>', _clean_copy)

        # 内部竖线与表头横线
        for x in edges[1:-1]:
            tk.Frame(wrap, bg='#b0b0b0', width=1).place(
                x=int(x) + 2, y=2, relheight=1.0, height=-4)
        line_h = bold.metrics('linespace')
        tk.Frame(wrap, bg='#b0b0b0', height=1).place(
            x=2, y=line_h + 2, relwidth=1.0, width=-4)
        return wrap

    class FolderSection(tk.Frame):
        """一个文件夹分区：标题行（含 + 展开与单组复制按钮）+ 可折叠文件明细 + 底图张数表"""

        def __init__(self, parent, name, n_files, n_pages, cols, stats, sheets, items, on_copy_one):
            super().__init__(parent, bg='white')
            self.expanded = False

            head = tk.Frame(self, bg='white')
            head.pack(fill='x', pady=(10, 2))
            self.btn = tk.Button(
                head, text='+', width=2, command=self.toggle,
                relief='solid', bd=1,
            )
            self.btn.pack(side='left', padx=(2, 8))
            tk.Label(
                head, text='📁 %s　（%d 个文件 · %d 页）' % (name, n_files, n_pages),
                bg='white', font=('', 10, 'bold'),
            ).pack(side='left')
            ttk.Button(
                head, text='复制本组',
                command=lambda: on_copy_one(name, cols, stats, sheets),
            ).pack(side='left', padx=(12, 0))

            # 明细容器：超过 20 项时自带垂直滚动条
            self.detail_wrap = tk.Frame(self, bg='white')
            self.detail = ttk.Treeview(
                self.detail_wrap,
                columns=('name', 'pages', 'dims', 'size', 'orient', 'note'),
                show='headings',
                height=min(max(len(items), 1), 20),
            )
            for cid, text, w, anc in [
                ('name', '文件名', 230, 'w'),
                ('pages', '页数', 48, 'center'),
                ('dims', '宽 × 高 (mm)', 125, 'center'),
                ('size', '图幅', 82, 'center'),
                ('orient', '方向', 45, 'center'),
                ('note', '备注', 200, 'w'),
            ]:
                self.detail.heading(cid, text=text)
                self.detail.column(cid, width=w, anchor=anc)

            self.detail.tag_configure('warn', foreground='#b58900')
            self.detail.tag_configure('err', foreground='#c0392b')

            for it in items:
                note_s = str(it[5])
                size_s = str(it[3])
                if note_s.startswith('解析失败'):
                    tags = ('err',)
                elif note_s.startswith('含') or size_s == '自定义':
                    tags = ('warn',)
                else:
                    tags = ()
                self.detail.insert('', 'end', values=it, tags=tags)

            self.detail.pack(side='left', fill='x', expand=True)
            if len(items) > 20:
                tree_sb = ttk.Scrollbar(
                    self.detail_wrap, orient='vertical', command=self.detail.yview)
                self.detail.configure(yscrollcommand=tree_sb.set)
                tree_sb.pack(side='right', fill='y')

            self.tbl = build_stat_table(self, cols, stats, sheets)
            self.tbl.pack(anchor='w', padx=(34, 0), pady=(2, 6))

        def set_expanded(self, state):
            if self.expanded == state:
                return
            self.expanded = state
            if self.expanded:
                self.detail_wrap.pack(fill='x', padx=(34, 8), pady=(2, 4), before=self.tbl)
                self.btn.config(text='−')
            else:
                self.detail_wrap.pack_forget()
                self.btn.config(text='+')

        def toggle(self):
            self.set_expanded(not self.expanded)

    class App(BaseTk):
        def __init__(self):
            super().__init__()
            self.title('PDF 图幅批量检测工具')
            self.geometry('840x700')
            self.minsize(780, 500)
            self._set_window_icon()

            self.rows = []
            self.stat_rows = []
            self.stat_cols = list(STAT_COLS)
            self.sections = []
            self.all_expanded = False

            self._scan_queue = queue.Queue()
            self._cancel_event = None
            self._scanning = False
            self._on_scan_done_cb = None

            self._build()
            if HAS_DND:
                self._enable_dnd()

        def _set_window_icon(self):
            base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
            ico = os.path.join(base, 'assets', 'app_icon.ico')
            if os.path.isfile(ico):
                try:
                    self.iconbitmap(ico)
                except Exception:
                    pass

        def _build(self):
            top = ttk.Frame(self)
            top.pack(fill='x', padx=10, pady=(8, 4))

            self.btn_folder = ttk.Button(top, text='选择文件夹', command=self.pick_folder)
            self.btn_folder.pack(side='left')
            self.btn_files = ttk.Button(top, text='选择 PDF 文件', command=self.pick_files)
            self.btn_files.pack(side='left', padx=(6, 0))

            ttk.Separator(top, orient='vertical').pack(side='left', fill='y', padx=10)

            self.btn_copy = ttk.Button(top, text='复制统计表', command=self.copy_stat_table)
            self.btn_copy.pack(side='left')
            self.btn_export_txt = ttk.Button(top, text='导出 TXT', command=self.export_txt)
            self.btn_export_txt.pack(side='left', padx=(6, 0))
            self.btn_export_csv = ttk.Button(top, text='导出明细 CSV', command=self.export_csv)
            self.btn_export_csv.pack(side='left', padx=(6, 0))

            ttk.Separator(top, orient='vertical').pack(side='left', fill='y', padx=10)

            self.btn_toggle_all = ttk.Button(top, text='全部展开', command=self.toggle_all)
            self.btn_toggle_all.pack(side='left')
            self.btn_clear = ttk.Button(top, text='清空', command=self.clear)
            self.btn_clear.pack(side='left', padx=(6, 0))
            self.btn_cancel = ttk.Button(
                top, text='取消扫描', command=self.cancel_scan, state='disabled')
            self.btn_cancel.pack(side='left', padx=(6, 0))

            # 第二行：提示与作者信息
            sub = ttk.Frame(self)
            sub.pack(fill='x', padx=10, pady=(0, 6))
            hint = '文件夹默认收起，点 + 展开复核明细'
            if HAS_DND:
                hint += ' · 支持直接拖入文件夹或 PDF'
            ttk.Label(sub, text=hint, foreground='#666').pack(side='left')
            ttk.Label(sub, text='作者：张裕锋', foreground='#888').pack(side='right')

            # 主内容滚动区域（同时支持垂直和水平滚动）
            wrap = ttk.Frame(self)
            wrap.pack(fill='both', expand=True, padx=10, pady=(0, 4))
            wrap.rowconfigure(0, weight=1)
            wrap.columnconfigure(0, weight=1)

            self.canvas = tk.Canvas(wrap, highlightthickness=0, bg='white')
            vbar = ttk.Scrollbar(wrap, orient='vertical', command=self.canvas.yview)
            hbar = ttk.Scrollbar(wrap, orient='horizontal', command=self.canvas.xview)
            self.canvas.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)

            self.canvas.grid(row=0, column=0, sticky='nsew')
            vbar.grid(row=0, column=1, sticky='ns')
            hbar.grid(row=1, column=0, sticky='ew')

            self.inner = tk.Frame(self.canvas, bg='white')
            self._win = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')
            self.inner.bind('<Configure>', self._sync_scrollregion)
            self.canvas.bind('<Configure>', self._sync_canvas_width)
            self.bind_all('<MouseWheel>', self._on_mousewheel)
            self.bind_all('<Shift-MouseWheel>', self._on_shift_mousewheel)

            # 底部状态栏 + 进度条
            foot = ttk.Frame(self)
            foot.pack(fill='x', padx=10, pady=(0, 8))
            self.progress = ttk.Progressbar(foot, mode='determinate', length=180)
            self.status = ttk.Label(
                foot,
                text='就绪 · 解析引擎: %s' % ('pypdf' if HAS_PYPDF else 'regex'),
                anchor='w',
            )
            self.status.pack(side='left', fill='x', expand=True)

        def _enable_dnd(self):
            self.drop_target_register(DND_FILES)
            self.dnd_bind('<<Drop>>', self._on_drop)

        def _on_drop(self, event):
            if self._scanning:
                return
            paths = list(self.tk.splitlist(event.data))
            if not paths:
                return
            if len(paths) == 1 and os.path.isdir(paths[0]):
                self.start_scan(folder=paths[0])
                return
            groups = {}
            for p in paths:
                if os.path.isdir(p):
                    sub = scan_folder(p)
                    folder_name = os.path.basename(os.path.normpath(p))
                    for g, flist in sub.items():
                        target_g = folder_name if g == '(根目录)' else os.path.join(folder_name, g)
                        groups.setdefault(target_g, []).extend(flist)
                elif os.path.isfile(p) and p.lower().endswith('.pdf'):
                    groups.setdefault('拖入文件', []).append((os.path.basename(p), p))
            if groups:
                self.start_scan(custom_groups=groups)

        def _sync_scrollregion(self, _event=None):
            bbox = self.canvas.bbox('all')
            if bbox:
                self.canvas.configure(scrollregion=bbox)
            self._sync_canvas_width()

        def _sync_canvas_width(self, _event=None):
            cw = self.canvas.winfo_width()
            req_w = self.inner.winfo_reqwidth()
            if cw > 1:
                self.canvas.itemconfig(self._win, width=max(cw, req_w))

        def _is_in_scrollable_tree(self, widget):
            w = widget
            while w is not None:
                if isinstance(w, ttk.Treeview):
                    first, last = w.yview()
                    return not (first <= 0.0 and last >= 1.0)
                w = getattr(w, 'master', None)
            return False

        def _on_mousewheel(self, event):
            if self._is_in_scrollable_tree(event.widget):
                return
            first, last = self.canvas.yview()
            if first <= 0.0 and last >= 1.0:
                return
            step = int(-event.delta / 120) if event.delta else 0
            if step:
                self.canvas.yview_scroll(step, 'units')

        def _on_shift_mousewheel(self, event):
            first, last = self.canvas.xview()
            if first <= 0.0 and last >= 1.0:
                return
            step = int(-event.delta / 120) if event.delta else 0
            if step:
                self.canvas.xview_scroll(step, 'units')

        def _set_scanning_state(self, active):
            self._scanning = active
            state = 'disabled' if active else 'normal'
            for btn in (self.btn_folder, self.btn_files, self.btn_clear):
                btn.config(state=state)
            self.btn_cancel.config(state='normal' if active else 'disabled')
            if active:
                self.progress['value'] = 0
                self.progress.pack(side='right', padx=(10, 0))
            else:
                self.progress.pack_forget()

        def pick_folder(self):
            d = filedialog.askdirectory(title='选择总文件夹')
            if d:
                self.start_scan(folder=d)

        def pick_files(self):
            fs = filedialog.askopenfilenames(
                title='选择 PDF 文件', filetypes=[('PDF 文件', '*.pdf')])
            if fs:
                self.start_scan(files=list(fs))

        def cancel_scan(self):
            if self._cancel_event is not None:
                self._cancel_event.set()
                self.status.config(text='正在取消…')

        def clear(self):
            if self._scanning:
                return
            for w in self.inner.winfo_children():
                w.destroy()
            self.rows = []
            self.stat_rows = []
            self.stat_cols = list(STAT_COLS)
            self.sections = []
            self.all_expanded = False
            self.btn_toggle_all.config(text='全部展开')
            self.canvas.yview_moveto(0)
            self.canvas.xview_moveto(0)
            self.status.config(
                text='就绪 · 解析引擎: %s' % ('pypdf' if HAS_PYPDF else 'regex'))

        def toggle_all(self):
            if not self.sections:
                return
            self.all_expanded = not self.all_expanded
            for sec in self.sections:
                sec.set_expanded(self.all_expanded)
            self.btn_toggle_all.config(text='全部收起' if self.all_expanded else '全部展开')
            self.after_idle(self._sync_scrollregion)

        def _copy_single_group(self, name, cols, stats, sheets):
            row = [name] + [stats.get(c, 0) for c in cols] + [sheets]
            tsv = _build_stat_tsv(cols, [row])
            self.clipboard_clear()
            self.clipboard_append(tsv)
            self.status.config(text='已复制分组「%s」统计表，可直接粘贴到 Excel' % name)

        def copy_stat_table(self):
            if not self.stat_rows:
                messagebox.showinfo('提示', '没有可复制的统计数据')
                return
            tsv = _build_stat_tsv(self.stat_cols, self.stat_rows)
            self.clipboard_clear()
            self.clipboard_append(tsv)
            self.status.config(text='已复制全部底图张数统计表，可直接粘贴到 Excel')

        def start_scan(self, folder=None, files=None, custom_groups=None, on_done=None):
            if self._scanning:
                return
            self.clear()
            self._on_scan_done_cb = on_done
            self._cancel_event = threading.Event()
            self._set_scanning_state(True)
            self.status.config(text='正在检索 PDF 文件…')

            cancel_ev = self._cancel_event

            def _worker():
                try:
                    if custom_groups is not None:
                        groups = custom_groups
                    elif folder:
                        groups = scan_folder(folder)
                    else:
                        groups = {'所选文件': [(os.path.basename(p), p) for p in files]}

                    if not groups:
                        self._scan_queue.put(('empty', None))
                        return

                    def _on_prog(done, total, cur_name):
                        self._scan_queue.put(('progress', (done, total, cur_name)))

                    group_data, all_cols, cancelled = analyze_groups(
                        groups,
                        use_cropbox=True,
                        on_progress=_on_prog,
                        cancel_event=cancel_ev,
                    )
                    self._scan_queue.put(('done', (group_data, all_cols, cancelled)))
                except Exception as e:
                    import traceback
                    self._scan_queue.put(('error', (e, traceback.format_exc())))

            threading.Thread(target=_worker, daemon=True).start()
            self.after(40, self._poll_scan_queue)

        def _poll_scan_queue(self):
            finished = False
            latest_prog = None

            try:
                while True:
                    kind, payload = self._scan_queue.get_nowait()
                    if kind == 'progress':
                        latest_prog = payload
                    elif kind == 'empty':
                        finished = True
                        self._set_scanning_state(False)
                        if self._on_scan_done_cb is None:
                            messagebox.showinfo('提示', '未发现 PDF 文件')
                        self.status.config(text='未发现 PDF 文件')
                        self._finish_callback(None)
                    elif kind == 'done':
                        finished = True
                        group_data, all_cols, cancelled = payload
                        self._set_scanning_state(False)
                        self._render_results(group_data, all_cols, cancelled)
                        self._finish_callback(None)
                    elif kind == 'error':
                        finished = True
                        err, tb = payload
                        self._set_scanning_state(False)
                        self.status.config(text='出错: %s' % err)
                        if self._on_scan_done_cb is None:
                            messagebox.showerror('扫描出错', '%s\n\n%s' % (err, tb))
                        self._finish_callback(tb)
            except queue.Empty:
                pass

            if latest_prog is not None and not finished:
                done, total, cur_name = latest_prog
                if total > 0:
                    self.progress['maximum'] = total
                    self.progress['value'] = done
                self.status.config(text='扫描中 (%d/%d)：%s' % (done, total, cur_name))

            if not finished:
                self.after(40, self._poll_scan_queue)

        def _finish_callback(self, err_tb):
            cb = self._on_scan_done_cb
            self._on_scan_done_cb = None
            if cb is not None:
                cb(err_tb)

        def _render_results(self, group_data, all_cols, cancelled):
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

                sec = FolderSection(
                    self.inner, g, nfiles, pages,
                    all_cols, stats, sheets, items,
                    on_copy_one=self._copy_single_group,
                )
                sec.pack(fill='x', anchor='w')
                self.sections.append(sec)

            if len(group_data) > 1:
                bar = tk.Frame(self.inner, bg='white')
                bar.pack(fill='x', pady=(14, 6))
                tk.Label(
                    bar,
                    text='总计（%d 个文件夹 · %d 个 PDF · %d 页）'
                    % (len(group_data), total_files, total_pages),
                    bg='white', font=('', 10, 'bold'),
                ).pack(anchor='w', pady=(0, 2))
                build_stat_table(bar, all_cols, total_stats, grand).pack(
                    anchor='w', padx=(34, 0))
                self.stat_rows.append(
                    ['总计'] + [total_stats.get(c, 0) for c in all_cols] + [grand])

            prefix = '已取消（部分结果）' if cancelled else '完成'
            self.status.config(
                text='%s：%d 个文件夹 · %d 个 PDF · %d 页（引擎: %s）'
                % (prefix, len(group_data), total_files, total_pages,
                   'pypdf' if HAS_PYPDF else 'regex'))
            self.after_idle(self._sync_scrollregion)

        def export_txt(self):
            if not self.stat_rows:
                messagebox.showinfo('提示', '没有可导出的数据')
                return
            p = filedialog.asksaveasfilename(
                title='导出 TXT', defaultextension='.txt',
                filetypes=[('文本文件', '*.txt')],
                initialfile='图幅统计.txt',
            )
            if not p:
                return
            try:
                content = '【底图张数统计】\n' + _build_stat_tsv(self.stat_cols, self.stat_rows) + '\n'
                with open(p, 'w', encoding='utf-8-sig') as f:
                    f.write(content)
                self.status.config(text='已导出 TXT: %s' % p)
            except OSError as e:
                messagebox.showerror('导出失败', '无法写入文件：\n%s' % e)

        def export_csv(self):
            if not self.rows:
                messagebox.showinfo('提示', '没有可导出的文件明细')
                return
            p = filedialog.asksaveasfilename(
                title='导出明细 CSV', defaultextension='.csv',
                filetypes=[('CSV 文件', '*.csv')],
                initialfile='图幅明细.csv',
            )
            if not p:
                return
            try:
                _write_detail_csv(p, self.rows)
                self.status.config(text='已导出明细 CSV: %s' % p)
            except OSError as e:
                messagebox.showerror('导出失败', '无法写入文件：\n%s' % e)

    app = App()
    if selftest:
        folder, out = selftest

        def _on_selftest_done(err_tb):
            if err_tb:
                msg = 'SELFTEST_FAIL\n' + err_tb
            else:
                n = len(app.inner.winfo_children())
                msg = 'SELFTEST_OK sections=%d' % n
            with open(out, 'w', encoding='utf-8') as f:
                f.write(msg)
            app.destroy()

        app.after(150, lambda: app.start_scan(folder=folder, on_done=_on_selftest_done))
    app.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='app.py',
        description='PDF 图幅批量检测工具（支持桌面 GUI、CLI 批处理与自测模式）',
    )
    parser.add_argument(
        '--cli', nargs='+', metavar=('FOLDER', 'OUT_TXT'),
        help='CLI 模式：传入 <PDF文件夹> [结果输出.txt]，省略输出路径或填 - 时打印到控制台',
    )
    parser.add_argument(
        '--csv', metavar='OUT_CSV',
        help='CLI 模式下同时导出逐文件明细 CSV',
    )
    parser.add_argument(
        '--mediabox', action='store_true',
        help='CLI 模式下强制仅按 MediaBox 统计（默认优先按可见 CropBox 统计）',
    )
    parser.add_argument(
        '--selftest', nargs=2, metavar=('FOLDER', 'OUT_TXT'),
        help='GUI 自测模式：扫描指定目录并将结果写入文件后退出',
    )
    args = parser.parse_args(argv)

    if args.cli:
        folder = args.cli[0]
        out_path = args.cli[1] if len(args.cli) >= 2 else None
        run_cli(folder, out_path, csv_path=args.csv, use_cropbox=not args.mediabox)
    elif args.selftest:
        run_gui(selftest=(args.selftest[0], args.selftest[1]))
    else:
        run_gui()


if __name__ == '__main__':
    main()
