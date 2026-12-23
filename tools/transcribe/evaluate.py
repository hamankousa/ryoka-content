"""採譜の結果（out/notes）を、楽譜を歌に合わせた結果（out/align）と比べて、出来を数字にする。
使い方（コンテナの中）: python evaluate.py [-q] [曲ID ...]   省略すると全曲。-q は合計だけ
出力: /work/out/eval.json と、画面に曲ごとの行

数字の意味（どれも、楽譜と突き合わせられた番の区間の中だけで数える）
 再現 : 楽譜の音符（0.15秒以上）のうち、同じ時間に採譜の音符があり、音名も同じものの割合
 適合 : 採譜の音符のうち、同じ時間の楽譜の音符と音名が同じものの割合
 始まり: 楽譜の音符の始まりから 0.1 秒以内に、採譜の音符の始まりがある割合（その逆が「始まりの適合」）
 個数比: 採譜の音符の数 ÷ 楽譜の音符の数（1 より小さいと音をつなげすぎ、大きいと切りすぎ）
楽譜と歌が実際に違う音もあるので、100% にはならない。
"""
import os, sys, glob, json
import numpy as np

NOTES = '/work/out/notes'
ALIGN = '/work/out/align'
HOP = 0.016


def fold(x):
    return (x + 6.0) % 12.0 - 6.0


def evaluate(sid, notes_dir=NOTES, align_dir=ALIGN):
    fa = os.path.join(align_dir, sid + '.json')
    fn = os.path.join(notes_dir, sid + '.json')
    if not (os.path.exists(fa) and os.path.exists(fn)):
        return None
    j = json.load(open(fa))
    r = json.load(open(fn))
    tune = np.load(os.path.join(notes_dir, sid + '.tune.npy')) if os.path.exists(os.path.join(notes_dir, sid + '.tune.npy')) else None
    return evaluate_core(j, r, tune)


def evaluate_core(j, r, tune):
    """j: 照合の結果、r: 採譜の結果、tune: コマごとの目盛りのずれ"""
    sid = j['id']
    if j.get('status') != 'ok' or r.get('status') != 'ok' or not r['notes']:
        return None
    g = np.array([[n[0], n[1], n[2]] for n in r['notes']], dtype=float)
    gs, ge, gp = g[:, 0], g[:, 1], g[:, 2]
    # 採譜の音符の高さを、録音そのままの高さ（目盛りのずれ込み）に戻して比べる
    gi = np.clip((gs / HOP).astype(int), 0, len(tune) - 1)
    graw = gp + tune[gi]
    T = len(tune)
    roll_g = np.full(T, np.nan)                  # コマごとの採譜の高さ（録音そのままの高さ）
    for a, b, p in zip(gs, ge, graw):
        roll_g[int(round(a / HOP)):int(round(b / HOP))] = p
    roll_r = np.full(T, np.nan)                  # コマごとの楽譜の高さ（歌に合わせたもの）
    tot = cov = same = 0
    on_tot = on_hit = 0
    g_in = g_same = g_on = g_oct = 0
    n_ref = 0
    in_any = np.zeros(len(g), bool)
    for vi, ver in enumerate(j['verses']):
        base = j['k0'] + ver['shift']
        # 歌ううちに全体が上下するぶん（前後の音符の平均的なずれ）を、楽譜の側の高さに足しておく
        nb = np.array([(nt['raw'][vi] - nt['vals'][vi]) if nt['vals'][vi] is not None else np.nan for nt in j['notes']])
        okn = ~np.isnan(nb)
        nb = np.interp(np.arange(len(nb)), np.nonzero(okn)[0], nb[okn]) if okn.any() else np.zeros(len(nb))
        ref = [(nt['t0'][vi], nt['t1'][vi], nt['pitch'] + nb[i]) for i, nt in enumerate(j['notes']) if nt['t0'][vi] is not None]
        if not ref:
            continue
        rs = np.array([x[0] for x in ref]); re_ = np.array([x[1] for x in ref]); rp = np.array([x[2] for x in ref], float)
        n_ref += int(np.sum(re_ - rs > 0))
        v0, v1 = rs.min(), re_.max()
        for a, b, p in ref:
            roll_r[int(round(a / HOP)):int(round(b / HOP))] = p + base
            if b - a < 0.15:
                continue
            tot += 1
            ov = np.minimum(ge, b) - np.maximum(gs, a)
            k = int(np.argmax(ov))
            if ov[k] >= 0.3 * (b - a):
                cov += 1
                same += abs(fold(graw[k] - p - base)) < 0.6
            on_tot += 1
            on_hit += np.min(np.abs(gs - a)) <= 0.1
        inside = (gs >= v0 - 0.05) & (ge <= v1 + 0.05) & ~in_any
        in_any |= inside
        ds = []
        for k in np.nonzero(inside)[0]:
            ov = np.minimum(re_, ge[k]) - np.maximum(rs, gs[k])
            i = int(np.argmax(ov))
            g_in += 1
            if ov[i] > 0:
                g_same += abs(fold(graw[k] - rp[i] - base)) < 0.6
                ds.append(graw[k] - rp[i] - base)
            g_on += np.min(np.abs(rs[re_ - rs > 0] - gs[k])) <= 0.1
        if ds:                                   # オクターブの高さまで含めて合っているか
            ds = np.array(ds)
            D = 12 * np.round(np.median(ds) / 12)
            g_oct += int(np.sum(np.abs(ds - D) < 0.6))
    if tot == 0 or g_in == 0:
        return None
    outside = ~in_any
    both = ~np.isnan(roll_g) & ~np.isnan(roll_r)
    agree = both & (np.abs(fold(np.nan_to_num(roll_g - roll_r))) < 0.6)
    t_recall = agree.sum() / max(1, (~np.isnan(roll_r)).sum())      # 楽譜が鳴っている時間のうち、採譜が同じ音名の時間
    inside_t = np.zeros(T, bool)
    for ver in j['verses']:
        inside_t[int(ver['start'] / HOP):int(ver['end'] / HOP) + 1] = True
    t_precision = agree.sum() / max(1, (~np.isnan(roll_g) & inside_t).sum())   # 採譜が鳴っている時間（番の中）のうち、楽譜と同じ音名の時間
    return dict(id=sid, t_recall=float(t_recall), t_precision=float(t_precision), n_ref=tot, recall=same / tot, covered=cov / tot, precision=g_same / g_in, precision_oct=g_oct / g_in,
                onset_recall=on_hit / on_tot, onset_precision=g_on / g_in, count_ratio=g_in / max(1, n_ref),
                n_out=int(outside.sum()), sec_out=float(np.sum((ge - gs)[outside])), n_notes=len(g),
                verses=j['n_verses'], match=min(v['match'] for v in j['verses']))


