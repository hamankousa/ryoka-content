"""歌唱の音の高さ（f0.py の出力）を楽譜（MIDI の旋律）と突き合わせ、食い違う音を探す。
使い方（コンテナの中）: python align.py <曲ID> [...]   省略すると全曲
出力: /work/out/align/<曲ID>.json

考え方
 1. 楽譜の旋律を「16分音符1つ＝1コマ」の列にする。
 2. 歌唱は調（キー）も速さも楽譜と違う。まず、速さ（20数通り）× 調（12通り）を総当たりし、
    楽譜の列を歌唱の上で滑らせて、いちばんよく重なる組と位置を探す（段階A）。
    音の高さはオクターブを無視して比べる。重なりの山が、歌詞の1番ぶん・2番ぶん…の始まりになる。
 3. 見つけた区間ごとに、時間を少し伸び縮みさせて細かく合わせ直す（段階B、DTW）。
 4. 区間ごと・音符ごとに「歌われた高さ − 楽譜の高さ」を半音単位で出す。
    アカペラは歌ううちに全体が上下にずれるので、前後の音の平均的なずれを引いてから判定する。
"""
import os, sys, glob, json
import numpy as np
import librosa
from scipy.ndimage import median_filter, maximum_filter1d
from scipy.signal import fftconvolve

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import midi

F0 = '/work/out/f0'
MIDI = '/data/audio/piano'
OUT = '/work/out/align'
ABS = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']

THETA = 0.7        # これより近ければ「合っている」とみなして得点にする境目（半音）
CAP = 2.0          # 1コマあたりのずれの上限（半音）
REST_BONUS = 0.2   # 楽譜が休符で歌声もないコマの得点
STAY = 0.05        # 同じ楽譜のコマにとどまる（歌唱がゆっくり）ときの罰点
SKIP = 0.5         # 楽譜のコマを飛ばす（歌唱が進まない）ときの罰点
MAX_VERSES = 12
# 16分音符1つの長さの候補（秒）。四分音符でいうと 毎分214拍〜16拍 にあたる
TAUS = [0.07 * (1.12 ** i) for i in range(24)]


def melody_of(m):
    """旋律パート（LilyPond の \\new:one）を単旋律にして返す。analyze.py と同じ規則。"""
    cands = [t for t in m['tracks'] if t['notes'] and not all(n[4] == 9 for n in t['notes'])]
    named = [t for t in cands if (t['name'] or '').startswith('\\new')]
    tr = named[0] if named else max(cands, key=lambda t: len(t['notes']))
    by = {}
    for s, d, p, v, ch in tr['notes']:
        if s not in by or p > by[s][2]:
            by[s] = (s, d, p)
    notes = [by[k] for k in sorted(by)]
    out = []
    for i, (s, d, p) in enumerate(notes):
        if i + 1 < len(notes) and s + d > notes[i + 1][0]:
            d = notes[i + 1][0] - s
        out.append((s, d, p))
    return out


def fold(x):
    """半音の差をオクターブ無視で -6〜+6 に折りたたむ。"""
    return (x + 6.0) % 12.0 - 6.0


def template(notes, div):
    """音符の列を 16分音符1つ＝1コマの列にする。戻り値: コマごとの高さ（休符は NaN）、コマごとの音符番号（休符は -1）"""
    unit = div / 4.0
    pitch, idx = [], []
    for i, (s, d, p) in enumerate(notes):
        if i > 0:
            gap = s - (notes[i - 1][0] + notes[i - 1][1])
            g = int(round(gap / unit))
            if g >= 1:
                pitch += [np.nan] * min(g, 8)
                idx += [-1] * min(g, 8)
        n = max(1, int(round(d / unit)))
        pitch += [float(p)] * n
        idx += [i] * n
    return np.array(pitch), np.array(idx)


