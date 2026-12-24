"""楽譜を下敷きにして、歌の録音から旋律を起こす。
使い方（コンテナの中）: python guide.py <録音ID> [...]   省略すると全曲
入力: f0.py・feat.py・align.py・transcribe.py の出力と、楽譜の MIDI
出力: /work/out/guided/<録音ID>.json （形は transcribe.py の出力と同じ。notes の後ろに出どころが付く）

考え方
 1. 楽譜の旋律を、録音全体に「何番でも繰り返してよい」「歌でないところ（語り・掛け声）は飛ばしてよい」という
    決まりで当てはめる（音符1つずつの長さを変えながら、全体としていちばんよく合う割り当てを選ぶ）。
    音の並びは楽譜から、始まりと長さは歌から決まる。
 2. 高さは楽譜のとおりにする。ただし、歌がはっきり違うところは歌に合わせる
    （どの番でも同じように違うときは全部の番で、長い音で迷いなく違うときはその番だけ）。
    短い音は1回では測りきれないので、全部の番の測った値を合わせて決める。
 3. 楽譜が当てはまらないところ（楽譜にない繰り返しなど）は、録音だけから起こした音（transcribe.py）を使う。
"""
import os, sys, glob, json
import numpy as np
from numba import njit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import midi
from align import melody_of, fold
import transcribe as TR

ALIGN = '/work/out/align'
NOTES = '/work/out/notes'
MIDI = '/data/audio/piano'
OUT = '/work/out/guided'
HOP = 0.016
if 'GUIDE_OUT' in os.environ:            # 設定を変えて試すとき、出力先を分ける
    OUT = os.environ['GUIDE_OUT']

P = dict(
    theta=0.7,         # 楽譜の高さとの差がこれ（半音）未満のコマは得点、超えるコマは減点
    cap=1.9,           # 1コマあたりの差の上限（半音）
    dur_w=5.0,         # 長さが見込みと違うことへの減点の重さ
    dur_sigma=0.45,    # 見込みの長さからのずれの許し方（対数）
    onset_w=5.0,       # 音の始まりに立ち上がり（または声の切れ目）があるときの得点
    rest_w=0.12,       # 声のないコマを音符に含めるときの減点
    enter=6.0,         # 楽譜の頭に入る・終わりから出るときの減点（短い偶然の一致を防ぐ）
    enter_mid=45.0,    # 楽譜の途中から入る・途中で出るときの減点
    min_dur=5,         # 音符の最短の長さ（コマ）
    max_sec=4.5,       # 音符の最長の長さ（秒）
    span_ok=0.55,      # 当てはまったかたまり（番）を採用する、高さの一致の下限
    span_ok_part=0.62, # 番の半分に満たないかたまりの場合の下限
    span_min=6,        # かたまりの最少の音符数
    extra_min=2.0,     # 楽譜の外の音は、続けてこれ（秒）以上あるときだけ使う
    # 高さを歌に合わせる決まり
    dev_multi=0.65,    # 2回以上歌われた音: ずれの中央値がこれ以上で、
    agree_multi=0.67,  # この割合以上の番が同じずれ方をしていれば、歌に合わせる
    dev_single=0.75,   # 1回しか測れない音: ずれがこれ以上で、
    len_single=0.35,   # 長さがこれ（秒）以上あり、揺れが小さければ、歌に合わせる
    spread=0.9,        # 「揺れが小さい」の境目（半音）
    pool_min=10,       # 短い音は、全部の番の測った値を合わせて決める: 合わせてこれ（コマ）以上あり、
    pool_dev=0.7,      # ずれの中央値がこれ以上で、
    pool_agree=0.6,    # この割合以上の値が同じずれ方をしていれば、歌に合わせる
    # ある番だけ違うとき（その番だけ歌に合わせる）
    dev_once=0.8,      # ずれがこれ以上で、
    len_once=0.35,     # 長さがこれ（秒）以上あり、
    off_once=0.4,      # 半音の目盛りからの外れがこれ未満で、
    spread_once=0.8,   # 揺れがこれ以下
)
P.update(json.loads(os.environ.get('GUIDE_P', '{}')))      # 例: GUIDE_P='{"cap": 1.5}'


