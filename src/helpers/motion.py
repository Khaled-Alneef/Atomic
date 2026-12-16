"""In-between pictures, so a moving shot moves at the screen's rate.

The owner, 16 December 2026, the day after scrolling subtitles were fixed
(helpers/moving_text): "now I want you to solve the video itself smoothness
issue", naming Attack on Titan S01E02 at 5:25-5:28 and the credits of Tatsuki
Fujimoto 17-26 S01E02 at 16:55-17:00. Both files were measured frame by frame
and neither is uneven: a pan of 24-28 pixels a frame that changes by under half
a pixel from one to the next, and credits at 6.21 every time. His log has
display-resample holding each frame for its ten refreshes. What he sees is the
text's fault again: a picture that stands still for 42ms and then jumps 35
pixels of his panel. Text could be drawn again at every refresh; a picture has
no in-between positions to draw, so they are made here.

**Not mpv's own interpolation**, which blends two frames and is the ghosting he
had removed ("useless!", 27 August 2026), and not SVP, which wants another
application installed. This is one GPU shader: it keeps the last two frames,
finds how each part of the picture moved between them, and draws it where it
would be at this refresh. Filmed off a 165Hz screen at every refresh, twice:

    the pan       24 positions a second, 20.9px apart  ->  165, 3.0px
    the credits   24, 6.2px                            ->  165, 0.94px

**It has to know when it is wrong.** Every second source frame was thrown away
and made again, and scored against the real one (PSNR, higher is nearer):

                         the pan   the credits
    the frame repeated     17.9       20.8
    two frames blended     19.5       23.3
    ffmpeg minterpolate    21.0       39.2
    this                   45.0       50.1

Two things got it there. The search is anchored on the pixels of a real frame,
both ways; matching outwards from the middle let a vector jump clean over a
line of credits, black on both sides being a perfect match, and the text
vanished (24.8). And where the two searches do not agree it has to say why.
Beside anything that moves, one of the frames shows background the other does
not: that strip is drawn from the frame that has it, moving as the background
moves ("what came out from behind", "each refresh picks"). Where neither frame
confirms the other - an arm swung across the screen between two drawings -
nothing is invented: the real drawing is shown whole, carried only by the
movement around it ("how sure", "carry the doubtful"), and past CUT_DOUBT both
frames are shown as they are.

The strip was the owner's next report, the same day, on The Hobbit: The Battle
of the Five Armies at 1:45:05: "the character has a boarder like blurred around
him". It was being taken for doubt, so 27% of that shot, a band round him and
every other edge, stepped at 24 a second in a picture that glided. 7.8% after.

And the outline itself is a curve. His next picture, a second later in that
shot, had stairs along the hat and pieces of wall stuck to it: the camera whips
there, 60-100 pixels a frame behind a man who hardly moves. Motion kept in
8-pixel cells had leaked on to the wall, and the edge was cut along 4-pixel ones
("up to the outline", and the two motions that meet in "draw"). Faint wisps are
left at the fastest of it.

**It shows one source frame late**, since a frame cannot be moved towards one
that has not arrived: the sound and the subtitles are moved by the same 42ms
(`frame_s`). A fansub sign that follows the picture frame by frame still steps
24 times a second over a picture that no longer does.

**Compiled out of sight.** The first use used to cost 2.4s of D3D compiling, a
frozen picture. Loops kept as loops and one call per search made it 0.8s; with
mpv's shader cache on disk it is 25-48ms. Sizes and rates are parameters rather
than text, so one compile serves every video. `warm` runs it in a second copy of
the app on windows that are never shown, and times the GPU while it is there:
about 1ms of a 4.17ms refresh on his RTX 5070 Ti at 1080p, over 16ms on the graphics
inside his Ryzen, which would be a slideshow - such a machine is left playing as
it did before."""

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

LABEL = "atomicmotion"
FLAG = "--motion-warm"
READY_FILE = "motion.json"
FOLDER = "motion"
# Bumped with any change to the shader: the compile is then done again.
VERSION = 5
# **How much of it.** Full makes every part of the picture glide, and is what
# anime gets: what was asked for, and "it is perfect". Films and series get
# Light, after four reports on The Hobbit in one evening. Anything that moves a
# person apart from what is behind them has to invent the strip between the two,
# and each way of doing it was seen: a blurred band, stairs along the hat, holes
# in it, and last a sheet that bent instead of tearing - beside an outline it
# drew the background 1.1px the wrong way 24 times a second, over 2px on 11% of
# a band that was a fifth of the picture, and none of it showed in a still. With
# this off he saw nothing wrong.
# So Light moves the picture whole, as the camera moved, and nothing is ever cut
# or bent. Where one motion does not account for the picture (a person fills it,
# or the camera follows one) the film's own frames are shown: 1,159 of 1,180
# pictures in his three scenes, while a pan and a line of credits glide at every
# refresh. People keep the film's 24 steps, which also answers "why is the speed
# looks like 1.15x ???????": the clock was exact, gliding people look hurried.
LEVELS = ("auto", "full", "light", "off")
# Light carries the picture only where the camera's motion accounts for this
# share of its detail (from none to all of it between the two), and almost
# nothing in it would be moved worse than the film moves it.
FIT = (0.7, 0.85)
HURT = (0.01, 0.04)
# Film, anime and television. 50 and 60 a second already move.
MAX_SOURCE_FPS = 31.0
# A screen under this many refreshes a source frame has little to show.
MIN_GAIN = 1.8
# The share of a refresh the shader may take, off the hidden run's timing. The
# same GPU is also scaling the video, the app's own windows and the desktop.
GPU_SHARE = 0.6
WARM_PIXELS = 1920 * 1080
# The share of the picture in doubt past which the two frames are shown as they
# are: a real cut reads 0.85 and over. From 0.15 to 0.3 the whole picture goes
# over to one frame at a time, still carried along. The scenes he named read
# 0.00-0.06, The Hobbit's 0.04 (0.39 at the whip of the camera), a Family Guy
# shot that jumps about 0.95.
CUT_DOUBT = 0.5


# **Loops are kept as loops.** D3D's compiler unrolls them otherwise, and that
# was most of the compile: 2,360ms -> 719ms told not to, with the same GPU time.
LOOPS = "#extension GL_EXT_control_flow_attributes : enable\n"
_LOOP = re.compile(r"\bfor\(")


_SAMPLE = """vec4 w4(float f){ float f2=f*f,f3=f2*f; return vec4(-0.5*f3+f2-0.5*f,1.5*f3-2.5*f2+1.0,-1.5*f3+2.0*f2+0.5*f,0.5*f3-0.5*f2); }
vec3 at(uint i, vec2 q){ q-=0.5; vec2 b=floor(q), f=q-b; ivec2 o=ivec2(b); if(f.x+f.y<0.004) return fr(i,o).rgb;
  vec4 x=w4(f.x), y=w4(f.y); vec3 s=vec3(0.0), lo=vec3(9.0), hi=vec3(-9.0);
  for(int j=0;j<4;j++)for(int k=0;k<4;k++){ vec3 c=fr(i,o+ivec2(k-1,j-1)).rgb; s+=c*x[k]*y[j]; if(j>0&&j<3&&k>0&&k<3){lo=min(lo,c);hi=max(hi,c);} }
  return clamp(s,lo,hi); }
"""
# Full's own textures, which Light has no use for.
_VEC = """//!TEXTURE VEC
//!SIZE {W4} {H4}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE SURE
//!SIZE {W4} {H4}
//!FORMAT rgba16f
//!STORAGE

"""
_TRUST = """//!TEXTURE TRUST
//!SIZE {W16} {H16}
//!FORMAT rgba16f
//!STORAGE

"""
_CAM = """//!BUFFER CAM
//!VAR vec4 ca
//!VAR vec4 cb
//!VAR float carry
//!VAR float fits
//!VAR float hurts
//!VAR uint good
//!VAR uint x0
//!VAR uint y0
//!VAR uint x1
//!VAR uint y1
//!STORAGE

"""


