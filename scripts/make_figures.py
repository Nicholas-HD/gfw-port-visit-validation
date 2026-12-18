"""
Gambar artikel dan gambar pelengkap (matplotlib). Nama berkas mengikuti urutan draf awal; padanannya di artikel:
fig1 = Fig. 1, fig2 = Fig. 3, fig3 = Fig. 4, fig4 = Fig. 5, fig6 = Fig. 6; fig5 dan figA1 (heatmap 24 dan 48
konfigurasi) tidak dimuat di artikel. Fig. 2 artikel (tahapan penelitian) adalah diagram yang digambar penulis.

Masukan : keluaran build_gfw_monthly.py, validate_external.py, sensitivity_grid.py,
          data/external/naturalearth/ne_10m_admin_0_countries.zip (domain publik)
Keluaran: outputs/figures/fig<N>_<nama>.pdf  (vektor)
          outputs/figures/fig<N>_<nama>.tif  (600 dpi, LZW)
          outputs/figures/fig<N>_<nama>.png  (300 dpi)
          outputs/figures/fig<N>_<nama>.xlsx (data yang diplot)

Aturan
  - Satu sumbu Y per panel (tidak ada dua skala); label sumbu kalimat biasa dengan satuan SI dalam kurung.
  - Warna kategorikal urutan tetap: biru (resmi), oranye (GFW), aqua (seri ketiga, selalu diberi
    label langsung karena kontras < 3:1); jarak warna antar-pasangan dicek untuk buta warna (latar putih).
  - Confidence memakai ramp ordinal biru; batas durasi dibedakan dengan bentuk penanda.
  - Tanpa judul di dalam gambar; judul ditulis di keterangan gambar artikel. Huruf panel (a), (b), ...
  - Semua gambar dihasilkan skrip ini dari data, bukan dengan AI generatif.

Pemakaian (dari folder induk scripts/):  python scripts/make_figures.py [--only 1 2 ...]
"""

import argparse

import geopandas as gpd
import matplotlib
import matplotlib.dates as mdates
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

import config

matplotlib.use("Agg")

BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
ORDINAL = {2: "#86b6ef", 3: "#2a78d6", 4: "#104281"}
SEQ = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5",
       "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b"]
INK, INK2, MUTED, GRID, AXIS = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
LAND, COAST = "#ecebe6", "#b9b8af"
COUNTRY = {"sgp": (BLUE, "Singapore"), "idn": (ORANGE, "Indonesia"), "mys": (AQUA, "Malaysia")}
NATURAL_EARTH = config.DATA_DIR / "external" / "naturalearth" / "ne_10m_admin_0_countries.zip"
FULL_W = 6.5   # inci (lebar penuh halaman)

plt.rcParams.update({
    "font.family": "Times New Roman", "mathtext.fontset": "stix", "font.size": 8, "axes.labelsize": 8,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 8, "axes.edgecolor": AXIS, "axes.linewidth": 0.6, "axes.labelcolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.major.width": 0.5, "ytick.major.width": 0.5,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "axes.grid.axis": "y",
    "grid.color": GRID, "grid.linewidth": 0.5, "grid.linestyle": "-", "legend.frameon": False,
    "lines.linewidth": 1.5, "pdf.fonttype": 42, "savefig.facecolor": "white",
})


def save(fig, name, data):
    config.FIG_DIR.mkdir(parents=True, exist_ok=True)
    base = config.FIG_DIR / name
    fig.savefig(base.with_suffix(".pdf"), bbox_inches="tight")
    fig.savefig(base.with_suffix(".tif"), dpi=600, bbox_inches="tight", pil_kwargs={"compression": "tiff_lzw"})
    fig.savefig(base.with_suffix(".png"), dpi=300, bbox_inches="tight")
    with pd.ExcelWriter(base.with_suffix(".xlsx")) as xw:
        for sheet, df in data.items():
            df.to_excel(xw, sheet_name=sheet[:31], index=False)
    plt.close(fig)
    print(f"  {name}: pdf, tif (600 dpi), png, xlsx")


def panel_letter(ax, letter, x=-0.08, y=1.04):
    ax.text(x, y, f"({letter})", transform=ax.transAxes, fontsize=9, fontweight="bold", color=INK, va="bottom")


def month_axis(ax, years=True):
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    if not years:
        ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 4, 7, 10]))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b\n%Y"))


