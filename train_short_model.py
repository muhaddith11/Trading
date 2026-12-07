"""AI model botining modelini o'qitish (AI_PROVIDER=model).

Kirish: train_data.npz — tadqiqotdan (trading-backtest/lookahead_check.py) chiqqan holatlar; taker_ls — jonli bot
  ko'radigan nisbat (nuqtagacha 5 daqiqa). Eski metrics'dagi taker_ls kirishdan keyingi 5 daqiqani ko'rgan — ishlatma.
  X — belgilar, y — SHORT maqsadga (−10%) stopdan (+3%) oldin yetdimi (1/0, noma'lum — NaN),
  features — belgilar nomi, coin, time_ms.
Chiqish: short_model.pkl — {model, features, threshold, trained_utc, period, n, sklearn}.
Chegara: o'qitish ma'lumotidagi baholarning 95-foizligi (bot eng ishonchli ~5% holatda kiradi).

  python train_short_model.py /home/ubuntu/mtrade-data/train_data.npz /home/ubuntu/mtrade-data/short_model.pkl
"""
import pickle
import sys
from datetime import datetime, timezone

import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier

PARAMS = dict(max_iter=300, learning_rate=0.03, max_leaf_nodes=15, min_samples_leaf=200, l2_regularization=1.0,
              random_state=0)
QUANTILE = 0.95


def month(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m")


def main(npz_path, out_path):
    d = np.load(npz_path, allow_pickle=False)
    X, y, features, t = d["X"], d["y"], [str(f) for f in d["features"]], d["time_ms"]
    ok = ~np.isnan(y)
    X, y, t = X[ok], y[ok].astype(int), t[ok]
    model = HistGradientBoostingClassifier(**PARAMS).fit(X, y)
    threshold = float(np.quantile(model.predict_proba(X)[:, 1], QUANTILE))
    out = {
        "model": model, "features": features, "threshold": threshold,
        "trained_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "period": f"{month(t.min())}…{month(t.max())}", "n": int(len(y)), "sklearn": sklearn.__version__,
    }
    with open(out_path, "wb") as fh:
        pickle.dump(out, fh)
    print(f"o'qitildi: {len(y)} holat ({out['period']}), yutish ulushi {y.mean() * 100:.1f}%, "
          f"chegara {threshold:.4f}, sklearn {sklearn.__version__} → {out_path}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