def _camera(p, LOAD, W, H, W2, H2, WHEN):
    """Light's own passes: find how the camera moved, and whether carrying the
    whole picture that way would serve every part of it."""
    # Black bars do not move with the picture.
    p("where the picture is",["L1","CAM","ST"],1,1,"NIL4",1,"void hook(){ if(isnew==1u){ x0=99999u; y0=99999u; x1=0u; y1=0u; } imageStore(out_image,ivec2(0),vec4(0.0)); }","1 1")
    p("its edges",["NIL4","L1","CAM","ST"],(W2+7)//8,(H2+7)//8,"NIL5",1,"""void hook(){ if(isnew==0u) return; uvec2 o=gl_GlobalInvocationID.xy; if(o.x>=uint(L1_size.x)||o.y>=uint(L1_size.y)) return; vec2 l=L1_tex((vec2(o)+0.5)*L1_pt).rg;
  if(max(l.x,l.y)>0.03){ if(o.x<x0) atomicMin(x0,o.x); if(o.y<y0) atomicMin(y0,o.y); if(o.x>x1) atomicMax(x1,o.x); if(o.y>y1) atomicMax(y1,o.y); } }""","1 1 8 8")
    # One motion for the whole picture: a slide with a zoom and a turn in it,
    # fitted to 3,072 places by what most of the detail does. Ten rounds, each
    # listening less to whatever disagrees.
    p("the camera",["NIL5","M1","L1","CAM","ST"],16,16,"NIL6",1,"""shared float part[3072]; shared float all_[12]; shared vec3 mx, my;
vec2 model(vec2 z){ vec3 k=vec3(1.0,z); return vec2(dot(mx,k),dot(my,k)); }
void hook(){ uint me=gl_LocalInvocationIndex; vec2 S=vec2(am_w,am_h), R=vec2(0.5*max(S.x,S.y)); vec2 at_[12]; vec2 v[12]; float w[12]; float seen_[12];
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(hi.x<=lo.x){ lo=vec2(0.0); hi=S; }
  for(int i=0;i<12;i++){ uint n=me+uint(i)*256u; vec2 q=(lo+(vec2(n%64u,n/64u)+0.5)/vec2(64.0,48.0)*(hi-lo))/S; q=(floor(q*M1_size)+0.5)*M1_pt; vec4 m=M1_tex(q); bool back=(n/64u+n)%2u==1u;
    vec2 u= back?m.zw:m.xy; vec2 to=q+(back?-u:u)/S; vec4 o=M1_tex(to); bool off=any(lessThan(to*S,lo))||any(greaterThan(to*S,hi)); float gap=length((back?o.xy:o.zw)-u);
    vec2 a=L1_tex(q+vec2(-2.0,-1.0)*L1_pt).rg,b=L1_tex(q+vec2(1.0,-2.0)*L1_pt).rg,c=L1_tex(q+vec2(2.0,1.0)*L1_pt).rg,e=L1_tex(q+vec2(-1.0,2.0)*L1_pt).rg; vec2 t=max(max(a,b),max(c,e))-min(min(a,b),min(c,e));
    seen_[i]=off?0.0:smoothstep(0.015,0.08,back?t.y:t.x); w[i]=seen_[i]*(1.0-smoothstep(1.0,2.0+0.04*length(u),gap)); v[i]=u; at_[i]=((q*S+(back?-0.5:0.5)*u)-0.5*S)/R; }
  float wide=1e6;
  for(int k=0;k<11;k++){
    float s[12]; for(int j=0;j<12;j++) s[j]=0.0;
    for(int i=0;i<12;i++){ float g=w[i]; if(k>0){ vec2 d=v[i]-model(at_[i]); float h=1.0+dot(d,d)/(wide*wide); g/=h*h; } vec3 z=vec3(1.0,at_[i]);
      s[0]+=g; s[1]+=g*z.y; s[2]+=g*z.z; s[3]+=g*z.y*z.y; s[4]+=g*z.y*z.z; s[5]+=g*z.z*z.z; s[6]+=g*v[i].x; s[7]+=g*v[i].x*z.y; s[8]+=g*v[i].x*z.z; s[9]+=g*v[i].y; s[10]+=g*v[i].y*z.y; s[11]+=g*v[i].y*z.z; }
    for(int j=0;j<12;j++) part[me*12u+uint(j)]=s[j];
    barrier(); if(me<12u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*12u+me]; all_[me]=t; }
    barrier(); if(me==0u){ float e=1e-4+0.01*all_[0]; mat3 A=mat3(all_[0]+1e-4,all_[1],all_[2],all_[1],all_[3]+e,all_[4],all_[2],all_[4],all_[5]+e); mat3 I=inverse(A); mx=I*vec3(all_[6],all_[7],all_[8]); my=I*vec3(all_[9],all_[10],all_[11]); }
    barrier(); wide= k==0?24.0:max(0.75,wide*0.65); }
  // Who is served by it, and who would be better left where the film has them.
  float s0=0.0, s1=0.0, s2=0.0; for(int i=0;i<12;i++){ float d=length(v[i]-model(at_[i])), l=length(v[i]); s0+=seen_[i]; s1+=w[i]*(1.0-smoothstep(0.75+0.02*l,1.5+0.05*l,d)); s2+=w[i]*smoothstep(0.5,1.5,d-l); }
  part[me*3u]=s0; part[me*3u+1u]=s1; part[me*3u+2u]=s2;
  barrier(); if(me<3u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*3u+me]; all_[me]=t; }
  barrier(); if(me==0u&&isnew==1u){ ca=vec4(mx,0.0); cb=vec4(my,0.0); float n=max(all_[0],1e-3); fits=all_[1]/n; hurts=all_[2]/n;
    float want= all_[0]<4.0||seen<2u?0.0:smoothstep(FIT_LO,FIT_HI,fits)*(1.0-smoothstep(HURT_LO,HURT_HI,hurts)); 
    // Let go in the middle of a shot, it stays let go until half a second has
    // been right: coming and going is worse than either. A new shot starts fresh.
    if(float(csum)/4096.0/max(float(ccnt),1.0)>0.045){ good=12u; want=0.0; } else good= want>0.0?min(good+1u,12u):0u;
    // Under half a pixel a frame there is nothing to see, and a still shot is
    // left perfectly still.
    float far=0.0; for(int i=0;i<4;i++) far=max(far,length(model(vec2(i%2==0?-1.0:1.0,i<2?-0.5:0.5)))); want*=smoothstep(0.3,0.6,far);
    carry= good<12u?min(want,carry):(want<carry?want:min(want,carry+0.25)); }
  imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(0.0)); }""".replace("FIT_LO",str(FIT[0])).replace("FIT_HI",str(FIT[1])).replace("HURT_LO",str(HURT[0])).replace("HURT_HI",str(HURT[1])),"16 16")
    p("draw",["NIL6","F0","F1","CAM","ST"],W,H,None,4,LOAD+_SAMPLE+f"""void hook(){{ ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 x=vec2(o)+0.5, S=vec2(am_w,am_h); float t={WHEN}; uint P=1u-cur, C=cur; bool early=t<0.5; vec3 r=fr(early?P:C,o).rgb;
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(x0>0u) lo.x+=2.0; if(y0>0u) lo.y+=2.0; if(hi.x<S.x) hi.x-=2.0; if(hi.y<S.y) hi.y-=2.0;
  if(carry>0.0&&all(greaterThan(x,lo))&&all(lessThan(x,hi))){{ float u= early?t*carry:1.0-(1.0-t)*carry; float R=0.5*max(S.x,S.y); mat2 B=mat2(ca.y,cb.y,ca.z,cb.z)/R; vec2 a=vec2(ca.x,cb.x);
    vec2 z=inverse(mat2(1.0)+(u-0.5)*B)*(x-0.5*S-(u-0.5)*a); vec2 m=a+B*z; z+=0.5*S; vec2 e=z-0.5*m, l=z+0.5*m;
    bool oe=any(lessThan(e,lo))||any(greaterThan(e,hi)), ol=any(lessThan(l,lo))||any(greaterThan(l,hi)); if(early&&oe&&!ol) early=false; else if(!early&&ol&&!oe) early=true;
    r=at(early?P:C,clamp(early?e:l,lo+0.5,hi-0.5)); }}
  imageStore(out_image,o,vec4(r,1.0)); }}""")


def build(W, H, step, reach=(8, 5), camera=False):
    """The shader for a W x H working picture, `step` source frames a refresh.
    `camera` is Light: the picture carried whole, as the camera moved."""
    # How far between the two frames this refresh is.
    WHEN = "clamp(phase,0.0,1.0)"
    W2,H2,W4,H4,W8,H8,W16,H16=[(n+d-1)//d for d in (2,4,8,16) for n in (W,H)]
    G=f"""//!PARAM am_w
