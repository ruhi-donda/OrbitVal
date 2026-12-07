"""
scripts/make_report_figures.py

Figures and tables for the CS462 report (docs/report/). Reads saved
files only: it never trains, recalibrates or rescores held-out data.

    .venv/bin/python scripts/make_report_figures.py

Writes to docs/report/figures/ and docs/report/generated/:
    pipeline.pdf            forecast-then-flag pipeline with tensor shapes
    loss_curves.pdf         train/val MSE per epoch, from the Stage 3 checkpoints
    stuck_trace.pdf         stuck solar sensor in steady sun (dev mission 0,
                            onset 768, the demo's "Stuck in sun" scene), seed 0
    telemanom_table.tex     held-out SMAP/MSL recall [95% Clopper-Pearson], false alarms, delay
    ci_orbitval.tex         held-out OrbitVal counts (per seed, of 20) with intervals
    heldout_detectability.png, false_alarms_dev_vs_heldout.png
                            copied unchanged from results/slides/

Inputs:
    results/stage3/weights/*.pt          training histories (tracked from v1.2.4-cs462)
    results/heldout/heldout/*.json       frozen held-out run, commit 3bb2e90 (tracked)
    orbitval/ml/app/weights/             demo checkpoints and dev thresholds (tracked)
"""

import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIG = ROOT / "docs" / "report" / "figures"
GEN = ROOT / "docs" / "report" / "generated"
WEIGHTS = ROOT / "results" / "stage3" / "weights"
HELDOUT = ROOT / "results" / "heldout" / "heldout"

COLORS = {"persistence": "#6b6b6b", "lstm": "#1f77b4", "gru": "#d95f02"}
LABELS = {"persistence": "Persistence", "lstm": "LSTM", "gru": "GRU"}

plt.rcParams.update({
    "font.family": "serif",
    "font.size": 9,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "savefig.bbox": "tight",
})
# No creation date in the PDFs, so a rerun gives byte-identical files.
PDF_META = {"CreationDate": None}


# ---------------------------------------------------------------- pipeline

def pipeline() -> None:
    fig, ax = plt.subplots(figsize=(7.0, 1.45))
    ax.set_xlim(-1.5, 100.5)
    ax.set_ylim(3.5, 24)
    ax.axis("off")

    w, gap, h, y = 16.4, 4.5, 10, 11
    boxes = [
        ("Past window\n$x_{t-64},\\dots,x_{t-1}$", "(B, 64, 1)"),
        ("Forecaster\nLSTM or GRU\n(or persistence)", "(B, 64, 32) → last\nstep (B, 32) →\nlinear (B, 1)"),
        ("Error\n$|x_t - \\hat{x}_t|$", "(T,) per channel"),
        ("EWMA, span 10\nrolling z-score\nover past 250", "(T,) per channel;\nmission: max\nover channels"),
        ("Alarm if\nscore > threshold", "threshold: ≤ 2 false\nalarms per 10k\nclean steps"),
    ]
    xs = [i * (w + gap) for i in range(len(boxes))]
    for x, (title, shape) in zip(xs, boxes):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3",
                                    fc="#f2f2f2", ec="#444444", lw=0.8))
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=7)
        ax.text(x + w / 2, y - 1.5, shape, ha="center", va="top", fontsize=6.3, color="#333333")
    for x in xs[:-1]:
        ax.add_patch(FancyArrowPatch((x + w + 0.5, y + h / 2), (x + w + gap - 0.5, y + h / 2),
                                     arrowstyle="-|>", mutation_scale=8, color="#444444"))
    ax.text(xs[1] + w / 2, y + h + 1.5, "learned (normal data only)", ha="center",
            va="bottom", fontsize=6.5, color=COLORS["lstm"])
    ax.text((xs[2] + xs[4] + w) / 2, y + h + 1.5, "shared by every detector, nothing learned",
            ha="center", va="bottom", fontsize=6.5, color="#555555")
    fig.savefig(FIG / "pipeline.pdf", metadata=PDF_META)
    plt.close(fig)


# ------------------------------------------------------------- loss curves

