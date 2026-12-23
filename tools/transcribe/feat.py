"""歌唱の MP3 から、採譜に使う追加の手がかりを測って保存する。
 - onset: 音の立ち上がりの強さ（音節の切れ目の手がかり）
 - praat: 別方式（Praat の自己相関法）で測った音の高さ。pYIN の結果の二重確認に使う
使い方（コンテナの中）: python feat.py <曲ID> [...]   省略すると全曲
出力: /work/out/feat/<曲ID>.npz  （時刻の刻みは f0.py と同じ 16ミリ秒）
"""
import os, sys, glob
import numpy as np
import librosa
import parselmouth

VOCAL = '/data/audio/vocal'
OUT = '/work/out/feat'
SR, HOP = 16000, 256
FMIN, FMAX = 70.0, 620.0


def run(sid):
    dst = os.path.join(OUT, sid + '.npz')
    if os.path.exists(dst):
        return sid, 'あり'
    y, _ = librosa.load(os.path.join(VOCAL, sid + '.mp3'), sr=SR, mono=True)
    n = 1 + len(y) // HOP
    times = np.arange(n) * HOP / SR
    onset = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP)[:n]
    snd = parselmouth.Sound(y.astype(np.float64), sampling_frequency=SR)
    pit = snd.to_pitch_ac(time_step=HOP / SR, pitch_floor=FMIN, pitch_ceiling=FMAX)
    f = pit.selected_array['frequency']
    xs = pit.xs()
    idx = np.clip(np.round((times - xs[0]) / (HOP / SR)).astype(int), 0, len(f) - 1)
    pf = f[idx]
    inside = (times >= xs[0] - HOP / SR) & (times <= xs[-1] + HOP / SR)
    pm = np.full(n, np.nan)
    ok = (pf > 0) & inside
    pm[ok] = 69 + 12 * np.log2(pf[ok] / 440.0)
    np.savez_compressed(dst, times=times, onset=onset.astype(np.float32), praat=pm.astype(np.float32))
    return sid, '%.0f秒 Praat有声%.0f%%' % (len(y) / SR, 100 * np.mean(ok))


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    ids = sys.argv[1:] or sorted(os.path.basename(p)[:-4] for p in glob.glob(VOCAL + '/*.mp3'))
    for sid in ids:
        try:
            print(*run(sid), flush=True)
        except Exception as e:
            print(sid, '失敗', repr(e), flush=True)
