"""歌唱の高さの測定結果（f0.py と feat.py の出力）から、楽譜に頼らずに音符の列を起こす（採譜）。
使い方（コンテナの中）: python transcribe.py <録音ID> [...]   省略すると全部
出力: /work/out/notes/<録音ID>.json  （notes: [始まりの秒, 終わりの秒, 音の高さ(MIDI番号), 確かさ]）

考え方
 1. アカペラは半音の目盛りから少しずれ、歌ううちに全体が上下する。まず、そのずれを時間を追って求めて引く。
 2. 16ミリ秒ごとの高さを、いちばん近い半音に寄せる。ただし細かい揺れ（ビブラートやずり上げ）で
    音が行ったり来たりしないよう、「音を変えるには罰点がかかる」規則で全体として最もよい割り当てを選ぶ。
 3. 同じ高さが続くところは、音の立ち上がり・音量の谷・声の短い切れ目で音節ごとに分ける。
 4. 短すぎる音は隣に寄せ、1オクターブの取り違えを直す。
 5. 別方式（Praat）で測った高さでも同じ音になるかを音符ごとに確かめ、確かさとして記録する。
"""
import os, sys, glob, json
import numpy as np
from scipy.ndimage import median_filter, uniform_filter1d, maximum_filter1d, minimum_filter1d

F0 = '/work/out/f0'
FEAT = '/work/out/feat'
SAL = '/work/out/sal'
OUT = '/work/out/notes'

P = dict(
    fill_gap=2,        # このコマ数以下の声の切れ目は、切れ目とみなさずつなぐ（1コマ=16ミリ秒）
    min_voiced=4,      # これより短い声のかたまりは捨てる（コマ）
    tune_win=16.0,     # 目盛りからのずれを見る窓（秒）
    tune_min_r=0.25,   # 窓の中のずれのそろい具合がこれ未満なら、その窓は使わない
    switch=2.0,        # 音を変える罰点（半音×コマ）
    cap=2.5,           # 1コマあたりのずれの上限（半音）
    min_note=0.16,     # これより短い音は隣に寄せる（秒）
    split_onset=2.2,   # 同じ高さが続くとき、立ち上がりの強さがこの値（録音内での偏差値のようなもの）以上なら分ける
    split_dip_db=7.0,  # 同じ高さが続くとき、音量がこれだけ（dB）落ち込んで戻るなら分ける
    split_min=0.13,    # 分けたあとの音の最短の長さ（秒）
    oct_max_len=1.2,   # 前後から跳んだかたまりをオクターブの取り違えとみなして直すのは、この長さ（秒）まで
    oct_range=10.0,    # 録音全体の真ん中の高さからこれ（半音）より外れた音は、オクターブ単位で中へ動かす
    oct_smooth=6.0,    # 高い方へ外れた音でも、前か後ろの音との差がこれ（半音）未満でつながっていれば本物として残す（0 で無効）
    oct_over=5.0,      # 上の決まりで残してよいのは、外れ幅がこれ（半音）まで
    oct_many=0.16,      # 高い方へ外れた音がこの割合（時間）以上ある録音では、上の決まりを使わない
    island_gap=2.5,    # 前後がこれ（秒）以上空いていて、
    island_min=1.0,    # 音の合計がこれ（秒）に満たないかたまりは捨てる
    cut_talk=1,        # 1 なら、歌の前の語り（曲紹介・前口上）を取り除く
    scale_w=0.3,       # どちらの半音にも取れる中間の高さのとき、その録音でよく使われている7つの音（音階）の側へ寄せる強さ（半音）。0 で無効
    fill=0,            # 1 なら、pYIN が高さを取れなかったところを倍音方式（sal.py）の値で埋める
    fill_db=14.0,      # 埋めるのは、音量が歌っているところの中央値よりこれ（dB）以上は小さくないコマだけ
    fill_stable=0.4,   # 埋めるのは、となりのコマとの差がこれ（半音）未満の落ち着いたコマだけ
    fill_min=6,        # 埋める区間の最短の長さ（コマ）
    fill_range=2.0,    # 埋めるのは、pYIN で取れた音域からこれ（半音）以内の高さだけ   # 1オクターブの取り違えとみなして直すのは、この長さ（秒）までのかたまり
)
PMIN, PMAX = 36, 80


