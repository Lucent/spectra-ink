"""Periodic table for the EM32DX in brightness-matched ink mixes: periodic-table.py periodic-table.svg (from ptable.com/image/); writes pt2.png, landscape.
Renders with the server container's Chromium. RUN is the command that enters it, by default `docker compose exec -T server`."""
import os,re,shlex,subprocess,sys,numpy as np
from PIL import Image
sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parent.parent)); from spectra_ink.inks import *
S=open(sys.argv[1]).read(); W,H,N=2560,1440,3
# mixes: base ink, then (ink, sixteenths) laid into the Bayer order; stroke ink
MIX={'Alkali':('Y',[('R',5)],'R'),'Alkaline':('Y',[],'Y'),'Transition':('W',[('R',4),('Y',5)],'R'),   # the three that looked good
 'Lanthanoid':('W',[('Y',8)],'Y'),'Actinoid':('R',[('B',4)],None),'Poor':('B',[],None),'Metalloid':('B',[('G',8)],None),'Nonmetal':('G',[],None),'Noble':('R',[('B',10)],None),'Unclassified':('W',[],'K')}
DARK={'Actinoid','Poor','Metalloid','Nonmetal','Noble','GasBox'}; MIX['GasBox']=('G',[],None)
keys={}
def key(v):
    i=len(keys)+1; c=(i*8,255-i*8,(i*37)%200+20); keys[c]=v; return 'rgb(%d,%d,%d)'%c
css=''.join(f'.Boxes .{n} use,.SeriesBoxes .{n} rect{{color:{key(("mix",n))}!important;fill:currentColor!important;stroke:{key(("ink",m[2])) if m[2] else "currentColor"}!important}}' for n,m in MIX.items())
kK,kB,kW,kV=key(('ink','K')),key(('ink','B')),key(('ink','W')),key(('mix','V')); MIX['V']=('W',[],'B')
css+=f'.StateLegend .Gas rect{{fill:{key(("mix","GasBox"))}!important}}.SeriesBoxes path,.StateLegend rect{{stroke:{kK}!important}}.GroupPeriod line{{stroke:{kB}!important}}.VerticalInner rect{{fill:{kV}!important;stroke:{kB}!important}}.Square{{fill:{kB}!important}}.Pt{{fill:{kW}!important;stroke:none!important}}.able{{fill:{kK}!important;stroke:none!important}}'
s=re.sub(r'<svg lang="en-US"([^>]*)viewBox="0 0 450 300"',r'<svg lang="en-US"\1viewBox="1.1 38.95 444.8 250.2" width="2560" height="1440"',S,count=1)
s=re.sub(r'\t<g class="Title".*?</g>\n','',s,flags=re.S)
s=s.replace('translate(11.5 295.5) scale(0.9574 1)','translate(84 239.6) scale(0.79 1)').replace('translate(382 292.5)','translate(12 257) scale(0.76 1)')
def page(extra): 
    i=s.rindex('</svg>'); return s[:i]+f'<style>{extra}</style></svg>'
open('fill.svg','w').write(page('*{shape-rendering:crispEdges!important}text{display:none!important}'+css))
open('text.svg','w').write(page('use,rect,line,path,.Logo>a>svg{display:none!important}text,tspan,a{fill:#000!important;stroke:none!important}.Gas{fill:#f00!important}.Liquid{fill:#00f!important}.UnknownState{fill:#0f0!important}.StateLegend text:not([class~=StateText]){fill:inherit!important}.Levels,.Levels *{font-family:Inter!important;font-weight:600!important;font-size:1.85px!important}'))
for n in('fill','text'):
    sh=f"cat > /tmp/{n}.svg <<'END_SVG'\n{open(n+'.svg').read()}\nEND_SVG\n"+f'chromium --headless --no-sandbox --disable-gpu --disable-lcd-text --hide-scrollbars --user-data-dir=/tmp/u{n} --force-device-scale-factor={N} --window-size={W},{H} --screenshot=/tmp/{n}.png file:///tmp/{n}.svg >/dev/null 2>&1 </dev/null; cat /tmp/{n}.png'
    open(n+'.png','wb').write(subprocess.run([*shlex.split(os.environ.get('RUN','docker compose exec -T server')),'sh','-s'],input=sh.encode(),stdout=subprocess.PIPE,check=True).stdout)
F=np.asarray(Image.open('fill.png').convert('RGB')); T=np.asarray(Image.open('text.png').convert('RGB')); print(F.shape,T.shape)
f=F[1::3,1::3]; out=np.tile(NATIVE[1],(H,W,1)); base=np.full((H,W),1); dark=np.zeros((H,W),bool); rank=np.tile(BAYER,(H//4,W//4)); un=~(f==255).all(-1)
for c,(k,v) in keys.items():
    m=(f==c).all(-1); un&=~m
    if k=='ink': out[m]=NATIVE[NAMES.index(v)]; base[m]=NAMES.index(v); continue
    b,add,_=MIX[v]; q=np.full((H,W),NAMES.index(b)); lo=0
    for ink,n in add: q[(rank>=lo)&(rank<lo+n)]=NAMES.index(ink); lo+=n
    out[m]=NATIVE[q[m]]; base[m]=NAMES.index(b); dark|=m&(v in DARK)
print('unmatched fill px',int(un.sum()))
t=255-T.reshape(H,N,W,N,3).astype(float).mean((1,3)); cov=t.max(-1)/255; ink=cov>np.where(dark,.39,.41)
r=t/np.maximum(t.max(-1,keepdims=True),1); col=np.zeros((H,W),int); col[(r[...,0]<.5)]=2; col[(r[...,2]<.5)]=5; col[(r[...,1]<.5)&(r[...,0]>=.5)&(r[...,2]>=.5)]=4

yy,xx=np.nonzero(ink&dark&(col==5)); out[yy.min()-5:yy.max()+6,xx.min()-5:xx.max()+6]=NATIVE[1]; print('liquid chip',xx.max()-xx.min(),yy.max()-yy.min())
col[dark&(col==0)]=1; col[dark&(col==2)]=3       # on dark tiles: solid = white, gas = yellow; bromine keeps blue on a white chip
out[ink]=NATIVE[col[ink]]; Image.fromarray(out).save('pt2.png')
l=INK[(out[:,:,None]==NATIVE).all(-1).argmax(-1)]; sim=lambda a:Image.fromarray((255*np.clip(a/INK[1],0,1)**(1/2.2)).astype(np.uint8))
sim(l.reshape(H//2,2,W//2,2,3).mean((1,3))).save('sim2.png'); sim(np.concatenate([l[330:790,1950:2550],l[80:540,380:980]],1)).resize((2000,767),0).save('zoom2.png')
A=lambda n:100*oklab(sum([(INK[NAMES.index(i)]*k/16) for i,k in MIX[n][1]],INK[NAMES.index(MIX[n][0])]*(1-sum(k for _,k in MIX[n][1])/16))/INK[1]); L={n:A(n) for n in [k for k in MIX if k not in('V','GasBox')]}
print('closest category pairs:',sorted((round(float(np.linalg.norm(L[a]-L[b])),1),a,b) for a in L for b in L if a<b)[:5])
