# -*- coding: utf-8 -*-
"""
PDF 图幅检测核心模块
- 优先使用 pypdf 解析页面（支持压缩对象流、CropBox、UserUnit、继承旋转与空密码权限加密）
- 失败或无 pypdf 时使用 mmap + bytes 正则兜底（低内存占用）
- 逐页归类统计底图张数，解决合订本多尺寸混合统计失真与 A5/自定义漏计问题
"""
import mmap
import os
import re

try:
    from pypdf import PdfReader
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False

SIZES = [
    ('A0', 841, 1189),
    ('A1', 594, 841),
    ('A2', 420, 594),
    ('A3', 297, 420),
    ('A4', 210, 297),
    ('A5', 148, 210),
]

# 常规加长（1/4 步进）与 A0 国标 1/8 步进
EXT_QUARTER_LABELS = [(1.25, '+1/4'), (1.5, '+1/2'), (1.75, '+3/4')]
EXT_A0_EIGHTH_LABELS = [
    (1.125, '+1/8'),
    (1.375, '+3/8'),
    (1.625, '+5/8'),
    (1.875, '+7/8'),
]

# 底图张数统计表默认列（行业口径：+ = +1/4，++ = +1/2）
STAT_COLS = [
    'A0++', 'A0+', 'A0',
    'A1++', 'A1+', 'A1',
    'A2++', 'A2+', 'A2',
    'A3', 'A4',
]

BASES = ['A0', 'A1', 'A2', 'A3', 'A4', 'A5']

_RE_MEDIABOX = re.compile(
    rb'/MediaBox\s*\[\s*([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+'
    rb'([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s*\]'
)
_RE_CROPBOX = re.compile(
    rb'/CropBox\s*\[\s*([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+'
    rb'([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s*\]'
)
_RE_PAGE_TYPE = re.compile(rb'/Type\s*/Page(?![a-zA-Z])')
_RE_ROTATE = re.compile(rb'/Rotate\s+([+-]?\d+)')
_RE_USERUNIT = re.compile(rb'/UserUnit\s+(\d+(?:\.\d+)?)')


def tol(length):
    return max(3.0, length * 0.005)


def natural_key(text):
    """自然排序键：支持数字按数值大小比较（1, 2, 10 而非 1, 10, 2）"""
    parts = re.split(r'(\d+)', str(text).lower())
    return [(0, int(p)) if p.isdigit() else (1, p) for p in parts]