def binned(sung, per):
    """16ミリ秒ごとの高さの列を、per フレームずつまとめた列にする（有声が半分以上なら中央値、そうでなければ NaN）。"""
    n = int(len(sung) // per)
    out = np.full(n, np.nan)
    for b in range(n):
        seg = sung[int(round(b * per)):int(round((b + 1) * per))]
        ok = ~np.isnan(seg)
        if len(seg) and ok.mean() >= 0.5:
            out[b] = np.median(seg[ok])
    return out


def onehot(seq, shift):
    """高さの列を、12の音名ごとの 0/1 の表にする（NaN はどの音名でもない）。"""
    out = np.zeros((12, len(seq)))
    ok = ~np.isnan(seq)
    pc = np.round(seq[ok] - shift).astype(int) % 12
    out[pc, np.nonzero(ok)[0]] = 1.0
    return out


def slide_scores(ref, sb, ang):
    """段階A: 楽譜の列を歌唱の列の上で滑らせ、調（12通り）ごと・位置ごとの重なりの点を返す。形は (12, 位置の数)
    点は「合ったコマ − 0.5×合わなかったコマ」を、楽譜の音符のコマ数で割ったもの。"""
    U, T = len(ref), len(sb)
    R = onehot(ref, 0.0)
    S = onehot(sb, ang)
    Sd = maximum_filter1d(S, size=3, axis=1)             # 前後1コマのずれは許す
    rany = R.sum(axis=0)
    sany = S.sum(axis=0)
    both = fftconvolve(sany, rany[::-1], mode='valid')    # 楽譜が音符で歌声もあるコマの数
    X = np.zeros((12, 12, T - U + 1))
    for c1 in range(12):
        if R[c1].sum() == 0:
            continue
        for c2 in range(12):
            X[c1, c2] = fftconvolve(Sd[c2], R[c1][::-1], mode='valid')
    out = np.zeros((12, T - U + 1))
    for k in range(12):
        match = sum(X[c, (c + k) % 12] for c in range(12))
        match = np.minimum(match, both)
        out[k] = (match - 0.5 * (both - match)) / max(1.0, rany.sum())
    return out


def cost_matrix(ref, sung, k):
    """段階B用。形は (楽譜のコマ数, 歌唱のコマ数)。値は「ずれ − THETA」で、合っているコマは負（得点）、ずれているコマは正（罰点）。
    歌声が取れていないコマは 0（どちらでもない）。"""
    rv = ~np.isnan(ref)
    sv = ~np.isnan(sung)
    r = np.where(rv, ref, 0.0)[:, None]
    s = np.where(sv, sung, 0.0)[None, :]
    C = np.minimum(np.abs(fold(s - r - k)), CAP) - THETA
    both = rv[:, None] & sv[None, :]
    C = np.where(both, C, 0.0)
    C[np.ix_(~rv, ~sv)] = -REST_BONUS
    return C


def fine_align(ref, seg, k):
    """段階B: 切り出した歌唱の区間 seg に、楽譜全体を伸び縮みさせて合わせる。戻り値: 経路（楽譜コマ, 区間内のコマ）"""
    C = cost_matrix(ref, seg, k)
    D, wp = librosa.sequence.dtw(C=C, subseq=True, step_sizes_sigma=np.array([[1, 1], [0, 1], [1, 0]]),
                                 weights_add=np.array([0.0, STAY, SKIP]))
    return wp[::-1]


def analyze(sid, sung=None, midi_id=None):
    """sung を渡すと、録音の測定値の代わりにその列（16ミリ秒ごとの高さ）を楽譜と突き合わせる（採譜結果の検証用）。
    midi_id は突き合わせる楽譜の曲ID（省略時は sid と同じ）。"""
    z = np.load(os.path.join(F0, sid + '.npz'))
    hop = float(z['times'][1] - z['times'][0])
    sung = (z['midi'] if sung is None else sung).astype(np.float64)
    v = ~np.isnan(sung)
    voiced_share = float(np.mean(v))
    # 短い飛びを消す（約80ミリ秒の中央値）
    sm = sung.copy()
    med = median_filter(np.where(v, sung, 0.0), size=5, mode='nearest')
    sm[v] = med[v]
    sung = sm

    m = midi.read(os.path.join(MIDI, (midi_id or sid) + '.midi'))
    notes = melody_of(m)
    div = m['division']
    ref, ridx = template(notes, div)
    U = len(ref)
    res = dict(id=sid, n_notes=len(notes), seconds=float(z['dur']), voiced_share=voiced_share)
    if voiced_share < 0.15 or len(notes) < 8:
        res['status'] = '歌声の高さがほとんど取れない'
        return res

    # 歌唱の「半音の目盛りからのずれ」をおおまかに推定（円平均）
    frac = sung[v] - np.round(sung[v])
    ang = float(np.angle(np.mean(np.exp(2j * np.pi * frac))) / (2 * np.pi))

    # 段階A: 速さ × 調 × 位置 の総当たり
    best = None
    for tau in TAUS:
        sb = binned(sung, tau / hop)
        if len(sb) < U + 1:
            continue
        sc = slide_scores(ref, sb, ang)
        k = int(np.argmax(sc.max(axis=1)))
        top = float(sc[k].max())
        if best is None or top > best[0]:
            best = (top, tau, k, sc[k].copy())
    if best is None:
        res['status'] = '録音が短すぎる'
        return res
    top, tau, k_int, sc = best
    k0 = k_int + ang
    res.update(tau=round(tau, 3), slide_score=round(top, 3))
    # 山を高い順に拾う（山どうしは楽譜1回ぶんの8割以上離す）
    starts = []
    order = np.argsort(-sc)
    for s in order:
        if sc[s] < max(0.12, 0.5 * top) or len(starts) >= MAX_VERSES:   # 最終的な採否は段階Bの合い具合で決める
            break
        if all(abs(int(s) - t) >= 0.8 * U for t in starts):
            starts.append(int(s))
    starts.sort()
    if not starts:
        res['status'] = '楽譜と合う区間が見つからない'
        return res

    # 段階B: 区間ごとに細かく合わせ直す（コマの幅は段階Aの半分）
    per2 = tau / 2 / hop
    sb2 = binned(sung, per2)
    ref2 = np.repeat(ref, 2)
    ridx2 = np.repeat(ridx, 2)
    U2 = len(ref2)
    margin = int(0.1 * U2)
    verses = []
    for s in starts:
        a = max(0, 2 * s - margin)
        b = min(len(sb2), 2 * s + U2 + margin)
        if b - a < U2 * 0.7:
            continue
        wp = fine_align(ref2, sb2[a:b], k0)
        wp = np.column_stack([wp[:, 0], wp[:, 1] + a])
        pr, ps = ref2[wp[:, 0]], sb2[wp[:, 1]]
        ok = ~np.isnan(pr) & ~np.isnan(ps)
        if ok.sum() < 10:
            continue
        dv = fold(ps[ok] - pr[ok] - k0)
        shift = float(np.median(dv))
        match = float(np.mean(np.abs(dv - shift) < 0.5))
        if match < 0.5 or ok.sum() < 0.35 * np.sum(~np.isnan(ref2)):
            continue
        verses.append(dict(b0=int(wp[0, 1]), b1=int(wp[-1, 1]), shift=shift, match=match, wp=wp, slide=float(sc[s])))
    if not verses:
        res['status'] = '楽譜と合う区間が見つからない'
        return res

    # 音符ごとの「歌われた高さ − 楽譜」。区間の切れ目は照合の結果から決め、高さは元の16ミリ秒ごとの列から取る
    n = len(notes)
    dev = np.full((len(verses), n), np.nan)
    t_on = np.full((len(verses), n), np.nan)     # 音符ごとの、歌唱での始まりと終わりの時刻（秒）
    t_off = np.full((len(verses), n), np.nan)
    seg_starts = [0] + [u for u in range(1, U2) if ridx2[u] != ridx2[u - 1]]
    for vi, ver in enumerate(verses):
        wp = ver['wp']
        base = k0 + ver['shift']
        first_bin = np.full(U2, -1)
        for u, t in wp:                       # そのコマに最初に対応した歌唱の位置
            if first_bin[u] < 0:
                first_bin[u] = t
        for si, u0 in enumerate(seg_starts):
            i = ridx2[u0]
            if i < 0:
                continue
            f0 = int(round(first_bin[u0] * per2))
            end_bin = first_bin[seg_starts[si + 1]] if si + 1 < len(seg_starts) else ver['b1'] + 1
            f1 = int(round(end_bin * per2))
            t_on[vi, i], t_off[vi, i] = f0 * hop, max(f1, f0) * hop
            p = sung[f0:max(f1, f0)]
            p = p[~np.isnan(p)]
            if len(p) >= 6:
                c = len(p) // 6
                p = p[c:len(p) - c]          # 音の出だしと終わりのずり上げ・ずり下げを除く
            if len(p) >= 3:
                dev[vi, i] = np.median(fold(p - notes[i][2] - base))
    # 前後の音の平均的なずれを引く（歌ううちに全体が上下するぶん）
    loc = np.full_like(dev, np.nan)
    for vi in range(len(verses)):
        row = dev[vi]
        for i in range(n):
            if np.isnan(row[i]):
                continue
            nb = np.concatenate([row[max(0, i - 8):i], row[i + 1:i + 9]])
            nb = nb[~np.isnan(nb)]
            loc[vi, i] = row[i] - (np.median(nb) if len(nb) >= 4 else 0.0)

    # 小節番号と歌詞
    tsig = sorted(set((int(x[0]), int(x[1]), int(x[2])) for tr in m['tracks'] for x in tr['timesig']))
    lyr_at = {}
    for t, s in sorted((int(x[0]), x[2]) for tr in m['tracks'] for x in tr['other'] if x[1] == 5):
        lyr_at.setdefault(t, s)

    def bar_of(tick):
        sig = ([(0, 4, 4)] if not tsig or tsig[0][0] > 0 else []) + tsig
        bar = 1
        for j, (t, nn, dd) in enumerate(sig):
            end = sig[j + 1][0] if j + 1 < len(sig) else None
            blen = div * 4 * nn // dd
            if end is None or tick < end:
                return bar + (tick - t) // blen
            bar += -(-(end - t) // blen)
        return bar

    out_notes = []
    for i, (s, d, p) in enumerate(notes):
        col = loc[:, i]
        col = col[~np.isnan(col)]
        out_notes.append(dict(
            i=i, bar=int(bar_of(s)), lyric=lyr_at.get(s, ''), pitch=int(p), name=ABS[p % 12],
            beats=round(d / div, 3), n=int(len(col)),
            med=(round(float(np.median(col)), 2) if len(col) else None),
            vals=[None if np.isnan(x) else round(float(x), 2) for x in loc[:, i]],
            raw=[None if np.isnan(x) else round(float(x), 2) for x in dev[:, i]],
            t0=[None if np.isnan(x) else round(float(x), 3) for x in t_on[:, i]],
            t1=[None if np.isnan(x) else round(float(x), 3) for x in t_off[:, i]]))
    b2s = tau / 2
    res.update(status='ok', transpose=round(k0 % 12, 2), k0=round(float(k0), 3), n_verses=len(verses),
               verses=[dict(start=round(ver['b0'] * b2s, 1), end=round((ver['b1'] + 1) * b2s, 1), slide=round(ver['slide'], 2),
                            shift=round(ver['shift'], 2), match=round(ver['match'], 2)) for ver in verses],
               notes=out_notes)
    return res


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    ids = sys.argv[1:] or sorted(os.path.basename(p)[:-4] for p in glob.glob(F0 + '/*.npz'))
    for sid in ids:
        if not os.path.exists(os.path.join(MIDI, sid + '.midi')):
            print(sid, '楽譜（MIDI）なし', flush=True)
            continue
        try:
            r = analyze(sid)
        except Exception as e:
            import traceback
            print(sid, '失敗', repr(e), traceback.format_exc().splitlines()[-3:], flush=True)
            continue
        json.dump(r, open(os.path.join(OUT, sid + '.json'), 'w'), ensure_ascii=False)
        if r['status'] != 'ok':
            print(sid, r['status'], '有声%.0f%%' % (100 * r['voiced_share']), r.get('slide_score'), flush=True)
            continue
        ns = [x for x in r['notes'] if x['med'] is not None]
        agree = sum(1 for x in ns if abs(x['med']) < 0.5)
        print(sid, '%d番ぶん' % r['n_verses'], '移調 %+.1f' % r['transpose'], '測れた音 %d/%d' % (len(ns), r['n_notes']),
              '一致 %.0f%%' % (100 * agree / max(1, len(ns))), '16分音符=%.2f秒' % r['tau'],
              '区間', [(v['start'], v['end']) for v in r['verses']], '合い具合', [v['match'] for v in r['verses']], flush=True)