def runs(mask):
    """True が続く区間の [始まり, 終わり) の一覧。"""
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]))


def clean_voicing(f0, p):
    """短い切れ目を埋め、短すぎる声のかたまりを捨てる。"""
    x = f0.copy()
    v = ~np.isnan(x)
    for a, b in runs(~v):
        if 0 < a and b < len(x) and b - a <= p['fill_gap'] and abs(x[a - 1] - x[b]) < 1.0:
            x[a:b] = np.linspace(x[a - 1], x[b], b - a + 2)[1:-1]
    v = ~np.isnan(x)
    for a, b in runs(v):
        if b - a < p['min_voiced']:
            x[a:b] = np.nan
    return x


def fuse(py, sal, rms_db, p):
    """pYIN が取れなかったコマを、倍音方式の値で埋める。戻り値: 埋めた列、出どころ（0=なし 1=pYIN 2=倍音方式）"""
    v = ~np.isnan(py)
    src = v.astype(np.int8)
    if not p['fill'] or v.sum() < 50:
        return py.copy(), src
    lo, hi = np.percentile(py[v], [2, 98])
    ref = np.median(rms_db[v])
    d = np.abs(np.diff(sal, prepend=sal[0]))
    stable = (d < p['fill_stable']) & (np.roll(d, -1) < p['fill_stable'])
    cand = ~v & (rms_db >= ref - p['fill_db']) & stable & (sal >= lo - p['fill_range']) & (sal <= hi + p['fill_range'])
    out = py.copy()
    for a, b in runs(cand):
        if b - a >= p['fill_min']:
            out[a:b] = sal[a:b]
            src[a:b] = 2
    return out, src


def song_start(raw, prob, hop, min_prob_gap=0.12, min_pitch_gap=3.0):
    """歌の前の語り（曲紹介・前口上）が終わって歌が始まる時刻（秒）を求める。語りがなければ 0。
    語りは、1人の声なので「高さのはっきり度」が高く、たいてい歌より声が高い。
    この2つがいっしょに切り替わる、いちばん大きな境目を探す（境目は録音の前半、長くても90秒まで）。"""
    v = ~np.isnan(raw)
    idx = np.nonzero(v)[0]
    n = len(idx)
    lo = int(2.0 / hop)                            # 語りは少なくとも2秒ぶんの声がある
    if n < 4 * lo:
        return 0.0, dict(reason='声が少ない')
    feats = [prob[idx] / (np.std(prob[idx]) + 1e-9), raw[idx] / (np.std(raw[idx]) + 1e-9)]
    limit = min(0.5 * len(raw) * hop, 90.0)
    ks = np.arange(lo, n - lo)
    ks = ks[idx[ks] * hop <= limit]
    if len(ks) == 0:
        return 0.0, dict(reason='候補なし')
    cost = np.zeros(len(ks))
    for x in feats:
        c1 = np.concatenate([[0], np.cumsum(x)])
        c2 = np.concatenate([[0], np.cumsum(x * x)])
        m1 = c1[ks] / ks
        m2 = (c1[n] - c1[ks]) / (n - ks)
        cost += (c2[ks] - ks * m1 * m1) + (c2[n] - c2[ks] - (n - ks) * m2 * m2)
    k = int(ks[int(np.argmin(cost))])
    dp = float(prob[idx[:k]].mean() - prob[idx[k:]].mean())
    dm = float(np.median(raw[idx[:k]]) - np.median(raw[idx[k:]]))
    info = dict(prob_gap=round(dp, 2), pitch_gap=round(dm, 1))
    if not (dp >= min_prob_gap or dm >= min_pitch_gap) or (dp < 0 and dm < min_pitch_gap + 2) or dm < -1.0:
        return 0.0, dict(info, reason='段差が小さい')
    # 境目の近くに声の切れ目（0.4秒以上）があれば、そこを歌い出しにする
    cut = idx[k]
    gaps = [(a, b) for a, b in runs(~v) if b - a >= int(0.4 / hop)]
    near = [(abs((a + b) / 2 - cut), b) for a, b in gaps if abs((a + b) / 2 - cut) <= 3.0 / hop]
    if near:
        cut = min(near)[1]
    return float(cut * hop), info