//!TYPE DYNAMIC float
{W}.0

//!PARAM am_h
//!TYPE DYNAMIC float
{H}.0

//!PARAM am_step
//!TYPE DYNAMIC float
{step:.8f}

//!TEXTURE F0
//!SIZE {W} {H}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE F1
//!SIZE {W} {H}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE VEC
//!SIZE {W4} {H4}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE SURE
//!SIZE {W4} {H4}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE TRUST
//!SIZE {W16} {H16}
//!FORMAT rgba16f
//!STORAGE

//!BUFFER ST
//!VAR float phase
//!VAR uint cur
//!VAR uint isnew
//!VAR uint diffcnt
//!VAR uint cut
//!VAR uint csum
//!VAR uint ccnt
//!VAR uint seen
//!VAR uint dsum
//!STORAGE

"""
    out=[G + _CAM if camera else G]
    def p(desc,binds,w,h,save,comps,body,comp="8 8"):
        s="//!HOOK MAIN\n//!BIND HOOKED\n"+"".join(f"//!BIND {b}\n" for b in binds)
        if save: s+=f"//!SAVE {save}\n"
        s+=f"//!WIDTH {w}\n//!HEIGHT {h}\n"
        s+=f"//!COMPONENTS {comps}\n//!COMPUTE {comp}\n//!DESC atomic motion: {desc}\n"+LOOPS+_LOOP.sub("[[dont_unroll]] for(",body)+"\n"
        out.append(s)
    # The picture at the working size: four looks when it is being made smaller.
    GRAB = """vec3 grab(ivec2 i){ vec2 S=vec2(am_w,am_h), q=(vec2(i)+0.5)/S, k=HOOKED_size/S; if(k.x<1.2) return HOOKED_tex(q).rgb;
  vec2 o=0.25/S; return 0.25*(HOOKED_tex(q+o).rgb+HOOKED_tex(q-o).rgb+HOOKED_tex(q+vec2(o.x,-o.y)).rgb+HOOKED_tex(q+vec2(-o.x,o.y)).rgb); }
"""
    LOAD="vec4 fr(uint i, ivec2 q){ q=clamp(q,ivec2(0),ivec2(int(am_w)-1,int(am_h)-1)); return i==0u?imageLoad(F0,q):imageLoad(F1,q); }\n"
    p("a new frame?",["F0","F1","ST"],128,128,"NIL",1,LOAD+GRAB+f"""void hook(){{
  vec2 q=(vec2(gl_GlobalInvocationID.xy)+0.5)/128.0; ivec2 i=ivec2(q*vec2(am_w,am_h));
  vec3 n=grab(i); vec3 o=fr(cur,i).rgb; vec3 d=abs(n-o);
  if(max(d.r,max(d.g,d.b))>0.004) atomicAdd(diffcnt,1u);
  imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(0.0)); }}""","32 32")
    # The clock runs on through a frame that comes a refresh early or late (a
    # file's timestamps are whole milliseconds): the end of one pair of frames
    # and the start of the next are the same picture, so there is a refresh to
    # give. Started again at each frame, 34 steps in 231 were doubled or lost.
    p("where between the two",["NIL","ST"],1,1,"NIL2",1,f"""void hook(){{
  float st=am_step; phase+=st; isnew=0u;
  if(diffcnt>2u || seen==0u){{ isnew=1u; phase=clamp(phase-1.0,0.0,1.5*st); if(phase>st) phase=max(st,phase-0.1*st); }}
  else if(phase>1.0+1.5*st){{ isnew=1u; phase-=1.0; }}
  diffcnt=0u; if(isnew==1u){{ cur=1u-cur; csum=0u; ccnt=0u; dsum=0u; }}
  if(seen==0u) cut=1u; seen=min(seen+isnew,9u);
  imageStore(out_image,ivec2(0),vec4(0.0)); }}""","1 1")
    p("keep it",["NIL2","F0","F1","ST"],(W+7)//8,(H+7)//8,"NIL3",1,GRAB+f"""void hook(){{
  if(isnew==0u) return; ivec2 i=ivec2(gl_GlobalInvocationID.xy); if(i.x>=int(am_w)||i.y>=int(am_h)) return;
  vec3 c=grab(i); vec4 v=vec4(c,dot(c,vec3(0.299,0.587,0.114)));
  if(cur==0u) imageStore(F0,i,v); else imageStore(F1,i,v); }}""","1 1 8 8")
    p("half",["NIL3","F0","F1","ST"],W2,H2,"L1",2,LOAD+"""void hook(){ ivec2 o=ivec2(gl_GlobalInvocationID.xy),i=o*2; vec2 s=vec2(0.0);
  for(int y=0;y<2;y++)for(int x=0;x<2;x++) s+=vec2(fr(1u-cur,i+ivec2(x,y)).a,fr(cur,i+ivec2(x,y)).a);
  imageStore(out_image,o,vec4(s*0.25,0.0,0.0)); }""")
    for k,w,h in ((2,W4,H4),(3,W8,H8),(4,W16,H16)):
        a=f"L{k-1}"
        p(f"1/{2**k}",[a,"ST"],w,h,f"L{k}",2,f"""void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 q=(vec2(o)+0.5)*2.0*{a}_pt;
  vec2 s={a}_tex(q).rg*0.5; s+=0.125*({a}_tex(q+vec2(1.0,0.0)*{a}_pt).rg+{a}_tex(q-vec2(1.0,0.0)*{a}_pt).rg+{a}_tex(q+vec2(0.0,1.0)*{a}_pt).rg+{a}_tex(q-vec2(0.0,1.0)*{a}_pt).rg);
  imageStore(out_image,o,vec4(s,0.0,0.0)); }}""")
    # The search is anchored on real pixels: direction 0 takes a block of the
    # earlier frame and finds it in the later one, 1 the other way round, both
    # written as motion earlier -> later. (Matching from the middle instead lets
    # a vector jump right over a line of credits: black on both sides matches.)
    def cost(L,r=2,sp="1.0"):
        n=(2*r+1)**2
        return f"""float an[{n}]; float act;
