"""Read the real GEE export, check quality, and generate the requested figure."""
from pathlib import Path
import sys, json, argparse

import numpy as np
import pandas as pd
from reportlab.graphics.charts.lineplots import ScatterPlot
from reportlab.graphics.widgets.markers import makeMarker
from reportlab.graphics.shapes import Drawing, String, Rect, PolyLine, Polygon
from reportlab.graphics import renderSVG
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

parser = argparse.ArgumentParser()
parser.add_argument('csv')
parser.add_argument('--out', default=str(Path(__file__).parent))
args = parser.parse_args()
out = Path(args.out)
out.mkdir(parents=True, exist_ok=True)
raw = pd.read_csv(args.csv)
required = ['water_fraction', 'lst_day_c', 'lst_night_c', 'delta_lst_c',
            'grid_col', 'grid_row', 'eligible', 'n_pair_days', 'n_cover_days']
missing = set(required) - set(raw.columns)
if missing:
    raise ValueError(f'Missing columns: {sorted(missing)}')
for col in required:
    raw[col] = pd.to_numeric(raw[col], errors='coerce')
if raw['grid_id'].duplicated().any():
    raise ValueError('Duplicate MODIS grid IDs')
d = raw.loc[raw.eligible.eq(1)].dropna(subset=required).copy()
if len(d) < 30 or d.water_fraction.nunique() < 3:
    raise ValueError(f'Insufficient usable observations: {len(d)}')
if not d.water_fraction.between(0, 1).all():
    raise ValueError('Water fraction outside [0,1]')
identity_error = float((d.lst_day_c - d.lst_night_c - d.delta_lst_c).abs().max())
if identity_error > 1e-4:
    raise ValueError(f'Day/night pairing identity failed: {identity_error}')

def spatial_bootstrap(frame, y_col, block_side=5, draws=2000):
    """Resample equal grid blocks; no independent-pixel p values."""
    work = frame[['grid_col', 'grid_row', 'water_fraction', y_col]].copy()
    work['bx'] = np.floor(work.grid_col / block_side).astype(int)
    work['by'] = np.floor(work.grid_row / block_side).astype(int)
    x, y = work.water_fraction.to_numpy(), work[y_col].to_numpy()
    work['n'] = 1
    work['x'], work['y'] = x, y
    work['xx'], work['yy'], work['xy'] = x*x, y*y, x*y
    a = work.groupby(['bx', 'by'])[['n', 'x', 'y', 'xx', 'yy', 'xy']].sum().to_numpy()
    def stats(s):
        n, sx, sy, sxx, syy, sxy = np.moveaxis(s, -1, 0)
        vx, vy, cov = sxx-sx*sx/n, syy-sy*sy/n, sxy-sx*sy/n
        with np.errstate(divide='ignore', invalid='ignore'):
            slope = cov / vx
            return np.stack([cov/np.sqrt(vx*vy), slope, sy/n-slope*sx/n], axis=-1)
    point = stats(a.sum(axis=0))
    result = {'n': len(work), 'blocks': len(a), 'block_side_pixels': block_side,
              'pearson_r': float(point[0]), 'slope_c_per_unit_fraction': float(point[1]),
              'intercept_c': float(point[2])}
    if len(a) < 20:
        return result, None
    rng = np.random.default_rng(20251126 + block_side)
    samples = np.array([stats(a[rng.integers(len(a), size=len(a))].sum(axis=0))
                        for _ in range(draws)])
    samples = samples[np.isfinite(samples).all(axis=1)]
    result['valid_bootstrap_draws'] = len(samples)
    result['requested_bootstrap_draws'] = draws
    result['r_ci95'] = np.quantile(samples[:, 0], [.025, .975]).tolist()
    result['slope_ci95'] = np.quantile(samples[:, 1], [.025, .975]).tolist()
    return result, samples

font='Helvetica'
for f in ['C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/simsun.ttc']:
    if Path(f).exists():
        try:
            pdfmetrics.registerFont(TTFont('CJK',f))
            font='CJK'
            break
        except Exception:
            continue
cols=['lst_day_c','lst_night_c','delta_lst_c']
titles=['A  白天地表温度','B  夜间地表温度','C  卫星过境时刻昼夜地表温差']
hexes=['#bd5c39','#3a68a0','#227a71']
results={}
drawing=Drawing(1500,550)
drawing.add(Rect(0,0,1500,550,fillColor=colors.white,strokeColor=None))
def text(x,y,value,size=11,color='#222222',anchor='start'):
    drawing.add(String(x,y,value,fontName=font,fontSize=size,fillColor=colors.HexColor(color),textAnchor=anchor))