def tuning_track(x, hop, p):
    """半音の目盛りからのずれ（半音単位）を、時間を追って求める。戻り値はコマごとの値（連続につないである）。"""
    v = ~np.isnan(x)
    d = np.abs(np.diff(x, prepend=np.nan))
    stable = v & (d < 0.25) & (np.roll(d, -1) < 0.25)      # ずり上げ・ずり下げの最中は使わない
    z = np.where(stable, np.exp(2j * np.pi * np.nan_to_num(x)), 0)
    step = int(round(1.0 / hop))
    half = int(round(p['tune_win'] / 2 / hop))
    cz = np.concatenate([[0], np.cumsum(z)])
    cn = np.concatenate([[0], np.cumsum(stable)])
    centers = np.arange(0, len(x), step)
    ang, ok = [], []
    for c in centers:
        a, b = max(0, c - half), min(len(x), c + half)
        n = cn[b] - cn[a]
        s = cz[b] - cz[a]
        r = abs(s) / n if n > 0 else 0.0
        ang.append(np.angle(s) / (2 * np.pi))
        ok.append(n >= 60 and r >= p['tune_min_r'])
    ang, ok = np.array(ang), np.array(ok)
    if not ok.any():
        return np.zeros(len(x)), 0.0
    # 使えない窓は前後から埋め、±0.5 をまたぐところは連続につなぐ
    good = np.nonzero(ok)[0]
    a = ang[good]
    for i in range(1, len(a)):
        while a[i] - a[i - 1] > 0.5:
            a[i] -= 1.0
        while a[i] - a[i - 1] < -0.5:
            a[i] += 1.0
    track = np.interp(np.arange(len(x)), centers[good], a)
    return track, float(np.mean(ok))


MAJOR = np.array([1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1], bool)


def guess_scale(xt):
    """録音全体でよく使われている7つの音（長音階・自然短音階の形）を、歌声だけから推し量る。
    戻り値: 12の音名ごとに、音階の音なら True"""
    v = xt[~np.isnan(xt)]
    near = v[np.abs(v - np.round(v)) < 0.3]            # 半音のはっきりしたところだけ数える
    h = np.bincount(np.round(near).astype(int) % 12, minlength=12).astype(float)
    best = max(range(12), key=lambda k: h[np.roll(MAJOR, k)].sum())
    inscale = np.roll(MAJOR, best)
    return inscale, float(h[inscale].sum() / max(1.0, h.sum())), int(best)


def viterbi(x, p, inscale=None):
    """声のかたまり1つ（NaN なし）の高さの列を、半音の列に割り当てる。"""
    states = np.arange(PMIN, PMAX + 1)
    C = np.minimum(np.abs(x[:, None] - states[None, :]), p['cap'])
    if inscale is not None and p['scale_w'] > 0:
        C = C + p['scale_w'] * (~inscale[states % 12])[None, :]
    T, S = C.shape
    D = np.empty((T, S))
    back = np.zeros((T, S), dtype=np.int16)
    D[0] = C[0]
    lam = p['switch']
    for t in range(1, T):
        j = int(np.argmin(D[t - 1]))
        jump = D[t - 1, j] + lam
        stay = D[t - 1]
        take = jump < stay
        D[t] = C[t] + np.where(take, jump, stay)
        back[t] = np.where(take, j, np.arange(S))
    q = np.empty(T, dtype=np.int64)
    q[-1] = int(np.argmin(D[-1]))
    for t in range(T - 1, 0, -1):
        q[t - 1] = back[t, q[t]]
    return states[q]


def merge_short(segs, x, hop, p):
    """短すぎる音を、同じかたまりの中の隣の音に寄せる。segs: [始まり, 終わり, 高さ]（コマ、終わりは含まない）"""
    segs = [list(s) for s in segs]
    need = int(round(p['min_note'] / hop))
    changed = True
    while changed:
        changed = False
        order = sorted(range(len(segs)), key=lambda i: segs[i][1] - segs[i][0])
        for i in order:
            a, b, pit = segs[i]
            if b - a >= need:
                break
            left = i > 0 and segs[i - 1][1] == a
            right = i + 1 < len(segs) and segs[i + 1][0] == b
            if not left and not right:
                continue
            med = np.median(x[a:b])
            if left and right:
                go_left = abs(segs[i - 1][2] - med) <= abs(segs[i + 1][2] - med)
            else:
                go_left = left
            if go_left:
                segs[i - 1][1] = b
            else:
                segs[i + 1][0] = a
            del segs[i]
            changed = True
            break
    # 寄せた結果、同じ高さが隣り合ったらつなぐ
    out = []
    for s in segs:
        if out and out[-1][1] == s[0] and out[-1][2] == s[2]:
            out[-1][1] = s[1]
        else:
            out.append(s)
    return out