void anchor(vec2 c, int dir){{ int k=0; float m=0.0; for(int y=-{r};y<={r};y++)for(int x=-{r};x<={r};x++){{ vec4 t={L}_tex((c+vec2(x,y)*{sp})*{L}_pt); an[k]= dir==0?t.r:t.g; m+=an[k]; k++; }}
  m/={n}.0; act=0.0; for(int j=0;j<{n};j++) act+=abs(an[j]-m); act/={n}.0; }}
float cost(vec2 c, vec2 v, int dir){{ float d[{n}]; float m=0.0; int k=0; vec2 o= dir==0?c+v:c-v;
  for(int y=-{r};y<={r};y++)for(int x=-{r};x<={r};x++){{ vec4 t={L}_tex((o+vec2(x,y)*{sp})*{L}_pt); d[k]=an[k]-(dir==0?t.g:t.r); m+=d[k]; k++; }}
  m*=0.6/{n}.0; float s=0.0; for(int j=0;j<{n};j++) s+=abs(d[j]-m); return s/{n}.0+0.15*abs(m); }}
"""
    rx,ry=reach
    p("look everywhere",["L4","ST"],(W16+1)//2,(H16+1)//2,"M4",4,cost("L4")+f"""void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 c=vec2(o)*2.0+1.0; vec4 r=vec4(0.0);
  for(int d=0;d<2;d++){{ anchor(c,d); float b=1e9; vec2 bv=vec2(0.0);
  for(int y=-{ry};y<={ry};y++)for(int x=-{rx};x<={rx};x++){{ vec2 v=vec2(x,y); float e=cost(c,v,d)+(x==0&&y==0?-0.0015:0.0004*length(v)); if(e<b){{b=e;bv=v;}} }}
  if(d==0) r.xy=bv*16.0; else r.zw=bv*16.0; }}
  imageStore(out_image,o,r); }}""")
    # `was` is how this part of the picture moved a frame ago: a line of credits
    # coming in at the edge has nothing to be matched with yet.
    # One loop over every candidate rather than one per kind: each place that
    # calls cost() is compiled whole.
    def refine(L, M, sv, scale, w, h, grid, steps, lam, extra=""):
        body=cost(L)+f"""void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 c=(vec2(o)+0.5)*{grid}.0; vec2 uv=c*{L}_pt; vec4 r=vec4(0.0);
  vec2 was={"vec2(0.0)" if camera else f"imageLoad(TRUST,ivec2(uv*vec2(am_w,am_h)/16.0)).xy/{scale}.0"};
  for(int d=0;d<2;d++){{ anchor(c,d); vec2 cand[9]; vec2 mean=vec2(0.0);
  for(int k=0;k<9;k++){{ vec4 m={M}_tex(uv+vec2(k%3-1,k/3-1)*{M}_pt)/{scale}.0; cand[k]= d==0?m.xy:m.zw; mean+=cand[k]/9.0; }}
  vec2 bv=vec2(0.0), s0=bv; float b=1e9, st=1.0;
  for(int i=0;i<{12 + 8 * steps};i++){{ vec2 v=vec2(0.0); float e= i==0?0.0005:0.0;
    if(i>0&&i<10) v=cand[i-1]; else if(i==10) v=mean; else if(i==11) v=was;
    else if(i>11){{ int j=(i-12)%8; if(j==0){{ s0=bv; if(i>12) st*=0.5; }} j= j<4?j:j+1; v=s0+vec2(j%3-1,j/3-1)*st; }}
    e+=cost(c,v,d)+{lam}*length(v-mean); if(e<b){{b=e;bv=v;}} }}
  {extra}
  if(d==0) r.xy=bv*{scale}.0; else r.zw=bv*{scale}.0; }}
  imageStore(out_image,o,r); }}"""
        p(f"closer, 1/{scale}",[L,M,*([] if camera else ["TRUST"]),"ST"],w,h,sv,4,body)
    refine("L3","M4","M3",8,(W8+1)//2,(H8+1)//2,2,2,"0.0006")
    refine("L2","M3","M2",4,(W4+1)//2,(H4+1)//2,2,2,"0.0006","atomicAdd(csum,uint(min(b,0.5)*4096.0)); atomicAdd(ccnt,1u);")
    if camera:
        refine("L1","M2","M1",2,(W2+3)//4,(H2+3)//4,4,3,"0.0008",
               # Between the half steps: the low point of the curve through three.
               "float near_[5]; for(int j=0;j<5;j++) near_[j]=cost(c,bv+vec2(j==1?-0.5:(j==2?0.5:0.0),j==3?-0.5:(j==4?0.5:0.0)),d);"
               " vec2 bend=vec2(near_[1]+near_[2],near_[3]+near_[4])-2.0*near_[0];"
               " bv+=clamp(0.25*vec2(near_[1]-near_[2],near_[3]-near_[4])/max(bend,vec2(1e-4)),-0.25,0.25);")
        _camera(p, LOAD, W, H, W2, H2, WHEN)
        return "".join(out).replace(_TRUST.format(W16=W16, H16=H16), "").replace(_VEC.format(W4=W4, H4=H4), "")
    refine("L1","M2","M1",2,(W2+3)//4,(H2+3)//4,4,3,"0.0008")
    p("agree with the neighbours",["M1","L1","ST"],(W2+3)//4,(H2+3)//4,"MS",4,"""void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 uv=(vec2(o)+0.5)*M1_pt; vec4 r=vec4(0.0);
  vec4 m[25]; vec2 ac[25]; int k=0; for(int y=-2;y<=2;y++)for(int x=-2;x<=2;x++){ vec2 q=uv+vec2(x,y)*M1_pt; m[k]=M1_tex(q);
    vec2 a=L1_tex(q+vec2(-2.0,-1.0)*L1_pt).rg,b=L1_tex(q+vec2(1.0,-2.0)*L1_pt).rg,c=L1_tex(q+vec2(2.0,1.0)*L1_pt).rg,e=L1_tex(q+vec2(-1.0,2.0)*L1_pt).rg; ac[k]=max(max(a,b),max(c,e))-min(min(a,b),min(c,e))+0.004; k++; }
  for(int d=0;d<2;d++){ float best=1e9; int bi=12; for(int i=0;i<25;i++){ vec2 vi= d==0?m[i].xy:m[i].zw; float s=0.0, w=0.0; for(int j=0;j<25;j++){ vec2 vj= d==0?m[j].xy:m[j].zw; s+=min(length(vi-vj),12.0)*ac[j][d]; w+=ac[j][d]; } s/=w; if(i==12) s-=0.25; if(s<best){best=s;bi=i;} }
    vec2 vb= d==0?m[bi].xy:m[bi].zw; vec2 a=vec2(0.0); float w=0.0; for(int j=0;j<25;j++){ vec2 vj= d==0?m[j].xy:m[j].zw; float l=length(vj-vb); float q=exp(-l*l*0.5)*ac[j][d]; a+=vj*q; w+=q; }
    if(d==0) r.xy=a/w; else r.zw=a/w; }
  imageStore(out_image,o,r); }""")
    # Colour at the motion field's own size, both frames.
    for side, name, which in ((0,"CP","1u-cur"),(1,"CC","cur")):
        p(f"colour, {'earlier' if side==0 else 'later'}",["NIL3","F0","F1","ST"],W4,H4,name,3,LOAD+f"""void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec3 s=vec3(0.0);
  for(int y=0;y<4;y++)for(int x=0;x<4;x++) s+=fr({which},o*4+ivec2(x,y)).rgb; imageStore(out_image,o,vec4(s/16.0,1.0)); }}""")
    # **What one frame has and the other has not.** Beside anything that moves
    # there is a strip of background coming out or going under, and it has no
    # match. It was taken for a mistake, and a band 60-100 pixels wide round
    # every moving person was left stepping at 24 a second in a picture that
    # glided: the owner's "boarder like blurred around him" (The Hobbit: The
    # Battle of the Five Armies, 1:45:05, 16 December 2026). It belongs to what
    # it looks like: the motion of the confirmed cells near it in its own colour.
    # **Motion up to the outline.** A block wide enough to be matched reaches over
    # an edge, so a person's motion leaked 10-20 pixels on to the wall behind him
    # and pieces of wall went along with his hat. Here each 4-pixel cell chooses
    # again among the motions around it by its own few pixels, in colour.
    p("up to the outline",["MS","CP","CC","L1","ST"],W4,H4,"MF",4,"""void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 S=vec2(am_w,am_h), uv=(vec2(o)+0.5)*CP_pt; vec4 own=MS_tex(uv), res=own;
  for(int d=0;d<2;d++){ float best=1e9; vec2 mine= d==0?own.xy:own.zw;
    for(int k=0;k<25;k++){ int i= k==0?12:(k==12?0:k); vec2 at=uv+vec2(i%5-2,i/5-2)*1.25*MS_pt; vec4 m=MS_tex(at); vec2 v= d==0?m.xy:m.zw; vec2 to=(d==0?v:-v)/S; float e=0.0;
      for(int j=0;j<9;j++){ vec2 q=uv+vec2(j%3-1,j/3-1)*0.75*CP_pt; vec3 c= d==0?CP_tex(q).rgb-CC_tex(q+to).rgb:CC_tex(q).rgb-CP_tex(q+to).rgb; e+=dot(abs(c),vec3(0.333)); }
      vec2 z=uv+to; if(any(lessThan(z,vec2(0.0)))||any(greaterThan(z,vec2(1.0)))) e=0.45;
      e=e/9.0+(k==0?0.0:0.0005)+0.0004*min(length(v-mine),40.0)/4.0; if(e<best){ best=e; if(d==0) res.xy=v; else res.zw=v; } } }
  imageStore(out_image,o,res); }""")
    p("confirmed by the other",["MF","ST"],W4,H4,"K0",2,"""float sure(vec2 uv, int d){ vec4 m=MF_tex(uv); vec2 v= d==0?m.xy:m.zw; vec2 to=uv+(d==0?v:-v)/vec2(am_w,am_h);
  if(any(lessThan(to,vec2(0.0)))||any(greaterThan(to,vec2(1.0)))) return 0.0; vec4 n=MF_tex(to); vec2 u= d==0?n.zw:n.xy; return 1.0-smoothstep(1.0,2.5+0.06*length(v),length(u-v)); }