text(60,510,'苏州夏季水体比例与地表昼夜温度的关系',25)
text(60,478,f'2021年6—8月   MODIS Aqua原生网格约927 m   每网格至少{int(d.n_pair_days.min())}个有效昼夜配对日 · 探索性分析',12,'#555555')
for i,(col,title,hx) in enumerate(zip(cols,titles,hexes)):
    result,boot=spatial_bootstrap(d,col)
    results[col]=result
    color=colors.HexColor(hx)
    left=60+i*485
    chart=ScatterPlot();chart.x=left+30;chart.y=145;chart.width=395;chart.height=240
    chart.xLabel='';chart.yLabel='';chart.lineLabelFormat=None
    chart.outerBorderOn=False
    chart.leftPadding=chart.rightPadding=chart.topPadding=chart.bottomPadding=0
    chart.data=[list(zip((d.water_fraction*100).tolist(),d[col].tolist()))]
    chart.joinedLines=False
    chart.lines[0].symbol=makeMarker('FilledCircle')
    chart.lines[0].symbol.size=2.3
    chart.lines[0].symbol.fillColor=colors.Color(color.red,color.green,color.blue,alpha=.25)
    chart.lines[0].symbol.strokeColor=None
    chart.lines[0].strokeColor=colors.Color(color.red,color.green,color.blue,alpha=.25)
    lo=float(d[col].min());hi=float(d[col].max());pad=max((hi-lo)*.1,1)
    ymin=np.floor((lo-pad)/2)*2;ymax=np.ceil((hi+pad)/2)*2
    if col=='delta_lst_c' and lo>=0:
        ymin=0
    chart.xValueAxis.valueMin=0;chart.xValueAxis.valueMax=100
    chart.xValueAxis.valueSteps=[0,20,40,60,80,100]
    chart.yValueAxis.valueMin=float(ymin);chart.yValueAxis.valueMax=float(ymax)
    step=2 if ymax-ymin<=12 else (4 if col=='delta_lst_c' else 5)
    chart.yValueAxis.valueSteps=np.arange(np.ceil(ymin/step)*step,ymax+.001,step).tolist()
    for axis in [chart.xValueAxis,chart.yValueAxis]:
        axis.labels.fontName=font;axis.labels.fontSize=10
        axis.strokeColor=colors.HexColor('#999999')
        axis.strokeWidth=.6
    chart.yValueAxis.visibleGrid=True
    chart.yValueAxis.gridStrokeColor=colors.HexColor('#e8e8e8')
    chart.yValueAxis.gridStrokeWidth=.4
    chart.yValueAxis.labelTextFormat='%0.1f'
    xx=np.linspace(d.water_fraction.min(),d.water_fraction.max(),120)
    def mapxy(x,y):
        return (chart.x+x*chart.width,chart.y+(y-ymin)/(ymax-ymin)*chart.height)
    if boot is not None:
        pred=boot[:,2,None]+boot[:,1,None]*xx[None,:]
        lower,upper=np.quantile(pred,[.025,.975],axis=0)
        coords=[]
        for x,y in zip(xx,lower):coords.extend(mapxy(x,y))
        for x,y in zip(xx[::-1],upper[::-1]):coords.extend(mapxy(x,y))
        drawing.add(Polygon(coords,fillColor=colors.Color(color.red,color.green,color.blue,alpha=.15),strokeColor=None))
    drawing.add(chart)
    fit=[]
    for x in xx:fit.extend(mapxy(x,result['intercept_c']+result['slope_c_per_unit_fraction']*x))
    drawing.add(PolyLine(fit,strokeColor=color,strokeWidth=2))
    text(left+30,440,title,15)
    text(left+30,425,'温差（°C）' if col=='delta_lst_c' else '地表温度（°C）',10,'#555555')
    text(left+30,410,f"Pearson r = {result['pearson_r']:.2f}    n = {len(d):,}",11)
    if 'r_ci95' in result:
        l,h=result['r_ci95']
        text(left+30,394,f'空间分块95%区间 [{l:.2f}, {h:.2f}]',10)
    text(left+230,105,'永久水体面积比例（%）',12,anchor='middle')
text(60,55,'水体比例：ESA WorldCover 2021。实线为描述性线性拟合，阴影为5×5网格空间分块自助法95%区间。',11,'#555555')
text(60,30,'有效样本为全市的部分网格，观测日期因网格而异。关联不等于周边陆地冷却效应；温差为两次过境观测之差。',11,'#555555')
renderSVG.drawToFile(drawing,str(out/'suzhou_water_temperature.svg'))
svgpath=out/'suzhou_water_temperature.svg'
svgpath.write_text(svgpath.read_text(encoding='utf-8').replace('font-family: CJK;', "font-family: 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif;"), encoding='utf-8')

summary = {'raw_rows': len(raw), 'eligible_complete_rows': len(d),
           'day_night_identity_max_error_c': identity_error,
           'water_fraction_quantiles': d.water_fraction.quantile([0,.1,.25,.5,.75,.9,1]).to_dict(),
           'valid_pair_days_quantiles': d.n_pair_days.quantile([0,.25,.5,.75,1]).to_dict(),
           'valid_cover_days_quantiles': d.n_cover_days.quantile([0,.25,.5,.75,1]).to_dict(),
           'correlations': results,
           'sensitivity': {}}
for block in [3, 10]:
    summary['sensitivity'][str(block)] = {c: spatial_bootstrap(d,c,block,1000)[0] for c in cols}
summary['mixed_water_land'] = {c: spatial_bootstrap(d.loc[d.water_fraction.between(.05,.95)],c,5,1000)[0]
                               for c in cols} if len(d.loc[d.water_fraction.between(.05,.95)]) >= 30 else None
(out/'suzhou_analysis_statistics.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2),encoding='utf-8')
print(json.dumps(summary, ensure_ascii=False, indent=2))

