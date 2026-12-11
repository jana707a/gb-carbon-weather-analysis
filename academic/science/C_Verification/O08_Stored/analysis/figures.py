"""Render deterministic editable SVGs and PNGs from V59's verified outputs."""
import argparse
from collections import defaultdict
import csv
from datetime import datetime
from html import escape
from pathlib import Path
from subprocess import run

CITIES=('London','Manchester','Edinburgh')
DAYS=('2026-12-03','2026-12-04','2026-12-05')
SWATCH=('#176176','#A44816','#544185')
INK='#172E3D'
MUTED='#425B6D'
GRID='#DCE5EA'
MISSING='#E9EFF2'
LINK='#145C7F'
FAMILY='Helvetica, Arial, sans-serif'
NULL=r'\N'


class Figure:
    def __init__(self,w,h,title):
        self.lines=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">',
                    f'<title>{escape(title)}</title>', f'<rect width="{w}" height="{h}" fill="white"/>']

    def text(self,x,y,s,size=14,colour=INK,anchor='start',weight=400,url=None):
        markup=(f'<text x="{x}" y="{y}" font-family="{FAMILY}" font-size="{size}" '
                f'font-weight="{weight}" text-anchor="{anchor}" fill="{colour}">{escape(s)}</text>')
        self.lines.append(f'<a href="{escape(url,quote=True)}">{markup}</a>' if url else markup)

    def rect(self,x,y,w,h,fill):
        self.lines.append(f'<rect x="{x:.3f}" y="{y:.3f}" width="{w:.3f}" height="{h:.3f}" fill="{fill}"/>')

    def line(self,x1,y1,x2,y2,stroke=GRID,width=1):
        self.lines.append(f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" stroke="{stroke}" stroke-width="{width}"/>')

    def symbol(self,x,y,i,size=4,opacity=0.72):
        style=f'fill="{SWATCH[i]}" opacity="{opacity}"'
        if i==0:
            self.lines.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{size}" {style}/>')
        elif i==1:
            self.lines.append(f'<rect x="{x-size:.3f}" y="{y-size:.3f}" width="{2*size}" height="{2*size}" {style}/>')
        else:
            self.lines.append(f'<path d="M {x:.3f} {y-size-1:.3f} L {x+size+1:.3f} {y+size:.3f} L {x-size-1:.3f} {y+size:.3f} Z" {style}/>')

    def point(self,x,y,stroke):
        self.lines.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="3.5" stroke="{stroke}" stroke-width="1.7" fill="white"/>')

    def credit(self,y):
        self.line(42,y-20,1158,y-20)
        self.text(42,y,'Weather data by',13,MUTED)
        self.text(143,y,'Open-Meteo',13,LINK,url='https://open-meteo.com/')
        self.text(220,y,'(CC BY 4.0)',13,LINK,url='https://creativecommons.org/licenses/by/4.0/')
        self.text(305,y,'National data by',13,MUTED)
        self.text(405,y,'NESO Carbon Intensity API',13,LINK,url='https://carbonintensity.org.uk/')
        self.text(571,y,'(CC BY 4.0)',13,LINK,url='https://creativecommons.org/licenses/by/4.0/')
        self.text(42,y+21,'Project transformations: UTC alignment, selection, aggregation and pairing.',13,MUTED)

    def save(self,p):
        p.write_text('\n'.join(self.lines+['</svg>','']),encoding='utf-8')


def read(folder,name):
    with (folder/(name+'.csv')).open(newline='') as f:
        return list(csv.DictReader(f))


def scatter(folder,out):
    eligible=[r for r in read(folder,'eligible_pairs') if r['relation']=='weather_carbon' and
              r['basis']=='LATEST_STORED_FORECAST']
    panes=defaultdict(list)
    for r in eligible:
        panes[r['city'],r['metric']].append(r)
    fig=Figure(1200,841,'Stored national Carbon Forecast and modelled city weather by valid hour')
    fig.text(42,41,'Weather and stored national Carbon Forecast',31,weight=700)
    fig.text(42,70,'GB Forecast in gCO₂/kWh by modelled weather metric. Matched valid hours, 3–5 December 2026 UTC.',16,MUTED)
    for i,d in enumerate(DAYS):
        x=45+122*i
        fig.symbol(x,99,i,5,1)
        fig.text(x+12,104,d[8:]+' Dec',14)
    fig.text(422,104,'Actual pairs: 0 in all cities and metrics',14,MUTED)
    fig.text(41,138,'Forecast axis is shared. Each panel is a separate city and metric.',13,MUTED)
    metrics=(('wind80','Wind at 80 m (km/h)',45,(0,15,30,45)),
             ('wind180','Wind at 180 m (km/h)',60,(0,20,40,60)),
             ('sunshine','Sunshine for H from H+1 (s)',3600,(0,1200,2400,3600)))
    for i,city in enumerate(CITIES):
        for j,(metric,label,upper,xticks) in enumerate(metrics):
            x=62+391*j
            y=194+190*i
            w,h=296,130
            panel=panes[city,metric]
            fig.text(x,y-13,f'{city}  |  n={len(panel)}/72',15,weight=700)
            if i==0:
                fig.text(x+w/2,161,label,15,anchor='middle',weight=700)
            for n in (80,140,200,260):
                py=y+h-(n-80)*h/190
                fig.line(x,py,x+w,py)
                fig.text(x-8,py+4,str(n),12,MUTED,'end')
            for n in xticks:
                px=x+n*w/upper
                fig.line(px,y,px,y+h)
                fig.text(px,y+h+17,str(n),12,MUTED,'middle')
            fig.line(x,y+h,x+w,y+h,INK)
            fig.line(x,y,x,y+h,INK)
            for r in panel:
                px=x+float(r['x_value'])*w/upper
                py=y+h-(float(r['y_value'])-80)*h/190
                fig.symbol(px,py,DAYS.index(r['hour_utc'][:10]),3.5)
    fig.text(42,749,'Each marker is one eligible hour in its panel. Points can overlap, especially valid zero sunshine.',13,MUTED)
    fig.text(42,767,'The same GB hours recur across cities and metrics. Blank hours are excluded from scatter panels.',13,MUTED)
    fig.credit(803)
    fig.save(out/'01_weather_carbon_pairs.svg')


def timeline(folder,out):
    national=read(folder,'national_hourly')
    pairs=[r for r in read(folder,'pair_candidates') if r['relation']=='weather_carbon' and
           r['basis']=='LATEST_STORED_FORECAST']
    fig=Figure(1200,680,'Expected UTC grid, national forecast and complete generation mix')
    fig.text(42,42,'Where the snapshot supports a comparison',31,weight=700)
    fig.text(42,69,'3–5 December 2026 UTC. Hourly grid, with gaps retained.',16,MUTED)
    start=126; width=1012; step=width/72
    for j,d in enumerate(DAYS):
        fig.text(start+(j*24+12)*step,102,d[8:]+' December',15,anchor='middle',weight=700)
    for j in range(3):
        fig.line(start+24*j*step,113,start+24*j*step,573,GRID,2)
    panels=(
        ('GB Carbon Forecast', 'gCO₂/kWh', 137,135,80,270,(80,140,200,260),('forecast_gco2_kwh',),(SWATCH[0],)),
        ('GB fixed fuel shares', '% of mix',322,112,0,15,(0,5,10,15),('wind_share_pct','solar_share_pct'),(SWATCH[0],SWATCH[1])),
    )
    for label,unit,top,height,low,high,ticks,fields,colours in panels:
        fig.text(start,top-10,label+' ('+unit+')',15,weight=700)
        for tick in ticks:
            y=top+height-(tick-low)*height/(high-low)
            fig.line(start,y,start+width,y)
            fig.text(start-10,y+4,str(tick),12,MUTED,'end')
        for j,r in enumerate(national):
            if r[fields[0]]==NULL:
                fig.rect(start+j*step,top,step,height,MISSING)
        for field,col in zip(fields,colours):
            prev=None
            for j,r in enumerate(national):
                v=r[field]
                if v==NULL:
                    prev=None
                    continue
                xy=(start+(j+.5)*step,top+height-(float(v)-low)*height/(high-low))
                if prev:
                    fig.line(*prev,*xy,col,2)
                fig.point(*xy,col)
                prev=xy
    fig.text(start,293,'53/72 complete Forecast hours. Actual: 0/72 eligible hours (106 stored NULL half-hours).',14,MUTED)
    fig.text(start+390,312,'Wind share',14,SWATCH[0],weight=700)
    fig.text(start+492,312,'Solar share',14,SWATCH[1],weight=700)
    fig.text(start,458,'5/24 complete mixes on 3 December, then 0/24 on each later day. Shaded cells are unavailable.',14,MUTED)
    fig.text(start,497,'Direct Weather–Forecast pair eligibility',15,weight=700)
    for i,(metric,label,n) in enumerate((('wind80','Wind 80 m',53),('wind180','Wind 180 m',53),('sunshine','Sunshine',52))):
        top=510+i*21
        elig_by_city={c:{r['hour_utc'] for r in pairs if r['city']==c and
                        r['metric']==metric and r['eligible']=='true'} for c in CITIES}
        if any(elig_by_city[c]!=elig_by_city[CITIES[0]] for c in CITIES):
            raise ValueError('Pair mask differs by city')
        hours=elig_by_city[CITIES[0]]
        if len(hours)!=n:raise ValueError('Unexpected plotted count')
        fig.text(start-10,top+12,label,13,MUTED,'end')
        for j,r in enumerate(national):
            fig.rect(start+j*step,top,step-.55,15,SWATCH[0] if r['hour_utc'] in hours else MISSING)
        fig.text(start+width+8,top+12,f'{n}/72',12,MUTED)
    fig.text(start,588,'Eligibility mask is identical across the three cities for each metric. Dark cells indicate usable pairs.',13,MUTED)
    for j,hour in enumerate((0,12,24,36,48,60)):
        fig.text(start+hour*step,608,('00:00' if j%2==0 else '12:00'),11,MUTED,'middle')
    fig.text(1148,608,'UTC',11,MUTED)
    fig.credit(647)
    fig.save(out/'02_hourly_coverage_and_context.svg')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('tables',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=False)
    scatter(a.tables,a.output)
    timeline(a.tables,a.output)
    for svg in sorted(a.output.glob('*.svg')):
        run(['rsvg-convert','--zoom=1.5','--output',str(svg.with_suffix('.png')),str(svg)],check=True)


if __name__=='__main__':main()