def summary(rows):
    w = np.array([e['n_ref'] for e in rows], float)
    def avg(k): return float(np.sum(w * np.array([e[k] for e in rows])) / w.sum())
    def med(k): return float(np.median([e[k] for e in rows]))
    return ('%d曲 時間 %.1f%%/%.1f%% 再現 %.1f%%（中央値 %.1f%%） 適合 %.1f%%（%.1f%%, オクターブ込み %.1f%%） 始まり %.1f%% / %.1f%%  個数比 %.2f  番の外の音 計%d個' % (
        len(rows), 100 * avg('t_recall'), 100 * avg('t_precision'), 100 * avg('recall'), 100 * med('recall'),
        100 * avg('precision'), 100 * med('precision'), 100 * avg('precision_oct'), 100 * avg('onset_recall'),
        100 * avg('onset_precision'), med('count_ratio'), sum(e['n_out'] for e in rows)))


if __name__ == '__main__':
    args = sys.argv[1:]
    quiet = '-q' in args
    args = [a for a in args if a != '-q']
    ids = args or sorted(os.path.basename(f)[:-5] for f in glob.glob(ALIGN + '/*.json'))
    rows = []
    for sid in ids:
        e = evaluate(sid)
        if e is None:
            continue
        rows.append(e)
        if not quiet:
            print('%-8s 時間 %3.0f%%/%3.0f%% 再現 %3.0f%% 適合 %3.0f%% 始まり %3.0f%%/%3.0f%% 個数比 %.2f 番の外の音 %3d個 %5.1f秒' % (
                e['id'], 100 * e['t_recall'], 100 * e['t_precision'], 100 * e['recall'], 100 * e['precision'],
                100 * e['onset_recall'], 100 * e['onset_precision'], e['count_ratio'], e['n_out'], e['sec_out']), flush=True)
    json.dump(rows, open('/work/out/eval.json', 'w'), ensure_ascii=False)
    if rows:
        print(summary(rows))
