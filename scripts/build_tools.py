#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""掃描儲存庫裡的 .html,更新 tools.json。

規則(不會動你手寫的內容):
  - tools.json 已有的項目:原樣保留(名稱、分類、標籤、備註、順序都不動),只更新 updated 日期
  - 新出現的 .html:自動加入。名稱取自 <title>,分類取自第一層資料夾
    (資料夾名稱和分類 id 比對時不分大小寫;沒有對應分類就自動建一個)
  - 檔案已被刪除的項目:自動移除
  - 「待補」佔位(status 為 pending、路徑以 / 結尾):該資料夾出現檔案後自動移除
  - updated 是自動欄位,取自 git 最後一次提交日期,手動改了下次也會被蓋掉

新加入的項目會排在同分類的最後面,想調整順序就直接改 tools.json 裡的排列。

用法:python3 scripts/build_tools.py    (GitHub Action 也是跑這個)
"""
import html
import json
import os
import re
import subprocess
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
TOOLS = os.path.join(ROOT, 'tools.json')
SKIP_DIRS = {'node_modules', 'fonts', 'scripts', 'img', 'images', 'audio', 'mus', 'assets'}
SKIP_FILES = {'index.html', '404.html'}  # 只略過根目錄的這幾個
PALETTE = ['#B5EAD7', '#C7CEEA', '#FFB7B2', '#FFE5B4', '#BFE3F2', '#FFDAC1', '#E6D4F5', '#D4F0C8']


def scan():
    found = []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = sorted(d for d in dns if not d.startswith('.') and d not in SKIP_DIRS)
        for fn in sorted(fns):
            if not fn.lower().endswith('.html'):
                continue
            rel = os.path.relpath(os.path.join(dp, fn), ROOT).replace(os.sep, '/')
            if rel in SKIP_FILES:
                continue
            found.append(rel)
    return found


def title_of(rel):
    try:
        with open(os.path.join(ROOT, rel), 'rb') as f:
            head = f.read(65536).decode('utf-8', 'ignore')
        m = re.search(r'<title[^>]*>(.*?)</title>', head, re.I | re.S)
        if m:
            t = re.sub(r'\s+', ' ', html.unescape(m.group(1))).strip()
            if t:
                return t
    except OSError:
        pass
    base = os.path.splitext(os.path.basename(rel))[0]
    return re.sub(r'[-_]+', ' ', base).strip() or rel


def updated_of(rel):
    try:
        out = subprocess.run(['git', 'log', '-1', '--format=%cs', '--', rel], cwd=ROOT,
                             capture_output=True, text=True, timeout=30).stdout.strip()
        if re.match(r'^\d{4}-\d{2}-\d{2}$', out):
            return out
    except Exception:
        pass
    try:
        return datetime.fromtimestamp(os.path.getmtime(os.path.join(ROOT, rel))).strftime('%Y-%m-%d')
    except OSError:
        return None


def fmt(v):
    """陣列裡的每個物件各佔一行,其餘用一般 JSON。"""
    if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
        return '[\n' + ',\n'.join('    ' + json.dumps(x, ensure_ascii=False) for x in v) + '\n  ]'
    return json.dumps(v, ensure_ascii=False)


def dump(data):
    return '{\n' + ',\n'.join('  %s: %s' % (json.dumps(k, ensure_ascii=False), fmt(v)) for k, v in data.items()) + '\n}\n'


def main():
    with open(TOOLS, encoding='utf-8') as f:
        data = json.load(f)
    old_text = open(TOOLS, encoding='utf-8').read()
    data.setdefault('version', 1)
    cats = data.setdefault('categories', [])
    items = data.setdefault('items', [])

    files = scan()
    fileset = set(files)
    log = []

    # 1) 移除已不存在的項目、已被補上的待補佔位
    kept = []
    for it in items:
        p = it.get('path', '')
        if it.get('status') == 'pending' and p.endswith('/'):
            if any(x.startswith(p) for x in files):
                log.append('移除待補佔位 ' + p)
                for c in cats:  # 分類副標若只是「待補」,一起清掉
                    if c.get('id') == it.get('category') and c.get('sub') == '待補':
                        c['sub'] = ''
                continue
            kept.append(it)
        elif p.endswith('/') or p.startswith('http'):
            kept.append(it)  # 資料夾或外部連結,不檢查
        elif p in fileset:
            kept.append(it)
        else:
            log.append('移除(檔案已不存在) ' + p)
    items[:] = kept

    # 2) 加入新檔案
    known = {it.get('path') for it in items}
    cat_by = {c['id'].lower(): c for c in cats}

    def sortkey(f):
        return (0 if os.path.basename(f).lower() == 'menu.html' else 1, f.lower())

    for f in sorted((x for x in files if x not in known), key=sortkey):
        seg = f.split('/')[0] if '/' in f else ''
        cid = seg.lower() if seg else 'other'
        if cid not in cat_by:
            c = {'id': cid, 'title': seg or '其他', 'sub': '', 'color': PALETTE[len(cats) % len(PALETTE)]}
            cats.append(c)
            cat_by[cid] = c
            log.append('新增分類 ' + c['title'])
        cat_id = cat_by[cid]['id']
        item = {'title': title_of(f), 'path': f, 'category': cat_id, 'tags': [], 'status': 'active'}
        idx = max([i for i, x in enumerate(items) if x.get('category') == cat_id], default=len(items) - 1) + 1
        items.insert(idx, item)
        log.append('新增 ' + f + '  (' + item['title'] + ')')

    # 3) 更新日期
    for it in items:
        p = it.get('path', '')
        if p in fileset:
            d = updated_of(p)
            if d:
                it['updated'] = d

    new_text = dump(data)
    if new_text == old_text:
        print('tools.json 沒有變動')
        return
    with open(TOOLS, 'w', encoding='utf-8', newline='\n') as f:
        f.write(new_text)
    print('tools.json 已更新')
    for line in log:
        print(' -', line)


if __name__ == '__main__':
    main()
