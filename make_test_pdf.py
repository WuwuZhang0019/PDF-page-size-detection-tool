# -*- coding: utf-8 -*-
"""生成本地测试用 PDF 目录夹（默认输出到脚本同级 test-folders/）"""
import os
import sys

DEFAULT_BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test-folders')


def pt(mm):
    return mm * 72.0 / 25.4


def make_pdf(path, pages_mm, rotate=None, crop_mm=None, user_unit=None):
    objs = []
    kids = ' '.join('%d 0 R' % (3 + i) for i in range(len(pages_mm)))
    objs.append('1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj')
    objs.append('2 0 obj<</Type/Pages/Kids[%s]/Count %d>>endobj' % (kids, len(pages_mm)))
    for i, (w, h) in enumerate(pages_mm):
        extra = ''
        if crop_mm and i < len(crop_mm) and crop_mm[i] is not None:
            cw, ch = crop_mm[i]
            extra += '/CropBox[0 0 %.2f %.2f]' % (pt(cw), pt(ch))
        if rotate is not None:
            rot = rotate[i] if isinstance(rotate, (list, tuple)) else rotate
            if rot:
                extra += '/Rotate %d' % rot
        if user_unit is not None:
            extra += '/UserUnit %.4f' % user_unit
        objs.append(
            '%d 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 %.2f %.2f]%s>>endobj'
            % (3 + i, pt(w), pt(h), extra)
        )
    out = '%PDF-1.4\n'
    offsets = []
    for o in objs:
        offsets.append(len(out.encode('latin1')))
        out += o + '\n'
    xref_pos = len(out.encode('latin1'))
    n = len(objs) + 1
    out += 'xref\n0 %d\n0000000000 65535 f \n' % n
    for off in offsets:
        out += '%010d 00000 n \n' % off
    out += 'trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % (n, xref_pos)
    with open(path, 'wb') as f:
        f.write(out.encode('latin1'))


DEFAULT_PLAN = {
    '1': {
        '总平面图-A0.pdf': [(841, 1189)],
        '一层平面-A1.pdf': [(594, 841), (594, 841)],
        '节点详图-A3.pdf': [(297, 420)],
    },
    '2': {
        '立面图-A1加长.pdf': [(594, 1261.5)],  # A1+1/2
        '剖面图-A1.pdf': [(594, 841)],
    },
    '3': {
        '目录-A4.pdf': [(210, 297), (210, 297), (210, 297)],
        '说明-A4横.pdf': [(297, 210)],
        '异形图.pdf': [(500, 700)],           # 自定义
    },
}


def generate(base_dir=DEFAULT_BASE):
    for folder, files in DEFAULT_PLAN.items():
        d = os.path.join(base_dir, folder)
        os.makedirs(d, exist_ok=True)
        for name, pages in files.items():
            make_pdf(os.path.join(d, name), pages)
            print('created', folder, name)
    print('done:', base_dir)


if __name__ == '__main__':
    target = sys.argv[1] if len(sys.argv) >= 2 else DEFAULT_BASE
    generate(target)
