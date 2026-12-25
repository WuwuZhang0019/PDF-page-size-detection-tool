# -*- coding: utf-8 -*-
"""PDF 图幅检测工具单元测试"""
import csv
import os
import tempfile
import threading
import unittest

import app
from make_test_pdf import make_pdf, pt
import pdf_core


class TestSizingAndOrdering(unittest.TestCase):
    def test_standard_sizes_both_orientations(self):
        cases = [
            (841, 1189, 'A0'), (1189, 841, 'A0'),
            (594, 841, 'A1'), (841, 594, 'A1'),
            (420, 594, 'A2'), (297, 420, 'A3'),
            (210, 297, 'A4'), (148, 210, 'A5'),
        ]
        for w, h, expected in cases:
            self.assertEqual(pdf_core.match_size(w, h), expected, (w, h))

    def test_extended_sizes(self):
        self.assertEqual(pdf_core.match_size(841, 1189 * 1.125), 'A0+1/8')
        self.assertEqual(pdf_core.match_size(841, 1189 * 1.25), 'A0+1/4')
        self.assertEqual(pdf_core.match_size(841, 1189 * 1.375), 'A0+3/8')
        self.assertEqual(pdf_core.match_size(594, 841 * 1.5), 'A1+1/2')
        self.assertEqual(pdf_core.match_size(420, 594 * 1.75), 'A2+3/4')
        self.assertEqual(pdf_core.match_size(841, 1189 * 2), 'A0×2')
        self.assertEqual(pdf_core.match_size(594, 841 * 2.25), 'A1×2+1/4')
        self.assertEqual(pdf_core.match_size(500, 700), '自定义')

    def test_stat_col_and_sort_cols(self):
        self.assertEqual(pdf_core.stat_col_of('A0'), 'A0')
        self.assertEqual(pdf_core.stat_col_of('A0+1/4'), 'A0+')
        self.assertEqual(pdf_core.stat_col_of('A0+1/2'), 'A0++')
        self.assertEqual(pdf_core.stat_col_of('A0+3/4'), 'A0+3/4')
        self.assertEqual(pdf_core.stat_col_of('A5'), 'A5')
        self.assertEqual(pdf_core.stat_col_of('自定义'), '自定义')

        cols = pdf_core.sort_cols({'A0×2', 'A1+3/4', 'A5', '自定义'})
        self.assertLess(cols.index('A0×2'), cols.index('A0++'))
        self.assertLess(cols.index('A1+3/4'), cols.index('A1++'))
        self.assertLess(cols.index('A4'), cols.index('A5'))
        self.assertEqual(cols[-1], '自定义')

    def test_natural_sort(self):
        raw = ['10', '2', '1', '11', '3']
        self.assertEqual(sorted(raw, key=pdf_core.natural_key), ['1', '2', '3', '10', '11'])


