"""In-between pictures, so a camera move moves at the screen's rate.

The owner, 16 December 2026, the day after scrolling subtitles were fixed
(helpers/moving_text): "now I want you to solve the video itself smoothness
issue", naming Attack on Titan S01E02 at 5:25-5:28 and the credits of Tatsuki
Fujimoto 17-26 S01E02 at 16:55-17:00. Both files were measured frame by frame
and neither is uneven: a pan of 24-28 pixels a frame that changes by under half
a pixel from one to the next, and credits at 6.21 every time. What he sees is
the text's fault again: a picture that stands still for 42ms and then jumps 35
pixels of his panel. Text could be drawn again at every refresh; a picture has
no in-between positions to draw, so they are made here.

**Not mpv's own interpolation**, which blends two frames and is the ghosting he
had removed ("useless!", 27 August 2026), and not SVP, which wants another
application installed. This is one GPU shader: it keeps the last two frames,
finds how the camera moved between them, and draws the whole picture where it
would be at this refresh.

**The picture moves whole or not at all.** A first version ("Full") found how
every part of it moved and carried each on its own. It scored 45dB on the pan
and 50 on the credits against frames held back, he called it perfect on anime,
and it was removed on 16 December 2026 at his word: "it is ruining everything".
Moving a person apart from what is behind them invents the strip between the
two, and each way of doing it was seen on The Hobbit in one evening: a blurred
band, stairs along a hat, holes in it, and a sheet that bent instead of
tearing but drew the background beside an outline 1.1px the wrong way 24 times a
second, over 2px on 11% of a band that was a fifth of the picture. None of that last
one showed in a still. With it off he saw nothing wrong. Do not bring it back.

So nothing here is ever cut or bent. Where one motion does not account for the
picture (a person fills it, or the camera follows one: FIT, HURT) the film's own
frames are shown: 1,159 of 1,180 pictures in the three scenes he sent, while a
pan and a line of credits glide at every refresh and never step backwards.
People keep the 24 steps they were filmed at, which also answers "why is the
speed looks like 1.15x ???????": the clock was exact (1.0000x over 22s), and
people who glide look hurried.

**A credit roll is two frames mixed, and a run is not let go on one frame's
noise** (19 December 2026, "sometimes I feel like it speeds up the scene, also
... a flicker especially on the ending credits like the Handyman Saitou"). The
flicker was the switch from one frame to the next at the middle of each one,
where a line of text changed shape at once (the draw pass says how much), and a
carry that dipped for one frame when sparse credits blipped across FIT or HURT:
the text glided short and jumped the rest. Over his ED's minute that was 282
jolts; it is 16, 12 of them the renderer's first second. The speed was measured
and is not the clock: his log holds display-resample at vsync-ratio 1.0 on every
file, and over E01's 34,093 frames no carried glide moved faster than the film
around it (none over 1.5x its pace). What did change pace was the carry coming
and going, steps to a glide and back - 8.6 times a minute on E01, 3.8 now.

**A rigid move is let through on whether it reproduces the frame, not only on
a vote** (20 December 2026: "in 12:10 to 12:12 there was an animation that
seemed really stuttering while moving, and this happens a lot more than you
think", I Parry Everything S01E03 on the AMZN WEB-DL). The file was even: 24
distinct frames a second, timestamps 41/42ms, one camera tilt of 30.0-30.6px a
frame easing to 4.8px, the two halves of the picture within 0.1px of each
other. The camera was found to the same 0.3px. It was refused anyway: FIT counts
block vectors that agree with the camera, the search gets noisier as the camera
gets faster, and fits read 0.62-0.78 against 0.85, so for 2.2s of the tilt the
screen held each frame 9 refreshes and jumped 30px on the tenth, 52 times. The
fast moves are the ones that judder worst, and they were the ones it let go.
Now the earlier frame is moved by the camera and laid on the later one; where
that matches 95% of the detail and standing still would have matched next to
none of it better (SHOWN, STILL_BETTER), the picture is carried whichever way
the vote went. On the tilt: 656 of 673 refreshes move, the largest step 4.1px.
Over a minute each of four episodes, every picture the vote carried is still
carried and 2.6-20x as many moving-camera pictures are; frames held back and
remade score 42.4 -> 48.3dB (E03), 39.3 -> 43.1 (E01), 43.8 -> 44.8 (Silicon
Valley S06) where the two differ. A person pasted over a 20px pan, held still or
walking the other way, is refused down to 5% of the picture; walking with it, the
picture is rigid and is carried.

**Matched within a pixel or two, not exactly** (21 December 2026, "on 12:51 to
12:54 there is a stutter happens twice"). That shot tilts over a town whose
clouds, castle and trees move up to 0.9px a frame apart; the exact match read
0.87-0.91 and the carry fell to 0.09 and 0.36 twice, steps of up to 4.9px among
refreshes that move under one. Each place may now be found within 0.5px plus 2%
of the motion of where the camera puts it: the carry holds at 0.98-1.00 through
both, the largest step in the shot is 1.0px, and the pasted person is refused as
before - his own motion is tens of pixels, not one.

**A title over a moving camera stays where it is printed** (21 December 2026,
I Left My A-Rank Party E01 5:20 and 22:26, E02 16:40: "when the text appeared
the whole scene flickered"). The title was carried with the town and snapped
back every frame, and counted against the camera until the tilt was let go.
A still layer is found once a frame and kept in place, and the camera is
decided without it - see "a still thing is kept still" below. And a camera
that keeps its track is no longer let go on one frame where the drawings on
it change ("a dip is not a refusal"). The same evening, E01 5:24-5:27: a pan
whose layers go 12-18px a frame was refused for not matching within a pixel;
a layer off the camera by under a quarter of its motion now counts ("and within
a share of the camera's own motion"), glides with the rest and is set right by
its difference once a frame, instead of stepping its whole 18px.

**A website shows the same 24 frames.** The scene is 24 pictures a second
wherever it plays; a browser holds each for 10 refreshes of a 240Hz panel as
mpv does under display-resample (counted on this panel, 4 September 2026:
0.2-1.0% of frames uneven). Nothing in the player made this scene step; what
was wrong is that the shader that exists to take the steps away gave up on it.

The search is anchored on the pixels of a real frame, both ways; matching
outwards from the middle let a vector jump clean over a line of credits, black
on both sides being a perfect match.

**It shows one source frame late**, since a frame cannot be moved towards one
that has not arrived: the sound and the subtitles are moved by the same 42ms
(`frame_s`). A fansub sign that follows the picture frame by frame still steps
24 times a second over a picture that no longer does.

**Compiled out of sight.** The first use used to cost 2.4s of D3D compiling, a
frozen picture. Loops are kept as loops, and mpv's shader cache keeps the result
on disk. Sizes and rates are parameters rather than text, so one compile serves
every video. `warm` runs it in a second copy of the app on windows that are
never shown, and times the GPU while it is there: 0.3ms of a 4.17ms refresh on
his RTX 5070 Ti at 1080p (21 December 2026, with nothing else on the GPU:
version 9 0.37-0.48ms, version 10 with the still layer 0.51-0.63ms; runs move
by 0.1ms, and a reading taken beside a running ffmpeg bench said 0.86). A machine that cannot keep up
is left playing as it did before."""