void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 uv=(vec2(o)+0.5)*MF_pt; imageStore(out_image,o,vec4(sure(uv,0),sure(uv,1),0.0,0.0)); }""")
    p("what came out from behind",["MF","K0","CP","CC","VEC","SURE","ST"],(W4+7)//8,(H4+7)//8,"NIL4",1,"""void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); if(o.x>=(int(am_w)+3)/4||o.y>=(int(am_h)+3)/4) return; vec2 px=MF_pt, uv=(vec2(o)+0.5)*px;
  vec4 own=MF_tex(uv), res=own; vec2 k=K0_tex(uv).xy;
  for(int d=0;d<2;d++){ float me= d==0?k.x:k.y; if(me>0.95) continue; vec3 c= d==0?CP_tex(uv).rgb:CC_tex(uv).rgb; float best=0.0; vec2 bv=vec2(0.0); vec2 v[81]; float w[81];
    for(int i=0;i<81;i++){ vec2 l=vec2(i%9-4,i/9-4); vec2 q=uv+l*3.0*px; vec4 m=MF_tex(q); v[i]= d==0?m.xy:m.zw; vec3 e=(d==0?CP_tex(q).rgb:CC_tex(q).rgb)-c; vec2 t=K0_tex(q).xy;
      w[i]=(d==0?t.x:t.y)*exp(-dot(l,l)/10.0)*(exp(-dot(e,e)/0.006)+0.02); if(w[i]>best){ best=w[i]; bv=v[i]; } }
    if(best>0.003){ vec2 a=vec2(0.0); float t=1e-6; for(int i=0;i<81;i++){ float n=w[i]*(1.0-smoothstep(1.0,4.0,length(v[i]-bv))); a+=v[i]*n; t+=n; } a/=t; if(d==0) res.xy=mix(a,own.xy,me); else res.zw=mix(a,own.zw,me); } }
  imageStore(VEC,o,res); imageStore(SURE,o,vec4(k,0.0,0.0)); }""","1 1 8 8")
    p("motion",["NIL4","VEC","ST"],W4,H4,"V",4,"void hook(){ ivec2 o=ivec2(gl_GlobalInvocationID.xy); imageStore(out_image,o,imageLoad(VEC,o)); }")
    p("confirmed",["NIL4","SURE","ST"],W4,H4,"K",2,"void hook(){ ivec2 o=ivec2(gl_GlobalInvocationID.xy); imageStore(out_image,o,imageLoad(SURE,o)); }")
    # **Each refresh picks for itself.** The pick was made once for each pair of
    # frames, half way between them, so an edge was right only there and off by
    # up to half the step at either end. z is what is left over, w which frame:
    # 0 both, 1 the later only, -1 the earlier only.
    # One frame's word is taken only where the other shows something confirmed
    # in front: without that, cells along a hat's edge took the hat itself for
    # the wall it was about to cover, and the edge came out in steps.
    def pick(desc, binds, save, t, gate=""):
        p(desc,["L1","V","K","TRUST","ST",*binds],W4,H4,save,4,f"""void hook(){{ {gate} ivec2 o=ivec2(gl_GlobalInvocationID.xy); float t={t};
  vec2 c=(vec2(o)+0.5)*2.0; vec2 uv=c*L1_pt; vec2 g=V_pt*3.0; vec2 cand[18]; vec4 m=V_tex(uv); cand[0]=m.xy; cand[1]=m.zw; cand[2]=vec2(0.0);
  cand[3]=V_tex(uv-0.5*t*m.xy*L1_pt).xy; cand[4]=V_tex(uv+0.5*(1.0-t)*m.zw*L1_pt).zw;
  vec4 n=V_tex(uv+vec2(g.x,0.0)); cand[5]=n.xy; cand[6]=n.zw; n=V_tex(uv-vec2(g.x,0.0)); cand[7]=n.xy; cand[8]=n.zw;
  n=V_tex(uv+vec2(0.0,g.y)); cand[9]=n.xy; cand[10]=n.zw; n=V_tex(uv-vec2(0.0,g.y)); cand[11]=n.xy; cand[12]=n.zw; cand[13]=imageLoad(TRUST,o/4).xy;
  n=V_tex(uv+vec2(g.x*2.5,0.0)); cand[14]=n.xy; cand[15]=n.zw; n=V_tex(uv-vec2(g.x*2.5,0.0)); cand[16]=n.xy; cand[17]=n.zw;
  // Background comes out where motions part and goes under where they meet.
  float apart=0.0; for(int h=2;h<=5;h++){{ vec2 l=float(h)*2.0*V_pt; vec4 e=V_tex(uv+vec2(l.x,0.0))-V_tex(uv-vec2(l.x,0.0)), f=V_tex(uv+vec2(0.0,l.y))-V_tex(uv-vec2(0.0,l.y)); apart+=(e.x+e.z+f.y+f.w)*0.125; }}
  float b=1e9, be=0.0, bw=0.0; vec2 bv=vec2(0.0);
  for(int k=0;k<18;k++){{ vec2 v=cand[k]; float s=0.0, lo=9.0, hi=-9.0, al=9.0, ah=-9.0, bl=9.0, bh=-9.0;
    for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++){{ vec2 q=c+vec2(x,y)*1.5; vec2 qa=q-0.5*t*v, qb=q+0.5*(1.0-t)*v; float A=L1_tex(qa*L1_pt).r, B=L1_tex(qb*L1_pt).g; bool out_=any(lessThan(min(qa,qb),vec2(0.0)))||any(greaterThan(max(qa,qb),L1_size)); s+= out_?0.02:abs(A-B); al=min(al,A); ah=max(ah,A); bl=min(bl,B); bh=max(bh,B); }}
    s/=9.0; vec2 pa=uv-0.5*t*v*L1_pt, pb=uv+0.5*(1.0-t)*v*L1_pt; float da=min(length(V_tex(pa).xy-v),6.0), db=min(length(V_tex(pb).zw-v),6.0), ka=K_tex(pa).x, kb=K_tex(pb).y;
    float e=s+0.006*(da+db)-0.04*min(max(ah,bh)-min(al,bl),0.5); if(e<b){{b=e;bv=v;be=s;bw=0.0;}}
    e=ONE+0.012*db+0.03*kb+0.04*(1.0-ka)+0.03*smoothstep(0.5,3.0,-apart)+0.004*(1.0-t)-0.04*min(bh-bl,0.5); if(e<b){{b=e;bv=v;be=ONE;bw=1.0;}}
    e=ONE+0.012*da+0.03*ka+0.04*(1.0-kb)+0.03*smoothstep(0.5,3.0,apart)+0.004*t-0.04*min(ah-al,0.5); if(e<b){{b=e;bv=v;be=ONE;bw=-1.0;}} }}
  imageStore(out_image,o,vec4(bv,be,bw)); }}""".replace("ONE","0.02"))
    pick("half way, to judge by",["NIL4"],"PM","0.5","if(isnew==0u) return;")
    p("how sure",["PM","L1","K","ST"],W16,H16,"D0",4,f"""void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 v=vec2(0.0); float r=0.0,off=0.0,one=0.0,lo=9.0,hi=-9.0;
  for(int y=0;y<4;y++)for(int x=0;x<4;x++){{ vec2 q=(vec2(o)*4.0+vec2(x,y)+0.5)*PM_pt; vec4 f=PM_tex(q); v+=f.xy; r+=f.z; off+=smoothstep(0.03,0.07,f.z); vec2 h=0.5*f.xy/vec2(am_w,am_h); one+=max(abs(f.w),(1.0-K_tex(q-h).x)*(1.0-K_tex(q+h).y)); float l=L1_tex(q).g; lo=min(lo,l); hi=max(hi,l); }}
  v/=16.0; r/=16.0; off/=16.0; one/=16.0; float d=max(smoothstep(0.022,0.055,r),smoothstep(0.1,0.35,off));
  imageStore(out_image,o,vec4(v,d,hi-lo+floor(one*64.0))); }}""")
    # `one` is where a frame stands alone, or neither will vouch for the other.
    # A strip with no match beside something moving is background coming out or
    # going under. A patch of it as thick as it is wide is a drawing that changed
    # - an arm swung across the screen - and the real one is shown there whole.
    p("carry the doubtful",["D0","TRUST","ST"],(W16+7)//8,(H16+7)//8,"NIL6",1,f"""void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); if(o.x>=(int(am_w)+15)/16||o.y>=(int(am_h)+15)/16) return; vec2 uv=(vec2(o)+0.5)*D0_pt;
  float d=0.0, w=1e-5, near=0.0, all=1e-5, patch_=0.0, pn=1e-5; vec2 g=vec2(0.0);
  for(int y=-3;y<=3;y++)for(int x=-3;x<=3;x++){{ float n=exp(-float(x*x+y*y)/5.0); patch_+=n*floor(D0_tex(uv+vec2(x,y)*D0_pt).w)/64.0; pn+=n; }} patch_=smoothstep(PATCH_LO,PATCH_HI,patch_/pn);
  for(int y=-7;y<=7;y++)for(int x=-7;x<=7;x++){{ vec4 q=D0_tex(uv+vec2(x,y)*D0_pt); float l=length(vec2(x,y)); q.w=fract(q.w); d=max(d,q.z*(1.0-smoothstep(0.8,2.3,l)));
    float n=exp(-l*l/24.0); all+=n; near+=n*(1.0-q.z); float k=n*(1.0-q.z)*(1.0-q.z)*(0.01+q.w); g+=k*q.xy; w+=k; }}
  d=max(d,patch_); atomicAdd(dsum,uint(d*256.0));
  imageStore(TRUST,o,vec4(g/w*smoothstep(0.05,0.4,near/all),d,0.0)); }}""".replace("PATCH_LO","0.5").replace("PATCH_HI","0.75"),"1 1 8 8")
    pick("each refresh picks",["NIL6"],"PK",WHEN)
    # A cell on its own is outvoted: one wrong pick put a bright nick in the "d"
    # of "Studios" for a refresh, in credits that were otherwise exact.
    p("a lone pick is outvoted",["PK"],W4,H4,"FL",4,"""void hook(){ ivec2 o=ivec2(gl_GlobalInvocationID.xy);
  vec2 uv=(vec2(o)+0.5)*PK_pt; vec4 m[25]; for(int k=0;k<25;k++) m[k]=PK_tex(uv+vec2(k%5-2,k/5-2)*PK_pt);
  float best=1e9; int bi=12; for(int i=0;i<25;i++){ vec2 l=vec2(i%5-2,i/5-2); float s=0.8*length(l); for(int j=0;j<25;j++){ vec2 z=vec2(j%5-2,j/5-2); s+=exp(-dot(z,z)/5.0)*min(length(m[i].xy-m[j].xy)+2.0*abs(m[i].w-m[j].w),6.0); } if(s<best){best=s;bi=i;} }
  imageStore(out_image,o,m[bi]); }""")
    p("cut?",["NIL6","ST"],1,1,"NIL5",1,f"""void hook(){{ if(isnew==1u && seen>1u) cut = (float(csum)/4096.0/max(float(ccnt),1.0) > 0.045 || float(dsum)/256.0/float(((int(am_w)+15)/16)*((int(am_h)+15)/16)) > CUT_DOUBT)?1u:0u; imageStore(out_image,ivec2(0),vec4(0.0)); }}""".replace("CUT_DOUBT",str(CUT_DOUBT)),"1 1")
    p("draw",["NIL5","F0","F1","FL","TRUST","ST"],W,H,None,4,LOAD+_SAMPLE+f"""vec4 cell(ivec2 o){{ return texelFetch(FL_raw,clamp(o,ivec2(0),ivec2((int(am_w)+3)/4-1,(int(am_h)+3)/4-1)),0)*FL_mul; }}