def match_size(w, h):
    """w/h 单位 mm，返回图幅名"""
    sw, sh = min(w, h), max(w, h)
    # 1. 标准图幅
    for name, bw, bh in SIZES:
        if abs(sw - bw) <= tol(bw) and abs(sh - bh) <= tol(bh):
            return name

    # 2. 长边加长图幅
    for name, bw, bh in SIZES:
        if abs(sw - bw) > tol(bw) or sh <= bh:
            continue
        ratio = sh / bh

        # +1/4, +1/2, +3/4
        for r, label in EXT_QUARTER_LABELS:
            if abs(sh - bh * r) <= tol(bh * r):
                return name + label

        # A0 国标 1/8 步进 (+1/8, +3/8, +5/8, +7/8)
        if name == 'A0':
            for r, label in EXT_A0_EIGHTH_LABELS:
                if abs(sh - bh * r) <= tol(bh * r):
                    return name + label

        # 整数倍加长 (×2, ×3, ...)
        n = round(ratio)
        if n >= 2 and abs(ratio - n) < 0.03:
            return '%s×%d' % (name, n)

        # 超 2 倍 1/4 步进加长 (如 ×2+1/4, ×2+1/2, ×2+3/4)
        q = round(ratio * 4)
        if q >= 9 and q % 4 != 0:
            target = bh * (q / 4.0)
            if abs(sh - target) <= tol(target):
                frac = {1: '+1/4', 2: '+1/2', 3: '+3/4'}[q % 4]
                return '%s×%d%s' % (name, q // 4, frac)

    return '自定义'


def stat_col_of(size):
    """图幅名 → 底图张数表列名（行业口径）
    A0      → 'A0'
    A0+1/4  → 'A0+'
    A0+1/2  → 'A0++'
    A0+3/4  → 'A0+3/4'
    A0×2    → 'A0×2'
    A5      → 'A5'
    自定义  → '自定义'
    """
    if size == '自定义':
        return '自定义'
    m = re.match(r'^(A\d)(.*)$', size)
    if not m:
        return '自定义'
    base, ext = m.group(1), m.group(2)
    if base not in BASES:
        return '自定义'
    if not ext:
        return base
    if ext == '+1/4':
        return base + '+'
    if ext == '+1/2':
        return base + '++'
    return base + ext


def _ext_amount(ext):
    """将列名中的加长后缀转为数值权重用于排序"""
    if not ext:
        return 0.0
    fixed = {
        '+1/8': 0.125,
        '+': 0.25,
        '+1/4': 0.25,
        '+3/8': 0.375,
        '++': 0.5,
        '+1/2': 0.5,
        '+5/8': 0.625,
        '+3/4': 0.75,
        '+7/8': 0.875,
    }
    if ext in fixed:
        return fixed[ext]
    m = re.match(r'^×(\d+)(?:\+(\d+)/(\d+))?$', ext)
    if m:
        val = float(m.group(1))
        if m.group(2) and m.group(3):
            val += float(m.group(2)) / float(m.group(3))
        return val
    return 0.9


def col_rank(col):
    """统计列排序：A0→A5，同一图幅内加长量大的排前面，自定义排最后"""
    if col == '自定义':
        return (98, 0.0)
    m = re.match(r'^(A\d)(.*)$', col)
    if not m:
        return (99, 0.0)
    base, ext = m.group(1), m.group(2)
    bi = BASES.index(base) if base in BASES else 99
    return (bi, -_ext_amount(ext))


def sort_cols(extra_cols):
    """将默认列与动态扩展列按行业顺序合并排序"""
    return sorted(set(STAT_COLS) | set(extra_cols), key=col_rank)


def _result_from_pages(page_dims, engine='pypdf', has_user_unit=False):
    """根据逐页 (w_mm, h_mm, rot_norm) 列表汇总单文件分析结果"""
    freq = {}
    dim_samples = {}
    size_counts = {}
    col_counts = {}
    rot_angles = set()

    for w_mm, h_mm, rot in page_dims:
        rot_norm = int(rot) % 360
        if rot_norm:
            rot_angles.add(rot_norm)
        k = (round(w_mm), round(h_mm))
        freq[k] = freq.get(k, 0) + 1
        if k not in dim_samples:
            dim_samples[k] = (w_mm, h_mm)
        sz = match_size(w_mm, h_mm)
        size_counts[sz] = size_counts.get(sz, 0) + 1
        col = stat_col_of(sz)
        col_counts[col] = col_counts.get(col, 0) + 1

    main_key = max(freq, key=lambda k: freq[k])
    main_wmm, main_hmm = dim_samples[main_key]
    main_size = match_size(main_wmm, main_hmm)
    sorted_rots = sorted(rot_angles)

    return {
        'pages': len(page_dims),
        'wmm': main_wmm,
        'hmm': main_hmm,
        'size': main_size,
        'orient': '横' if main_wmm > main_hmm else '纵',
        'variants': len(freq),
        'size_counts': size_counts,
        'col_counts': col_counts,
        'rot': sorted_rots[0] if sorted_rots else 0,
        'rot_angles': sorted_rots,
        'engine': engine,
        'has_user_unit': has_user_unit,
    }


def analyze_pypdf(path, use_cropbox=True):
    reader = PdfReader(path, strict=False)
    if reader.is_encrypted:
        try:
            decrypted = reader.decrypt('')
        except Exception as e:
            raise ValueError('PDF 已加密，无法解密: %s' % e)
        if not decrypted:
            raise ValueError('PDF 已加密，需要打开密码')

    page_dims = []
    has_user_unit = False

    for page in reader.pages:
        mb = page.mediabox
        ml, mb_b, mr, mt = float(mb.left), float(mb.bottom), float(mb.right), float(mb.top)
        left, bottom, right, top = ml, mb_b, mr, mt

        if use_cropbox:
            try:
                cb = page.cropbox
                cl, cb_b, cr, ct = float(cb.left), float(cb.bottom), float(cb.right), float(cb.top)
                il, ib = max(ml, cl), max(mb_b, cb_b)
                ir, it = min(mr, cr), min(mt, ct)
                if ir > il and it > ib:
                    left, bottom, right, top = il, ib, ir, it
            except Exception:
                pass

        w_pt = abs(right - left)
        h_pt = abs(top - bottom)
        if w_pt <= 0 or h_pt <= 0:
            continue

        uu = 1.0
        try:
            raw_uu = getattr(page, 'user_unit', 1.0)
            if raw_uu is not None:
                val = float(raw_uu)
                if val > 0:
                    uu = val
                    if abs(uu - 1.0) > 1e-6:
                        has_user_unit = True
        except Exception:
            uu = 1.0

        w_mm = w_pt * uu * 25.4 / 72.0
        h_mm = h_pt * uu * 25.4 / 72.0

        try:
            rot = int(getattr(page, 'rotation', 0) or 0) % 360
        except Exception:
            raw_r = page.get('/Rotate')
            rot = int(raw_r) % 360 if raw_r else 0

        if rot in (90, 270):
            w_mm, h_mm = h_mm, w_mm
        page_dims.append((w_mm, h_mm, rot))

    if not page_dims:
        raise ValueError('无有效页面')
    return _result_from_pages(page_dims, engine='pypdf', has_user_unit=has_user_unit)


def _extract_boxes_bytes(data, use_cropbox=True):
    """在字节缓冲区中提取页面尺寸、旋转与 UserUnit"""
    box_re = _RE_CROPBOX if use_cropbox else _RE_MEDIABOX
    raw_boxes = []
    for m in box_re.finditer(data):
        w = abs(float(m.group(3)) - float(m.group(1)))
        h = abs(float(m.group(4)) - float(m.group(2)))
        if w > 0 and h > 0:
            raw_boxes.append((w, h))

    if use_cropbox and not raw_boxes:
        for m in _RE_MEDIABOX.finditer(data):
            w = abs(float(m.group(3)) - float(m.group(1)))
            h = abs(float(m.group(4)) - float(m.group(2)))
            if w > 0 and h > 0:
                raw_boxes.append((w, h))

    if not raw_boxes:
        raise ValueError('未找到 MediaBox')

    # 若 MediaBox 仅写在父节点 /Pages 上（继承），按 /Type /Page 数量展开
    page_count = len(_RE_PAGE_TYPE.findall(data))
    if len(raw_boxes) == 1 and page_count > 1:
        raw_boxes = raw_boxes * page_count

    uu = 1.0
    has_user_unit = False
    uu_m = _RE_USERUNIT.search(data)
    if uu_m:
        val = float(uu_m.group(1))
        if val > 0:
            uu = val
            if abs(uu - 1.0) > 1e-6:
                has_user_unit = True

    rot_m = _RE_ROTATE.search(data)
    rot = int(rot_m.group(1)) % 360 if rot_m else 0

    page_dims = []
    for w_pt, h_pt in raw_boxes:
        w_mm = w_pt * uu * 25.4 / 72.0
        h_mm = h_pt * uu * 25.4 / 72.0
        if rot in (90, 270):
            w_mm, h_mm = h_mm, w_mm
        page_dims.append((w_mm, h_mm, rot))
    return _result_from_pages(page_dims, engine='regex', has_user_unit=has_user_unit)


def analyze_regex(path, use_cropbox=True):
    size = os.path.getsize(path)
    if size == 0:
        raise ValueError('空文件')
    with open(path, 'rb') as f:
        try:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                return _extract_boxes_bytes(mm, use_cropbox=use_cropbox)
        except (ValueError, OSError):
            return _extract_boxes_bytes(f.read(), use_cropbox=use_cropbox)


def analyze(path, use_cropbox=True):
    pypdf_err = None
    if HAS_PYPDF:
        try:
            return analyze_pypdf(path, use_cropbox=use_cropbox)
        except Exception as e:
            pypdf_err = e
            # 若明确因密码加密失败，不再盲目正则误报
            if '需要打开密码' in str(e):
                raise
    try:
        return analyze_regex(path, use_cropbox=use_cropbox)
    except Exception:
        if pypdf_err is not None:
            raise pypdf_err
        raise


def scan_folder(root):
    """返回 {子文件夹名: [(显示名, pdf 绝对路径)]}，根目录直属文件归入 '(根目录)'"""
    groups = {}
    root = os.path.abspath(root)
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            if not fn.lower().endswith('.pdf'):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            parts = rel.split(os.sep)
            if len(parts) >= 2:
                g = parts[0]
                display = os.path.join(*parts[1:]) if len(parts) > 2 else fn
            else:
                g = '(根目录)'
                display = fn
            groups.setdefault(g, []).append((display, full))
    return groups


def format_notes(r):
    """生成文件备注：混合尺寸明细、旋转角度、UserUnit 等"""
    notes = []
    size_counts = r.get('size_counts') or {}
    if len(size_counts) > 1:
        ordered = sorted(
            size_counts.items(),
            key=lambda kv: col_rank(stat_col_of(kv[0])),
        )
        detail = ', '.join('%s×%d' % (k, v) for k, v in ordered)
        notes.append('含%d种图幅(%s)' % (len(size_counts), detail))
    elif r.get('variants', 1) > 1:
        notes.append('含%d种尺寸/方向' % r['variants'])

    rot_angles = r.get('rot_angles') or ([r['rot']] if r.get('rot') else [])
    if rot_angles:
        notes.append('旋转%s' % '/'.join('%d°' % a for a in rot_angles))

    if r.get('has_user_unit'):
        notes.append('含UserUnit缩放')

    return ' '.join(notes)


def analyze_groups(groups, use_cropbox=True, on_progress=None, cancel_event=None):
    """分析所有分组，返回 (group_data, all_cols, cancelled)
    groups 值支持 [(显示名, 绝对路径)] 或 [绝对路径]（向后兼容）
    group_data: [(组名, 文件数, 总页数, stats字典, 张数, items列表, rows列表)]
    items: (显示名, 页数, 尺寸, 图幅, 方向, 备注)；错误项页数为 '—'
    """
    normalized = {}
    total_files = 0
    for g, flist in groups.items():
        norm_list = []
        for entry in flist:
            if isinstance(entry, (tuple, list)) and len(entry) == 2:
                norm_list.append((entry[0], entry[1]))
            else:
                norm_list.append((os.path.basename(entry), entry))
        norm_list.sort(key=lambda item: natural_key(item[0]))
        normalized[g] = norm_list
        total_files += len(norm_list)

    group_data = []
    extra_cols = set()
    done = 0
    cancelled = False

    for g in sorted(normalized, key=natural_key):
        flist = normalized[g]
        stats = {}
        pages = sheets = 0
        items = []
        rows = []

        for display_name, fp in flist:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            done += 1
            if on_progress is not None:
                on_progress(done, total_files, display_name)

            try:
                r = analyze(fp, use_cropbox=use_cropbox)
                for col, cnt in r['col_counts'].items():
                    stats[col] = stats.get(col, 0) + cnt
                    if col not in STAT_COLS:
                        extra_cols.add(col)
                pages += r['pages']
                sheets += sum(r['col_counts'].values())
                note_text = format_notes(r)
                dims = '%.1f × %.1f' % (r['wmm'], r['hmm'])
                items.append((display_name, r['pages'], dims, r['size'],
                              r['orient'], note_text))
                rows.append([g, display_name, r['pages'], dims, r['size'],
                             r['orient'], note_text])
            except Exception as e:
                err_msg = '解析失败: %s' % e
                items.append((display_name, '—', '—', '—', '—', err_msg))
                rows.append([g, display_name, '', '', '', '', err_msg])

        if items or not cancelled:
            group_data.append((g, len(items), pages, stats, sheets, items, rows))
        if cancelled:
            break

    all_cols = sort_cols(extra_cols)
    return group_data, all_cols, cancelled