import hashlib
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
# Bumped with any change to the shader. It is no longer the only guard: the
# shader's own text is fingerprinted into the file name and the compile record
# (`_digest`), so a change made without the bump still reaches the player.
VERSION = 11
# The picture is carried only where the camera's motion accounts for this share
# of its detail (from none to all of it between the two), and almost nothing in
# it would be moved worse than the film moves it.
FIT = (0.7, 0.85)
HURT = (0.01, 0.04)
# Or where moving the earlier frame by that motion reproduces the later one
# over this share of its detail, and standing still would have reproduced
# almost none of it better (see "does the motion reproduce the frame").
SHOWN = (0.90, 0.95)
STILL_BETTER = (0.03, 0.06)
# A part off the camera's motion by up to this share of that motion still
# counts as reproduced: layers of one pan at different depths (see "and within
# a share of the camera's own motion").
PARALLAX = 0.25
# A run whose camera keeps its track rides out this many refused frames in a
# row before it is let go (see "a dip is not a refusal").
HOLD = 3
# A still thing's edge (see "a still thing is kept still"): a 3x3 spanning
# STAY_EDGE of luma whose pattern is the same in both frames where it stands -
# correlation over STAY_CORR, each frame's spread over STAY_SD, whatever its
# brightness did, so a title fading in counts - and beats by STAY_BEAT the match
# along the camera's way. Its flat inside, a pixel within STAY_REACH of such an
# edge that changed by under STAY_OWN, is the still thing too.
STAY_EDGE = 0.08
STAY_SD = 0.03
STAY_CORR = 0.9
STAY_BEAT = 0.15
STAY_OWN = 0.06
STAY_REACH = 4
# ... and its 3x3 changes by STAY_ALONG[1] of its spread somewhere along
# STAY_ALONG[0] pixels of the camera's way (see "and it changes along the
# camera's way").
STAY_ALONG = (2.0, 0.35)
# ... and, where this place's own block search found a motion of at least this
# many pixels that is also this far from the camera's, it matches better
# standing still than at that motion too.
STAY_LOCAL_MIN = 3.0
# A 3x3 the same in both frames to this much luma at every pixel is a still
# thing on its own word: a printed title is, a mesh that lined up by accident
# is not quite (asked of the title too, 1.0% of its letters were lost).
STAY_EXACT = 0.02
# Above this share of the detail the still layer is the picture, not a thing on
# it, and the camera is decided as it was before there was one.
STILL_SHARE = 0.4
# **Motion blur** (the third choice in Settings > Watching): the film's own
# frames, each smeared along the camera's motion while it moves, by this share
# of the motion between two frames - a film camera's 180-degree shutter - over
# at most BLUR_TAPS samples. See "the film's frames, blurred where it moves".
SHUTTER = 0.5
BLUR_TAPS = 24
# Film, anime and television. 50 and 60 a second already move.
MAX_SOURCE_FPS = 31.0
# A screen under this many refreshes a source frame has little to show.
MIN_GAIN = 1.8
# The share of a refresh the shader may take, off the hidden run's timing. The
# same GPU is also scaling the video, the app's own windows and the desktop.
GPU_SHARE = 0.6
WARM_PIXELS = 1920 * 1080


# **Loops are kept as loops.** D3D's compiler unrolls them otherwise, and that
# was most of the compile: 2,360ms -> 719ms told not to, with the same GPU time.
LOOPS = "#extension GL_EXT_control_flow_attributes : enable\n"
_LOOP = re.compile(r"\bfor\(")


_SAMPLE = """vec4 w4(float f){ float f2=f*f,f3=f2*f; return vec4(-0.5*f3+f2-0.5*f,1.5*f3-2.5*f2+1.0,-1.5*f3+2.0*f2+0.5*f,0.5*f3-0.5*f2); }
vec3 at(uint i, vec2 q, out vec3 lo, out vec3 hi){ q-=0.5; vec2 b=floor(q), f=q-b; ivec2 o=ivec2(b);
  vec4 x=w4(f.x), y=w4(f.y); vec3 s=vec3(0.0); lo=vec3(9.0); hi=vec3(-9.0);
  for(int j=0;j<4;j++)for(int k=0;k<4;k++){ vec3 c=fr(i,o+ivec2(k-1,j-1)).rgb; s+=c*x[k]*y[j]; if(j>0&&j<3&&k>0&&k<3){lo=min(lo,c);hi=max(hi,c);} }
  return clamp(s,lo,hi); }
"""
_CAM = """//!BUFFER CAM
//!VAR vec4 ca
//!VAR vec4 cb
//!VAR float carry
//!VAR float fits
//!VAR float hurts
//!VAR uint good
//!VAR uint held
//!VAR uint x0
//!VAR uint y0
//!VAR uint x1
//!VAR uint y1
//!STORAGE

"""


