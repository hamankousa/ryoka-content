"""guide.py（楽譜を下敷きにした採譜）の出来を確かめる。楽譜を材料に使っているので、楽譜との一致では測れない。
使い方（コンテナの中）:
  python check_guide.py sung [録音ID ...]     歌声との一致を、録音だけから起こした旋律（transcribe.py）と比べる
  python check_guide.py trap [録音ID ...]     楽譜の音をわざと変えて渡し、歌を聞いて元に戻せるかを調べる
  python check_guide.py chance [録音ID ...]   別の曲の楽譜を渡し、偶然でもどのくらい合って見えるかを調べる（1曲に数分かかる）
出力: 1曲ごとに /work/out/check/<sung|trap|chance>/<録音ID>.json と画面。sung の結果は write_midi.py が確かさの区分に使う
"""
import os, sys, glob, json, zlib
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guide as G
import transcribe as TR
HOP = G.HOP


def roll(notes, T):
    r = np.full(T, np.nan)
    for n in notes:
        r[int(round(n[0] / HOP)):int(round(n[1] / HOP))] = n[2]
    return r


def sung(sid):
    """声が測れたコマ（語りを除く）のうち、音符があって高さが合う割合。オクターブの取り違えは区別しない。"""
    old = json.load(open(os.path.join(G.NOTES, sid + '.json')))
    new = json.load(open(os.path.join(G.OUT, sid + '.json')))
    d = TR.load(sid)
    x, v, _ = G.prepare(d, old)
    # 物差しは採譜に使っていない別の測り方（Praat）。ある所だけで比べる
    y = d['praat'].copy(); y[:int(round(old.get('song_start', 0) / HOP))] = np.nan
    # 歌っている時間（音量がある時間）。transcribe.py の coverage と同じ決め方
    raw = d['raw'].copy(); raw[:int(round(old.get('song_start', 0) / HOP))] = np.nan
    db = 20 * np.log10(np.maximum(d['rms'], 1e-6))
    loud = db >= np.median(db[~np.isnan(raw)]) - 12.0
    loud[:int(round(old.get('song_start', 0) / HOP))] = False
    res = dict(id=sid)
    for name, r, folder in (('old', old, G.NOTES), ('new', new, G.OUT)):
        tune = np.load(os.path.join(folder, sid + '.tune.npy'))
        n = min(len(x), len(tune))
        q = roll(r['notes'], n)
        for tag, z in (('py', x), ('pr', y)):
            ok = ~np.isnan(z[:n])
            dd = np.abs(G.fold(z[:n] - tune[:n] - q))
            res[name + '_' + tag] = [int(ok.sum()), int((ok & ~np.isnan(q)).sum()), int((ok & (dd < 0.5)).sum()), int((ok & (dd < 1.0)).sum())]
        res[name + '_n'] = len(r['notes'])
        res[name + '_cover'] = round(float((loud[:n] & ~np.isnan(q)).sum() / max(1, loud[:n].sum())), 3)
    return res


def trap(sid, share=0.1):
    """楽譜の音の1割を ±1〜3 半音ずらして渡す。"""
    rng = np.random.default_rng(zlib.crc32(sid.encode()))
    ref, _, r0 = G.build(sid)
    if ref is None:
        return None
    pit = r0['pit'].copy()
    N = len(pit)
    idx = rng.choice(N, max(1, int(round(N * share))), replace=False)
    amt = rng.choice([-3, -2, -1, 1, 2, 3], len(idx))
    pit[idx] += amt
    out, _, r1 = G.build(sid, pit_override=pit)
    if out is None:
        return None
    wrong = dict(zip(idx.tolist(), amt.tolist()))
    n_occ = np.bincount([q[0] for q in r1['path']], minlength=N)
    right = {}                                    # 正しい楽譜を渡したときの答え（音符の番号 → 出てくるところ）
    for n in ref['notes']:
        if n[6] >= 0:
            right.setdefault(n[6], []).append(n)
    rows, n_other, changed = [], 0, 0
    for n in out['notes']:
        if n[6] < 0:
            continue
        near = min(right.get(n[6], []), key=lambda q: abs(q[0] - n[0]), default=None)
        if near is None or abs(near[0] - n[0]) > 0.5:
            continue
        same = (n[2] - near[2]) % 12 == 0
        if n[6] in wrong:
            rows.append([abs(wrong[n[6]]), int(n_occ[n[6]]), round(n[1] - n[0], 2), bool(same)])
        else:
            n_other += 1; changed += not same
    return dict(id=sid, rows=rows, n_other=n_other, other_changed=changed)


def figures(out, r):
    """当てはめの出来: 当てはまった割合、高さの一致、総合点（高さ・始まりの得点から、長さをゆがめた減点を引いたもの）、
    長さのゆがみ（見込みとの比の対数のばらつき）"""
    if out is None:
        return [0.0, 0.0, 0.0, 9.0]
    ratio = [np.log((b - a) * HOP / (r['step'][i] * r['spb'])) for i, a, b in r['path']]
    return [out['guided_share'], out['score_match'], round(float(r['score']), 1), round(float(np.std(ratio)), 3)]


def chance(sid, n=2):
    """音符の数が近い別の曲の楽譜を、どの調でもよい決まりで当てはめる。"""
    count = {s: len(G.score_of(s)[0]) for s in ALL}
    others = sorted((s for s in ALL if s.rstrip('b') != sid.rstrip('b')), key=lambda s: abs(count[s] - count[sid]))
    out, _, r = G.build(sid)
    own = figures(out, r)
    rows = []
    for o in others[:n]:
        out, _, r = G.build(sid, score=G.score_of(o), first_offsets=np.arange(-6.0, 6.0, 2.0))
        rows.append([o] + figures(out, r))
    return dict(id=sid, own=own, other=rows)


ALL = sorted(os.path.basename(f)[:-5] for f in glob.glob(G.OUT + '/*.json'))
MODES = dict(sung=sung, trap=trap, chance=chance)

if __name__ == '__main__':
    mode, ids = sys.argv[1], sys.argv[2:]
    ids = ids or ALL
    folder = os.path.join(os.path.dirname(G.OUT), 'check', mode)
    os.makedirs(folder, exist_ok=True)
    for sid in ids:
        r = MODES[mode](sid)
        if r:
            json.dump(r, open(os.path.join(folder, sid + '.json'), 'w')); print(json.dumps(r), flush=True)