@njit(cache=True)
def fit(E, on, durs, lo, hi, dw, ds, enter, enter_mid, min_dur):
    """E: (音符, コマ+1) の累積得点。on: コマごとの始まりの得点。durs: 音符ごとの見込みの長さ（コマ）。
    戻り値: 最高得点と、選ばれた (音符, 始まり, 終わり) の列（逆順）"""
    N, T1 = E.shape
    T = T1 - 1
    NEG = -1e18
    D = np.full((N, T1), NEG)            # 音符 i がコマ t で終わるときの最高得点
    Bd = np.zeros((N, T1), np.int32)     # その音符の長さ
    Bp = np.zeros((N, T1), np.int32)     # 直前: 1=音符 i-1 から、0=歌でないところから
    F = np.zeros(T1)                     # 歌でないところにいるときの最高得点
    Fb = np.full(T1, -1, np.int32)       # -1=ひとつ前のコマも歌でない、i=音符 i を終えて出た
    logd = np.log(durs)
    for t in range(1, T1):
        for i in range(N):
            best = NEG; bd = 0; bp = 0
            a = max(min_dur, lo[i]); b = min(hi[i], t)
            for d in range(a, b + 1):
                s = t - d
                pf = F[s] - (enter if i == 0 else enter_mid)
                pn = D[i - 1, s] if i > 0 else NEG
                src = 0
                p = pf
                if pn >= pf:
                    p = pn; src = 1
                if p <= NEG / 2:
                    continue
                r = (np.log(d) - logd[i]) / ds
                pen = 0.5 * r * r
                if pen > 6.0:
                    pen = 6.0
                v = p + E[i, t] - E[i, s] + on[s] - dw * pen * 0.5
                if v > best:
                    best = v; bd = d; bp = src
            D[i, t] = best; Bd[i, t] = bd; Bp[i, t] = bp
        F[t] = F[t - 1]
        for i in range(N):
            v = D[i, t] - (enter if i == N - 1 else enter_mid)
            if v > F[t]:
                F[t] = v; Fb[t] = i
    out = []
    t = T
    while t > 0:
        i = Fb[t]
        if i < 0:
            t -= 1
            continue
        while True:
            d = Bd[i, t]; p = Bp[i, t]
            out.append((i, t - d, t))
            t -= d
            if p == 0:
                break
            i -= 1
    return F[T], out


def score_of(sid):
    """楽譜の旋律: 高さと長さ（四分音符いくつぶん。後ろの休符も含めた「次の音まで」と、音だけの長さ）"""
    m = midi.read(os.path.join(MIDI, sid + '.midi'))
    mel = melody_of(m)
    div = m['division']
    pit = np.array([p for _, _, p in mel], float)
    own = np.array([d / div for _, d, _ in mel])
    step = np.array([(mel[i + 1][0] - mel[i][0]) / div if i + 1 < len(mel) else mel[i][1] / div for i in range(len(mel))])
    return pit, own, np.minimum(step, own + 2.0)


def spans_of(path):
    """当てはめの結果を、途切れずに続くかたまり（たいてい1番ぶん）に分ける。"""
    out = []
    for i, a, b in path:
        if out and out[-1][-1][0] == i - 1 and out[-1][-1][2] == a:
            out[-1].append((i, a, b))
        else:
            out.append([(i, a, b)])
    return out