# **A still thing is kept still** (21 December 2026). Three reports from one
# evening, all I Left My A-Rank Party: "the text in Japanese is flickering on
# 5:20 to 5:22" (E01, the title 冒険都市 フィニス printed over a tilt across the
# city), "on 22:26 to 22:28 when the text appeared the whole scene flickered"
# (E01's ED, staff names coming in over a tilt) and the same at E02 16:40-16:45
# (オルダン湖畔森林 over a tilt above the lake). Two faults, measured on his own
# files through ffmpeg's libplacebo:
# - The whole picture was carried, the title with it: half a frame it slid
#   with the town, then it was back where it was printed. 18.7% of the title's
#   pixels were over 25 levels off across its steady second (p95 34.8%), 24
#   times a second.
# - The title counted against the camera: on E01 the carry sat at 0.55-0.70 for
#   all of it (the town glided part of the way and jumped the rest), and on the
#   ED and E02 the tilt was let go outright when the text came in - 2.6s of the
#   lake in 24 steps, which is "the whole scene".
# Now, once a frame, the passes below find the still layer: an edge the same
# in both frames where it stands and not where the camera would put it, and
# the flat inside of one. There the two frames are mixed in place (a fade is
# that, too), wherever the camera says; beside it the background is taken from
# the frame the still thing does not cover; and the camera's decision leaves it
# out ("the still thing is the draw's"). After, same files: the title 0.1% off
# (p95 0.5%), its fade-in 30% -> 5% of the text outside both frames' values, the
# carry 1.0 through all three, and the ED's names steady over the chest 2.6% ->
# 0.0%. This moves no part apart from the rest: nothing is given a motion of
# its own, a still thing is left exactly where the film has it.
#
# Measured on the way, so it is not tried again: a test asked only where the
# two carried frames disagreed missed the letters' insides and the rows of 冒
# that a 6px tilt carries onto the next stroke, and drew the title in stripes;
# at half size the outline's outer ring, which touches the moving town, was
# never found; and "the same in both frames" alone took every line along a
# tilt's way (the characters' vertical lines on the ED), which pushed the layer
# past STILL_SHARE. What is not answered: names fading in over a character who
# moves - for the 0.3s they are faint, a few glyphs over the armour on the ED
# smear at the middle of a frame, because nothing local tells them from it.
def _camera(p, LOAD, W, H, W2, H2, blur=False):
    """The passes that find how the camera moved, and whether carrying
    the whole picture that way would serve every part of it, and draw it."""
    # The camera here is the last pair's (this pair's is found after): it is
    # only asked which way a still thing would have had to go.
    p("still places",["F0","F1","M1","CAM","ST"],W,H,"SS",1,LOAD+"""void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); uint P=1u-cur, C=cur; vec2 S=vec2(am_w,am_h);
  vec3 z=vec3(1.0,(vec2(o)+0.5-0.5*S)/(0.5*max(S.x,S.y))); vec2 mf=vec2(dot(ca.xyz,z),dot(cb.xyz,z)); ivec2 m=ivec2(round(mf));
  ivec2 w=ivec2(round(mf/max(length(mf),1e-3)*STAY_ALONG_PX));
  vec2 vl=M1_tex((vec2(o)+0.5)/S).xy; ivec2 ml=ivec2(round(vl));
  float lo=9.0, hi=-9.0, dx=0.0; vec3 s1=vec3(0.0), s2=vec3(0.0); float sab=0.0, smb=0.0, along=0.0, sl_=0.0, sll=0.0, slb=0.0;
  for(int j=0;j<9;j++){ ivec2 t=o+ivec2(j%3-1,j/3-1); float a=fr(P,t).a, b=fr(C,t).a, c=fr(P,t-m).a, d=fr(P,t-ml).a; lo=min(lo,min(a,b)); hi=max(hi,max(a,b));
    s1+=vec3(a,b,c); s2+=vec3(a*a,b*b,c*c); sab+=a*b; smb+=c*b; along=max(along,abs(a-fr(P,t+w).a)); dx=max(dx,abs(a-b)); sl_+=d; sll+=d*d; slb+=d*b; }
  vec3 v=max(s2/9.0-s1*s1/81.0,vec3(0.0)); float cs=(sab/9.0-s1.x*s1.y/81.0)/sqrt(max(v.x*v.y,1e-10)), cm=(smb/9.0-s1.z*s1.y/81.0)/sqrt(max(v.z*v.y,1e-10));
  float vd=max(sll/9.0-sl_*sl_/81.0,0.0), cl=(slb/9.0-sl_*s1.y/81.0)/sqrt(max(vd*v.y,1e-10));
  // The same pattern in both frames where it stands - brighter, darker or
  // neither - and plainly not where the camera would have put it: an edge
  // along the camera's way is the same in both frames too, and is the camera's.
  // **And it changes along the camera's way** (21 December 2026, his picture
  // of 5:25: the ship's rigging drawn in dashes). That ship goes 18px a frame,
  // the camera - fixed on the background - 15, so neither carried nor still is
  // right for it; and its rungs, short lines along a level pan, are nearly the
  // same in both frames where they stand. They were called still and drawn in
  // place between carried neighbours. A pattern that does not change along the
  // way of the motion says nothing about whether it moved, whatever it matches.
  // **And not where this place's own search put it** (the same picture): the
  // rigging is a mesh, and a mesh that moves by a multiple of its spacing is
  // the same where it stands - no test of one place can see through that. The
  // block search can: it found the ship's 18px there. So where it found a
  // motion, standing still must beat that too; around a title it finds the
  // title standing still, and there is nothing to beat - give or take the
  // search's own pixel or two, at which a thick stroke still matches itself
  // (asked from 1px, the title lost 2% of its letters: 0.1% -> 2.1% off), or
  // the camera's own motion, which the test above has already asked about
  // (asked wherever the search found 3px or more, still 1.0% off).
  // A pattern along the way is not refused, only not taken on its own word:
  // like a flat inside, it joins a still thing whose edges are found near it
  // (alone, the top edge of フ along the pan was carried and its corner notched).
  bool like= hi-lo>STAY_EDGE&&v.x>STAY_SD*STAY_SD&&v.y>STAY_SD*STAY_SD&&cs>STAY_CORR&&cs>cm+STAY_BEAT&&(dx<STAY_EXACT||length(vl)<STAY_LOCAL_MIN||length(vl-mf)<STAY_LOCAL_MIN||cs>cl+STAY_BEAT);
  bool kept= like&&along>STAY_ALONG*(hi-lo);
  float own=abs(fr(P,o).a-fr(C,o).a);
  imageStore(out_image,o,vec4(kept?1.0:(like||own<STAY_OWN?0.5:0.0))); }""".replace("STAY_EDGE",str(STAY_EDGE)).replace("STAY_SD",str(STAY_SD)).replace("STAY_CORR",str(STAY_CORR)).replace("STAY_OWN",str(STAY_OWN)).replace("STAY_BEAT",str(STAY_BEAT)).replace("STAY_LOCAL_MIN",str(STAY_LOCAL_MIN)).replace("STAY_EXACT",str(STAY_EXACT)).replace("STAY_ALONG_PX",str(STAY_ALONG[0])).replace("STAY_ALONG",str(STAY_ALONG[1])))
    # **Still in this pair of frames and the last** (the same picture, after
    # the two tests above): a moving mesh still lines up with itself here and
    # there, by accident - at another place each frame as the ship goes. A
    # title is still frame after frame. So an edge counts only if it was one
    # within a pixel of here in the pair before (STP, written below); a title
    # fading in loses its first, faintest frame. (No `break` or early `return`
    # in these loops: D3D's compiler refuses what SPIRV-Cross makes of a break
    # out of the nested loop - "cannot use casts on l-values" - and the shader
    # then never ran on his machine, while Vulkan's compiler took it.)
    p("the still thing",["SS","STL","STP","ST"],(W+7)//8,(H+7)//8,"NIL7",1,f"""bool was(ivec2 q){{ ivec2 m=imageSize(STP)-1; float b=0.0; for(int j=0;j<9;j++) b=max(b,imageLoad(STP,clamp(q+ivec2(j%3-1,j/3-1),ivec2(0),m)).r); return b>0.5; }}
void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); if(o.x>=int(SS_size.x)||o.y>=int(SS_size.y)) return;
  float s=SS_tex((vec2(o)+0.5)*SS_pt).r, v= s>0.75&&was(o)?1.0:0.0;
  if(s>0.25&&v==0.0) for(int y=-{STAY_REACH};y<={STAY_REACH};y+=2)for(int x=-{STAY_REACH};x<={STAY_REACH};x+=2) if(v==0.0&&SS_tex((vec2(o)+0.5+vec2(x,y))*SS_pt).r>0.75&&was(o+ivec2(x,y))) v=1.0;
  imageStore(STL,o,vec4(v)); }}""","1 1 8 8")
    p("for the next frame",["SS","STP","ST"],(W+7)//8,(H+7)//8,"NIL8",1,"""void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); if(o.x>=int(SS_size.x)||o.y>=int(SS_size.y)) return;
  imageStore(STP,o,vec4(SS_tex((vec2(o)+0.5)*SS_pt).r>0.75?1.0:0.0)); }""","1 1 8 8")
    # Black bars do not move with the picture.
    p("where the picture is",["NIL7","NIL8","L1","CAM","ST"],1,1,"NIL4",1,"void hook(){ if(isnew==1u){ x0=99999u; y0=99999u; x1=0u; y1=0u; } imageStore(out_image,ivec2(0),vec4(0.0)); }","1 1")
    p("its edges",["NIL4","L1","CAM","ST"],(W2+7)//8,(H2+7)//8,"NIL5",1,"""void hook(){ if(isnew==0u) return; uvec2 o=gl_GlobalInvocationID.xy; if(o.x>=uint(L1_size.x)||o.y>=uint(L1_size.y)) return; vec2 l=L1_tex((vec2(o)+0.5)*L1_pt).rg;
  if(max(l.x,l.y)>0.03){ if(o.x<x0) atomicMin(x0,o.x); if(o.y<y0) atomicMin(y0,o.y); if(o.x>x1) atomicMax(x1,o.x); if(o.y>y1) atomicMax(y1,o.y); } }""","1 1 8 8")
    # One motion for the whole picture: a slide with a zoom and a turn in it,
    # fitted to 3,072 places by what most of the detail does. Ten rounds, each
    # listening less to whatever disagrees.
    p("the camera",["NIL5","M1","L1","STL","CAM","ST"],16,16,"NIL6",1,"""shared float part[3072]; shared float all_[12]; shared vec3 mx, my; shared float pshown, pstill;
