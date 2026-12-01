from pathlib import Path

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, patheffects
from matplotlib.colors import to_rgba
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from shapely.ops import nearest_points

OUT = Path(__file__).resolve().parent
DATA = OUT.parent / "12周" / "data"
FONT_OPTIONS = ["Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC", "SimHei", "PingFang SC"]
# 数据色均取自指定 ColorSpace 页的色卡。按亮度排序，以深色表示高密度。
PURPLES = ["#FBEAFF", "#DCB0FF", "#BE93FD", "#A178DF", "#845EC2", "#533391"]
GREENS = ["#FBEAFF", "#C4FCEF", "#4FFBDF", "#00C9A7", "#00896F", "#005B44"]
INK, GRAY, HIGHLIGHT = "#4B4453", "#B0A8B9", "#C34A36"
PURPLE, TEAL = "#845EC2", "#00896F"
DPI = 320


def configure_plotting():
    available = set(font_manager.get_font_names())
    font = next((name for name in FONT_OPTIONS if name in available), None)
    if font is None:
        raise RuntimeError("请安装微软雅黑或思源黑体等中文字体后重新运行。")
    plt.rcParams.update({
        "font.family": font, "font.size": 10, "text.color": INK, "axes.labelcolor": INK,
        "xtick.color": INK, "ytick.color": INK, "axes.unicode_minus": False,
        "figure.facecolor": "white", "savefig.facecolor": "white",
    })


def prepare_data():
    grid = gpd.read_file(DATA / "pop_grid_320500.gpkg", engine="pyogrio",
                         columns=["population"], fid_as_index=True).rename_axis("grid_id")
    nodes = gpd.read_file(DATA / "suzhou_nodes.gpkg", engine="pyogrio",
                          columns=["osmid", "street_count"])
    roads = gpd.read_file(DATA / "suzhou_roads.gpkg", engine="pyogrio", columns=["name"])
    grid = grid.to_crs(32651)
    nodes = nodes.to_crs(grid.crs)
    roads = roads.to_crs(grid.crs)
    if grid.population.isna().any() or (grid.population < 0).any():
        raise ValueError("人口字段存在空值或负值，请检查来源。")
    grid["area_km2"] = grid.area / 1e6
    if (grid.area_km2 <= 0).any() or not grid.geometry.is_valid.all():
        raise ValueError("人口网格存在无效几何或零面积。")

    junctions = nodes.loc[nodes.street_count >= 3].drop_duplicates("osmid")
    matches = gpd.sjoin(junctions[["osmid", "geometry"]], grid[["geometry"]],
                        how="inner", predicate="intersects")
    # 极少数刚好落在共边上的点只分配一次，固定取较小的网格编号。
    matches = matches.sort_values("grid_id").drop_duplicates("osmid")
    counts = matches.groupby("grid_id").size()
    grid["junctions"] = counts.reindex(grid.index, fill_value=0)
    grid["people_km2"] = grid.population / grid.area_km2
    grid["junctions_km2"] = grid.junctions / grid.area_km2
    assert grid.junctions.sum() == len(matches)
    print(f"网格 {len(grid):,}，人口合计 {grid.population.sum():,}；"
          f"符合定义的节点 {len(junctions):,}，落入网格 {len(matches):,}，"
          f"落在网格外 {len(junctions) - len(matches):,}。")

    # 以第12周路网中的实际道路作定位参照，取距离全部同名线段中心最近的线上点。
    landmarks = {}
    for name in ["方塔街", "前进中路", "干将东路"]:
        geometry = roads.loc[roads.name.eq(name), "geometry"].union_all()
        if not geometry.is_empty:
            landmarks[name] = nearest_points(geometry, geometry.centroid)[0]
    return grid, landmarks


def header(fig, title, subtitle):
    fig.text(.063, .935, title, fontsize=25, fontweight="bold", va="center")
    fig.text(.064, .877, subtitle, fontsize=10.5, va="center")
    fig.add_artist(Line2D([.064, .943], [.840, .840], transform=fig.transFigure,
                          color=to_rgba(GRAY, .6), lw=.8))


def footer(fig, source, note):
    fig.add_artist(Line2D([.064, .943], [.103, .103], transform=fig.transFigure,
                          color=to_rgba(GRAY, .6), lw=.7))
    fig.text(.064, .066, source, fontsize=8.5)
    fig.text(.064, .032, note, fontsize=8.5)


def draw_locator(ax, bounds):
    xmin, ymin, xmax, ymax = bounds
    # 网格坐标系为 UTM 51N，比例尺由真实投影长度构造。
    x, y = xmin + 2400, ymin + 2200
    for i in range(2):
        ax.add_patch(Rectangle((x + i * 10000, y), 10000, 950,
                               fc=INK if i == 0 else "white", ec=INK, lw=.7, zorder=6))
    ax.annotate("0", (x, y), xytext=(0, -4), textcoords="offset points",
                ha="center", va="top", fontsize=7.5)
    ax.annotate("20 km", (x + 20000, y), xytext=(0, -4), textcoords="offset points",
                ha="center", va="top", fontsize=7.5)
    nx, ny = xmin + 5400, ymax - 13500
    ax.annotate("", xy=(nx, ny + 7000), xytext=(nx, ny),
                arrowprops={"arrowstyle": "-|>", "lw": 1, "color": INK})
    ax.annotate("N", (nx, ny + 7000), xytext=(0, 2), textcoords="offset points",
                ha="center", fontsize=9, fontweight="bold")