def loss_curves() -> dict:
    """Returns best epochs and val MSE per run, for cross-checking the text."""
    fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.3))
    summary = {}
    for ax, dataset, title in zip(axes, ("smap", "msl", "orbitval"),
                                  ("SMAP", "MSL", "OrbitVal (standardized)")):
        for model in ("lstm", "gru"):
            for seed, style in zip((0, 1, 2), ("-", "--", ":")):
                ckpt = torch.load(WEIGHTS / f"{dataset}_{model}_seed{seed}.pt",
                                  map_location="cpu", weights_only=True)
                hist = ckpt["history"]
                epochs = np.arange(1, len(hist["val_losses"]) + 1)
                ax.plot(epochs, hist["val_losses"], style, color=COLORS[model], lw=1.0,
                        label=f"{LABELS[model]} seed {seed}")
                ax.plot(epochs, hist["train_losses"], style, color=COLORS[model], lw=0.6, alpha=0.35)
                b = hist["best_epoch"]
                ax.plot(b + 1, hist["val_losses"][b], "o", color=COLORS[model], ms=3)
                summary[f"{dataset}_{model}_seed{seed}"] = {
                    "best_epoch_0based": b, "epochs_run": len(epochs),
                    "best_val_mse": hist["best_val_loss"]}
        ax.set_title(title)
        ax.set_xlabel("epoch")
        ax.set_yscale("log")
    axes[0].set_ylabel("MSE (val solid/dashed/dotted;\ntrain faint)")
    axes[2].legend(fontsize=6, frameon=False, loc="upper right")
    fig.tight_layout()
    fig.savefig(FIG / "loss_curves.pdf", metadata=PDF_META)
    plt.close(fig)
    return summary


# ----------------------------------------------------------- stuck trace

def stuck_trace() -> dict:
    from orbitval.config.hardware_3u_schema import load_hardware_config
    from orbitval.ml.app.core import load_demo_detector, load_manifest, run_demo

    hardware = load_hardware_config(ROOT / "satellite.yaml")
    manifest = load_manifest()
    onset, mission = 768, 0
    lo, hi = onset - 120, onset + 130

    fig, axes = plt.subplots(2, 3, figsize=(7.0, 3.6), sharex=True,
                             gridspec_kw={"height_ratios": [1.2, 1]})
    out = {}
    for col, name in enumerate(("persistence", "lstm", "gru")):
        det, thr = load_demo_detector(name, 0, manifest)
        run = run_demo(det, thr, hardware, "stuck_sensor", 0.0, onset, mission, "solar_power_w")
        t = np.arange(len(run.data))[lo:hi]
        c = 0  # solar_power_w
        ev = run.event
        top, bot = axes[0, col], axes[1, col]
        for ax in (top, bot):
            ax.axvspan(ev[0], ev[1], color="#e41a1c", alpha=0.12, lw=0)
            shade = run.illumination[lo:hi] < 1.0
            for a, b in _runs(shade):
                ax.axvspan(t[a], t[b], color="#999999", alpha=0.18, lw=0)
        top.plot(t, run.clean[lo:hi, c], color="#999999", lw=0.9, ls="--", label="clean twin")
        top.plot(t, run.data[lo:hi, c], color="black", lw=0.9, label="measured (stuck)")
        top.plot(t, run.forecast[lo:hi], color=COLORS[name], lw=0.9, label="forecast")
        top.set_title(f"{LABELS[name]}" + ("" if name == "persistence" else " (seed 0)"))
        cap = 3 * thr
        s = np.clip(run.scores[lo:hi], None, cap)
        bot.plot(t, s, color=COLORS[name], lw=0.9)
        bot.axhline(thr, color="black", lw=0.8, ls=":")
        bot.set_xlabel("step (1 min)")
        out[name] = {
            "threshold": thr,
            "detected": run.summary.detected,
            "in_fault_runs": run.summary.in_fault,
            "recovery_runs": run.summary.recovery,
            "false_runs": run.summary.false,
            "max_score_in_fault": float(np.nanmax(run.scores[ev[0]:ev[1] + 1])),
            "mean_abs_err_fault_stuck": float(np.nanmean(np.abs(
                run.data[ev[0]:ev[1] + 1, c] - run.forecast[ev[0]:ev[1] + 1]))),
        }
    axes[0, 0].set_ylabel("solar power (W)")
    axes[1, 0].set_ylabel("surprise score\n(max over channels)")
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.legend(handles, labels, loc="lower center", ncol=3, fontsize=7, frameon=False)
    fig.savefig(FIG / "stuck_trace.pdf", metadata=PDF_META)
    plt.close(fig)
    return out