vec2 model(vec2 z){ vec3 k=vec3(1.0,z); return vec2(dot(mx,k),dot(my,k)); }
float stl(vec2 q){ return imageLoad(STL,clamp(ivec2(q),ivec2(0),imageSize(STL)-1)).r; }
void hook(){ uint me=gl_LocalInvocationIndex; vec2 S=vec2(am_w,am_h), R=vec2(0.5*max(S.x,S.y)); vec2 at_[12]; vec2 v[12]; float w[12]; float seen_[12]; float sl[12];
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(hi.x<=lo.x){ lo=vec2(0.0); hi=S; }
  for(int i=0;i<12;i++){ uint n=me+uint(i)*256u; vec2 q=(lo+(vec2(n%64u,n/64u)+0.5)/vec2(64.0,48.0)*(hi-lo))/S; q=(floor(q*M1_size)+0.5)*M1_pt; vec4 m=M1_tex(q); bool back=(n/64u+n)%2u==1u;
    vec2 u= back?m.zw:m.xy; vec2 to=q+(back?-u:u)/S; vec4 o=M1_tex(to); bool off=any(lessThan(to*S,lo))||any(greaterThan(to*S,hi)); float gap=length((back?o.xy:o.zw)-u);
    vec2 a=L1_tex(q+vec2(-2.0,-1.0)*L1_pt).rg,b=L1_tex(q+vec2(1.0,-2.0)*L1_pt).rg,c=L1_tex(q+vec2(2.0,1.0)*L1_pt).rg,e=L1_tex(q+vec2(-1.0,2.0)*L1_pt).rg; vec2 t=max(max(a,b),max(c,e))-min(min(a,b),min(c,e));
    seen_[i]=off?0.0:smoothstep(0.015,0.08,back?t.y:t.x); w[i]=seen_[i]*(1.0-smoothstep(1.0,2.0+0.04*length(u),gap)); v[i]=u; at_[i]=((q*S+(back?-0.5:0.5)*u)-0.5*S)/R;
    vec2 qc=q*S, qf=qc+u*(back?-1.0:1.0); sl[i]=0.0; for(int j=0;j<5;j++){ vec2 h=vec2(j==1?-4.0:(j==2?4.0:0.0),j==3?-4.0:(j==4?4.0:0.0)); sl[i]=max(sl[i],max(stl(qc+h),stl(qf+h))); } }
  // (A place counts as the still thing's if any pixel it is judged by is:
  // with the centre alone, the names' edges still read as "not reproduced"
  // from the places beside them, shown 0.86-0.90.)
  // **The still thing is the draw's, not the camera's** (21 December 2026). A
  // title or a block of credits the draw keeps where the film has it is no
  // reason to refuse the camera, and no part of finding it: those places are
  // left out of the fit and of every share below. Measured on the ED of the
  // same episode, 22:26.9: a block of names coming in over a tilt was 10-22%
  // of the detail, hurts rose 0.04 -> 0.22, and the tilt was let go for the
  // rest of the shot - "the whole scene flickered". Only while the still layer
  // is under STILL_SHARE of the detail: a person walking over a background that
  // stands still is the background's case, decided as it always was.
  { float a=0.0, b=0.0; for(int i=0;i<12;i++){ a+=seen_[i]; b+=seen_[i]*sl[i]; } part[me*2u]=a; part[me*2u+1u]=b;
  barrier(); if(me<2u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*2u+me]; all_[me]=t; }
  barrier(); bool drop= all_[1]<STILL_SHARE_N*all_[0];
  for(int i=0;i<12;i++){ if(drop){ seen_[i]*=1.0-sl[i]; w[i]*=1.0-sl[i]; } else sl[i]=0.0; }
  barrier(); }
  float wide=1e6;
  for(int k=0;k<11;k++){
    float s[12]; for(int j=0;j<12;j++) s[j]=0.0;
    for(int i=0;i<12;i++){ float g=w[i]; if(k>0){ vec2 d=v[i]-model(at_[i]); float h=1.0+dot(d,d)/(wide*wide); g/=h*h; } vec3 z=vec3(1.0,at_[i]);
      s[0]+=g; s[1]+=g*z.y; s[2]+=g*z.z; s[3]+=g*z.y*z.y; s[4]+=g*z.y*z.z; s[5]+=g*z.z*z.z; s[6]+=g*v[i].x; s[7]+=g*v[i].x*z.y; s[8]+=g*v[i].x*z.z; s[9]+=g*v[i].y; s[10]+=g*v[i].y*z.y; s[11]+=g*v[i].y*z.z; }
    for(int j=0;j<12;j++) part[me*12u+uint(j)]=s[j];
    barrier(); if(me<12u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*12u+me]; all_[me]=t; }
    barrier(); if(me==0u){ float e=1e-4+0.01*all_[0]; mat3 A=mat3(all_[0]+1e-4,all_[1],all_[2],all_[1],all_[3]+e,all_[4],all_[2],all_[4],all_[5]+e); mat3 I=inverse(A); mx=I*vec3(all_[6],all_[7],all_[8]); my=I*vec3(all_[9],all_[10],all_[11]); }
    barrier(); wide= k==0?24.0:max(0.75,wide*0.65); }
  // **Does the motion reproduce the frame?** (20 December 2026.) The vote
  // below counts block vectors that agree with the camera, and they get
  // noisier as the camera gets faster: I Parry Everything S01E03 12:10-12:13
  // is one rigid tilt of 30.0-30.6px a frame, the camera found to 0.3px of the
  // file's own (30.1-30.4), and fits read 0.62-0.78 against FIT_HI 0.85 - so
  // 2.2s of it were the film's 24 steps of 30px, the stutter he saw. Here the
  // earlier frame is moved by the camera and laid on the later one: 0.95-0.96
  // of the detail lands within a fraction of its own contrast, and standing
  // still would have matched 0.2-0.5% of it better. A person walking against
  // the camera is detail it does not reproduce, so this cannot carry what the
  // vote refused for that reason.
  { float n=0.0, shown=0.0, still=0.0;
  for(int i=0;i<12;i++){ vec2 mid=at_[i]*R+0.5*S, mv=model(at_[i]), e=mid-0.5*mv, l=mid+0.5*mv;
    if(sl[i]>0.5||any(lessThan(min(e,l),lo+6.0))||any(greaterThan(max(e,l),hi-6.0))) continue;
    // Within a pixel or two of where the camera puts it, and more the faster it
    // goes: 12:51-12:54 of the same episode is a tilt over a town whose clouds,
    // castle and trees move at speeds up to 0.9px a frame apart, and asking for
    // the exact place read 0.87-0.91 there - two let-gos, twice a 25px step.
    // Carried, a part a pixel off is a pixel soft at the half-way picture.
    // **And within a share of the camera's own motion** (21 December 2026, "the
    // smooth does not work on scenes like ep 1 5:24 to 5:27"): a pan across a
    // harbour whose ship and bridge go 18px a frame and the trees and castle
    // behind them 12-14. Asked for within a pixel, 82-91% was reproduced for
    // the whole shot and it played in the film's 24 steps of 14-18px. Carried
    // whole, a layer 4px off the camera glides and is set right by its 4px
    // once a frame - every part closer to where it belongs than the film puts
    // it. So two further rings, out to PARALLAX of the motion; a figure
    // walking against the camera, or held still while it pans, is off by more
    // than all of its motion and is refused as before. After: the shot carried
    // for 93% of it (0% before), the ship set right by 4-5px once a frame;
    // frames held back and remade 25.4 -> 33.7dB there, and 29.7 -> 32.3,
    // 36.3 -> 38.8, 40.3 -> 43.1, 37.8 -> 42.0 on the evening's other four
    // scenes; A-Rank E02 8:20 and Silicon Valley S06E01 10:00 unchanged.
    float dm=9.0, d0=0.0, a0=9.0, a1=-9.0, g=0.5+0.02*length(mv), g2=max(2.0*g,PARALLAX_K*length(mv));
    // The wider rings only for a place the first did not reproduce: on a rigid
    // pan that is almost none, and this pass is one workgroup, so every search
    // position is paid in sequence (1.37ms a refresh at 1080p asking all 25).
    for(int j=0;j<25;j++){ if(j==9&&0.2*dm<0.01+0.15*(a1-a0)) break; int jj= j<9?j:(j-9)%8; jj+= jj>=4&&j>=9?1:0; vec2 h=vec2(jj%3-1,jj/3-1)*(j<9?g:(j<17?0.5*(g+g2):g2)); float d=0.0;
      for(int k=0;k<5;k++){ vec2 o=vec2(k==1?-4.0:(k==2?4.0:0.0),k==3?-4.0:(k==4?4.0:0.0));
        float a=L1_tex((e+o)/S).r, b=L1_tex((l+h+o)/S).g; d+=abs(a-b);
        if(j==4){ d0+=abs(L1_tex((mid+o)/S).r-L1_tex((mid+o)/S).g); a0=min(a0,min(a,b)); a1=max(a1,max(a,b)); } }
      dm=min(dm,d); }
    dm*=0.2; d0*=0.2; float r=a1-a0, k=smoothstep(0.015,0.08,r);
    n+=k; shown+=k*float(dm<0.01+0.15*r); still+=k*float(d0<0.5*dm&&dm>0.02+0.15*r); }
  part[me*3u]=n; part[me*3u+1u]=shown; part[me*3u+2u]=still;
  barrier(); if(me<3u){ float t=0.0; for(uint j=0u;j<256u;j++) t+=part[j*3u+me]; all_[me]=t; }
  barrier(); if(me==0u){ float t=max(all_[0],1e-3); pshown= all_[0]<4.0?0.0:all_[1]/t; pstill=all_[2]/t; }
  barrier(); }
  // Who is served by it, and who would be better left where the film has them.
  float s0=0.0, s1=0.0, s2=0.0; for(int i=0;i<12;i++){ float d=length(v[i]-model(at_[i])), l=length(v[i]); s0+=seen_[i]; s1+=w[i]*(1.0-smoothstep(0.75+0.02*l,1.5+0.05*l,d)); s2+=w[i]*smoothstep(0.5,1.5,d-l); }
  part[me*3u]=s0; part[me*3u+1u]=s1; part[me*3u+2u]=s2;
  barrier(); if(me<3u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*3u+me]; all_[me]=t; }
  barrier(); if(me==0u&&isnew==1u){ vec3 qa=ca.xyz, qb=cb.xyz; float qf=fits, qh=hurts; ca=vec4(mx,0.0); cb=vec4(my,0.0); float n=max(all_[0],1e-3); fits=all_[1]/n; hurts=all_[2]/n;
    // A carried run whose camera moves as it did a frame ago is judged by the
    // better of this frame and the last, on the same bars. Sparse credits
    // blip across them for one frame (fits 0.79-0.83, hurts 0.016-0.023 on
    // Handyman Saitou's ED, the roll at 10.3px every frame), and each blip
    // was a carry of 0.58-0.78: the text glided short and jumped the rest
    // mid-frame, 51 times in a minute. A person coming in is let go one
    // frame later at most.
    float moved=0.0, gap_=0.0; for(int i=0;i<4;i++){ vec3 k=vec3(1.0,i%2==0?-1.0:1.0,i<2?-0.5:0.5); vec2 now=model(k.yz); moved=max(moved,length(now)); gap_=max(gap_,length(now-vec2(dot(qa,k),dot(qb,k)))); }
    bool run= good==12u&&carry>0.99&&gap_<0.5+0.03*moved;
    float want= all_[0]<4.0||seen<2u?0.0:max(smoothstep(FIT_LO,FIT_HI,run?max(fits,qf):fits)*(1.0-smoothstep(HURT_LO,HURT_HI,run?min(hurts,qh):hurts)),
      smoothstep(SHOWN_LO,SHOWN_HI,pshown)*(1.0-smoothstep(STILL_LO,STILL_HI,pstill)));
    // **A dip is not a refusal** (21 December 2026, "the scene from 10:07 to
    // 10:11 the scene flickered when she drew her sword", I Left My A-Rank
    // Party S01E01, Judas). The camera pans -12px every frame from 10:06 to
    // 10:12 without a break; the characters in it are drawn on twos, and on
    // each frame where a drawing changes the share the motion reproduces fell
    // to 0.83-0.93 (and the still share rose to 3-4%), every other frame. One
    // such frame let go, the half second below followed, and the pan stepped
    // 12px at a time for 0.7s between two glides. While the camera keeps its
    // track, up to HOLD refused frames in a row are carried through; a person
    // coming in is let go HOLD frames later at most.
    if(run&&want<carry&&held<HOLD_N){ held+=1u; want=carry; } else if(want>=carry) held=0u;
    // Let go in the middle of a shot, it stays let go until half a second has
    // been right: coming and going is worse than either. A new shot starts fresh.
    if(float(csum)/4096.0/max(float(ccnt),1.0)>0.045){ good=12u; want=0.0; } else good= want>0.0?min(good+1u,12u):0u;
    // Under half a pixel a frame there is nothing to see, and a still shot is
    // left perfectly still.
    float far=0.0; for(int i=0;i<4;i++) far=max(far,length(model(vec2(i%2==0?-1.0:1.0,i<2?-0.5:0.5)))); want*=smoothstep(0.3,0.6,far);
    carry= good<12u?min(want,carry):(want<carry?want:min(want,carry+0.25)); }
  imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(0.0)); }""".replace("FIT_LO",str(FIT[0])).replace("FIT_HI",str(FIT[1])).replace("HURT_LO",str(HURT[0])).replace("HURT_HI",str(HURT[1])).replace("SHOWN_LO",str(SHOWN[0])).replace("SHOWN_HI",str(SHOWN[1])).replace("STILL_LO",str(STILL_BETTER[0])).replace("STILL_HI",str(STILL_BETTER[1])).replace("HOLD_N",f"{HOLD}u").replace("STILL_SHARE_N",str(STILL_SHARE)).replace("PARALLAX_K",str(PARALLAX)),"16 16")
    # Both frames are carried to the same moment and mixed by how far along it
    # is; the one of less weight is first held to what the other has within a
    # pixel, so a part the camera does not account for cannot leave a ghost.
    # Taking the earlier frame and then the later one, switched at the middle,
    # changed the letters' shape at once 24 times a second (19 December 2026,
    # "a flicker especially on the ending credits ... clearer on the English
    # words"): Handyman Saitou's ED rolls 10.38px a frame, so each frame draws
    # every stroke at another sub-pixel phase - 0.78 levels apart at their best
    # alignment against 0.15 of noise. The refresh after the switch was 1.2-1.4
    # off what the move explained, against 0.22 around it; mixed, 0.36 against
    # 0.30. Remade frames (every other one held back): 40.1 -> 41.9dB on the
    # credits, the worst 22.0 -> 36.3, and five pans the same or better.
    # **The film's frames, blurred where it moves** (21 December 2026). His
    # ask after the site he watches it on was measured: "Build it". That site
    # plays the plain 24 frames a second, 10 refreshes each, and its picture is
    # softer than his 1080p file - his frame blurred by 1.4px at 720p matched
    # it best (0.961 against 0.949 sharp), with half the sharp edges at full
    # screen. A sharp edge in a pan jumps from one place to the next 24 times
    # a second; a soft one smears across the jump. So nothing is made between
    # frames: the newest frame is shown as it arrives, smeared along the
    # camera's motion by SHUTTER of a frame's travel, as a film camera's
    # shutter would have, only where the camera accounts for the picture
    # (carry) and never on the still layer - a title stays sharp, and the
    # town behind it does not take its letters into the smear. A shot that
    # does not move is the film exactly.
    if blur:
        p("draw",["NIL6","F0","F1","STL","CAM","ST"],W,H,None,4,LOAD+"""float still(vec2 q){ ivec2 i=clamp(ivec2(q),ivec2(0),imageSize(STL)-1); return imageLoad(STL,i).r; }