def map_key(fig, heading, labels, colors, bins, summary, median, unit):
    ax = fig.add_axes([.700, .205, .245, .57])
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.axis("off")
    ax.text(0, .98, heading, fontsize=13, fontweight="bold", va="top")
    ax.text(0, .895, f"单位：{unit}　·　区间含上限", fontsize=8.5, va="top")
    ax.text(1, .815, "网格占比", ha="right", fontsize=8.5)
    shares = np.bincount(bins, minlength=len(colors)) / len(bins)
    for i, (label, color, share) in enumerate(zip(labels, colors, shares)):
        y = .735 - .089 * i
        ax.add_patch(Rectangle((0, y-.020), .066, .040, facecolor=color,
                               edgecolor=to_rgba(INK, .38), linewidth=.45))
        ax.text(.105, y, label, fontsize=9.6, va="center")
        ax.text(1, y, f"{share:.1%}", ha="right", va="center", fontsize=9.5)
    ax.plot([0, 1], [.215, .215], color=to_rgba(GRAY, .55), lw=.7)
    ax.text(0, .14, summary, fontsize=9)
    ax.text(0, .015, median, fontsize=19, fontweight="bold", color=colors[-1])


def mark_example(ax, xy, label, offset):
    ax.plot(*xy, marker="o", ms=6, mfc="none", mec=HIGHLIGHT, mew=1.2, zorder=7)
    annotation = ax.annotate(label, xy, xytext=offset, textcoords="offset points",
                             ha="right" if offset[0] < 0 else "left", va="center",
                             fontsize=8.5, color=HIGHLIGHT, zorder=7,
                             arrowprops={"arrowstyle": "-", "color": HIGHLIGHT,
                                         "lw": .75, "shrinkB": 4})
    annotation.set_path_effects([patheffects.withStroke(linewidth=2.4, foreground="white")])


def density_map(grid, landmarks, boundary, example, *, column, title, subtitle, cuts,
                labels, colors, unit, key_title, filename):
    values = grid[column].to_numpy()
    # right=True 对应 (a, b]；对于路口密度，首个断点 0 单独保留零值组。
    bins = np.digitize(values, cuts, right=True)
    fig = plt.figure(figsize=(9.2, 7.5))
    header(fig, title, f"{subtitle}　·　{len(grid):,} 个网格")
    ax = fig.add_axes([.044, .140, .623, .665])
    grid.plot(ax=ax, color=np.asarray(colors)[bins], edgecolor="face",
              linewidth=.10, aspect="equal", antialiased=False)
    boundary.plot(ax=ax, color=to_rgba(GRAY, .7), linewidth=.32)
    for name, point in landmarks.items():
        ax.plot(point.x, point.y, "o", ms=3, color=INK, mec="white", mew=.6, zorder=4)
        ann = ax.annotate(name, (point.x, point.y), xytext=(4, 2), textcoords="offset points",
                          fontsize=8, zorder=5)
        ann.set_path_effects([patheffects.withStroke(linewidth=2.0, foreground="white")])
    center = example.geometry.centroid
    mark_example(ax, (center.x, center.y), f"网格 {example.name}", (-33, -15))
    xmin, ymin, xmax, ymax = grid.total_bounds
    ax.set(xlim=(xmin-2200, xmax+2600), ylim=(ymin-6000, ymax+2400), aspect="equal")
    draw_locator(ax, (xmin, ymin, xmax, ymax))
    ax.axis("off")
    median = np.median(values)
    value_label = f"{median:,.0f}" if column == "people_km2" else f"{median:,.1f}"
    map_key(fig, key_title, labels, colors, bins, "网格中位数", f"{value_label} {unit}", unit)
    source = "数据来源：第12周苏州市人口网格与道路网络　｜　投影：WGS 84 / UTM 51N"
    footer(fig, source, f"空白区域无人口网格记录。红圈标出零路口网格中人口密度最高的一格（{example.people_km2:,.0f} 人/km²）。")
    fig.savefig(OUT / filename, dpi=DPI)
    plt.close(fig)


def signed_sqrt(values):
    values = np.asarray(values)
    return np.sign(values) * np.sqrt(np.abs(values))


def signed_square(values):
    values = np.asarray(values)
    return np.sign(values) * values**2