// this pixel by one cell's word; a is how badly the two frames disagree about it
vec4 by(vec4 f, vec2 x, float t, uint P, uint C){{ vec2 a=x-t*f.xy, b=x+(1.0-t)*f.xy; vec2 S=vec2(am_w,am_h);
  bool oa=any(lessThan(a,vec2(0.0)))||any(greaterThan(a,S)), ob=any(lessThan(b,vec2(0.0)))||any(greaterThan(b,S));
  bool late=(f.w>0.5&&!ob)||(oa&&!ob), early=!late&&((f.w<-0.5&&!oa)||(ob&&!oa)); vec3 q[2]; q[0]=vec3(0.0); q[1]=vec3(0.0);
  for(int i=0;i<2;i++) if(i==0?!late:!early) q[i]=at(i==0?P:C,i==0?a:b);
  if(late) return vec4(q[1],0.06); if(early) return vec4(q[0],0.06);
  vec3 d=abs(q[0]-q[1]); float e=max(d.r,max(d.g,d.b)); float s=mix(0.5,0.08,smoothstep(0.04,0.2,e)); return vec4(mix(q[0],q[1],clamp((t-0.5)/(2.0*s)+0.5,0.0,1.0)),e); }}
vec3 tr(vec2 q){{ q=q/16.0-0.5; vec2 b=floor(q), f=q-b; ivec2 o=ivec2(b), m=ivec2((int(am_w)-1)/16,(int(am_h)-1)/16);
  vec3 a=imageLoad(TRUST,clamp(o,ivec2(0),m)).xyz,c=imageLoad(TRUST,clamp(o+ivec2(1,0),ivec2(0),m)).xyz,d=imageLoad(TRUST,clamp(o+ivec2(0,1),ivec2(0),m)).xyz,e=imageLoad(TRUST,clamp(o+ivec2(1,1),ivec2(0),m)).xyz;
  return mix(mix(a,c,f.x),mix(d,e,f.x),f.y); }}