def _runs(mask):
    m = np.asarray(mask, dtype=np.int8)
    d = np.diff(np.concatenate([[0], m, [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1))


# --------------------------------------------------------------------- CIs

def _binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def _solve(f, target: float) -> float:
    """p in [0, 1] with f(p) = target, for f decreasing in p (bisection)."""
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if f(mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    """
    Exact (Clopper-Pearson) interval for a binomial proportion k/n:
        lower: P(X >= k | p) = a/2,   upper: P(X <= k | p) = a/2
    Plain Python, so the script needs no scipy.
    """
    a = 1 - level
    # Lower bound via the failures, Y = n - X ~ Binomial(n, 1 - p):
    # P(X >= k | p) = P(Y <= n - k | 1 - p).
    lo = 0.0 if k == 0 else 1 - _solve(lambda q: _binom_cdf(n - k, n, q), a / 2)
    hi = 1.0 if k == n else _solve(lambda p: _binom_cdf(k, n, p), a / 2)
    return float(lo), float(hi)


def _runs_list():
    return [("persistence", 0)] + [(m, s) for m in ("lstm", "gru") for s in (0, 1, 2)]


def _fmt(k, n):
    lo, hi = clopper_pearson(k, n)
    return f"{k}/{n} [{100 * lo:.0f}, {100 * hi:.0f}]"


def ci_tables() -> dict:
    record = {}
    # Table 5: held-out SMAP/MSL headline metrics, recall with its interval.
    lines = [r"% Generated by scripts/make_report_figures.py from results/heldout/heldout/{smap,msl}_*.json",
             r"% (frozen held-out run, commit 3bb2e90), one-sided at budget 2. Recall: detected/events",
             r"% [95% Clopper-Pearson, percent]. FA: false alarms per 10k normal steps, grace 74. Delay: median steps.",
             r"\begin{tabular}{llcccccc}", r"\toprule",
             r"& & \multicolumn{3}{c}{SMAP} & \multicolumn{3}{c}{MSL} \\",
             r"\cmidrule(lr){3-5}\cmidrule(lr){6-8}",
             r"Detector & Seed & Recall [95\% CI] & FA & Delay & Recall [95\% CI] & FA & Delay \\",
             r"\midrule"]
    for model, seed in _runs_list():
        cells = []
        for ds in ("smap", "msl"):
            m = json.loads((HELDOUT / f"{ds}_{model}_seed{seed}.json").read_text())["metrics"]["one_sided"]
            k, n = m["n_detected"], m["n_events"]
            cells += [_fmt(k, n), f"{m['false_alarms_per_10k']:.2f}", f"{m['median_delay']:.0f}"]
            record[f"{ds}_{model}_seed{seed}"] = (k, n, *clopper_pearson(k, n))
        lines.append(f"{LABELS[model]} & {'--' if model == 'persistence' else seed} & "
                     + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (GEN / "telemanom_table.tex").write_text("\n".join(lines) + "\n")

    picks = [("power_brownout", 0.05, "Brownout 0.05"), ("power_brownout", 0.1, "Brownout 0.1"),
             ("sensor_noise", 0.1, "Noise 0.1"), ("eclipse_power_stress", 0.1, "Eclipse 0.1"),
             ("sensor_drift", 1.0, "Drift 1.0"), ("stuck_sensor", 1.0, "Stuck")]
    lines = [r"% Generated by scripts/make_report_figures.py from results/heldout/heldout/orbitval_*.json",
             r"% (frozen held-out run, commit 3bb2e90). One-sided, missions detected of 20, 95% Clopper-Pearson, percent.",
             r"\begin{tabular}{ll" + "l" * len(picks) + "}", r"\toprule",
             "Detector & Seed & " + " & ".join(p[2] for p in picks) + r" \\", r"\midrule"]
    for model, seed in _runs_list():
        d = json.loads((HELDOUT / f"orbitval_{model}_seed{seed}.json").read_text())
        cells = []
        for fault, sev, _ in picks:
            c = next(c for c in d["cells"] if c["fault"] == fault and c["severity"] == sev)
            m = c["metrics"]["one_sided"]
            k, n = m["n_detected"], m["n_events"]
            cells.append(_fmt(k, n).replace("/20 ", r"\,"))
            record[f"orbitval_{model}_seed{seed}_{fault}_{sev}"] = (k, n, *clopper_pearson(k, n))
        lines.append(f"{LABELS[model]} & {'--' if model == 'persistence' else seed} & "
                     + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (GEN / "ci_orbitval.tex").write_text("\n".join(lines) + "\n")
    return record


def copy_slide_figures() -> None:
    """Existing held-out figures from results/slides/, copied so docs/report/ compiles on its own."""
    import shutil
    for name in ("heldout_detectability.png", "false_alarms_dev_vs_heldout.png"):
        shutil.copy2(ROOT / "results" / "slides" / name, FIG / name)


def main() -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    GEN.mkdir(parents=True, exist_ok=True)
    copy_slide_figures()
    pipeline()
    log = {"loss_curves": loss_curves(), "stuck_trace": stuck_trace(), "ci": ci_tables()}
    (GEN / "figure_numbers.json").write_text(json.dumps(log, indent=1) + "\n")
    print(json.dumps(log["stuck_trace"], indent=1))


if __name__ == "__main__":
    main()