def split_repeats(segs, onset_z, rms_db, hop, p):
    """同じ高さが続く音を、立ち上がりの強いところ・音量が落ち込んで戻るところで分ける。"""
    need = int(round(p['split_min'] / hop))
    out = []
    for a, b, pit in segs:
        cuts = []
        if b - a >= 2 * need:
            lo, hi = a + need, b - need
            cand = []
            for t in range(lo, hi + 1):
                o = onset_z[t]
                if o >= p['split_onset'] and o >= onset_z[max(a, t - 3):t + 4].max():
                    cand.append((o, t))
                elif p['split_dip_db'] > 0:
                    # 音量の谷：前後 0.2 秒の山より大きく落ち込み、その場で最小
                    w = int(round(0.2 / hop))
                    l = rms_db[max(a, t - w):t + 1].max()
                    r = rms_db[t:min(b, t + w + 1)].max()
                    if rms_db[t] <= rms_db[max(a, t - 3):t + 4].min() and min(l, r) - rms_db[t] >= p['split_dip_db']:
                        cand.append((p['split_onset'] * 0.99, t + 1))
            for o, t in sorted(cand, reverse=True):
                if all(abs(t - c) >= need for c in cuts) and t - a >= need and b - t >= need:
                    cuts.append(t)
        pts = [a] + sorted(cuts) + [b]
        for i in range(len(pts) - 1):
            out.append([pts[i], pts[i + 1], pit])
    return out


def fix_octaves(segs, hop, p):
    """1オクターブ（または2オクターブ）の取り違えを直す。高さの測り間違いの定番で、合唱では上の倍音を拾いやすい。
    寮歌の旋律の音域は1オクターブ強なので、
     (1) 録音全体の真ん中の高さから大きく外れた音は、オクターブ単位で動かして中に入るなら動かす。
     (2) 前後の音から大きく跳んで戻る短いかたまりは、オクターブ単位で動かして前後に近づくなら動かす。"""
    segs = [list(s) for s in segs]
    if len(segs) < 8:
        return segs, 0
    dur = np.array([s[1] - s[0] for s in segs], float)
    pit = np.array([s[2] for s in segs], float)
    order = np.argsort(pit)
    cw = np.cumsum(dur[order])
    med = pit[order][np.searchsorted(cw, cw[-1] / 2)]          # 時間で重みを付けた中央値
    fixed = 0
    # 高い方へ外れた音のうち、前後の音となめらかにつながっているものは、旋律の山（本当に歌われた高い音）
    # とみなして動かさない。測り間違いは、ほぼ1オクターブ跳んで入り、跳んで戻るので見分けられる。
    # 低い方へ外れる音は、調べた限りほぼすべて測り間違い（下の倍音や雑音）なので、これまでどおり動かす。
    keep = np.zeros(len(segs), bool)
    top = med + p['oct_range']
    # ただし、高い方へ外れた音が録音の時間の oct_many 以上を占めるなら、取り違えの多い録音なので、この決まりは使わない。
    if p['oct_smooth'] > 0 and float(dur[pit > top].sum()) < p['oct_many'] * float(dur.sum()):
        near = int(1.0 / hop)
        i = 0
        while i < len(segs):
            if pit[i] <= top:
                i += 1
                continue
            j = i
            while j + 1 < len(segs) and pit[j + 1] > top and segs[j + 1][0] - segs[j][1] <= near:
                j += 1
            jumps = []
            if i > 0 and segs[i][0] - segs[i - 1][1] <= near:
                jumps.append(abs(pit[i] - pit[i - 1]))
            if j + 1 < len(segs) and segs[j + 1][0] - segs[j][1] <= near:
                jumps.append(abs(pit[j + 1] - pit[j]))
            if jumps and min(jumps) < p['oct_smooth'] and pit[i:j + 1].max() <= top + p['oct_over']:
                keep[i:j + 1] = True
            i = j + 1
    for i in range(len(segs)):
        if keep[i]:
            continue
        k = 0
        while pit[i] + 12 * k > med + p['oct_range']:
            k -= 1
        while pit[i] + 12 * k < med - p['oct_range']:
            k += 1
        if k and abs(pit[i] + 12 * k - med) <= p['oct_range']:
            pit[i] += 12 * k
            fixed += 1
    # (2) 前後から跳んだ短いかたまり
    n = len(segs)
    i = 1
    while i < n:
        jump = pit[i] - pit[i - 1]
        if abs(jump) < 9 or segs[i][0] - segs[i - 1][1] > int(1.0 / hop):
            i += 1
            continue
        j = i
        while j + 1 < n and abs(pit[j + 1] - pit[i]) < 6 and segs[j + 1][0] - segs[j][1] <= int(0.5 / hop):
            j += 1
        length = (segs[j][1] - segs[i][0]) * hop
        lo, hi = max(0, i - 6), min(n, j + 7)
        ctx = np.concatenate([pit[lo:i], pit[j + 1:hi]])
        if length <= p['oct_max_len'] and len(ctx) >= 3:
            c = np.median(ctx)
            here = np.median(pit[i:j + 1])
            k = int(np.round((c - here) / 12.0))
            if k and abs(here + 12 * k - c) <= 5 and abs(here - c) >= 9:
                pit[i:j + 1] += 12 * k
                fixed += j - i + 1
        i = j + 1
    for s, q in zip(segs, pit):
        s[2] = int(q)
    return segs, fixed