void hook(){{ ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 x=vec2(o)+0.5; float t={WHEN}; uint P=1u-cur, C=cur;
  vec3 near=fr(t<0.5?P:C,o).rgb; vec3 r=near;
  if(cut==0u){{ vec2 q=x*0.25-0.5; ivec2 c=ivec2(floor(q)); vec4 n[16]; float w[16]; float apart=0.0;
    for(int i=0;i<16;i++){{ ivec2 k=c+ivec2(i%4-1,i/4-1); n[i]=cell(k); vec2 l=vec2(k)-q; w[i]=exp(-dot(l,l)*SOFT); apart=max(apart,length(n[i].xy-n[0].xy)+4.0*abs(n[i].w-n[0].w)); }}
    vec4 two[2]; float part[2]; part[1]=0.0; two[1]=vec4(0.0);
    // The two motions that meet here, each with the share of the cells behind
    // it: the line between them runs where the shares are equal, which is a
    // curve and not the cells' own steps.
    if(apart<1.5){{ vec4 a=vec4(0.0); float t_=0.0; for(int j=0;j<16;j++){{ a+=n[j]*w[j]; t_+=w[j]; }} two[0]=a/t_; part[0]=1.0; }}
    else for(int z=0;z<2;z++){{ float top=-1.0; int ti=-1; for(int i=0;i<16;i++){{ if(w[i]<=0.0) continue; float h=0.0; for(int j=0;j<16;j++) if(length(n[i].xy-n[j].xy)+4.0*abs(n[i].w-n[j].w)<NEAR) h+=w[j]; if(h>top){{ top=h; ti=i; }} }}
      part[z]=0.0; if(ti<0) break; vec4 key=n[ti]; vec4 a=vec4(0.0); for(int j=0;j<16;j++) if(w[j]>0.0&&length(key.xy-n[j].xy)+4.0*abs(key.w-n[j].w)<NEAR){{ a+=n[j]*w[j]; part[z]+=w[j]; w[j]=0.0; }} two[z]=a/max(part[z],1e-6); }}
    float f=part[0]/max(part[0]+part[1],1e-6); f=smoothstep(0.5-EDGE,0.5+EDGE,f); vec3 sum=vec3(0.0);
    for(int z=0;z<2;z++){{ float h= z==0?f:1.0-f; if(h>0.002) sum+=by(two[z],x,t,P,C).rgb*h; }} r=sum;
    vec3 g=tr(x); float share=float(dsum)/256.0/float(((int(am_w)+15)/16)*((int(am_h)+15)/16)); float doubt=max(smoothstep(0.15,0.6,g.z*(1.0+4.0*share)),smoothstep(SHARE_LO,SHARE_HI,share));
    if(doubt>0.0){{ vec3 N=at(t<0.5?P:C,t<0.5?x-t*g.xy:x+(1.0-t)*g.xy); r=mix(r,N,doubt); }} }}
  imageStore(out_image,o,vec4(r,1.0)); }}""".replace("SOFT","0.45").replace("NEAR","4.0").replace("EDGE","0.22").replace("SHARE_LO","0.15").replace("SHARE_HI","0.3"))
    return "".join(out)


def _folder() -> Path:
    from . import storage
    return Path(storage.DATA_DIR) / FOLDER


def cache_options() -> dict:
    """mpv options that keep compiled shaders on disk. Every core has them,
    so the hidden run and the player read the same cache."""
    try:
        folder = _folder() / "cache"
        folder.mkdir(parents=True, exist_ok=True)
        return {"gpu_shader_cache": True, "gpu_shader_cache_dir": str(folder)}
    except OSError:
        return {}


def _machine() -> str:
    return os.environ.get("COMPUTERNAME") or "this machine"


def _key() -> str:
    return f"{VERSION}"


def _record() -> dict:
    """What is known about this machine, {} when the shader must be compiled."""
    from . import storage
    record = (storage.load(READY_FILE, {}) or {}).get(_machine()) or {}
    if record.get("key") != _key():
        return {}
    try:
        if not any((_folder() / "cache").iterdir()):
            return {}                   # the cache was cleared: 2.4s again
    except OSError:
        return {}
    return record


def _keep(record):
    from . import storage
    data = storage.load(READY_FILE, {}) or {}
    data[_machine()] = record
    storage.save(READY_FILE, data)


def enabled() -> bool:
    from . import app_settings
    return (os.environ.get("ATOMIC_NO_MOTION") != "1"
            and app_settings.get_smooth_motion() != "off")


def light(kind) -> bool:
    """Whether this title's pictures follow the camera alone."""
    from . import app_settings
    level = app_settings.get_smooth_motion()
    if level == "auto":
        return str(kind or "").strip().lower() != "anime"
    return level == "light"