vec3 bil(uint i, vec2 q){ q-=0.5; ivec2 b=ivec2(floor(q)); vec2 f=q-floor(q);
  return mix(mix(fr(i,b).rgb,fr(i,b+ivec2(1,0)).rgb,f.x),mix(fr(i,b+ivec2(0,1)).rgb,fr(i,b+ivec2(1,1)).rgb,f.x),f.y); }
"""+f"""void hook(){{ ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 x=vec2(o)+0.5, S=vec2(am_w,am_h); uint C=cur; vec3 r=fr(C,o).rgb;
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(x0>0u) lo.x+=2.0; if(y0>0u) lo.y+=2.0; if(hi.x<S.x) hi.x-=2.0; if(hi.y<S.y) hi.y-=2.0;
  if(carry>0.0&&all(greaterThan(x,lo))&&all(lessThan(x,hi))&&still(x)<0.5){{ vec3 z=vec3(1.0,(x-0.5*S)/(0.5*max(S.x,S.y))); vec2 m=vec2(dot(ca.xyz,z),dot(cb.xyz,z));
    float L={SHUTTER}*carry*length(m);
    if(L>1.0){{ int n=int(clamp(ceil(L),2.0,{float(BLUR_TAPS)})); vec2 d=m/length(m)*L; vec3 acc=vec3(0.0); float w=0.0;
      for(int i=0;i<{BLUR_TAPS};i++){{ if(i>=n) break; vec2 q=clamp(x+d*((float(i)+0.5)/float(n)-0.5),lo+0.5,hi-0.5); if(still(q)>0.5) continue; acc+=bil(C,q); w+=1.0; }}
      if(w>0.0) r=acc/w; }} }}
  imageStore(out_image,o,vec4(r,1.0)); }}""")
        return
    p("draw",["NIL6","F0","F1","STL","CAM","ST"],W,H,None,4,LOAD+_SAMPLE+"float still(vec2 q){ ivec2 i=clamp(ivec2(q),ivec2(0),imageSize(STL)-1); return imageLoad(STL,i).r; }\n"+f"""void hook(){{ ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 x=vec2(o)+0.5, S=vec2(am_w,am_h); float t=clamp(phase,0.0,1.0); uint P=1u-cur, C=cur; bool early=t<0.5; vec3 r=fr(early?P:C,o).rgb;
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(x0>0u) lo.x+=2.0; if(y0>0u) lo.y+=2.0; if(hi.x<S.x) hi.x-=2.0; if(hi.y<S.y) hi.y-=2.0;
  if(carry>0.0&&all(greaterThan(x,lo))&&all(lessThan(x,hi))){{ float u= early?t*carry:1.0-(1.0-t)*carry; float R=0.5*max(S.x,S.y); mat2 B=mat2(ca.y,cb.y,ca.z,cb.z)/R; vec2 a=vec2(ca.x,cb.x);
    vec2 z=inverse(mat2(1.0)+(u-0.5)*B)*(x-0.5*S-(u-0.5)*a); vec2 m=a+B*z; z+=0.5*S; vec2 e=z-0.5*m, l=z+0.5*m;
    bool oe=any(lessThan(e,lo))||any(greaterThan(e,hi)), ol=any(lessThan(l,lo))||any(greaterThan(l,hi));
    vec3 pl,ph,cl,ch; vec3 a_=at(P,clamp(e,lo+0.5,hi-0.5),pl,ph), b_=at(C,clamp(l,lo+0.5,hi-0.5),cl,ch);
    float k= oe&&!ol?1.0:(ol&&!oe?0.0:u);
    bool E=still(e)>0.5, Q=still(l)>0.5;
    if(still(x)>0.5||(E&&Q)) k=-1.0; else if(E) k=1.0; else if(Q) k=0.0;
    if(k>=0.0) r= k<0.5?mix(a_,clamp(b_,pl,ph),k):mix(clamp(a_,cl,ch),b_,k); else r=mix(fr(P,o).rgb,fr(C,o).rgb,t); }}
  imageStore(out_image,o,vec4(r,1.0)); }}""")


def build(W, H, step, reach=(8, 5), blur=False):
    """The shader for a W x H working picture, `step` source frames a refresh;
    with `blur`, the film's own frames blurred along the camera instead."""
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