# ----------------------------------------------------------------------
# FIG 1 - wilayah studi
# ----------------------------------------------------------------------

def marker_size(n):
    """Luas penanda (pt^2) untuk n kunjungan; dipakai peta, legenda, dan penempat label."""
    return 4 + 0.9 * np.sqrt(n)


def place_labels(fig, ax, points_xy, radii_pt, items, avoid=(), pad_px=1.5):
    """Letakkan label anotasi tanpa menimpa titik data, label lain, atau kotak `avoid` (Bbox layar).

    items: [(x, y, teks, jari-jari titik sendiri dalam pt)]. Untuk tiap label dicoba jarak 5-60 pt dan 16 arah;
    dipilih jarak terkecil yang seluruh kotaknya di dalam sumbu dan tidak beririsan dengan lingkaran titik mana pun.
    Setiap label diberi garis penunjuk tipis ke tepi titiknya, supaya tidak terbaca sebagai label titik tetangga."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    px_per_pt = fig.dpi / 72
    centers = ax.transData.transform(np.asarray(points_xy, float))
    radii = np.asarray(radii_pt, float) * px_per_pt + pad_px
    axbox = ax.get_window_extent(renderer)
    boxes = list(avoid)
    style = dict(fontsize=8, color=INK, zorder=5, path_effects=[pe.withStroke(linewidth=2.2, foreground="white")])

    def free(bb):
        if bb.x0 < axbox.x0 or bb.x1 > axbox.x1 or bb.y0 < axbox.y0 or bb.y1 > axbox.y1:
            return False
        if any(bb.overlaps(b) for b in boxes):
            return False
        cx = np.clip(centers[:, 0], bb.x0, bb.x1)
        cy = np.clip(centers[:, 1], bb.y0, bb.y1)
        return not np.any((centers[:, 0] - cx) ** 2 + (centers[:, 1] - cy) ** 2 < radii ** 2)

    placed = []
    for x, y, text, own_pt in items:
        choice = None
        for r in (5, 8, 12, 17, 23, 30, 38, 48, 60):
            for ang in np.arange(0, 360, 22.5):
                dx, dy = r * np.cos(np.radians(ang)), r * np.sin(np.radians(ang))
                ha = "left" if dx > 1 else "right" if dx < -1 else "center"
                va = "bottom" if dy > 1 else "top" if dy < -1 else "center"
                t = ax.annotate(text, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va=va, **style)
                bb = t.get_window_extent(renderer).expanded(1.04, 1.08)
                t.remove()
                if free(bb):
                    choice = (r, dx, dy, ha, va)
                    break
            if choice:
                break
        if choice is None:
            raise RuntimeError(f"Tidak ada posisi bebas untuk label {text!r}")
        r, dx, dy, ha, va = choice
        arrow = dict(arrowstyle="-", color=INK2, lw=0.5, shrinkA=1, shrinkB=own_pt + 0.5)
        t = ax.annotate(text, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va=va,
                        arrowprops=arrow, **style)
        boxes.append(t.get_window_extent(renderer).expanded(1.04, 1.08))
        placed.append(t)
    return placed


def fig1():
    pts = pd.read_csv(config.PROCESSED_DIR / "gfw_anchorage_points.csv").sort_values("n_events")
    land = gpd.read_file(f"zip://{NATURAL_EARTH}")
    x0, x1, y0, y1 = 103.35, 104.45, 0.78, 1.58
    fig, ax = plt.subplots(figsize=(FULL_W, FULL_W * (y1 - y0) / (x1 - x0) + 0.75))   # + ruang legenda di bawah
    ax.set_facecolor("white")
    land.cx[x0:x1, y0:y1].plot(ax=ax, color=LAND, edgecolor=COAST, linewidth=0.4, zorder=1)
    p = config.POLYGON
    ax.add_patch(Rectangle((p["lon_min"], p["lat_min"]), p["lon_max"] - p["lon_min"], p["lat_max"] - p["lat_min"],
                           fill=False, edgecolor=INK2, linewidth=0.9, zorder=2))
    for code, (color, label) in COUNTRY.items():
        s = pts[pts["start_country"] == code]
        ax.scatter(s["startAnchorage_lon"], s["startAnchorage_lat"], s=marker_size(s["n_events"]),
                   color=color, edgecolor="white", linewidth=0.3, alpha=0.9, zorder=3, label=label)
    places = [ax.text(lon, lat, text, fontsize=8, color=MUTED, ha="center", fontweight="bold", zorder=4)
              for lon, lat, text in [(103.82, 1.36, "SINGAPORE"), (104.00, 1.05, "BATAM"),
                                     (104.38, 1.02, "BINTAN"), (103.50, 1.54, "JOHOR (MALAYSIA)"),
                                     (103.46, 0.95, "KARIMUN")]]
    ax.plot([103.40, 103.40 + 10 / 111.1], [0.82, 0.82], color=INK, linewidth=1.2)
    scale = ax.text(103.40 + 5 / 111.1, 0.83, "10 km", fontsize=8, ha="center", va="bottom", color=INK)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.grid(False)
    for s in ["top", "right"]:
        ax.spines[s].set_visible(True)
    ax.set_xlabel("Longitude (°E)")
    ax.set_ylabel("Latitude (°N)")
    country = [Line2D([], [], marker="o", ls="", color=c, label=l, ms=5) for c, l in COUNTRY.values()]
    sizes = [Line2D([], [], marker="o", ls="", color=MUTED, mec="white", label=f"{n:,} visits",
                    ms=np.sqrt(marker_size(n))) for n in (100, 10000, 90000)]
    # urutan kolom demi kolom: baris 1 = negara dan poligon, baris 2 = ukuran gelembung
    handles = [country[0], sizes[0], country[1], sizes[1], country[2], sizes[2],
               Line2D([], [], color=INK2, lw=0.9, label="Query polygon")]
    # legenda di bawah peta, di luar area plot, supaya tidak menutupi titik
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.11), ncol=4, fontsize=8,
              title="Start anchorage of visit", title_fontsize=8, frameon=False, labelspacing=1.0,
              columnspacing=1.6, handletextpad=0.6)
    # label pelabuhan: posisi dipilih otomatis agar tidak menimpa titik, label lain, atau nama wilayah
    named = {"idn-idn-189": "Batam Centre\n(idn-idn-189)", "idn-pulausambu": "Pulau Sambu",
             "mys-tanjungpelepas": "Tanjung Pelepas", "mys-pasirgudang": "Pasir Gudang",
             "idn-nipahanchorage": "Nipah anchorage", "idn-tanjunguban": "idn-tanjunguban",
             "idn-idn-430": "idn-idn-430"}
    inside = pts[pts["startAnchorage_lon"].between(x0, x1) & pts["startAnchorage_lat"].between(y0, y1)]
    top = inside.sort_values("n_events").groupby("startAnchorage_id").tail(1).set_index("startAnchorage_id")
    items = [(top.loc[pid, "startAnchorage_lon"], top.loc[pid, "startAnchorage_lat"], text,
              np.sqrt(marker_size(top.loc[pid, "n_events"])) / 2) for pid, text in named.items() if pid in top.index]
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    avoid = [t.get_window_extent(renderer).expanded(1.05, 1.1) for t in places + [scale]]
    place_labels(fig, ax, inside[["startAnchorage_lon", "startAnchorage_lat"]].to_numpy(),
                 np.sqrt(marker_size(inside["n_events"].to_numpy())) / 2, items, avoid=avoid)
    save(fig, "fig1_study_area", {"anchorage_points": pts})


# ----------------------------------------------------------------------
# FIG 2 (Fig. 3 artikel) - seri bulanan GFW vs MPA
# ----------------------------------------------------------------------

def fig2():
    s = pd.read_csv(config.PROCESSED_DIR / "rq1_aligned_series.csv")
    s["date"] = pd.to_datetime(s["month"])
    panels = [("Total", "All vessels"), ("Passenger", "Passenger"), ("Cargo", "Cargo"), ("Other", "Other")]
    fig, axes = plt.subplots(2, 2, figsize=(FULL_W, 4.0), sharex=True)
    for ax, letter, (key, title) in zip(axes.flat, "abcd", panels):
        d = s[s["series"] == key]
        ax.plot(d["date"], d["M"], color=BLUE, label="MPA arrivals (>75 GT)")
        ax.plot(d["date"], d["G"], color=ORANGE, label="GFW port visits (Singapore start)")
        ax.set_ylim(0, max(d["M"].max(), d["G"].max()) * 1.12)
        ax.set_title(title, loc="left", fontsize=8, color=INK, pad=3)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        month_axis(ax)
        panel_letter(ax, letter, x=-0.14)
        if letter in "ac":
            ax.set_ylabel("Arrivals or visits per month (count)")
    fig.tight_layout(h_pad=1.6, w_pad=2.0)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2)   # di atas panel
    save(fig, "fig2_monthly_series", {"series": s.drop(columns="date")})


# ----------------------------------------------------------------------
# FIG 3 (Fig. 4 artikel) - Bland-Altman
# ----------------------------------------------------------------------

TYPE_COLORS = {"Passenger": BLUE, "Cargo": ORANGE, "Other": AQUA, "Total": INK2}
TYPE_NAMES = {"Passenger": "Passenger", "Cargo": "Cargo", "Other": "Other", "Total": "All vessels"}
BREAK_DATE = pd.Timestamp("2022-06-15")   # feri regional HarbourFront dibuka lagi (config.RECOVERY_BREAK_MONTH)


def num(v, fmt="{:.2f}"):
    return fmt.format(v).replace("-", "−")


def fig3():
    """(a-c) Bland-Altman per jenis kapal; (d) log-rasio per bulan dengan tren piecewise (patahan Juli 2022)."""
    s = pd.read_csv(config.PROCESSED_DIR / "rq1_aligned_series.csv")
    tbl = pd.read_csv(config.TABLE_DIR / "tbl3_validation_metrics.csv")
    tbl = tbl[tbl["period"] == "full"].set_index("series")
    pw = pd.read_csv(config.TABLE_DIR / "rq1_piecewise_trends.csv").set_index("series")
    fig = plt.figure(figsize=(FULL_W, 5.1))
    gs = fig.add_gridspec(2, 3, height_ratios=[1, 1.15], hspace=0.55, wspace=0.55)
    half = 0.85  # rentang y sama di tiap panel (bias +/- 0,85): sebaran sebanding, ruang untuk kotak bias/LoA
    data = {}
    for j, (key, letter) in enumerate(zip(["Passenger", "Cargo", "Other"], "abc")):
        ax = fig.add_subplot(gs[0, j])
        d = s[s["series"] == key].copy()
        gm = np.sqrt(d["G"] * d["M"])
        color = TYPE_COLORS[key]
        ax.scatter(gm, d["d"], s=11, color=color, edgecolor="white", linewidth=0.3, zorder=3)
        r = tbl.loc[key]
        for y, style in [(r["ba_bias"], "-"), (r["ba_loa_high"], "--"), (r["ba_loa_low"], "--")]:
            ax.axhline(y, color=INK2, linewidth=0.8, linestyle=style, zorder=2)
        ax.text(0.04, 0.97, f"Bias {num(r['ba_bias'])}\nLoA {num(r['ba_loa_low'])} to {num(r['ba_loa_high'])}",
                transform=ax.transAxes, fontsize=8, color=INK, va="top", ha="left", zorder=5,
                bbox=dict(boxstyle="square,pad=0.15", facecolor="white", edgecolor="none", alpha=0.85))
        ax.set_ylim(r["ba_bias"] - half, r["ba_bias"] + half)
        ax.set_xscale("log")
        wide = gm.max() / gm.min() > 5
        cand = (100, 300, 1000, 3000) if wide else (1000, 1200, 1500, 1800, 2200, 2600)
        ticks = [t for t in cand if gm.min() * 0.95 <= t <= gm.max() * 1.05]
        ax.xaxis.set_major_locator(matplotlib.ticker.FixedLocator(ticks))
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.set_title(TYPE_NAMES[key], loc="left", fontsize=8, color=INK, pad=3)
        ax.set_xlabel("Geometric mean (count, log)")
        if j == 0:
            ax.set_ylabel("Log ratio ln(GFW / MPA)")
        panel_letter(ax, letter, x=-0.3 if j == 0 else -0.22)
        data[f"3{letter}"] = d.assign(geometric_mean=gm)
    ax = fig.add_subplot(gs[1, :])
    for key in ["Total", "Passenger", "Cargo", "Other"]:
        d = s[s["series"] == key].copy()
        d["date"] = pd.to_datetime(d["month"])
        color = TYPE_COLORS[key]
        ax.scatter(d["date"], d["d"], s=8, color=color, edgecolor="white", linewidth=0.25, zorder=3,
                   label=TYPE_NAMES[key])
        p = pw.loc[key]
        t = (d["date"] - d["date"].iloc[0]).dt.days.to_numpy() / 365.25
        post = (d["month"] >= config.RECOVERY_BREAK_MONTH).to_numpy()
        fit = p["a"] + p["b1"] * t + post * (p["c"] + p["b2"] * (t - p["t0_years"]))
        for part in (~post, post):
            ax.plot(d["date"][part], fit[part], color=color, linewidth=1.2, zorder=2)
        dy = {"Other": 5, "Total": -5}.get(key, 0)
        ax.annotate(TYPE_NAMES[key], (d["date"].iloc[-1], fit[-1]), xytext=(5, dy), textcoords="offset points",
                    va="center", fontsize=8, color=INK)
    ax.axvline(BREAK_DATE, color=MUTED, linewidth=0.8, linestyle=":", zorder=1)
    ax.text(BREAK_DATE, 0.98, " HarbourFront ferries\n resume (15 Jun 2022)", transform=ax.get_xaxis_transform(),
            fontsize=8, color=INK2, va="top")
    month_axis(ax)
    ax.set_xlim(pd.Timestamp("2020-12-01"), pd.Timestamp("2026-12-31"))
    ax.set_ylabel("Log ratio ln(GFW / MPA)")
    ax.set_xlabel("Month (dots: monthly log ratio; lines: piecewise trend)")
    panel_letter(ax, "d", x=-0.08)
    data["3d_trends"] = pw.reset_index()
    save(fig, "fig3_bland_altman", data)


# ----------------------------------------------------------------------
# FIG 4 (Fig. 5 artikel) - Batam
# ----------------------------------------------------------------------

def segments(ax, d, col, color, label, marker):
    """Garis hanya antara bulan berurutan; bulan yang tidak bersebelahan tidak disambung."""
    d = d.sort_values("date")
    idx = pd.PeriodIndex(d["month"], freq="M")
    run = np.r_[0, np.cumsum((idx[1:] - idx[:-1]).map(lambda x: x.n) != 1)]
    for k, (_, part) in enumerate(d.groupby(run)):
        ax.plot(part["date"], part[col], color=color, marker=marker, ms=3.2, label=label if k == 0 else None)


def fig4():
    gfw = pd.read_csv(config.PROCESSED_DIR / "gfw_batam_comparison_monthly.csv")
    bp = pd.read_csv(config.PROCESSED_DIR / "bpbatam_group_monthly.csv")
    tri = pd.read_csv(config.TABLE_DIR / "rq1c_ferry_triangulation.csv")
    titles = {"Batam Centre terminal": "Batam Centre ferry terminal",
              "Batam passenger terminals (all)": "All Batam passenger terminals",
              "Batam cargo terminals (all)": "All Batam cargo terminals"}
    fig, axes = plt.subplots(2, 2, figsize=(FULL_W, 4.15))
    data = {}
    for ax, letter, (name, title) in zip(axes.flat, "abc", titles.items()):
        g = gfw[gfw["comparison"] == name][["month", "n_events"]]
        b = bp[bp["group"] == name][["month", "calls", "source"]]
        d = b.merge(g, on="month", how="left")
        d["date"] = pd.to_datetime(d["month"])
        segments(ax, d[d["source"] == "direct"], "calls", BLUE, "BP Batam calls", "o")
        der = d[d["source"] == "derived"]
        ax.scatter(der["date"], der["calls"], s=16, facecolor="white", edgecolor=BLUE, linewidth=1.0, zorder=3,
                   label="BP Batam, derived from cumulative totals")
        segments(ax, d, "n_events", ORANGE, "GFW docked visits", "s")
        ax.set_ylim(0, max(d["calls"].max(), d["n_events"].max()) * 1.15)
        ax.set_title(title, loc="left", fontsize=8, color=INK, pad=3)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        month_axis(ax, years=False)
        panel_letter(ax, letter, x=-0.14)
        if letter in "ac":
            ax.set_ylabel("Calls or visits per month (count)")
        data[f"4{letter}"] = d.drop(columns="date")
    axes[0, 0].legend(loc="lower left")
    ax = axes[1, 1]
    tri["date"] = pd.to_datetime(tri["month"])
    ref = tri[tri["month"].str[:4] == "2025"]
    for col, color, label, marker in [("mpa_passenger", BLUE, "MPA passengers", None),
                                      ("gfw", ORANGE, "GFW, Batam Centre", None),
                                      ("bpbatam", AQUA, "BP Batam, Batam Centre", "o")]:
        idx = tri[["month", "date"]].assign(v=100 * tri[col] / ref[col].mean()).dropna()
        if marker:
            segments(ax, idx, "v", color, label, marker)
        else:
            ax.plot(idx["date"], idx["v"], color=color, label=label)
    ax.axvline(BREAK_DATE, color=MUTED, linewidth=0.8, linestyle=":", zorder=1)
    ax.set_ylabel("Index (2025 mean = 100)")
    ax.set_title("Cross-border ferry traffic", loc="left", fontsize=8, color=INK, pad=3)
    ax.set_ylim(0, None)
    month_axis(ax)
    ax.legend(loc="lower right")   # label pendek: legenda tetap di kanan bawah yang kosong, tidak menimpa kenaikan 2022
    panel_letter(ax, "d", x=-0.14)
    data["4d"] = tri.drop(columns="date")
    fig.tight_layout(h_pad=1.8, w_pad=2.0)
    save(fig, "fig4_batam", data)


# ----------------------------------------------------------------------
# FIG 5 dan A1 (tidak di artikel) - heatmap grid
# ----------------------------------------------------------------------

def config_label(r, overlap=True):
    conf = "= 4" if r["min_confidence"] == 4 else f"≥ {r['min_confidence']}"
    dur = "no cap" if pd.isna(r["max_duration_h"]) else f"≤ {int(r['max_duration_h'])} h"
    dock = "all" if r["dock_scope"] == "all" else "docked"
    label = f"conf {conf} · {dur} · {dock}"
    return label + f" · overlaps {'kept' if r['overlap'] == 'keep' else 'dropped'}" if overlap else label


def fig5(all_configs=False):
    """Heatmap grid: fig5 = 24 konfigurasi dengan tumpang-tindih dibuang; figA1 (all_configs) = semua 48."""
    g = pd.read_csv(config.TABLE_DIR / "rq2_grid_results.csv")
    if not all_configs:
        g = g[g["overlap"] == "drop"].reset_index(drop=True)
    cols = [("pct_retained", "Events\nretained (%)", "{:.1f}"), ("mape_pct", "MAPE vs\nMPA (%)", "{:.1f}"),
            ("sd_logratio", "SD of\nlog ratio", "{:.3f}"), ("r_dlog_day", "Change\ncorrelation (r)", "{:.2f}"),
            ("dur_median_h", "Median\nduration (h)", "{:.1f}"), ("dur_p90_h", "P90\nduration (h)", "{:.0f}")]
    cmap = matplotlib.colors.LinearSegmentedColormap.from_list("seq", SEQ)
    n = len(g)
    fig, ax = plt.subplots(figsize=(FULL_W, (0.165 if all_configs else 0.2) * n + 1.0))
    ax.grid(False)
    for j, (col, _, fmt) in enumerate(cols):
        v = g[col].to_numpy(float)
        z = (v - np.nanmin(v)) / (np.nanmax(v) - np.nanmin(v))
        for i in range(n):
            ax.add_patch(Rectangle((j + 0.03, i + 0.06), 0.94, 0.88, color=cmap(0.08 + 0.85 * z[i]), linewidth=0))
            ax.text(j + 0.5, i + 0.5, fmt.format(v[i]), ha="center", va="center", fontsize=6,
                    color="white" if z[i] > 0.55 else INK)
    b = int(np.flatnonzero(g["is_baseline"])[0])
    ax.add_patch(Rectangle((0, b), len(cols), 1, fill=False, edgecolor=INK, linewidth=1.2))
    ax.set_xlim(0, len(cols))
    ax.set_ylim(n, 0)
    ax.set_xticks(np.arange(len(cols)) + 0.5)
    ax.set_xticklabels([c[1] for c in cols], fontsize=7)
    ax.xaxis.tick_top()
    ax.set_yticks(np.arange(n) + 0.5)
    labels = [config_label(r, overlap=all_configs) for _, r in g.iterrows()]
    ax.set_yticklabels(labels, fontsize=6)
    ax.get_yticklabels()[b].set_fontweight("bold")
    for k in range(n // 3, n, n // 3):
        ax.axhline(k, color=INK2, linewidth=0.8)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.text(len(cols) + 0.08, b + 0.5, "Baseline", va="center", fontsize=6.5, fontweight="bold", color=INK)
    save(fig, "figA1_grid_heatmap_all" if all_configs else "fig5_grid_heatmap", {"grid": g.assign(label=labels)})


# ----------------------------------------------------------------------
# FIG 6 (Fig. 6 artikel) - kompromi kesesuaian level vs perubahan
# ----------------------------------------------------------------------

FIG6_H = 3.7   # tinggi Gbr. 6 (in); legenda 0,60 in di bawah tepi bawah gambar


def fig6():
    """Kesesuaian level (MAPE mentah vs SD log-rasio bebas skala) terhadap korelasi perubahan per hari.
    Semua sel 'semua kunjungan' dan 'hanya bersandar'; tumpang-tindih dibuang (24 konfigurasi)."""
    g = pd.read_csv(config.TABLE_DIR / "rq2_grid_results.csv")
    g = g[g["overlap"] == "drop"]
    markers = {168.0: "o", 336.0: "s", 720.0: "^", None: "D"}
    fig, (a, b) = plt.subplots(1, 2, figsize=(FULL_W, FIG6_H), sharex=True)
    for ax, ycol, ylabel, letter in [(a, "mape_pct", "MAPE vs MPA arrivals (%)", "a"),
                                     (b, "sd_logratio", "SD of log ratio ln(GFW / MPA)", "b")]:
        for _, r in g.iterrows():
            m = markers[None if pd.isna(r["max_duration_h"]) else r["max_duration_h"]]
            ax.scatter(r["r_dlog_day"], r[ycol], marker=m, s=26, color=ORDINAL[int(r["min_confidence"])],
                       edgecolor="white", linewidth=0.5, zorder=3)
        base = g[g["is_baseline"]].iloc[0]
        ax.scatter(base["r_dlog_day"], base[ycol], s=110, facecolor="none", edgecolor=INK, linewidth=1.0, zorder=4)
        ax.annotate("Baseline", (base["r_dlog_day"], base[ycol]), xytext=(-12, 22), textcoords="offset points",
                    fontsize=8, color=INK, arrowprops={"arrowstyle": "-", "color": INK2, "lw": 0.5})
        ax.set_xlabel("Correlation of monthly changes per day with MPA (r)")
        ax.set_ylabel(ylabel)
        ax.grid(True, axis="both")
        panel_letter(ax, letter, x=-0.16)
        docked, allv = g.loc[g["dock_scope"] == "any_dock", ycol], g.loc[g["dock_scope"] == "all", ycol]
        pad = 0.03 * (g[ycol].max() - g[ycol].min())
        ax.text(0.03, docked.min() - pad, "Docked visits only", transform=ax.get_yaxis_transform(), fontsize=8,
                color=INK2, va="top")
        ax.text(0.03, allv.max() + pad, "All visits", transform=ax.get_yaxis_transform(), fontsize=8,
                color=INK2, va="bottom")
    handles = [Line2D([], [], marker="o", ls="", color=c, ms=5, label=f"Confidence {'= 4' if k == 4 else '≥ ' + str(k)}")
               for k, c in ORDINAL.items()]
    handles += [Line2D([], [], marker=m, ls="", color=MUTED, ms=5,
                       label="No duration cap" if k is None else f"Duration ≤ {int(k)} h") for k, m in markers.items()]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.60 / FIG6_H), ncol=3, fontsize=8,
               handletextpad=0.2, columnspacing=1.2)
    fig.tight_layout(w_pad=2.5)
    save(fig, "fig6_tradeoff", {"grid": g})


FIGURES = {1: fig1, 2: fig2, 3: fig3, 4: fig4, 5: fig5, 6: fig6, 7: lambda: fig5(all_configs=True)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="+", type=int, default=list(FIGURES),
                        help="nomor berkas fig<N>; 7 = figA1 (heatmap 48 konfigurasi)")
    args = parser.parse_args()
    for k in args.only:
        FIGURES[k]()


if __name__ == "__main__":
    main()