def ready() -> bool:
    """Whether it can be switched on without a pause."""
    return bool(_record())


def working_size(width, height, screen_height, screen_width=None) -> tuple:
    """The size the shader works at: the video's, or what the screen can show
    of a larger one. By width too: a 3840x1608 film on his 2560x1440 panel was
    worked at 3438 wide and then shown at 2560."""
    width, height = int(width), int(height)
    scale = min(screen_height / height if screen_height else 1.0,
                screen_width / width if screen_width else 1.0)
    if scale < 0.91:
        width, height = round(width * scale), round(height * scale)
    return width & ~1, height & ~1


def plan(width, height, video_fps, display_fps, speed=1.0, screen_height=None,
         screen_width=None):
    """How to play this video here: {rate, step, frame_s, size}, or a string
    saying why it is left as it is."""
    if not width or not height or not video_fps or not display_fps:
        return "the video or the screen has not said its rate"
    speed = max(0.1, float(speed or 1.0))
    if video_fps > MAX_SOURCE_FPS:
        return f"{video_fps:.0f} frames a second already"
    refreshes = display_fps / (video_fps * speed)
    if refreshes < MIN_GAIN:
        return f"{refreshes:.1f} refreshes a frame on this screen"
    record = _record()
    if not record:
        return "the shader is not compiled yet"
    size = working_size(width, height, screen_height, screen_width)
    pixels = size[0] * size[1]
    takes = float(record.get("gpu_ms") or 0.0) * pixels / WARM_PIXELS
    if takes > 1000.0 / display_fps * GPU_SHARE:
        return (f"the GPU would need {takes:.1f}ms of every "
                f"{1000.0 / display_fps:.1f}ms")
    if pixels * display_fps >= _lost_at:
        return "it lost frames here earlier"
    return {"rate": display_fps / speed, "step": 1.0 / refreshes,
            "frame_s": 1.0 / video_fps, "size": size}


# The least work it has been seen to lose frames at. For this run of the app
# only: a game open beside it is the likelier reason, and games are closed.
_lost_at = float("inf")


def too_slow(size, display_fps):
    """It lost frames at this size and rate: not tried again in this run."""
    global _lost_at
    _lost_at = min(_lost_at, size[0] * size[1] * display_fps)


def shader_file(size, step, camera=False) -> str:
    """The shader on disk for this size. The step is only its first value;
    `step_option` moves it while it runs."""
    width, height = size
    path = _folder() / (f"{'camera' if camera else 'motion'}-{VERSION}-"
                        f"{width}x{height}.glsl")
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_suffix(".tmp")
        half.write_text(build(width, height, step, camera=camera), encoding="utf-8",
                        newline="\n")
        os.replace(half, path)
    return str(path)


def step_option(step) -> str:
    return f"am_step={step:.8f}"


_warming = threading.Lock()


def warm(on_done=None):
    """Compile and time the shader in a second copy of the app, once per
    version and machine. Returns at once."""
    if sys.platform != "win32" or not enabled() or ready():
        return
    if not _warming.acquire(blocking=False):
        return

    def run():
        try:
            from . import logs, storage
            command = [sys.executable]
            if not getattr(sys, "frozen", False):
                command.append(str(Path(__file__).resolve().parent.parent
                                   / "main.py"))
            command += [FLAG, str(storage.DATA_DIR)]
            began = time.monotonic()
            code = subprocess.run(
                command, creationflags=0x08000000 | 0x00004000,  # hidden, below normal
                stdin=subprocess.DEVNULL, timeout=90).returncode
            record = _record()
            logs.info(f"motion: shader compiled in {time.monotonic() - began:.1f}s, "
                      f"{record['gpu_ms']:.2f}ms of GPU a refresh at 1080p"
                      if record else f"motion: the shader could not be compiled "
                      f"here (exit {code})")
            if record and on_done is not None:
                on_done()
        except Exception:
            from . import logs
            logs.exception("The motion shader could not be prepared")
        finally:
            _warming.release()

    threading.Thread(target=run, daemon=True, name="motion-warm").start()


# What the hidden run plays: an ordinary picture and an HDR one. Every compiled
# shader carries constants from the video's and the screen's brightness range
# (found 16 December 2026: the same bytecode filed under another name on his
# second monitor), so both are compiled for each screen. Anything else - a
# screen plugged in later - compiles when it is met, in 0.8s.
CARDS = ("av://lavfi:testsrc2=s=1920x1080:r=24",
         "av://lavfi:testsrc2=s=1920x1080:r=24,format=yuv420p10,"
         "setparams=color_primaries=bt2020:color_trc=smpte2084:"
         "colorspace=bt2020nc")


def warm_main(data_dir) -> int:
    """The second copy (main.py's --motion-warm branch): no Qt, windows
    nobody sees, a test card for a video."""
    import ctypes
    from ctypes import wintypes
    from . import storage, video_backend
    storage.DATA_DIR = Path(data_dir)
    video_backend._load()
    import mpv
    user = ctypes.WinDLL("user32")
    user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    user.CreateWindowExW.restype = ctypes.c_void_p
    user.CreateWindowExW.argtypes = (
        [ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4)
    screens = []
    visit = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)

    def seen(_monitor, _dc, rect, _data):
        screens.append((rect.contents.left, rect.contents.top))
        return 1

    user.EnumDisplayMonitors(None, None, visit(seen), None)
    message = wintypes.MSG()

    def wait(seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            while user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                user.DispatchMessageW(ctypes.byref(message))
            time.sleep(0.01)

    options = {key: value for key, value in video_backend.default_options().items()
               if key in ("gpu_context", "gpu_shader_cache",
                          "gpu_shader_cache_dir", "target_colorspace_hint")}
    taken = []
    for left, top in screens or [(0, 0)]:
        # WS_POPUP, NOACTIVATE | TOOLWINDOW, and never shown.
        window = user.CreateWindowExW(0x08000080, "Static", "", 0x80000000,
                                      left, top, 1920, 1080, None, None, None, None)
        handle = mpv.MPV(wid=str(int(window)), ao="null", ytdl=False,
                         video_sync="display-resample", **options)
        try:
            handle["vf"] = f"@{LABEL}:fps=240"
            for card, camera in [(c, light_) for light_ in (False, True) for c in CARDS]:
                handle["glsl-shaders"] = shader_file((1920, 1080), 0.1, camera)
                handle.play(card)
                wait(0.5)
                for _ in range(40):
                    wait(0.25)
                    try:
                        passes = [p for p in handle.vo_passes["fresh"]
                                  if "atomic motion" in p["desc"]]
                        if passes and (handle.time_pos or 0) > 1.0:
                            taken.append(sum(p["avg"] for p in passes) / 1e6)
                            break
                    except Exception:
                        continue
        finally:
            handle.terminate()
    if not taken:
        return 1
    _keep({"key": _key(), "gpu_ms": round(max(taken), 3),
           "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    return 0