def occurrence(x, v, a, b, base, pitch):
    """音符1つぶんの、歌の高さのずれ（半音）・揺れ・測れたコマ数"""
    c = (b - a) // 5
    seg = x[a + c:b - c]
    seg = seg[~np.isnan(seg)]
    if len(seg) < 3:
        return np.nan, np.nan, len(seg)
    d = fold(seg - base[(a + b) // 2] - pitch)
    return float(np.median(d)), float(np.percentile(d, 80) - np.percentile(d, 20)), len(seg)


def update_base(path, x, pit, base):
    """歌ううちに全体が上下するぶんを、当てはまった音符のずれから求め直す。
    かたまり（番）ごとに、前後 25 音の中央値をつなぐ。番の間で調が変わっていても混ざらない。"""
    v = ~np.isnan(x)
    ts, ds = [], []
    for sp in spans_of(path):
        t1, d1 = [], []
        for i, a, b in sp:
            d, _, n = occurrence(x, v, a, b, base, pit[i])
            if n >= 4 and abs(d) < 1.5:
                t1.append((a + b) / 2); d1.append(d)
        if len(t1) < 6:
            continue
        d1 = np.array(d1)
        ts += t1
        ds += [np.median(d1[max(0, k - 12):k + 13]) for k in range(len(d1))]
    if len(ts) < 6:
        return base
    return base + np.interp(np.arange(len(base)), ts, ds)


def prepare(d, res):
    x = TR.clean_voicing(d['raw'], TR.P)
    x[:int(round(res.get('song_start', 0.0) / HOP))] = np.nan
    v = ~np.isnan(x)
    on = d['onset']
    med = np.median(on); mad = np.median(np.abs(on - med)) + 1e-9
    oz = np.clip((on - med) / (1.4826 * mad), 0, 4) / 4
    start = v & ~np.roll(v, 1)                       # 声の切れ目のあとの声の始まり
    oz = np.maximum(oz, 0.9 * start)
    return x, v, oz


def fit_song(x, v, oz, pit, step, base, spb, p, offsets=(0.0,)):
    """戻り値: (得点, 経路, 使った高さのずらし)"""
    T = len(x)
    durs = np.maximum(step * spb / HOP, p['min_dur'])
    lo = np.maximum(p['min_dur'], (durs * 0.3).astype(np.int64))
    hi = np.minimum(int(p['max_sec'] / HOP), np.maximum(durs * 3.2, 30).astype(np.int64))
    on = np.append(p['onset_w'] * oz, 0.0)
    best = None
    for off in offsets:
        dev = np.abs(fold(np.nan_to_num(x)[None, :] - (base + off)[None, :] - pit[:, None]))
        e = p['theta'] - np.minimum(dev, p['cap'])
        e = np.where(v[None, :], e, -p['rest_w'])
        E = np.concatenate([np.zeros((len(pit), 1)), np.cumsum(e, axis=1)], axis=1)
        sc, path = fit(E, on, durs, lo, hi, p['dur_w'], p['dur_sigma'], p['enter'], p['enter_mid'], p['min_dur'])
        if best is None or sc > best[0]:
            best = (sc, path[::-1], off)
    return best


def span_quality(sp, x, v, base, pit):
    """かたまり1つの出来: 歌の高さが楽譜と合っている（半音の6割以内）時間の割合と、測れた時間（秒）"""
    good = n = 0
    for i, a, b in sp:
        q = np.abs(fold(x[a:b][v[a:b]] - base[a:b][v[a:b]] - pit[i])) if v[a:b].any() else np.zeros(0)
        good += int((q < 0.6).sum()); n += len(q)
    return good / max(1, n), n * HOP


def keep_good(path, x, v, base, pit, p):
    """出来の悪いかたまり（語りや掛け声に偶然当てはまったもの）を捨てる。"""
    out = []
    for sp in spans_of(path):
        q, sec = span_quality(sp, x, v, base, pit)
        if q >= (p['span_ok'] if len(sp) >= 0.5 * len(pit) else p['span_ok_part']) and len(sp) >= p['span_min']:
            out += sp
    return out


def fill_gaps(path, x, v, oz, pit, step, base, spb, p):
    """当てはまらなかった長い区間を、調と速さを変えながら当てはめ直す。戻り値: 新しい経路と基準の高さ"""
    T = len(x)
    base = base.copy()
    edges = [0] + [q for sp in spans_of(path) for q in (sp[0][1], sp[-1][2])] + [T]
    verse = step.sum() * spb / HOP
    added = []
    for a, b in zip(edges[::2], edges[1::2]):
        if v[a:b].sum() < 0.25 * verse:
            continue
        best = None
        for f in (0.8, 1.0, 1.25):
            sc, sub, off = fit_song(x[a:b], v[a:b], oz[a:b], pit, step, base[a:b], spb * f, p,
                                    offsets=np.arange(-3.0, 3.01, 0.5))
            if sub and (best is None or sc > best[0]):
                best = (sc, sub, off)
        if best is None:
            continue
        sub = [(i, s + a, t + a) for i, s, t in best[1]]
        if span_quality(sub, x, v, base + best[2], pit)[0] < p['span_ok']:
            continue
        base[a:b] += best[2]
        added += sub
    return sorted(path + added, key=lambda q: q[1]), base


def align_song(sid, p=P, pit_override=None, score=None, first_offsets=(0.0,)):
    """楽譜を録音全体に当てはめる。戻り値: dict（経路、基準の高さ、速さ など）か None
    score・first_offsets は検査用: 別の曲の楽譜を渡し、どの調でもよいことにする（check_guide.py の chance）"""
    ja = json.load(open(os.path.join(ALIGN, sid + '.json')))
    res = json.load(open(os.path.join(NOTES, sid + '.json')))
    if ja.get('status') != 'ok':
        return None, res
    d = TR.load(sid)
    pit, own, step = score or score_of(sid)
    if pit_override is not None:
        pit = pit_override
    x, v, oz = prepare(d, res)
    T = len(x)
    # 高さの基準の初めの見当: 突き合わせ（align.py）の結果をつなぐ
    ts, bs = [], []
    for vi, ver in enumerate(ja['verses']):
        ts.append((ver['start'] + ver['end']) / 2 / HOP); bs.append(ja['k0'] + ver['shift'])
    base = np.interp(np.arange(T), ts, bs)
    k0 = float(np.median(bs))
    spb0 = ja['tau'] * 4
    # 1回目: 速さの見当を変えて試す。2回目からは、基準の高さと速さを結果から求め直す
    best = None
    for f in (0.75, 0.87, 1.0, 1.15, 1.33):
        sc, path, off = fit_song(x, v, oz, pit, step, base, spb0 * f, p, first_offsets)
        if path and (best is None or sc > best[0]):
            best = (sc, path, spb0 * f, off)
    if best is None:
        return None, res
    sc, path, spb, off = best
    base = base + off
    for k in range(4):
        base = update_base(path, x, pit, base)
        spb = float(np.median([(b - a) * HOP / step[i] for i, a, b in path]))
        path = keep_good(path, x, v, base, pit, p)
        if k < 3:
            path, base = fill_gaps(path, x, v, oz, pit, step, base, spb, p)
            base = update_base(path, x, pit, base)
        sc, path, _ = fit_song(x, v, oz, pit, step, base, spb, p)
        if not path:
            return None, res
    base = update_base(path, x, pit, base)
    path = keep_good(path, x, v, base, pit, p)
    if not path:
        return None, res
    return dict(path=path, base=base, spb=spb, score=sc, pit=pit, own=own, step=step, x=x, v=v, d=d, tau0=spb0, k0=k0), res


def choose_pitches(r, p=P):
    """音符ごとに、楽譜の高さのままにするか、歌に合わせて何半音動かすかを決める。
    戻り値: 楽譜の音符ごとの動かす量（半音。0 なら楽譜のまま）と、音符1つずつの (ずれ, 揺れ, 動かす量)"""
    x, v, base, pit = r['x'], r['v'], r['base'], r['pit']
    occ = {}
    pool = {}
    vals = []
    for i, a, b in r['path']:
        d, s, n = occurrence(x, v, a, b, base, pit[i])
        ok = n >= max(4, 0.35 * (b - a)) and not np.isnan(d)
        vals.append((d if ok else np.nan, s))
        c = (b - a) // 4
        seg = x[a + c:b - c]
        seg = seg[~np.isnan(seg)]
        if len(seg):
            pool.setdefault(i, []).append(fold(seg - base[(a + b) // 2] - pit[i]))
        if ok:
            occ.setdefault(i, []).append((d, s, (b - a) * HOP))
    delta = np.zeros(len(pit), int)
    for i, q in occ.items():
        ds = np.array([o[0] for o in q])
        m = float(np.median(ds))
        k = int(np.round(m))
        if k == 0:
            k = int(np.sign(m))
        if len(q) >= 2:
            if abs(m) >= p['dev_multi'] and np.mean(np.abs(ds - k) < 0.5) >= p['agree_multi']:
                delta[i] = k
        elif abs(m) >= p['dev_single'] and abs(m - k) < 0.4 and q[0][2] >= p['len_single'] and q[0][1] <= p['spread']:
            delta[i] = k
    for i, q in pool.items():
        if delta[i] or len(q) < 2:
            continue
        z = np.concatenate(q)
        m = float(np.median(z))
        k = int(np.round(m)) or int(np.sign(m))
        if len(z) >= p['pool_min'] and abs(m) >= p['pool_dev'] and np.mean(np.abs(z - k) < 0.6) >= p['pool_agree']:
            delta[i] = k
    out = []
    for (i, a, b), (d, s) in zip(r['path'], vals):
        k = int(delta[i])
        rest = d - k
        if not np.isnan(d) and abs(rest) >= p['dev_once'] and (b - a) * HOP >= p['len_once'] and s <= p['spread_once'] \
                and abs(d - np.round(d)) < p['off_once']:
            k = int(np.round(d))
        out.append((d, s, k))
    return delta, out


def build(sid, p=P, pit_override=None, **other):
    """1曲ぶん。戻り値: (結果, 基準の高さの列)。楽譜を当てはめられなければ None"""
    r, res = align_song(sid, p, pit_override, **other)
    if r is None:
        return None, None, None
    x, v, base, pit = r['x'], r['v'], r['base'], r['pit']
    T = len(x)
    delta, vals = choose_pitches(r, p)
    # 調は、全体で1つの整数の移調にする。歌ううちのずれは写さない
    K = int(np.round(np.median([base[(a + b) // 2] for _, a, b in r['path']])))
    # 音符の高さは、歌のオクターブに合わせる（楽譜の高さ＋移調をオクターブ単位で動かす）
    raw = [np.nanmedian(x[a:b]) - (base[(a + b) // 2] + pit[i]) for i, a, b in r['path'] if v[a:b].sum() >= 4]
    octv = 12 * int(np.round(np.median(raw) / 12))
    notes = []
    inside = np.zeros(T, bool)
    for (i, a, b), (d, s, moved) in zip(r['path'], vals):
        inside[a:b] = True
        end = b
        # 楽譜の休符のぶん・声が切れて戻らないぶんは、音を鳴らさない
        run = 0
        while end - 1 > a and not v[end - 1]:
            end -= 1; run += 1
        if run * HOP < 0.12:
            end = b
        end = max(end, a + p['min_dur'])
        off = 0.0 if np.isnan(d) else d - moved
        conf = 0.8 if np.isnan(d) else (1.0 if abs(off) < 0.5 else 0.5)
        notes.append([round(a * HOP, 3), round(end * HOP, 3), int(pit[i]) + K + octv + moved, conf,
                      round(off, 2), 'song' if moved else 'score', int(i)])
    # 楽譜が当てはまらなかったところは、録音だけから起こした音を使う（短いかけらは捨てる）
    tune = np.load(os.path.join(NOTES, sid + '.tune.npy'))
    group, extra = [], []
    def flush():
        if group and sum(g[1] - g[0] for g in group) >= p['extra_min']:
            extra.extend(group)
        group.clear()
    for n in TR_notes(res):
        a, b = int(n[0] / HOP), int(n[1] / HOP)
        if inside[a:b].mean() > 0.2 if b > a else True:
            flush(); continue
        if group and n[0] - group[-1][1] > 1.5:
            flush()
        c = min((a + b) // 2, T - 1)
        q = int(np.round(n[2] + tune[min(c, len(tune) - 1)] - base[c])) + K
        group.append([n[0], n[1], q, min(n[3], 0.6), n[4], 'recording', -1])
    flush()
    notes = sorted(notes + extra, key=lambda n: n[0])
    vin = float((inside & v).sum() / max(1, v.sum()))
    q = [span_quality(sp, x, v, base, pit) for sp in spans_of(r['path'])]
    match = float(sum(a * b for a, b in q) / max(1e-9, sum(b for _, b in q)))
    out = {k: res[k] for k in ('id', 'seconds', 'hop', 'song_start', 'voiced_share', 'loud_seconds') if k in res}
    out.update(status='ok', coverage=res.get('coverage'), notes=notes, n_notes=len(notes), guided_share=round(vin, 3), score_match=round(match, 3),
               spans=[[sp[0][0], sp[-1][0], round(sp[0][1] * HOP, 2), round(sp[-1][2] * HOP, 2), round(qq[0], 2)] for sp, qq in zip(spans_of(r['path']), q)],
               n_score=len(pit), moved={int(i): int(delta[i]) for i in np.nonzero(delta)[0]}, n_extra=len(extra), transpose=K, spb=round(r['spb'], 3))
    # base は「歌の高さ − 楽譜の高さ」。検証（verify.py）では、出した音からのずれ（base − K）として使う
    return out, (base - K).astype(np.float32), r


def TR_notes(res):
    return [n for n in res.get('notes', [])]


if __name__ == '__main__':
    import time
    os.makedirs(OUT, exist_ok=True)
    ids = sys.argv[1:] or sorted(os.path.basename(f)[:-5] for f in glob.glob(ALIGN + '/*.json'))
    for sid in ids:
        t = time.time()
        try:
            out, tune, r = build(sid)
        except Exception as e:
            import traceback
            print(sid, '失敗', repr(e), traceback.format_exc().splitlines()[-3:], flush=True)
            continue
        if out is None:
            print(sid, '楽譜を当てはめられない', flush=True)
            continue
        json.dump(out, open(os.path.join(OUT, sid + '.json'), 'w'), ensure_ascii=False)
        np.save(os.path.join(OUT, sid + '.tune.npy'), tune)
        print(sid, '楽譜の当てはまった声 %.0f%%' % (100 * out['guided_share']), '高さの一致 %.0f%%' % (100 * out['score_match']),
              '歌に合わせた音 %d/%d' % (len(out['moved']), out['n_score']), '楽譜の外の音 %d' % out['n_extra'],
              'かたまり', [(s[0], s[1], s[4]) for s in out['spans']], '%.0f秒' % (time.time() - t), flush=True)