class TestPdfParsingEdgeCases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_mixed_size_pdf_counted_per_page(self):
        p = os.path.join(self.dir, '合订本.pdf')
        make_pdf(p, [(210, 297), (594, 841), (594, 841), (420, 594)])
        r = pdf_core.analyze(p)
        self.assertEqual(r['pages'], 4)
        self.assertEqual(r['size'], 'A1')
        self.assertEqual(r['col_counts'], {'A4': 1, 'A1': 2, 'A2': 1})
        note = pdf_core.format_notes(r)
        self.assertIn('含3种图幅', note)
        self.assertIn('A1×2', note)
        self.assertIn('A2×1', note)
        self.assertIn('A4×1', note)

    def test_cropbox_and_mediabox_switch(self):
        p = os.path.join(self.dir, '裁切图.pdf')
        make_pdf(p, [(841, 1189)], crop_mm=[(420, 594)])
        r_crop = pdf_core.analyze(p, use_cropbox=True)
        r_media = pdf_core.analyze(p, use_cropbox=False)
        self.assertEqual(r_crop['size'], 'A2')
        self.assertEqual(r_media['size'], 'A0')

    def test_user_unit_scaling(self):
        p = os.path.join(self.dir, '超长缩放.pdf')
        # MediaBox 为一半 A0，配合 UserUnit=2 应识别为 A0
        make_pdf(p, [(841 / 2.0, 1189 / 2.0)], user_unit=2.0)
        r = pdf_core.analyze(p)
        self.assertEqual(r['size'], 'A0')
        self.assertTrue(r['has_user_unit'])
        self.assertIn('UserUnit', pdf_core.format_notes(r))

    def test_negative_and_per_page_rotation(self):
        p1 = os.path.join(self.dir, '负旋转.pdf')
        make_pdf(p1, [(210, 297)], rotate=-90)
        r1 = pdf_core.analyze(p1)
        self.assertEqual(r1['orient'], '横')
        self.assertEqual(r1['rot'], 270)

        # 第 1 页旋转 90°，第 2-3 页未旋转，主方向应为纵，不被第 1 页污染
        p2 = os.path.join(self.dir, '混合旋转.pdf')
        make_pdf(p2, [(210, 297), (210, 297), (210, 297)], rotate=[90, 0, 0])
        r2 = pdf_core.analyze(p2)
        self.assertEqual(r2['orient'], '纵')
        self.assertEqual(r2['variants'], 2)

    def test_inherited_mediabox_in_regex_fallback(self):
        p = os.path.join(self.dir, 'inherited.pdf')
        raw = (
            '%%PDF-1.4\n'
            '1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
            '2 0 obj<</Type/Pages/MediaBox[0 0 %.2f %.2f]/Kids[3 0 R 4 0 R 5 0 R]/Count 3>>endobj\n'
            '3 0 obj<</Type/Page/Parent 2 0 R>>endobj\n'
            '4 0 obj<</Type/Page/Parent 2 0 R>>endobj\n'
            '5 0 obj<</Type/Page/Parent 2 0 R>>endobj\n'
            '%%%%EOF\n'
        ) % (pt(210), pt(297))
        with open(p, 'wb') as f:
            f.write(raw.encode('latin1'))
        r = pdf_core.analyze_regex(p)
        self.assertEqual(r['pages'], 3)
        self.assertEqual(r['size'], 'A4')

    @unittest.skipUnless(pdf_core.HAS_PYPDF, 'requires pypdf')
    def test_encrypted_pdfs(self):
        from pypdf import PdfWriter

        # 权限加密（空打开密码）应可正常解析
        p_owner = os.path.join(self.dir, '权限加密.pdf')
        w1 = PdfWriter()
        w1.add_blank_page(width=pt(594), height=pt(841))
        w1.encrypt(user_password='', owner_password='secret')
        with open(p_owner, 'wb') as f:
            w1.write(f)
        r = pdf_core.analyze(p_owner)
        self.assertEqual(r['size'], 'A1')

        # 带打开密码的 PDF 应明确报密码错误
        p_user = os.path.join(self.dir, '需密码.pdf')
        w2 = PdfWriter()
        w2.add_blank_page(width=pt(210), height=pt(297))
        w2.encrypt(user_password='1234', owner_password='secret')
        with open(p_user, 'wb') as f:
            w2.write(f)
        with self.assertRaises(ValueError) as ctx:
            pdf_core.analyze(p_user)
        self.assertIn('密码', str(ctx.exception))

    def test_group_totals_match_sum_and_nested_names(self):
        for sub in ('2', '10', os.path.join('1', '初版'), os.path.join('1', '终版')):
            os.makedirs(os.path.join(self.dir, sub), exist_ok=True)
        make_pdf(os.path.join(self.dir, '1', '初版', '01.pdf'), [(148, 210)])  # A5
        make_pdf(os.path.join(self.dir, '1', '终版', '01.pdf'), [(500, 700)])  # 自定义
        make_pdf(os.path.join(self.dir, '2', 'mix.pdf'), [(210, 297), (841, 1189)])
        make_pdf(os.path.join(self.dir, '10', 'a0x2.pdf'), [(841, 1189 * 2)])

        groups = pdf_core.scan_folder(self.dir)
        group_data, all_cols, cancelled = pdf_core.analyze_groups(groups)
        self.assertFalse(cancelled)
        self.assertEqual([g[0] for g in group_data], ['1', '2', '10'])
        self.assertIn('A5', all_cols)
        self.assertIn('自定义', all_cols)
        self.assertIn('A0×2', all_cols)

        # 每一组：各列之和必须严格等于总张数
        for _g, _nf, pages, stats, sheets, _items, _rows in group_data:
            self.assertEqual(sum(stats.values()), sheets)
            self.assertEqual(pages, sheets)

        # 组 '1' 下嵌套重名文件应携带相对子路径区分
        names_g1 = [it[0] for it in group_data[0][5]]
        self.assertEqual(len(set(names_g1)), 2)

    def test_cancel_event(self):
        os.makedirs(os.path.join(self.dir, 'g1'), exist_ok=True)
        make_pdf(os.path.join(self.dir, 'g1', 'a.pdf'), [(210, 297)])
        ev = threading.Event()
        ev.set()
        _gd, _cols, cancelled = pdf_core.analyze_groups(
            pdf_core.scan_folder(self.dir), cancel_event=ev)
        self.assertTrue(cancelled)

    def test_tsv_and_csv_formatting(self):
        tsv = app._build_stat_tsv(['A0', 'A4'], [['组1', 0, 3, 3], ['空组', 0, 0, 0]])
        lines = tsv.splitlines()
        self.assertEqual(lines[0], '文件夹\tA0\tA4\t总张数')
        self.assertEqual(lines[1], '组1\t\t3\t3')
        self.assertEqual(lines[2], '空组\t\t\t0')

        csv_out = os.path.join(self.dir, 'detail.csv')
        app._write_detail_csv(csv_out, [['组1', 'a.pdf', 1, '210.0 × 297.0', 'A4', '纵', '']])
        with open(csv_out, 'r', encoding='utf-8-sig', newline='') as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][1], 'a.pdf')


if __name__ == '__main__':
    unittest.main()