def scatter_plot(grid, example):
    x, y = grid.people_km2, grid.junctions_km2
    pearson, spearman = x.corr(y), x.corr(y, method="spearman")
    zero = int((y == 0).sum())
    print(f"零路口网格 {zero:,}，Pearson r={pearson:.6f}，Spearman rho={spearman:.6f}。")
    fig = plt.figure(figsize=(9.2, 7.5))
    header(fig, "人口密度与路口密度", f"苏州　·　每个点代表一个人口网格，共 {len(grid):,} 个。")
    ax = fig.add_axes([.125, .231, .660, .507])
    top = fig.add_axes([.125, .746, .660, .062], sharex=ax)
    right = fig.add_axes([.796, .231, .102, .507], sharey=ax)
    ax.set_axisbelow(True)
    ax.set_xscale("function", functions=(signed_sqrt, signed_square))
    ax.set_yscale("function", functions=(signed_sqrt, signed_square))
    ax.grid(True, which="major", color=to_rgba(GRAY, .34), linewidth=.55)
    ax.scatter(x, y, s=8, color=PURPLE, alpha=.24, linewidths=0, clip_on=True, zorder=2)
    groups = grid.groupby(pd.qcut(x, 10, duplicates="drop"), observed=True)
    med = groups[["people_km2", "junctions_km2"]].median()
    ax.plot(med.people_km2, med.junctions_km2, color=TEAL, marker="o", ms=4.0,
            mec="white", mew=.6, lw=1.8, zorder=4)
    mark_example(ax, (example.people_km2, example.junctions_km2),
                 f"网格 {example.name} · {example.people_km2:,.0f} 人/km²", (26, 13))
    ax.set_xticks([0, 500, 2000, 5000, 10000, 20000, 33000],
                  labels=["0", "500", "2,000", "5,000", "10,000", "20,000", "33,000"])
    ax.set_yticks([0, 2, 5, 10, 20, 40, 80, 120, 200])
    ax.set_xlim(-24, max(34000, x.max()*1.04))
    ax.set_ylim(-.23, max(205, y.max()*1.04))
    for side in ["top", "right"]:
        ax.spines[side].set_visible(False)
    for side in ["left", "bottom"]:
        ax.spines[side].set_color(GRAY)
    ax.tick_params(length=3, color=GRAY, labelsize=8.8)
    ax.set_xlabel("人口密度（人/km²）", labelpad=8)
    ax.set_ylabel("路口密度（个/km²）", labelpad=8)
    ax.legend(handles=[Line2D([], [], lw=0, marker="o", ms=4.5, color=PURPLE, label="单个网格"),
                       Line2D([], [], lw=1.8, marker="o", ms=4, color=TEAL, label="按人口密度十分位分组的中位数")],
              loc="upper left", frameon=False, fontsize=8.2, borderaxespad=.5)
    # 边缘直方图按显示坐标等宽分箱；两个边缘图分别使用各自的频数尺度。
    xb = np.linspace(0, np.sqrt(ax.get_xlim()[1]), 38)**2
    yb = np.linspace(0, np.sqrt(ax.get_ylim()[1]), 30)**2
    top.hist(x, bins=xb, color="#B39CD0", edgecolor="white", lw=.35)
    right.hist(y, bins=yb, orientation="horizontal", color="#4D8076", edgecolor="white", lw=.35)
    for marginal in [top, right]:
        marginal.set_axis_off()
    fig.text(.125, .128, f"Pearson r = {pearson:.3f}     ·     Spearman ρ = {spearman:.3f}",
             color=INK, fontsize=11, fontweight="bold")
    footer(fig, "数据来源：第12周苏州市人口网格与路网节点。两轴均采用平方根刻度，刻度标签为原始密度。",
           f"上方和右侧直方图分别表示人口密度与路口密度的分布；图中保留了 {zero:,} 个零路口网格。")
    fig.savefig(OUT / "03_苏州人口密度与路口密度散点图.png", dpi=DPI)
    plt.close(fig)


def main():
    configure_plotting()
    grid, landmarks = prepare_data()
    example = grid.loc[grid.loc[grid.junctions.eq(0), "people_km2"].idxmax()]
    boundary = gpd.GeoSeries([grid.geometry.union_all().boundary], crs=grid.crs)
    density_map(grid, landmarks, boundary, example, column="people_km2", title="苏州人口密度",
                subtitle="每个网格的人口数 ÷ 网格实际面积", cuts=[500, 1000, 2000, 5000, 10000],
                labels=["≤ 500", "500–1,000", "1,000–2,000", "2,000–5,000", "5,000–10,000", "> 10,000"],
                colors=PURPLES, unit="人/km²", key_title="人口密度分级", filename="01_苏州人口密度图.png")
    density_map(grid, landmarks, boundary, example, column="junctions_km2", title="苏州路口密度",
                subtitle="每个网格中连接至少三条街段的路网节点数 ÷ 网格实际面积", cuts=[0, 5, 10, 20, 40],
                labels=["0", "> 0 至 5", "5–10", "10–20", "20–40", "> 40"],
                colors=GREENS, unit="个/km²", key_title="路口密度分级", filename="02_苏州路口密度图.png")
    scatter_plot(grid, example)


if __name__ == "__main__":
    main()