def load(sid):
    z = np.load(os.path.join(F0, sid + '.npz'))
    w = np.load(os.path.join(FEAT, sid + '.npz'))
    n = min(len(z['midi']), len(w['onset']))
    # 倍音方式（別の測り方）の値。試したが採用しなかった穴埋め（fill=1）のときだけ使う。無ければ空として扱う。
    sal_path = os.path.join(SAL, sid + '.npz')
    sal = np.load(sal_path)['midi'][:n] if os.path.exists(sal_path) else np.full(n, np.nan)
    n = min(n, len(sal))
    return dict(id=sid, hop=float(z['times'][1] - z['times'][0]), dur=float(z['dur']),
                raw=z['midi'][:n].astype(np.float64), rms=z['rms'][:n].astype(np.float64),
                praat=w['praat'][:n].astype(np.float64), onset=w['onset'][:n].astype(np.float64),
                sal=sal[:n].astype(np.float64), prob=z['prob'][:n].astype(np.float64))


def transcribe(sid, p=P, d=None, tune_override=None):
    d = d or load(sid)
    hop, raw, rms, praat, onset = d['hop'], d['raw'], d['rms'], d['praat'], d['onset']
    rms_db = 20 * np.log10(np.maximum(rms, 1e-6))
    fused, src = fuse(raw, d['sal'], rms_db, p)

    start, start_info = song_start(raw, d['prob'], hop) if p['cut_talk'] else (0.0, {})
    x = clean_voicing(fused, p)
    x[:int(round(start / hop))] = np.nan
    v = ~np.isnan(x)
    res = dict(id=sid, seconds=d['dur'], hop=hop, voiced_share=float(np.mean(~np.isnan(raw))), filled_share=float(np.mean(src == 2)))
    if v.sum() < 200:
        res.update(status='歌声の高さがほとんど取れない', notes=[])
        return res
    tune, tune_ok = tuning_track(x, hop, p)
    if tune_override is not None:
        tune = tune_override
    xt = x - tune

    # 立ち上がりの強さを録音内でそろえる（中央値と散らばりで割る）、音量は dB に
    med = np.median(onset)
    mad = np.median(np.abs(onset - med)) + 1e-9
    onset_z = (onset - med) / (1.4826 * mad)

    inscale, scale_share, scale_key = guess_scale(xt)
    segs = []
    for a, b in runs(v):
        q = viterbi(xt[a:b], p, inscale)
        cut = np.concatenate([[0], np.nonzero(np.diff(q))[0] + 1, [b - a]])
        part = [[a + cut[i], a + cut[i + 1], int(q[cut[i]])] for i in range(len(cut) - 1)]
        segs += merge_short(part, xt, hop, p)
    # かたまり全体が短すぎるもの（孤立した短い声）は捨てる
    need = int(round(p['min_note'] / hop))
    segs = [s for s in segs if s[1] - s[0] >= need]
    n_before = len(segs)
    segs = split_repeats(segs, onset_z, rms_db, hop, p)
    segs, n_oct = fix_octaves(segs, hop, p)
    # 前後が長く空いた、ごく短い音のかたまり（拍手のあとの声、咳、物音など）は捨てる
    islands, cur = [], []
    for sg in segs:
        if cur and sg[0] - cur[-1][1] > int(p['island_gap'] / hop):
            islands.append(cur)
            cur = []
        cur.append(sg)
    if cur:
        islands.append(cur)
    n_island = sum(len(g) for g in islands if sum(b - a for a, b, _ in g) * hop < p['island_min'])
    segs = [sg for g in islands if sum(b - a for a, b, _ in g) * hop >= p['island_min'] for sg in g]

    # 音符ごとの確かさ
    pt = praat - tune
    notes = []
    agree = 0
    for a, b, pit in segs:
        c = (b - a) // 6
        core = xt[a + c:b - c]
        dev = float(np.median(core) - pit)                   # 半音の目盛りからどれだけ離れているか
        spread = float(np.percentile(core, 85) - np.percentile(core, 15))
        pp = pt[a + c:b - c]
        pp = pp[~np.isnan(pp)]
        if len(pp) >= max(2, (b - a - 2 * c) // 3):
            pd = float(np.median(pp) - pit)
            praat_same = abs(pd) < 0.5
            praat_oct = abs(abs(pd) - 12) < 0.5
        else:
            praat_same = praat_oct = False
        agree += praat_same
        from_sal = float(np.mean(src[a:b] == 2))
        conf = 1.0
        if from_sal > 0.5:
            conf -= 0.3
        if not praat_same:
            conf -= 0.4
        if abs(dev) > 0.35:
            conf -= 0.3
        if spread > 1.2:
            conf -= 0.2
        notes.append([round(a * hop, 3), round(b * hop, 3), int(pit), round(max(conf, 0.1), 2),
                      round(dev, 2), bool(praat_same), bool(praat_oct), round(from_sal, 2)])
    # 歌っている時間（音量がある時間）のうち、音符にできた割合
    loud = rms_db >= np.median(rms_db[~np.isnan(raw)]) - 12.0
    in_note = np.zeros(len(raw), bool)
    for a, b, pit in segs:
        in_note[a:b] = True
    coverage = float((in_note & loud).sum() / max(1, loud.sum()))
    res.update(coverage=round(coverage, 3), loud_seconds=round(float(loud.sum() * hop), 1),
               mean_conf=round(float(np.mean([x[3] for x in notes])) if notes else 0.0, 3))
    res.update(song_start=round(start, 2), song_start_info=start_info)
    res.update(status='ok', notes=notes, n_notes=len(notes), scale_key=scale_key, scale_share=round(scale_share, 3), n_split=len(segs) - n_before, n_octave_fixed=n_oct, n_island_dropped=n_island,
               praat_agree=round(agree / max(1, len(notes)), 3), tune_ok=round(tune_ok, 3),
               tune_start=round(float(tune[0]), 3), tune_end=round(float(tune[-1]), 3),
               tune_min=round(float(tune.min()), 3), tune_max=round(float(tune.max()), 3))
    return res, tune


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    ids = sys.argv[1:] or sorted(os.path.basename(f)[:-4] for f in glob.glob(F0 + '/*.npz'))
    for sid in ids:
        try:
            r = transcribe(sid)
        except Exception as e:
            import traceback
            print(sid, '失敗', repr(e), traceback.format_exc().splitlines()[-3:], flush=True)
            continue
        if isinstance(r, tuple):
            r, tune = r
            np.save(os.path.join(OUT, sid + '.tune.npy'), tune.astype(np.float32))
        json.dump(r, open(os.path.join(OUT, sid + '.json'), 'w'), ensure_ascii=False)
        if r['status'] != 'ok':
            print(sid, r['status'], flush=True)
            continue
        print(sid, '音符 %d' % r['n_notes'], '同音の分割 %d' % r['n_split'], 'オクターブ直し %d' % r['n_octave_fixed'],
              'Praat一致 %.0f%%' % (100 * r['praat_agree']), '目盛りずれ %+.2f→%+.2f' % (r['tune_start'], r['tune_end']), flush=True)