//!TEXTURE STL
//!SIZE {W} {H}
//!FORMAT r16f
//!STORAGE

//!TEXTURE STP
//!SIZE {W} {H}
//!FORMAT r16f
//!STORAGE

//!BUFFER ST
//!VAR float phase
//!VAR uint cur
//!VAR uint isnew
//!VAR uint diffcnt
//!VAR uint csum
//!VAR uint ccnt
//!VAR uint seen
//!STORAGE

"""
    out=[G + _CAM]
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
  diffcnt=0u; if(isnew==1u){{ cur=1u-cur; csum=0u; ccnt=0u; }}
  seen=min(seen+isnew,9u);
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
    # One loop over every candidate rather than one per kind: each place that
    # calls cost() is compiled whole.
    def refine(L, M, sv, scale, w, h, grid, steps, lam, extra=""):
        body=cost(L)+f"""void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 c=(vec2(o)+0.5)*{grid}.0; vec2 uv=c*{L}_pt; vec4 r=vec4(0.0);
  for(int d=0;d<2;d++){{ anchor(c,d); vec2 cand[9]; vec2 mean=vec2(0.0);
  for(int k=0;k<9;k++){{ vec4 m={M}_tex(uv+vec2(k%3-1,k/3-1)*{M}_pt)/{scale}.0; cand[k]= d==0?m.xy:m.zw; mean+=cand[k]/9.0; }}
  vec2 bv=vec2(0.0), s0=bv; float b=1e9, st=1.0;
  for(int i=0;i<{11 + 8 * steps};i++){{ vec2 v=vec2(0.0);
    if(i>0&&i<10) v=cand[i-1]; else if(i==10) v=mean;
    else if(i>10){{ int j=(i-11)%8; if(j==0){{ s0=bv; if(i>11) st*=0.5; }} j= j<4?j:j+1; v=s0+vec2(j%3-1,j/3-1)*st; }}
    float e=cost(c,v,d)+{lam}*length(v-mean); if(e<b){{b=e;bv=v;}} }}
  {extra}
  if(d==0) r.xy=bv*{scale}.0; else r.zw=bv*{scale}.0; }}
  imageStore(out_image,o,r); }}"""
        p(f"closer, 1/{scale}",[L,M,"ST"],w,h,sv,4,body)
    refine("L3","M4","M3",8,(W8+1)//2,(H8+1)//2,2,2,"0.0006")
    refine("L2","M3","M2",4,(W4+1)//2,(H4+1)//2,2,2,"0.0006","atomicAdd(csum,uint(min(b,0.5)*4096.0)); atomicAdd(ccnt,1u);")
    refine("L1","M2","M1",2,(W2+3)//4,(H2+3)//4,4,3,"0.0008",
           # Between the half steps: the low point of the curve through three.
           "float near_[5]; for(int j=0;j<5;j++) near_[j]=cost(c,bv+vec2(j==1?-0.5:(j==2?0.5:0.0),j==3?-0.5:(j==4?0.5:0.0)),d);"
           " vec2 bend=vec2(near_[1]+near_[2],near_[3]+near_[4])-2.0*near_[0];"
           " bv+=clamp(0.25*vec2(near_[1]-near_[2],near_[3]-near_[4])/max(bend,vec2(1e-4)),-0.25,0.25);")
    _camera(p, LOAD, W, H, W2, H2, blur)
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


_digest_text = None


def _digest() -> str:
    """A fingerprint of the shader as this build writes it.

    **The version number alone let a fix never reach the screen** (21 December
    2026, "the 5:24-5:27 in ep 1 is still very bad"). `shader_file` writes a
    file only when none of that name exists, and the name carried VERSION and
    the size. The harbour fix changed the shader and left VERSION at 10, so his
    app went on playing motion-10-1920x1080.glsl as the build before had written
    it at 18:57 - 26,463 bytes, without the change - while every measurement of
    the new text said the scene was fixed. Now the text itself names the file."""
    global _digest_text
    if _digest_text is None:
        text = build(1920, 1080, 0.1) + build(1920, 1080, 0.0, blur=True)
        _digest_text = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    return _digest_text


def _key() -> str:
    return f"{VERSION}-{_digest()}"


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


def mode() -> str:
    """"on" (pictures in between) for everyone, "off" only for a test run
    with ATOMIC_NO_MOTION=1.

    **Always on, with no choice** (21 December 2026): the owner, after
    watching it on his own panel - "this is 100% perfect, make this
    smoothing ALWAYS on and remove the choose in the settings". The
    Settings row (On / Motion blur / Off) is gone, and a "smooth_motion"
    value already in a settings file is no longer read. "blur" stays a
    mode the code knows (`blurring`) but nothing selects it now."""
    if os.environ.get("ATOMIC_NO_MOTION") == "1":
        return "off"
    return "on"


def enabled() -> bool:
    return mode() != "off"


def blurring() -> bool:
    return mode() == "blur"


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
         screen_width=None, blur=False):
    """How to play this video here: {rate, step, frame_s, size} (and `blur`),
    or a string saying why it is left as it is."""
    if not width or not height or not video_fps or not display_fps:
        return "the video or the screen has not said its rate"
    speed = max(0.1, float(speed or 1.0))
    if video_fps > MAX_SOURCE_FPS:
        return f"{video_fps:.0f} frames a second already"
    refreshes = display_fps / (video_fps * speed)
    if refreshes < MIN_GAIN and not blur:
        return f"{refreshes:.1f} refreshes a frame on this screen"
    record = _record()
    if not record or (blur and not record.get("blur_gpu_ms")):
        return "the shader is not compiled yet"
    size = working_size(width, height, screen_height, screen_width)
    pixels = size[0] * size[1]
    takes = float(record.get("blur_gpu_ms" if blur else "gpu_ms") or 0.0) * pixels / WARM_PIXELS
    if takes > 1000.0 / display_fps * GPU_SHARE:
        return (f"the GPU would need {takes:.1f}ms of every "
                f"{1000.0 / display_fps:.1f}ms")
    if pixels * display_fps >= _lost_at:
        return "it lost frames here earlier"
    if blur:
        # Each frame shown as it arrives: nothing waits, so nothing is moved.
        return {"rate": video_fps * speed, "step": 0.0, "frame_s": 0.0,
                "size": size, "blur": True}
    return {"rate": display_fps / speed, "step": 1.0 / refreshes,
            "frame_s": 1.0 / video_fps, "size": size}


# The least work it has been seen to lose frames at. For this run of the app
# only: a game open beside it is the likelier reason, and games are closed.
_lost_at = float("inf")


def too_slow(size, display_fps):
    """It lost frames at this size and rate: not tried again in this run."""
    global _lost_at
    _lost_at = min(_lost_at, size[0] * size[1] * display_fps)


def shader_file(size, step, blur=False) -> str:
    """The shader on disk for this size. The step is only its first value;
    `step_option` moves it while it runs."""
    width, height = size
    kind = "-blur" if blur else ""
    path = _folder() / f"motion-{VERSION}-{_digest()}{kind}-{width}x{height}.glsl"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_suffix(".tmp")
        half.write_text(build(width, height, step, blur=blur), encoding="utf-8",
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
    taken = {False: [], True: []}
    for left, top in screens or [(0, 0)]:
        # WS_POPUP, NOACTIVATE | TOOLWINDOW, and never shown.
        window = user.CreateWindowExW(0x08000080, "Static", "", 0x80000000,
                                      left, top, 1920, 1080, None, None, None, None)
        handle = mpv.MPV(wid=str(int(window)), ao="null", ytdl=False,
                         video_sync="display-resample", **options)
        try:
            # Both shaders, each with every card: the pictures in between at
            # 240 a second, and the blur at the film's own rate.
            for blur in (False, True):
                handle["glsl-shaders"] = shader_file((1920, 1080), 0.0 if blur else 0.1, blur=blur)
                handle["vf"] = "" if blur else f"@{LABEL}:fps=240"
                for card in CARDS:
                    handle.play(card)
                    wait(0.5)
                    for _ in range(40):
                        wait(0.25)
                        try:
                            passes = [p for p in handle.vo_passes["fresh"]
                                      if "atomic motion" in p["desc"]]
                            if passes and (handle.time_pos or 0) > 1.0:
                                taken[blur].append(sum(p["avg"] for p in passes) / 1e6)
                                break
                        except Exception:
                            continue
        finally:
            handle.terminate()
    if not taken[False]:
        return 1
    _keep({"key": _key(), "gpu_ms": round(max(taken[False]), 3),
           "blur_gpu_ms": round(max(taken[True]), 3) if taken[True] else 0.0,
           "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    return 0
