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
One exception, 22 December 2026: a single solid thing that a fast camera follows
(a snowmobile, Family Guy S09E07 17:17), which shook when carried with the snow
and stuttered when the shot was refused (see "what the camera follows"). Never a
person: see THING_MOST.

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
VERSION = 27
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
# A soft thing in front of a pan may run ahead of the camera by up to this share
# of its motion (see "nearer than what the camera follows"); soft is no step
# between two samples over NEAR_SOFT of its own range. And a pan along one line
# that changes speed by up to PICKS_UP of it in a frame is still on its track.
NEAR = 0.8
NEAR_SOFT = 0.25
PICKS_UP = 0.35
# **A layer that slides across the camera's way** (29 December 2026, Yozakura
# S01E21 20:55: "the smoothing was not on in the whole scene"). A tilt easing
# from 15px a frame to nothing past a wall, with a fireplace in front that goes
# down as fast and 8-12px sideways besides. The camera settled on the wall, the
# fireplace then counted as not reproduced, and 82% shown is under SHOWN: of the
# tilt's 3.2 seconds the first 0.4 and the last 1.4 played at 24.
# A place counts as such a layer when its own motion goes the camera's way as
# fast as the camera (PARALLAX) and is off it sideways by at most ACROSS pixels
# at 1080p. HIDDEN: what a layer passes over is in one frame only, so as much
# unfound detail as HIDDEN of the layer is put down to it. SLIDES is the layer's
# least share of the picture (9-28% there, 3.4% at most in the gun's shot), and
# SLIDES_ON the share a run already going must keep. The layer itself still
# steps sideways once a frame; everything's way down is smooth.
ACROSS = 16.0
HIDDEN = 0.9
SLIDES = 0.05
SLIDES_ON = 0.80
# One solid thing the camera follows is carried along its own path (see "what
# the camera follows"): it covers over this share of the picture for this many
# frames in a row, this share of it agrees on one motion, and that motion has
# under FOLLOW_ALONG of the camera's in the camera's direction.
FOLLOWED = 0.002
FOLLOW_RUN = 3
ONE_THING = 0.7
FOLLOW_ALONG = 0.5
# Only under a camera moving at least this share of the picture's height a
# frame (13px at 1080). Under slow ones it found people: a man by a car and a
# hand with a mug (Silicon Valley S06E01 7:14, S05E06 7:18), which is what
# "Full" was removed for.
FAST = 0.012
# And a person is never cut out (24 December 2026, Legolas on the rocks, The
# Fellowship of the Ring 1:51, his arm and tunic in shreds: "what is going on???!
# fix this issue now"). A person turns and swings, so what was remembered of him
# one frame no longer fits the next, and the cut-out came apart in holes. In the
# sled's shot what moves apart is 0.12-0.63% of the picture under a camera going
# 23-25px a frame at 1920 wide; he is 1.6-6% under one of 6-18. So only something
# under THING_MOST of the picture, under a camera going THING_FAST of its width
# a frame, is cut out. Something bigger lets the shot go: the film's own
# frames, as wherever the camera follows a person. Carried with the rocks
# instead he would slide 10px and be set back 24 times a second. And only one
# lump of a thing: what moves apart lies within 2.0-3.5% of the width of the
# sled's middle (root mean square), 7-10% for a cable behind a man that had a
# bite taken out of it (Silicon Valley S06E01 22:32), 6-15% for him.
THING_MOST = 0.01
THING_FAST = 0.01
# **Under a slower pan it can neither be cut out nor held** (29 December 2026,
# Mission: Yozakura Family S01E21 17:56, a gun barrel with its outline in dashes).
# The pan goes 15.3px a frame, under THING_FAST, so it was not cut out; the gun
# drifts about 1px a frame, so half its outline passed for a still thing and the
# rest went with the floor. Cutting it out there took 2,567 damaged pixels a
# picture to 715-844, but left ghost lines and scraps against the pink shirt behind
# it. So a thing over SLOW_SHARE of the picture that moves under SLOW_MOST of the
# camera's own motion, for FOLLOW_RUN frames of a camera the picture otherwise
# accounts for (SLOW_SHOWN), lets the shot go to the film's own frames, for
# JUMP_HOLD. In ten other minutes of eight episodes it let go no carried frame.
SLOW_SHARE = 0.0008
SLOW_MOST = 0.25
SLOW_SHOWN = 0.9
THING_WIDE = 0.05
# How far apart, in half-size pixels, two parts of it may be and still have the
# flat inside between them counted as its own.
FILL = 16
# A run whose camera keeps its track rides out this many refused frames in a
# row before it is let go (see "a dip is not a refusal").
HOLD = 3
# A let-go waits for twelve right frames (half a second) before the picture is
# carried again; a frame fully accounted for, with the camera on its track,
# counts as this many of them (see "unless the evidence is whole").
SURE_STEP = 4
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
# STAY_SOME such edges within reach, or it is an accident; and STAY_MANY of them in
# the 56px around, or it is no title (see "two edges together").
STAY_SOME = 2
STAY_MANY = 200
# From how much of what is within 4px held still a place is held too, and when it
# is wholly (see "a soft margin round the letters").
STAY_SOFT = (0.05, 0.35)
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
# An edge matching better where the block search put it, a drift of up to this
# many pixels, says the thing it belongs to is moving; over STAY_VOTE of the
# still edges within about 28px, none of them is a still thing (see "a still
# thing is still all over").
STAY_DRIFT = 6.0
STAY_VOTE = 0.5
# **A still thing that jumps is a person** (28 December 2026, Mission: Yozakura
# Family S01E16 3:58, EMBER, "there is an issue in the smoothing as you can see":
# a man walking before a forest that pans 4.6px a frame, his outline in dashes).
# He is drawn on threes: the same to the pixel for two frames, then 3px up or down.
# Standing, his face passed every test a title does and was held in place, but his
# outline was not, and went with the forest. A title never jumps: where a still edge
# was a frame ago and the search now finds it moved, is counted. JUMP_SHARE of them
# at once, over JUMP_MANY of the picture, and it is someone the camera follows: the
# film's own frames, as for THING_MOST, which only looks under a FAST camera. On
# that shot 0.30-0.57 of them jump every third frame, of the title printed beside
# him 0.01. It holds for JUMP_HOLD film frames after the last jump, or to the cut.
JUMP_SHARE = 0.25
JUMP_MANY = 0.0005
JUMP_HOLD = 48
# **Or it stands and is gone and stands again** (30 December 2026, his picture of
# Yozakura S02E08 at 20:13, a small dog on a red lead before a pan of 28px a frame,
# its outline in chips and its eye torn). Drawn on twos: still edges read 12,950, 456,
# 12,897, 484, one frame and the next. So fast a pan leaves the search no way to say
# where it went (535 "moved" at most, 4%, under JUMP_SHARE), but no title does this:
# in 50s of A-Rank E07 words stood on 199 frames and never once. GONE: under this share
# of what stood, over STOOD_MANY of the picture, and over RETURNS of it again within
# GONE_FRAMES. Looser (a quarter, over JUMP_MANY) it let go of clean pans: credits
# coming in over the opening of S02E02 (2,307 -> 572 once) and the tilt over a field
# with five people on threes, A-Rank E07 6:16 (9,440 at most, and nothing torn).
# Only under a camera going THING_FAST of the width a frame: a tear is as wide as the
# camera's step, and under slow ones it stopped two clean shots (that field, and two
# men by a car, Silicon Valley S06E01 7:23, where the still count comes and goes).
# In the first SETTLE frames of a shot the picture is not carried on the frame
# something begins to stand, nor while it is gone: until it has done one or the other,
# a dog and a title are the same.
STOOD_MANY = 0.003
GONE = 0.1
RETURNS = 0.5
GONE_FRAMES = 4
SETTLE = 6
# Above this share of the detail the still layer is the picture, not a thing on
# it, and the camera is decided as it was before there was one.
STILL_SHARE = 0.4
# **Words printed into the film along its bottom** (24 December 2026, "there is no
# smooth on this scene": I Left My A-Rank Party S01E16 9:43, the Judas file, two
# rows of Japanese burned in over a tilt of 20px a frame). Still, hard-edged letters
# were two thirds of all the detail the search found in a flat drawing, over
# STILL_SHARE, so the camera read 0px for 1.8s and the tilt was never carried. They
# are told by where they are: in the lowest WORDS_BAND of the picture over a fifth
# of the detail stands still (under WORDS_STILL px), WORDS_MOST of that is light
# against dark (WORDS_EDGE), and in the rest of the picture under WORDS_REST of it
# stands still. Then that band has no say in the camera. On that scene: 0.82 of the
# band still, 0.80 of it hard-edged, 0.00 of the rest. In 22 minutes of
# episodes 16 and 17 it was seen on nothing but these lines and the opening's names,
# of which 25s were compared: two film frames changed, both for the better.
WORDS_BAND = 0.34
WORDS_STILL = 0.5
WORDS_EDGE = 0.25
WORDS_REST = 0.1
WORDS_MOST = 0.6
# How far the camera moves (px at 1080p) after such words come before it is carried,
# 3 to 8 film frames: until then what is behind them has not been seen.
WORDS_LEARN = 90
# **Nor does a shot wait for words that come or stay with it** (the same day, "the
# scene start on 9:40 exactly, the smooth did not start on the scene start!"). Two
# waits, measured on that scene. At 9:39.7 the shot opens without words and they
# fade in over its first four film frames; each of those frames they fit the camera
# less, so it was let go, had to be right for a while again and then waited for
# WORDS_LEARN: carried from the 11th film frame (0.46s). At 9:42.7 the words stand
# through the cut and only WORDS_LEARN held it: the 5th. Both are now carried from
# the first pair, whole from the third and the second.
# Fading in: within WORDS_COME film frames of a cut, where everything above the band
# is reproduced whole and only the band is not, the frame before is the clean
# background, and what differs from it by WORDS_NEW is new. It is words once
# WORDS_STAY[0] of the new was there one frame earlier at the same place on the
# screen, and WORDS_STAY[1] more than along the camera's way (0.91 and 0.26 there).
# Without that proof two people walking at the start of a shot were taken for words
# and torn. In 20 minutes of episodes 16 and 17 it fired on that shot alone, and 47
# clips of other scenes came out as before but for one film frame of the opening.
# Standing through a cut: half the letters' pixels unchanged ("a new frame?").
WORDS_COME = 5
WORDS_NEW = (0.01, 0.03)
WORDS_STAY = (0.75, 0.12)
# **The ink of printed words** (27 December 2026, Mission: Yozakura Family S01E08
# 3:33, DKB, "fix the smoothing issue here!": a building's name in a black frame over
# a tilt of 9px a frame, its corner broken off and scraps of it on the wall). A
# stroke along the camera's way is the same in both frames whether it moved or not,
# so only its ends were ever found; the rest of it was kept as background and
# carried with the building. Given every pixel of the ink, the damage was gone (66
# pixels of the sign lost a picture, 167 at worst -> 0), so the ink is found: when
# INK_MOST of the still edges in the band have black (all of it under INK_DARK),
# white (over INK_BRIGHT) or a vivid colour (INK_VIVID) in them, that is what the words are printed in, and what is
# of that ink, unchanged, a stroke (it ends within INK_THICK px both ways, along,
# across or on a diagonal, which is what a frame's corner has; a dark wall does not) and joined within INK_REACH px to
# ink held before or to a still edge is the words' too. Held once, it stays while it does not change, so a long stroke
# fills in over a few frames. Over the shot: 71.5 -> 1.1 pixels lost a picture and
# dark scraps 29 -> 1.5; black words printed over a made-up tilt 1,356 -> 0.9. A picture
# with no such words is the same to the pixel.
# His second picture the same day ("still the issue is there"): white flecks along the
# frame's thin lines, which a count of solid ink alone had missed. Counted at the edges,
# 239 a picture before any of this, 9.7 after the above (168 at worst), 0.0 now (2 at
# worst). Two causes. The edges with black in them fell from 72 to 69 in 100 as a bright
# window went by, under an INK_MOST of 0.7, and the ink was forgotten for ten frames: it
# is half now for black (0.3 took dark cloth for ink), and a colour once learnt is kept while the words are up. And ink over
# something as dark was let go as no different from it ("behind the words").
# The rest, the same evening ("fix all issues and test them"), on made-up shots of
# words over level pans, tilts, dark cloth and an uneven camera. Damaged pixels of the
# letters a picture, 3.56 -> now: black over level pans 869 -> 26, 1,346 -> 17 and
# 714 -> 0, white 411 -> 0 and 654 -> 0.2, black over dark cloth 1,165 -> 0. Four things:
# * over a busy pan the words were too small a part of the band to be seen at all; they
#   are now, by INK_EDGES still edges of which INK_SURE share one ink ("the camera");
# * what changed while the words are up is no letter for ten frames ("for the next
#   frame"), which stops dark cloth joining black letters as it passes them;
# * ink spreads from ink held before only beside something INK_CLEAR away from it;
# * a camera uneven by a third of its speed restarted the learning for ever.
# Not answered: a shot that opens on words shows the film's own steps for its first 8-11
# frames, while what is behind them is learnt.
INK_DARK = 0.12
INK_BRIGHT = 0.85
INK_MOST = (0.5, 0.3, 0.3)
INK_VIVID = 0.6
INK_CLEAR = 0.08
INK_THICK = 24
INK_EDGES = 500
INK_SURE = 0.75
INK_REACH = 24
# **White words anywhere, not only in the band** (30 December 2026, his picture of the
# opening of Yozakura S01E26 at 1:56: "the op is showing some missed up frames!"). Staff
# names stand over a zoom into a house, up to 19px a frame at the sides. The ink above
# is asked only of the bottom band and only once words are known there; these stand
# beside the door, so their level strokes (the camera goes sideways there) were carried
# with the house: 三 broken in three, corners off 弓, brackets half gone. So a white
# stroke is joined to the still edges beside it anywhere, along the camera's way at its
# own place (a zoom has a different one at each), where WHITE_MOST of the still edges
# within about 56px have white in them and there are STAY_MANY of them. The same count
# keeps a small bracket, which had too few edges of its own close by.
# Letters' pixels lost a picture, frames 71-87 of that shot: 116 (472 at worst) -> 12
# (126, at the foot of 平, two frames before the shot is let go). White words laid over A-Rank E07 6:14:
# 55.7 (150) -> 2.5 (6). The carry is the same to the frame on ten other clips, and what
# changed in the five of them that are carried and have no such words is 106 pixels at
# most (Silicon Valley S06E01 7:14, a shirt's edge, for the better).
WHITE_MOST = 0.6
# **And black words anywhere** (30 December 2026, his picture of Yozakura S02E03 at
# 11:05: "the smoothing has some issues!"). "The next day" in black brackets, top right,
# over a tilt of a house: the level strokes stepped wherever roof or bricks passed
# behind them, for black was still looked for in the bottom band alone. The same rule as
# white, by BLACK_MOST of the still edges, and black once held stays while it does not
# change: a thin bracket has under STAY_MANY edges near its ends, and bricks behind
# a stroke hide its edges for a frame at a time.
# **Black here is BLACK, not INK_DARK**: a printed letter reads 0 (median), what is merely
# dark in a film 7-18 of 255. By INK_DARK a suitcase's handle and a cabinet's side were
# held as letters and came out ragged (Silicon Valley S06E01 7:16, S05E06 7:20).
# Letters' pixels lost a picture over that shot: 194 (1,257 at worst) -> 2.8 (40). Other
# scenes that are carried (A-Rank E07 6:08, Yozakura S02E01 5:00, both of the above)
# are the same to the pixel.
BLACK_MOST = 0.5
BLACK = 0.03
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
//!VAR uint words
//!VAR float wrest
//!VAR uint age
//!VAR uint clean
//!VAR uint maybe
//!VAR uint fades
//!VAR uint cnew
//!VAR uint chere
//!VAR uint calong
//!VAR uint good_
//!VAR float carry_
//!VAR uint young
//!VAR uint knew
//!VAR uint nlet
//!VAR uint nsame
//!VAR uint stays
//!VAR uint wordy
//!VAR uint kept
//!VAR uint held
//!VAR uint fol
//!VAR uint folx
//!VAR uint foly
//!VAR uint agree
//!VAR float subx
//!VAR float suby
//!VAR float orgx
//!VAR float orgy
//!VAR uint trail
//!VAR uint folrun
//!VAR uint person
//!VAR uint bigrun
//!VAR uint slowrun
//!VAR uint wx
//!VAR uint wy
//!VAR uint wxx
//!VAR uint wyy
//!VAR float spread
//!VAR float follows
//!VAR uint x0
//!VAR uint y0
//!VAR uint x1
//!VAR uint y1
//!VAR uint edges
//!VAR uint darks
//!VAR uint brights
//!VAR uint vivids
//!VAR uint inks
//!VAR uint inked
//!VAR uint stood
//!VAR uint jumped
//!VAR float stoodat
//!VAR uint gone
//!VAR uint alive
//!VAR float shows
//!VAR uint slides
//!VAR float slid
//!VAR float went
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
def _camera(p, LOAD, W, H, W2, H2):
    """The passes that find how the camera moved, and whether carrying
    the whole picture that way would serve every part of it, and draw it."""
    # Black bars do not move with the picture.
    p("where the picture is",["L1","CAM","ST"],1,1,"NIL4",1,"void hook(){ if(isnew==1u){ x0=99999u; y0=99999u; x1=0u; y1=0u; } imageStore(out_image,ivec2(0),vec4(0.0)); }","1 1")
    p("its edges",["NIL4","L1","CAM","ST"],(W2+7)//8,(H2+7)//8,"NIL5",1,"""void hook(){ if(isnew==0u) return; uvec2 o=gl_GlobalInvocationID.xy; if(o.x>=uint(L1_size.x)||o.y>=uint(L1_size.y)) return; vec2 l=L1_tex((vec2(o)+0.5)*L1_pt).rg;
  if(max(l.x,l.y)>0.03){ if(o.x<x0) atomicMin(x0,o.x); if(o.y<y0) atomicMin(y0,o.y); if(o.x>x1) atomicMax(x1,o.x); if(o.y>y1) atomicMax(y1,o.y); } }""","1 1 8 8")
    # One motion for the whole picture: a slide with a zoom and a turn in it,
    # fitted to 3,072 places by what most of the detail does. Ten rounds, each
    # listening less to whatever disagrees.
    p("the camera",["NIL5","M1","L1","STL","CAM","ST"],16,16,"NIL6",1,"""shared float part[3072]; shared float all_[12]; shared vec3 mx, my; shared float pshown, pstill, rshown, rstill;
vec2 model(vec2 z){ vec3 k=vec3(1.0,z); return vec2(dot(mx,k),dot(my,k)); }
float stl(vec2 q){ return imageLoad(STL,clamp(ivec2(q),ivec2(0),imageSize(STL)-1)).r; }
void hook(){ uint me=gl_LocalInvocationIndex; vec2 S=vec2(am_w,am_h), R=vec2(0.5*max(S.x,S.y)); vec2 at_[12]; vec2 v[12]; float w[12]; float seen_[12]; float sl[12]; bool low=false; uint band=0u, hard=0u;
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(hi.x<=lo.x){ lo=vec2(0.0); hi=S; }
  for(int i=0;i<12;i++){ uint n=me+uint(i)*256u; vec2 q=(lo+(vec2(n%64u,n/64u)+0.5)/vec2(64.0,48.0)*(hi-lo))/S; q=(floor(q*M1_size)+0.5)*M1_pt; vec4 m=M1_tex(q); bool back=(n/64u+n)%2u==1u;
    vec2 u= back?m.zw:m.xy; vec2 to=q+(back?-u:u)/S; vec4 o=M1_tex(to); bool off=any(lessThan(to*S,lo))||any(greaterThan(to*S,hi)); float gap=length((back?o.xy:o.zw)-u);
    vec2 a=L1_tex(q+vec2(-2.0,-1.0)*L1_pt).rg,b=L1_tex(q+vec2(1.0,-2.0)*L1_pt).rg,c=L1_tex(q+vec2(2.0,1.0)*L1_pt).rg,e=L1_tex(q+vec2(-1.0,2.0)*L1_pt).rg; vec2 t=max(max(a,b),max(c,e))-min(min(a,b),min(c,e));
    float con=back?t.y:t.x; seen_[i]=off?0.0:smoothstep(0.015,0.08,con); w[i]=seen_[i]*(1.0-smoothstep(1.0,2.0+0.04*length(u),gap)); v[i]=u; at_[i]=((q*S+(back?-0.5:0.5)*u)-0.5*S)/R;
    if(at_[i].y*R.y>=(0.5-WORDS_BAND_N)*(hi.y-lo.y)) band|=1u<<i; if(length(u)<WORDS_STILL_N) hard|=(con>WORDS_EDGE_N?0x10001u:1u)<<i;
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
  // (Asked before the still thing is left out too: that is when it is first seen.)
  { vec4 a=vec4(0.0); float h=0.0;
  for(int i=0;i<12;i++){ float b=float(band>>i&1u), g=w[i], z=g*float(hard>>i&1u); a+=vec4(b*g,b*z,g-b*g,z-b*z); h+=b*z*float(hard>>(i+16)&1u); }
  part[me*5u]=a.x; part[me*5u+1u]=a.y; part[me*5u+2u]=h; part[me*5u+3u]=a.z; part[me*5u+4u]=a.w;
  barrier(); if(me<5u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*5u+me]; all_[me]=t; }
  barrier(); low= all_[3]>4.0&&all_[4]<WORDS_REST_N*all_[3]&&all_[2]>WORDS_MOST_N*all_[1]&&all_[1]>0.2*all_[0];
  barrier(); }
  { float a=0.0, b=0.0; for(int i=0;i<12;i++){ a+=seen_[i]; b+=seen_[i]*sl[i]; } part[me*2u]=a; part[me*2u+1u]=b;
  barrier(); if(me<2u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*2u+me]; all_[me]=t; }
  barrier(); bool drop= all_[1]<STILL_SHARE_N*all_[0];
  for(int i=0;i<12;i++){ if(drop){ seen_[i]*=1.0-sl[i]; w[i]*=1.0-sl[i]; } else sl[i]=0.0; }
  barrier(); }
  // Words printed along the bottom (WORDS_BAND) are no part of the camera.
  // (No branches in either test: with an `if` this pass took 0.51ms, 0.20 without.)
  { vec4 a=vec4(0.0); float h=0.0;
  for(int i=0;i<12;i++){ float b=float(band>>i&1u), g=w[i], z=g*float(hard>>i&1u); a+=vec4(b*g,b*z,g-b*g,z-b*z); h+=b*z*float(hard>>(i+16)&1u); }
  part[me*5u]=a.x; part[me*5u+1u]=a.y; part[me*5u+2u]=h; part[me*5u+3u]=a.z; part[me*5u+4u]=a.w;
  barrier(); if(me<5u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*5u+me]; all_[me]=t; }
  barrier(); bool now_= ( all_[3]>4.0&&all_[4]<WORDS_REST_N*all_[3]&&all_[2]>WORDS_MOST_N*all_[1]&&all_[1]>0.2*all_[0]);
  low=low||now_||(inked>1u&&all_[3]>4.0&&all_[4]<WORDS_REST_N*all_[3]); for(int i=0;i<12;i++){ float b=now_?float(band>>i&1u):0.0; seen_[i]*=1.0-b; w[i]*=1.0-b; sl[i]=max(sl[i],b); }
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
  { vec3 ys[12], up=vec3(0.0); for(int i=0;i<12;i++) ys[i]=vec3(0.0); float n=0.0, shown=0.0, still=0.0;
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
    // **Nearer than what the camera follows** (28 December 2026, "from 22:18 to
    // 22:20 the smoothing did not work why?", Yozakura S01E16). An eased pan of
    // up to 33px a frame past an out-of-focus arm that goes 1.72-1.76 times as
    // fast as the sky: 0.69-0.88 was reproduced and the film's own steps were
    // shown. So a soft place is also looked for further on, along the camera's
    // way only. Soft, since something sharp that outruns the camera is a person;
    // and never where standing still serves it better.
    float ok=float(dm<0.01+0.15*r);
    if(ok<0.5&&k>0.0&&length(mv)>2.0){ vec2 along=normalize(mv)*2.0; float c0=9.0, c1=-9.0, st=0.0, was=0.0, dn=9.0;
      for(int j=0;j<13;j++){ float a=L1_tex((e+along*float(j-6))/S).r; c0=min(c0,a); c1=max(c1,a); if(j>0) st=max(st,abs(a-was)); was=a; }
      if(st<NEAR_SOFT_K*(c1-c0)+0.01) for(int j=1;j<=10;j++){ float d=0.0; for(int q=0;q<5;q++){ vec2 o=vec2(q==1?-4.0:(q==2?4.0:0.0),q==3?-4.0:(q==4?4.0:0.0)); d+=abs(L1_tex((e+o)/S).r-L1_tex((e+mv*(1.0+NEAR_K*0.1*float(j))+o)/S).g); } dn=min(dn,0.2*d); }
      if(dn<0.01+0.15*r&&dn<d0) ok=1.0; }
    vec3 y=k*vec3(1.0,ok,float(ok<0.5&&d0<0.5*dm&&dm>0.02+0.15*r)); n+=y.x; shown+=y.y; still+=y.z; ys[i]=y; }
  // Summed after the loop: inside it this pass took 0.48ms a refresh, not 0.18.
  for(int i=0;i<12;i++) up+=ys[i]*(1.0-float(band>>i&1u));
  part[me*6u]=n; part[me*6u+1u]=shown; part[me*6u+2u]=still; part[me*6u+3u]=up.x; part[me*6u+4u]=up.y; part[me*6u+5u]=up.z;
  barrier(); if(me<6u){ float t=0.0; for(uint j=0u;j<256u;j++) t+=part[j*6u+me]; all_[me]=t; }
  barrier(); if(me==0u){ float t=max(all_[0],1e-3); pshown= all_[0]<4.0?0.0:all_[1]/t; pstill=all_[2]/t; t=max(all_[3],1e-3); rshown= all_[3]<4.0?0.0:all_[4]/t; rstill=all_[5]/t; }
  barrier(); }
  // Who is served by it, and who would be better left where the film has them.
  float s0=0.0, s1=0.0, s2=0.0; vec3 up=vec3(0.0); for(int i=0;i<12;i++){ float d=length(v[i]-model(at_[i])), l=length(v[i]); vec3 y=vec3(seen_[i],w[i]*(1.0-smoothstep(0.75+0.02*l,1.5+0.05*l,d)),w[i]*smoothstep(0.5,1.5,d-l)); s0+=y.x; s1+=y.y; s2+=y.z; up+=y*(1.0-float(band>>i&1u)); }
  part[me*6u]=s0; part[me*6u+1u]=s1; part[me*6u+2u]=s2; part[me*6u+3u]=up.x; part[me*6u+4u]=up.y; part[me*6u+5u]=up.z;
  barrier(); if(me<6u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*6u+me]; all_[me]=t; }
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
    { float n=max(all_[3],1e-3); wrest= all_[3]<4.0||all_[3]<0.4*all_[0]||seen<2u?0.0:max(smoothstep(FIT_LO,FIT_HI,all_[4]/n)*(1.0-smoothstep(HURT_LO,HURT_HI,all_[5]/n)),smoothstep(SHOWN_LO,SHOWN_HI,rshown)*(1.0-smoothstep(STILL_LO,STILL_HI,rstill))); }
    bool cut= float(csum)/4096.0/max(float(ccnt),1.0)>0.045; age= cut?0u:min(age+1u,99u);
    // Words fading in over a new shot: see WORDS_COME.
    bool come= !cut&&age<=WORDS_COME_Nu&&wrest>0.97&&rshown>0.99&&all_[5]<0.01*all_[3]&&all_[4]>0.7*all_[3]&&want<0.97, cand= come&&fades==0u, fade= come&&fades>0u; if(fade) want=wrest;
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
    // **Unless the evidence is whole and the camera is keeping its track**
    // (21 December 2026, "on ep 5 on 20:11 and 20:12 the start movement of
    // the scene was stuttering"). A cross-dissolve, the room fading in under
    // a close-up while it already pans 16px a frame: refused through the
    // dissolve, rightly, and then held off for the half second below and
    // ramped in over four more frames - 0.67s of the pan's start in the
    // film's steps or glided part way. Where the picture is fully accounted
    // for and the camera moves as it did a frame ago, three such frames are
    // enough and the carry is whole at once; anything less sure still waits.
    // An eased pan changes speed by up to a third of it a frame and is on its
    // track all the same, if it stays on one line and is reproduced whole. Let
    // through on speed alone, a hand-held camera (Silicon Valley S06E01 22:32
    // and 9:20-10:20) was carried in bursts of 2-6 frames.
    vec2 was_=vec2(qa.x,qb.x), is_=vec2(ca.x,cb.x); bool eased= pshown>0.97&&hurts<0.004&&moved>6.0&&dot(was_,is_)>0.0&&abs(was_.x*is_.y-was_.y*is_.x)<0.5*length(is_);
    bool sure= want>0.99&&gap_<0.5+(eased?PICKS_UP_K:0.03)*moved;
    bool stay= cut&&wordy>0u&&stays==1u; knew= stay?4u:(cut?0u:(knew>0u?knew-1u:0u)); clean= cand&&wordy==0u&&maybe==0u?1u:0u; maybe= cand&&(clean>0u||maybe>0u)?maybe+1u:0u; fades= cut?0u:fades; cnew=0u; chere=0u; calong=0u; good_=good; carry_=carry; young= cut||(fades==0u&&maybe==0u)?0u:(clean>0u?10u:(young>0u?young-1u:0u));
    words= cut||!low?0u:(gap_<0.5+0.35*moved?min(words+1u,99u):1u); wordy= cut&&!stay?0u:(low||fade||stay?12u:(wordy>0u?wordy-1u:0u)); kept= wordy>0u?min(kept+1u,99u):0u; bool wait= low&&knew==0u&&carry<=0.0&&float(words)<clamp(WORDS_LEARN_N/max(moved,1.0),3.0,8.0);
    shows=pshown; alive= cut||pshown<0.6?0u:(alive>0u?alive-1u:0u);
    if(cut){ good=12u; want=0.0; } else good= want>0.0?min(good+(sure?SURE_STEP_N:1u),12u):0u;
    // Under half a pixel a frame there is nothing to see, and a still shot is
    // left perfectly still.
    float far=0.0; for(int i=0;i<4;i++) far=max(far,length(model(vec2(i%2==0?-1.0:1.0,i<2?-0.5:0.5)))); want*=smoothstep(0.3,0.6,far);
    if(alive>0u) good=0u;
    carry= wait||alive>0u?0.0:good<12u?min(want,carry):(want<carry||sure?want:min(want,carry+0.25));
    // ... the answer if they are words, taken by "are they words?"
    if(far<0.6) maybe=0u; if(maybe>1u){ good_=min(good_+(sure?SURE_STEP_N:1u),12u); carry_= good_<12u?min(wrest,carry_):(wrest<carry_||sure?wrest:min(wrest,carry_+0.25)); } }
  imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(0.0)); }""".replace("WORDS_COME_N",str(WORDS_COME)).replace("FIT_LO",str(FIT[0])).replace("FIT_HI",str(FIT[1])).replace("HURT_LO",str(HURT[0])).replace("HURT_HI",str(HURT[1])).replace("SHOWN_LO",str(SHOWN[0])).replace("SHOWN_HI",str(SHOWN[1])).replace("STILL_LO",str(STILL_BETTER[0])).replace("STILL_HI",str(STILL_BETTER[1])).replace("HOLD_N",f"{HOLD}u").replace("STILL_SHARE_N",str(STILL_SHARE)).replace("WORDS_BAND_N",str(WORDS_BAND)).replace("WORDS_STILL_N",str(WORDS_STILL)).replace("WORDS_EDGE_N",str(WORDS_EDGE)).replace("WORDS_REST_N",str(WORDS_REST)).replace("WORDS_MOST_N",str(WORDS_MOST)).replace("WORDS_LEARN_N",f"{WORDS_LEARN*H/1080:.2f}").replace("SURE_STEP_N",f"{SURE_STEP}u").replace("PARALLAX_K",str(PARALLAX)).replace("NEAR_SOFT_K",str(NEAR_SOFT)).replace("NEAR_K",str(NEAR)).replace("PICKS_UP_K",str(PICKS_UP)),"16 16")
    # **A pass of its own, and it can only add** (29 December 2026). Counted inside
    # "the camera" instead, the same test took a right pan away: Yozakura S01E14
    # 1:32, 50px a frame, went from 100% shown to 85-96% and 31 frames of it from
    # smooth to 24, with nothing sliding in it. Not explained: with the new part
    # switched off but its code left in, it still read 86-99%.
    p("a layer that slides",["NIL6","M1","L1","STL","CAM","ST"],16,16,"NIL14",1,"""shared float part[1024]; shared float all_[4];
float stl(vec2 q){ return imageLoad(STL,clamp(ivec2(q),ivec2(0),imageSize(STL)-1)).r; }
void hook(){ uint me=gl_LocalInvocationIndex; vec2 S=vec2(am_w,am_h); float R=0.5*max(S.x,S.y); vec4 sum=vec4(0.0);
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(hi.x<=lo.x){ lo=vec2(0.0); hi=S; }
  if(isnew==1u) for(int i=0;i<12;i++){ uint n=me+uint(i)*256u; vec2 q=(lo+(vec2(n%64u,n/64u)+0.5)/vec2(64.0,48.0)*(hi-lo))/S; q=(floor(q*M1_size)+0.5)*M1_pt; vec4 m=M1_tex(q); bool back=(n/64u+n)%2u==1u;
    vec2 u=back?m.zw:m.xy; vec4 o=M1_tex(q+(back?-u:u)/S); float gap=length((back?o.xy:o.zw)-u);
    vec2 mid=q*S+(back?-0.5:0.5)*u; vec3 z=vec3(1.0,(mid-0.5*S)/R); vec2 mv=vec2(dot(ca.xyz,z),dot(cb.xyz,z)), a=mid-0.5*u, b=mid+0.5*u;
    if(any(lessThan(min(a,b),lo+6.0))||any(greaterThan(max(a,b),hi-6.0))||stl(mid)>0.5) continue;
    float d=0.0, d0=0.0, dc=0.0, l0=9.0, l1=-9.0;
    for(int j=0;j<5;j++){ vec2 h=vec2(j==1?-4.0:(j==2?4.0:0.0),j==3?-4.0:(j==4?4.0:0.0)); float e=L1_tex((a+h)/S).r, f=L1_tex((b+h)/S).g; d+=0.2*abs(e-f); d0+=0.2*abs(L1_tex((mid+h)/S).r-L1_tex((mid+h)/S).g); dc+=0.2*abs(L1_tex((mid-0.5*mv+h)/S).r-L1_tex((mid+0.5*mv+h)/S).g); l0=min(l0,min(e,f)); l1=max(l1,max(e,f)); }
    float k=smoothstep(0.015,0.08,l1-l0), l=length(mv), by=abs(dot(u-mv,mv))/max(l,1e-3), over=abs(u.x*mv.y-u.y*mv.x)/max(l,1e-3); vec2 off=u-mv;
    bool found= gap<1.5+0.03*length(u)&&d<0.01+0.15*(l1-l0), with= dc<0.01+0.15*(l1-l0)||(found&&length(off)<max(1.5,PARALLAX_K*l)), side= found&&!with&&by<max(1.0,PARALLAX_K*l)&&over<ACROSS_N&&length(off)<length(u)&&d<d0;
    sum+=k*vec4(1.0,float(with),float(side),float(!found)); }
  for(int j=0;j<4;j++) part[me*4u+uint(j)]=sum[j];
  barrier(); if(me<4u){ float t=0.0; for(uint n=0u;n<256u;n++) t+=part[n*4u+me]; all_[me]=t; }
  barrier(); if(me==0u&&isnew==1u){ float n=max(all_[0],1e-3), far=0.0; slid=all_[2]/n; float all=(all_[1]+all_[2]+min(all_[3],HIDDEN_K*all_[2]))/n;
    for(int i=0;i<4;i++){ vec3 k=vec3(1.0,i%2==0?-1.0:1.0,i<2?-0.5:0.5); far=max(far,length(vec2(dot(ca.xyz,k),dot(cb.xyz,k)))); }
    bool cut= age==0u, yes= !cut&&all_[0]>4.0&&slid>SLIDES_K&&all>(slides>=3u?SLIDES_ON:SHOWN_LO)&&slowrun==0u&&far>0.6&&alive==0u&&wordy==0u&&maybe==0u;
    slides= cut?3u:(yes?min(slides+1u,9u):0u);
    if(yes&&(slides>=3u||went>0.5)) carry=max(carry,min(1.0,went+0.25)*smoothstep(0.3,0.6,far));
    went= cut?0.0:carry; } imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(0.0)); }""".replace("PARALLAX_K",str(PARALLAX)).replace("HIDDEN_K",str(HIDDEN)).replace("SLIDES_K",str(SLIDES)).replace("SLIDES_ON",str(SLIDES_ON)).replace("SHOWN_LO",str(SHOWN[0])).replace("ACROSS_N",f"{ACROSS*H/1080:.2f}"),"16 16")
    # **After the camera, with this pair's camera** (21 December 2026, his
    # picture of A-Rank E07 6:22: bands of a roof's tile rows drawn broken).
    # These passes ran before the camera was found and asked the last pair's;
    # that camera was slowing from 16 to 8px a frame, 4-6px a frame off, so a
    # roof of rows repeating at about that spacing matched better standing
    # still than where the stale camera put it - 23-30 thousand pixels of it
    # a frame called still. Found now, the camera's own decision reads the
    # still layer the pair before left (one frame late, which a title does not
    # notice).
    # **What the camera follows** (22 December 2026, the same snowmobile once its
    # specks were gone: "it is shaking"). The background goes 24px a frame and
    # the sled 4 up the picture; carried with the snow it slid away from its
    # place and was set back, 24 times a second. SHOWN could not see it: the
    # sled is 2% of the camera's 3,072 places, so 0.98 of the picture was
    # reproduced. So every 8px cell is asked: a motion both searches agree on,
    # that reproduces it where the camera's does not. The sled is 0.25-0.65% of
    # the picture on nearly every frame.
    # Showing the film's own frames for the shot was tried first and refused on
    # sight ("the whole scene is stuttering now"): the snow then jumps 24px a
    # frame. So the one thing goes along its own path and the picture along the
    # camera's. Its step per refresh at 240Hz: worst 23.3px carried with the
    # snow, 1.4 now, and the snow glides; frames held back and remade are 1.8
    # levels off around it, from 15.5. This is a narrow piece of what "Full"
    # did, and it is kept narrow: ONE motion, shared by ONE_THING of what moves
    # apart, under a camera going FAST. What still shows, for a few pixels: its
    # edge while a tree passes in front, and the track right behind it, which
    # the film redraws every frame.
    # Three wrong turns, each caught on a scene he had approved:
    # - "nearly standing still" missed the sled's first 0.7s, when it climbs as
    #   fast as the camera pans;
    # - "far from the camera's motion" refused the harbour (A-Rank E01 5:24),
    #   whose ship is a nearer layer of the same pan. Layers of a pan all move
    #   along the camera's line, faster or slower; a subject does not;
    # - one frame's count refused a tilt over a field (E07 6:16), whose figures,
    #   drawn on threes, count on every third frame.
    # With all three: carry of E01 5:20, 5:24, 10:06, its ED and E07 6:16
    # the same as without this, frame for frame.
    p("what the camera follows",["NIL6","M1","L1","STL","CAM","ST"],(W2+3)//4,(H2+3)//4,"FC",4,"""void hook(){ imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(0.0)); if(isnew==0u) return; vec2 S=vec2(am_w,am_h), c=(vec2(gl_GlobalInvocationID.xy)+0.5)*8.0; vec2 u=M1_tex(c/S).xy;
  vec3 z=vec3(1.0,(c-0.5*S)/(0.5*max(S.x,S.y))); vec2 m=vec2(dot(ca.xyz,z),dot(cb.xyz,z)); float lu=length(u);
  if(length(m)<(trail+person>0u?0.5:1.0)*FAST_N*am_h||lu<0.75||dot(u,m)>FOLLOW_ALONG_K*dot(m,m)) return;
  vec2 lo=vec2(x0,y0)*2.0+8.0, hi=vec2(x1,y1)*2.0-6.0; if(any(lessThan(min(c,c+m),lo))||any(greaterThan(max(c,c+m),hi))) return;
  if(length(M1_tex((c+u)/S).zw-u)>1.5) return;
  float a0=9.0, a1=-9.0, du=0.0, dc=0.0, ds=0.0; for(int j=0;j<9;j++){ vec2 o=vec2(j%3-1,j/3-1)*4.0; float a=L1_tex((c+o)/S).r; a0=min(a0,a); a1=max(a1,a);
    du+=abs(a-L1_tex((c+u+o)/S).g); dc+=abs(a-L1_tex((c+m+o)/S).g); ds+=abs(a-L1_tex((c+o)/S).g); }
  float r=a1-a0; du/=9.0; dc/=9.0; ds/=9.0;
  if(r>0.08&&du<0.01+0.1*r&&dc>0.02+0.15*r&&dc>2.0*du&&ds>2.0*du&&imageLoad(STL,ivec2(c)).r<0.5){ atomicAdd(fol,1u); atomicAdd(folx,uint(clamp(u.x*16.0+8192.5,0.0,16384.0))); atomicAdd(foly,uint(clamp(u.y*16.0+8192.5,0.0,16384.0))); imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(u,1.0,0.0)); } }""".replace("FAST_N",str(FAST)).replace("FOLLOW_ALONG_K",str(FOLLOW_ALONG)))
    p("its one motion",["FC","CAM","ST"],1,1,"NIL9",1,"""void hook(){ if(isnew==1u){ follows=float(fol)*64.0/(am_w*am_h); if(fol>0u){ subx=(float(folx)/float(fol)-8192.0)/16.0; suby=(float(foly)/float(fol)-8192.0)/16.0; } folx=0u; foly=0u; agree=0u; } imageStore(out_image,ivec2(0),vec4(0.0)); }""","1 1")
    p("and who shares it",["NIL9","FC","CAM","ST"],(W2+3)//4,(H2+3)//4,"FG",1,"""void hook(){ if(isnew==0u) return; vec4 c=FC_tex((vec2(gl_GlobalInvocationID.xy)+0.5)*FC_pt); bool y=c.z>0.5&&length(c.xy-vec2(subx,suby))<3.0;
  if(y){ uvec2 g=gl_GlobalInvocationID.xy; atomicAdd(wx,g.x); atomicAdd(wy,g.y); atomicAdd(wxx,g.x*g.x); atomicAdd(wyy,g.y*g.y); atomicAdd(agree,1u); atomicAdd(folx,uint(clamp(c.x*16.0+8192.5,0.0,16384.0))); atomicAdd(foly,uint(clamp(c.y*16.0+8192.5,0.0,16384.0))); } imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(y?1.0:0.0)); }""")
    p("is it one thing",["FG","CAM","ST"],1,1,"NIL10",1,"""void hook(){ if(isnew==1u){ float n=max(float(agree),1.0); vec2 mid=vec2(float(wx),float(wy))/n; spread=8.0*sqrt(max(float(wxx)/n+float(wyy)/n-dot(mid,mid),0.0))/am_w; wx=0u; wy=0u; wxx=0u; wyy=0u; bool one= agree>0u&&float(agree)>ONE_THING*float(fol); if(agree>0u){ subx=(float(folx)/float(agree)-8192.0)/16.0; suby=(float(foly)/float(agree)-8192.0)/16.0; }
  if(float(csum)/4096.0/max(float(ccnt),1.0)>0.045){ folrun=0u; trail=0u; person=0u; bigrun=0u; slowrun=0u; } else { float s=one?float(agree)*64.0/(am_w*am_h):0.0; folrun= s>FOLLOWED_N&&spread<THING_WIDE_N?folrun+1u:0u; bigrun= s>THING_MOST_N?bigrun+1u:0u; person= bigrun>=FOLLOW_RUN_N||(person>0u&&s>0.3*THING_MOST_N)?1u:0u;
    if(person==0u&&s<THING_MOST_N&&spread<THING_WIDE_N&&((folrun>=FOLLOW_RUN_N&&length(vec2(ca.x,cb.x))>THING_FAST_N*am_w)||(trail>0u&&s>0.2*FOLLOWED_N))) trail=min(trail+1u,2u); else trail=0u; if(person>0u){ carry=0.0; good=0u; } float cm=length(vec2(ca.x,cb.x)); slowrun= trail==0u&&shows>SLOW_SHOWN_N&&float(agree)*64.0/(am_w*am_h)>SLOW_SHARE_N&&length(vec2(subx,suby))<SLOW_MOST_N*cm&&cm<THING_FAST_N*am_w?slowrun+1u:0u; if(slowrun>=FOLLOW_RUN_N) alive=JUMP_HOLD_N; if(slowrun>=FOLLOW_RUN_N||(slowrun>0u&&age<6u)){ carry=0.0; good=0u; }
    if(trail==2u){ orgx+=subx; orgy+=suby; } else { orgx=0.0; orgy=0.0; } }
  fol=0u; folx=0u; foly=0u; } imageStore(out_image,ivec2(0),vec4(0.0)); }""".replace("ONE_THING",str(ONE_THING)).replace("SLOW_SHARE_N",str(SLOW_SHARE)).replace("SLOW_MOST_N",str(SLOW_MOST)).replace("SLOW_SHOWN_N",str(SLOW_SHOWN)).replace("JUMP_HOLD_N",f"{JUMP_HOLD}u").replace("FOLLOWED_N",str(FOLLOWED)).replace("FOLLOW_RUN_N",f"{FOLLOW_RUN}u").replace("THING_MOST_N",str(THING_MOST)).replace("THING_FAST_N",str(THING_FAST)).replace("THING_WIDE_N",str(THING_WIDE)),"1 1")
    for name,i in (("H0","1u-cur"),("H1","cur")):
        p("in colour",["NIL10","F0","F1","CAM","ST"],W2,H2,name,3,LOAD+f"""void hook(){{ if(isnew==0u||trail==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec3 s=vec3(0.0); for(int j=0;j<4;j++) s+=fr({i},o*2+ivec2(j%2,j/2)).rgb; imageStore(out_image,o,vec4(0.25*s,1.0)); }}""")
    # Which pixels, at half size, in each frame: 1 only its motion explains, -1
    # only the camera's does, 0 either (a flat inside, plain snow).
    p("whose pixels",["H0","H1","FG","L1","CAM","ST"],W2,H2,"WP",2,"""float far(vec3 a, vec3 b){ a=abs(a-b); return max(a.r,max(a.g,a.b)); }
void hook(){ if(isnew==0u||trail==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 c=vec2(o)+0.5, S=vec2(am_w,am_h); vec2 r=vec2(0.0);
  float near=0.0; for(int j=0;j<49;j++) near=max(near,FG_tex(c*L1_pt+vec2(j%7-3,j/7-3)*1.5*FG_pt).r);
  if(near>0.0){ vec3 z=vec3(1.0,(c*2.0-0.5*S)/(0.5*max(S.x,S.y))); vec2 m=0.5*vec2(dot(ca.xyz,z),dot(cb.xyz,z)), s=0.5*vec2(subx,suby);
    for(int d=0;d<2;d++){ float es=0.0, em=0.0; for(int j=0;j<9;j++){ vec2 q=c+vec2(j%3-1,j/3-1);
        if(d==0){ vec3 a=H0_tex(q*L1_pt).rgb; es+=far(a,H1_tex((q+s)*L1_pt).rgb); em+=far(a,H1_tex((q+m)*L1_pt).rgb); }
        else { vec3 a=H1_tex(q*L1_pt).rgb; es+=far(a,H0_tex((q-s)*L1_pt).rgb); em+=far(a,H0_tex((q-m)*L1_pt).rgb); } }
      es/=9.0; em/=9.0; float v= em>0.016+2.0*es?1.0:(es>0.016+2.0*em?-1.0:0.0); if(d==0) r.x=v; else r.y=v; } }
  imageStore(out_image,o,vec4(r,0.0,0.0)); }""")
    # Its flat insides are filled by closing the gaps between those that are.
    def sweep(src,dst,axis,grow,desc):
        op="max" if grow else "min"; n=FILL if grow else FILL-1
        first= f"vec2 v={src}_tex(c*{src}_pt).rg;" + (" v=max(v,vec2(0.0));" if src=="WP" else "")
        p(desc,[src,"CAM","ST"],W2,H2,dst,2,f"""void hook(){{ if(isnew==0u||trail==0u) return; vec2 c=vec2(gl_GlobalInvocationID.xy)+0.5; {first}
  for(int j=1;j<={n};j++){{ vec2 h={'vec2(j,0)' if axis==0 else 'vec2(0,j)'}; v={op}(v,{op}({src}_tex((c+h)*{src}_pt).rg,{src}_tex((c-h)*{src}_pt).rg)); }}
  imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(v,0.0,0.0)); }}""")
    sweep("WP","G1",0,True,"grow across"); sweep("G1","G2",1,True,"grow down"); sweep("G2","G3",0,False,"shrink across"); sweep("G3","G4",1,False,"shrink down")
    # What it looks like is remembered, so what covers it is not taken for it.
    TPLF = """vec3 half_(ivec2 o){ return H1_tex((vec2(o)+0.5)*H1_pt).rgb; }
ivec2 wrap(ivec2 i){ ivec2 n=imageSize(TPL); return ((i%n)+n)%n; }
"""
    p("the thing",["G4","WP","H1","SUB","TPL","CAM","ST"],(W2+7)//8,(H2+7)//8,"NIL11",1,TPLF+"""void hook(){ if(isnew==0u||trail==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 q=vec2(o)+0.5; if(q.x>G4_size.x||q.y>G4_size.y) return; vec2 v=G4_tex(q*G4_pt).rg, w=WP_tex(q*WP_pt).rg;
  float was=imageLoad(SUB,o).g, a= v.x>0.5&&w.x>-0.5?1.0:0.0, b= v.y>0.5&&w.y>-0.5?1.0:0.0, front=0.0, act= b>0.5?0.34:(w.y<-0.5?-1.0:-0.25);
  if(trail==2u){ a= was>0.5?1.0:(w.x>0.5?a:0.0); vec2 h=vec2(o)-0.5*vec2(orgx,orgy); ivec2 i=ivec2(floor(h)); vec2 f=h-vec2(i); float ok=1.0, d=0.0; vec3 l0=vec3(9.0), h0=vec3(-9.0);
    for(int j=0;j<9;j++){ ivec2 g=ivec2(j%3-1,j/3-1); vec4 A=imageLoad(TPL,wrap(i+g)),B=imageLoad(TPL,wrap(i+g+ivec2(1,0))),C=imageLoad(TPL,wrap(i+g+ivec2(0,1))),D=imageLoad(TPL,wrap(i+g+ivec2(1,1)));
      vec4 T=mix(mix(A,B,f.x),mix(C,D,f.x),f.y); if(j==4) ok=T.a; if(T.a>KNOWN){ l0=min(l0,T.rgb); h0=max(h0,T.rgb); vec3 e=abs(T.rgb-half_(o+g)); d+=max(e.r,max(e.g,e.b))*(j==4?3.0:1.0)/11.0; } }
    if(ok>KNOWN){ vec3 k=h0-l0; bool same= d<0.04+0.2*max(k.r,max(k.g,k.b)); if(b>0.5&&w.y>0.5) same=true; bool cams=w.y<-0.5; act= !same?0.0:(cams?-1.0:(b>0.5?0.34:-0.25)); b= same&&!cams?1.0:0.0; front= same?0.0:1.0; } }
  imageStore(SUB,o,vec4(a,b,front,act)); }""".replace("KNOWN","0.95"),"1 1 8 8")
    p("remember it",["NIL11","H1","SUB","TPL","CAM","ST"],(W2+7)//8,(H2+7)//8,"NIL12",1,TPLF+"""void hook(){ if(isnew==0u||trail==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy), n=imageSize(TPL); if(o.x>=n.x||o.y>=n.y) return;
  vec2 h=vec2(o)+0.5*vec2(orgx,orgy); h-=floor(h/vec2(n))*vec2(n); ivec2 i=ivec2(floor(h)); vec2 f=h-vec2(i);
  vec4 old= trail==1u?vec4(0.0):imageLoad(TPL,o); float d=min(min(imageLoad(SUB,i).a,imageLoad(SUB,wrap(i+ivec2(1,0))).a),min(imageLoad(SUB,wrap(i+ivec2(0,1))).a,imageLoad(SUB,wrap(i+ivec2(1,1))).a));
  float known=clamp(old.a+d,0.0,2.0); vec3 c= d>0.0?mix(mix(half_(i),half_(i+ivec2(1,0)),f.x),mix(half_(i+ivec2(0,1)),half_(i+ivec2(1,1)),f.x),f.y):old.rgb;
  imageStore(TPL,o,vec4(c,known)); }""","1 1 8 8")
    p("still places",["NIL12","F0","F1","M1","CAM","ST"],W,H,"SS",4,LOAD+"""void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); uint P=1u-cur, C=cur; vec2 S=vec2(am_w,am_h);
  vec3 z=vec3(1.0,(vec2(o)+0.5-0.5*S)/(0.5*max(S.x,S.y))); vec2 mf=vec2(dot(ca.xyz,z),dot(cb.xyz,z)); ivec2 m=ivec2(round(mf));
  ivec2 w=ivec2(round(mf/max(length(mf),1e-3)*STAY_ALONG_PX));
  vec2 vl=M1_tex((vec2(o)+0.5)/S).xy; ivec2 ml=ivec2(round(vl)), wl=length(vl-mf)>0.5*length(mf)?w:ivec2(round(normalize(vl)*STAY_ALONG_PX));
  float lo=9.0, hi=-9.0, dx=0.0; vec3 s1=vec3(0.0), s2=vec3(0.0); float sab=0.0, smb=0.0, along=0.0, own_way=0.0, sl_=0.0, sll=0.0, slb=0.0;
  for(int j=0;j<9;j++){ ivec2 t=o+ivec2(j%3-1,j/3-1); float a=fr(P,t).a, b=fr(C,t).a, c=fr(P,t-m).a, d=fr(P,t-ml).a; lo=min(lo,min(a,b)); hi=max(hi,max(a,b));
    s1+=vec3(a,b,c); s2+=vec3(a*a,b*b,c*c); sab+=a*b; smb+=c*b; along=max(along,abs(a-fr(P,t+w).a)); own_way=max(own_way,abs(a-fr(P,t+wl).a)); dx=max(dx,abs(a-b)); sl_+=d; sll+=d*d; slb+=d*b; }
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
  // **The way is this place's own, too** (29 December 2026, S01E21 20:55: the
  // upright edges of a door frame in steps). A tilt of 15px a frame whose
  // layers also slide sideways: an edge slanted along its own layer's motion
  // changes along the camera's way, looks the same where it stands, and was
  // held. So it must change along the block search's motion as well, where that
  // is within half the camera's; anything further off is noise around printed
  // words (used everywhere, S01E08's building name changed in 144 of 671
  // pictures, for the worse; so limited, in none).
  // A pattern along the way is not refused, only not taken on its own word:
  // like a flat inside, it joins a still thing whose edges are found near it
  // (alone, the top edge of フ along the pan was carried and its corner notched).
  bool like= hi-lo>STAY_EDGE&&v.x>STAY_SD*STAY_SD&&v.y>STAY_SD*STAY_SD&&cs>STAY_CORR&&cs>cm+STAY_BEAT&&(dx<STAY_EXACT||length(vl)<STAY_LOCAL_MIN||length(vl-mf)<STAY_LOCAL_MIN||cs>cl+STAY_BEAT);
  bool kept= like&&min(along,own_way)>STAY_ALONG*(hi-lo);
  float own=abs(fr(P,o).a-fr(C,o).a);
  bool drifts= hi-lo>STAY_EDGE&&length(vl)>0.75&&length(vl)<STAY_DRIFT_PX&&(length(vl)<0.5*length(mf)||length(vl-mf)>0.75*length(mf))&&cl>STAY_CORR&&cl>cs+STAY_BEAT;
  float white=0.0, black=0.0; if(kept) for(int j=0;j<9;j++){ ivec2 t=o+ivec2(j%3-1,j/3-1); vec3 g=min(fr(P,t).rgb,fr(C,t).rgb), d=max(fr(P,t).rgb,fr(C,t).rgb); if(min(g.r,min(g.g,g.b))>INK_BRIGHT) white=1.0; if(max(d.r,max(d.g,d.b))<BLACK_IS) black=1.0; }
  imageStore(out_image,o,vec4(kept?1.0:(like||own<STAY_OWN?0.5:0.0),drifts?1.0:0.0,white,black)); }""".replace("STAY_DRIFT_PX",str(STAY_DRIFT)).replace("STAY_EDGE",str(STAY_EDGE)).replace("STAY_SD",str(STAY_SD)).replace("STAY_CORR",str(STAY_CORR)).replace("STAY_OWN",str(STAY_OWN)).replace("STAY_BEAT",str(STAY_BEAT)).replace("STAY_LOCAL_MIN",str(STAY_LOCAL_MIN)).replace("STAY_EXACT",str(STAY_EXACT)).replace("INK_BRIGHT",str(INK_BRIGHT)).replace("BLACK_IS",str(BLACK)).replace("STAY_ALONG_PX",str(STAY_ALONG[0])).replace("STAY_ALONG",str(STAY_ALONG[1])))
    # **A still thing is still all over** (22 December 2026, his picture of
    # Family Guy S09E07 17:17-17:21: a snowmobile full of white and black
    # specks). The camera follows it at 24px a frame and it drifts 2-4px up the
    # picture. A stretch of its outline that runs along that drift is the same
    # in both frames where it stands, and is not where the camera would put it,
    # so every test of one place calls it still, frame after frame; it was
    # pinned and the rest of the sled carried. Its other edges say what it does:
    # they match at the drift and not standing still. A title has none of those.
    # Pinned pixels on the sled, mean a refresh: 1,127 -> 4. Titles over a
    # moving camera (A-Rank E01 5:20 and its ED at 22:26): 0.0% and 0.1% lost.
    p("how the edges around vote",["SS","ST"],(W+7)//8,(H+7)//8,"SV",4,"""void hook(){ if(isnew==0u) return; vec2 o=vec2(gl_GlobalInvocationID.xy)*8.0; vec4 n=vec4(0.0);
  for(int j=0;j<64;j++){ vec4 s=SS_tex((o+vec2(j%8,j/8)+0.5)*SS_pt); n+=vec4(s.r>0.75?1.0:0.0,s.gba); }
  imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),n/64.0); }""")
    # **Still in this pair of frames and the last** (the same picture, after
    # the two tests above): a moving mesh still lines up with itself here and
    # there, by accident - at another place each frame as the ship goes. A
    # title is still frame after frame. So an edge counts only if it was one
    # within a pixel of here in the pair before (STP, written below); a title
    # fading in loses its first, faintest frame. (No `break` or early `return`
    # in these loops: D3D's compiler refuses what SPIRV-Cross makes of a break
    # out of the nested loop - "cannot use casts on l-values" - and the shader
    # then never ran on his machine, while Vulkan's compiler took it.)
    # **Two edges together, looked for at every pixel** (24 December 2026, his
    # picture of A-Rank E16 9:45: printed words with dots round every letter). One
    # was enough, looked for at every second pixel, so a single accident pinned a
    # 9x9 lattice of dots around itself. The same dots were on a mug (Silicon
    # Valley S05E06 7:18) and a shirt (S06E01 7:14), which are no titles at all:
    # they have no STAY_MANY edges, and a thing drifting any way but the camera's
    # says so now (`drifts`; it was counted only under half the camera's speed).
    p("the still thing",["SS","SV","STL","STP","F0","F1","CAM","ST"],(W+7)//8,(H+7)//8,"NIL7",1,LOAD+f"""bool was(ivec2 q){{ ivec2 m=imageSize(STP)-1; float b=0.0; for(int j=0;j<9;j++) b=max(b,imageLoad(STP,clamp(q+ivec2(j%3-1,j/3-1),ivec2(0),m)).r); return b>0.5; }}
float lo_(vec3 v){{ return min(v.r,min(v.g,v.b)); }}
float hi_(vec3 v){{ return max(v.r,max(v.g,v.b)); }}
bool vivid(vec3 c){{ return hi_(c)>{INK_BRIGHT}&&hi_(c)-lo_(c)>{INK_VIVID}; }}
// 1 dark, 2 bright, 4 vivid, 0 none of them or not the same in both frames.
uint ink(ivec2 q){{ vec3 a=fr(0u,q).rgb, b=fr(1u,q).rgb; if(hi_(abs(a-b))>0.1) return 0u; return hi_(max(a,b))<{INK_DARK}?1u:(lo_(min(a,b))>{INK_BRIGHT}?2u:(vivid(b)?4u:0u)); }}
// Clearly another brightness, not the speckle of dark cloth.
bool far_(ivec2 q, uint k){{ vec3 a=fr(0u,q).rgb, b=fr(1u,q).rgb; return k==1u?hi_(max(a,b))>{INK_DARK}+{INK_CLEAR}:(k==2u?lo_(min(a,b))<{INK_BRIGHT}-{INK_CLEAR}:!vivid(b)); }}
// Printed black, not something dark: it or a pixel beside it is black.
bool pure(ivec2 o){{ float a=9.0; for(int j=0;j<9;j++){{ ivec2 q=o+ivec2(j%3-1,j/3-1); a=min(a,hi_(max(fr(0u,q).rgb,fr(1u,q).rgb))); }} return a<{BLACK}; }}
// Which inks the still edges round here are printed in: 2 white, 1 black.
uint around(ivec2 o){{ vec4 n=vec4(0.0); for(int j=0;j<49;j++) n+=4.0*SV_tex((vec2(o)+0.5)/8.0*SV_pt+2.0*vec2(j%7-3,j/7-3)*SV_pt); if(n.x*64.0<{STAY_MANY}.0||n.y>={STAY_VOTE}*n.x) return 0u; return (n.z>{WHITE_MOST}*n.x?2u:0u)+(n.w>{BLACK_MOST}*n.x?1u:0u); }}
void hook(){{ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); if(o.x>=int(SS_size.x)||o.y>=int(SS_size.y)) return;
  float s=SS_tex((vec2(o)+0.5)*SS_pt).r, v=0.0, near=0.0;
  if(s>0.25&&(s<0.75||was(o))) for(int y=-{STAY_REACH};y<={STAY_REACH};y++)for(int x=-{STAY_REACH};x<={STAY_REACH};x++) if(near<{STAY_SOME}.0&&SS_tex((vec2(o)+0.5+vec2(x,y))*SS_pt).r>0.75&&was(o+ivec2(x,y))) near+=1.0;
  v= near>={STAY_SOME}.0?1.0:0.0;
  if(v>0.0){{ vec2 n=vec2(0.0); for(int j=0;j<49;j++) n+=SV_tex((vec2(o)+0.5)/8.0*SV_pt+vec2(j%7-3,j/7-3)*SV_pt).rg; if((n.y>{STAY_VOTE}*n.x||n.x*64.0<{STAY_MANY}.0)&&around(o)==0u) v=0.0; }}
  bool band=float(o.y)>mix(float(y0)*2.0,float(y1)*2.0+2.0,1.0-{WORDS_BAND});
  if((wordy==0u||!band)&&imageLoad(STP,o).r>0.5){{ atomicAdd(stood,1u); if(SS_tex((vec2(o)+0.5)*SS_pt).g>0.5) atomicAdd(jumped,1u); }}
  if(band){{
    if(s>0.75&&v>0.0){{ float a=9.0, b=-9.0; bool vv=false; for(int j=0;j<9;j++){{ vec3 c=fr(cur,o+ivec2(j%3-1,j/3-1)).rgb; vv=vv||vivid(c); a=min(a,hi_(c)); b=max(b,lo_(c)); }} atomicAdd(edges,1u); if(a<{INK_DARK}) atomicAdd(darks,1u); if(b>{INK_BRIGHT}) atomicAdd(brights,1u); if(vv) atomicAdd(vivids,1u); }}
  }}
  bool said=band&&wordy>0u&&inks>0u; uint k= v<0.5&&(!said||imageLoad(STP,o).r>-0.05)?ink(o):0u, may=inks; if(!said){{ if(k==4u||(k==1u&&!pure(o))) k=0u; may= k==0u?0u:(k==1u&&imageLoad(STP,o).r>0.2?1u:around(o)); }}
    // Held before is asked of STP (a quarter there), not of STS: that is an average
    // over 9px, and the 8px side of a frame never reads whole in it.
    // (Arrays: D3D's compiler refuses a vector written to by a loop's index.)
    if(k>0u&&(may&k)>0u){{ if(imageLoad(STL,o).r>0.5||(!said&&k==1u&&imageLoad(STP,o).r>0.2)) v=1.0; else {{
      vec2 w=vec2(ca.x,cb.x); if(!said){{ vec3 z=vec3(1.0,(vec2(o)+0.5-0.5*vec2(am_w,am_h))/(0.5*max(am_w,am_h))); w=vec2(dot(ca.xyz,z),dot(cb.xyz,z)); }} w/=max(length(w),1e-3); vec2 n=vec2(-w.y,w.x), x=vec2(o)+0.5; float one[4], two[4], on[4], c1[4], c2[4]; for(int i=0;i<4;i++){{ one[i]=0.0; two[i]=0.0; c1[i]=0.0; c2[i]=0.0; on[i]=1.0; }}
      for(int j={INK_THICK}/3;j<={INK_THICK};j+={INK_THICK}/3)for(int i=0;i<4;i++){{ vec2 h=(i==0?n:(i==1?w:(i==2?0.7071*(n+w):0.7071*(n-w))))*float(j); if(ink(ivec2(x+h))!=k) one[i]=1.0; if(ink(ivec2(x-h))!=k) two[i]=1.0; if(far_(ivec2(x+h),k)) c1[i]=1.0; if(far_(ivec2(x-h),k)) c2[i]=1.0; }}
      float clear=c1[0]*c2[0]+c1[1]*c2[1]+c1[2]*c2[2]+c1[3]*c2[3];
      if(one[0]*two[0]+one[1]*two[1]+one[2]*two[2]+one[3]*two[3]>0.5) for(int j=1;j<={INK_REACH};j++) for(int i=0;i<4;i++) if(v<0.5&&on[i]>0.5){{ ivec2 q=ivec2(x+(i<2?w:n)*float(i%2==0?j:-j)); bool same=ink(q)==k; if(same&&clear>0.5&&imageLoad(STP,q).r>0.2) v=1.0; if(SS_tex((vec2(q)+0.5)*SS_pt).r>0.75&&was(q)) v=1.0; if(!same) on[i]=0.0; }} }} }}
  imageStore(STL,o,vec4(v)); }}""","1 1 8 8")
    p("is it alive",["NIL7","CAM","ST"],1,1,"NIL13",1,f"""void hook(){{ if(isnew==1u){{ if(shows>0.8&&float(jumped)>{JUMP_MANY}*am_w*am_h&&float(jumped)>{JUMP_SHARE}*float(stood)){{ alive={JUMP_HOLD}u; carry=0.0; good=0u; }}
    float now=float(stood), most={STOOD_MANY}*am_w*am_h; bool quick= length(vec2(ca.x,cb.x))>{THING_FAST}*am_w; if(age==0u){{ stoodat=0.0; gone=0u; }}
    if(stoodat>0.0&&now<{GONE}*stoodat){{ gone+=1u; if(quick&&age<{SETTLE}u) carry=0.0; if(gone>{GONE_FRAMES}u){{ stoodat=0.0; gone=0u; }} }}
    else if(now>most){{ if(gone>0u&&quick&&now>{RETURNS}*stoodat){{ alive={JUMP_HOLD}u; carry=0.0; good=0u; }} else if(quick&&stoodat<=0.0&&age<{SETTLE}u) carry=0.0; stoodat=now; gone=0u; }}
    stood=0u; jumped=0u; }}
  imageStore(out_image,ivec2(0),vec4(0.0)); }}""","1 1")
    # **A soft margin round the letters** (the same picture). Holding just what was
    # found still, the picture gliding past picked up the letters' thin shadow, and
    # at each pixel it was one frame or the other. So STS is how much of what is
    # within 4px is held; the draw holds from STAY_SOFT of it, and takes less of
    # the frame that has a letter where it looks, a little at a time. Specks the
    # film does not have, a picture, round those words: 94 (530 at worst), 26 with
    # the two edges alone, 2 with both (51 at worst). A title fading in over a pan
    # (E01 5:20) was broken for 7 film frames and is rough for one faint one. Nine
    # scenes with no words over a moving camera are the same to the pixel.
    # **Every pixel of the 9x9, not every second one** (30 December 2026, the same opening:
    # a grid of dots round the names). STL is speckled at its rim, and 25 samples two
    # apart see the even places or the odd ones, so neighbours disagreed and the draw
    # held every other pixel. The other 56 are read only where the first 25 disagree.
    p("for the next frame",["SS","NIL13","F0","F1","STL","STS","STP","CAM","ST"],(W+7)//8,(H+7)//8,"NIL8",1,LOAD+"""void hook(){ if(isnew==0u) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); if(o.x>=int(SS_size.x)||o.y>=int(SS_size.y)) return;
  float s=0.0; ivec2 m=imageSize(STL)-1; for(int j=0;j<25;j++) s+=imageLoad(STL,clamp(o+2*ivec2(j%5-2,j/5-2),ivec2(0),m)).r; if(s>0.0&&s<25.0){ for(int j=0;j<56;j++){ ivec2 h= j<16?2*ivec2(j%4,j/4)-3:(j<36?ivec2(2*((j-16)%5)-4,2*((j-16)/5)-3):ivec2(2*((j-36)%4)-3,2*((j-36)/4)-4)); s+=imageLoad(STL,clamp(o+h,ivec2(0),m)).r; } s/=81.0; } else s/=25.0; float w=kept>1u?imageLoad(STS,o).r:0.0; if(w>s){ vec3 d=abs(fr(0u,o).rgb-fr(1u,o).rgb); s=max(s,w*(knew>1u?1.0:1.0-smoothstep(0.05,0.1,max(d.r,max(d.g,d.b))))); if(s<0.02) s=0.0; } imageStore(STS,o,vec4(s));
  // What changes while the words are up is none of them, for ten frames (below 0).
  vec3 ch=abs(fr(0u,o).rgb-fr(1u,o).rgb); float was_=imageLoad(STP,o).r, no= kept>1u&&max(ch.r,max(ch.g,ch.b))>0.1?-1.0:min(was_<-0.05?was_+0.1:0.0,0.0);
  imageStore(STP,o,vec4(SS_tex((vec2(o)+0.5)*SS_pt).r>0.75?1.0:(imageLoad(STL,o).r>0.5?0.25:no))); }""","1 1 8 8")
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
    # **What is behind printed words** (24 December 2026, the same scene: scraps of
    # the picture round the letters). A letter hides the same place in both film
    # frames, so between them there was nothing to draw but the two mixed in place,
    # each line twice. Older frames have seen it, so while such words are up their
    # band's background is kept without them (BG0, BG1) and carried with the camera.
    # With it a letter is where the film differs from that background in both
    # frames, and its shadow is how much darker the film is, laid on whatever is
    # behind it now. Specks beyond the film's, a picture: 27 (756 at worst) -> 1 (69),
    # and on 9:41 226 with 3.52 -> 7. Paid for on the way:
    # - a letter's pixel missed for one frame was kept as background and then
    #   punched a hole in the letter (5,811 pixels at worst), so a place stays the
    #   letters' while the film shows the same there (STS, "for the next frame");
    # - a stroke along the camera's way looks the same moving or still and is never
    #   found: it is left alone where both frames and both ends agree, and is no
    #   background if it has a still edge beside it;
    # - filling in from the nearest places instead gave stripes (115-183 specks).
    # Only in that band and only while the words are there (wordy): on a shirt and on
    # lines in snow it made scraps of its own. Eighteen clips without such words are
    # the same to the pixel.
    BACK="float top(vec3 v){ return max(v.r,max(v.g,v.b)); }\nvec4 bg(uint i, ivec2 q){ q=clamp(q,ivec2(0),ivec2(int(am_w)-1,int(am_h)-1)); if(clean>0u&&i!=cur) return vec4(fr(i,q).rgb,1.0); return i==0u?imageLoad(BG0,q):imageLoad(BG1,q); }\n"
    p("what may be background",["NIL8","F0","F1","BG0","BG1","BGT","LAY","STS","CAM","ST"],(W+7)//8,(H+7)//8,"BGA",1,LOAD+BACK+"""float still(vec2 q){ return imageLoad(STS,clamp(ivec2(q),ivec2(0),imageSize(STS)-1)).r; }
void hook(){ if(isnew==0u||(wordy==0u&&maybe==0u)) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); if(o.x>=int(am_w)||o.y>=int(am_h)) return; vec2 x=vec2(o)+0.5; float s=still(x), c=s; for(int j=0;j<8;j++) c=max(c,still(x+4.0*vec2(cos(0.7854*float(j)),sin(0.7854*float(j)))));
  c=smoothstep(0.0,0.08,c); vec4 b=bg(1u-cur,o); vec3 f=fr(cur,o).rgb; float v=(kept>1u||clean>0u||maybe>0u)&&knew<4u?abs(b.a):0.0, own=0.0, new=0.0;
  if(b.a>0.0){ if(s>0.6) v=0.0; else if(top(abs(f-fr(1u-cur,o).rgb))<0.04){ if(c>0.0) v=0.0; else { vec2 a=vec2(ca.x,cb.x), n=vec2(-a.y,a.x)/max(length(a),1e-3); for(int j=0;j<4;j++){ ivec2 q=ivec2(x+n*(j<2?5.0:9.0)*(j%2==0?1.0:-1.0)); vec3 g=fr(cur,q).rgb; if(top(abs(g-f))>EDGE_N&&top(abs(g-fr(1u-cur,q).rgb))<0.04) own=1.0; } } } }
  if(young>0u){ vec2 S=vec2(am_w,am_h); float R=0.5*max(S.x,S.y); mat2 B=mat2(ca.y,cb.y,ca.z,cb.z)/R; vec2 a=vec2(ca.x,cb.x), e=x-(a+B*(inverse(mat2(1.0)+0.5*B)*(x-0.5*S-0.5*a)));
    if(all(greaterThan(e,vec2(2.0)))&&all(lessThan(e,S-2.0))&&x.y>mix(float(y0)*2.0,float(y1)*2.0+2.0,1.0-WORDS_BAND_N)-8.0){ ivec2 q=ivec2(floor(e-0.5)); vec3 l=vec3(9.0), h=vec3(-9.0); float t=1.0; for(int j=0;j<16;j++){ vec4 g=bg(1u-cur,q+ivec2(j%4-1,j/4-1)); l=min(l,g.rgb); h=max(h,g.rgb); t=min(t,abs(g.a)); }
      if(maybe>1u&&(o.x|o.y)%2==0&&t>0.5&&top(max(l-f,f-h))>NEW_HI){ atomicAdd(cnew,1u); if(imageLoad(LAY,o).a>0.5) atomicAdd(chere,1u); if(imageLoad(LAY,ivec2(e)).a>0.5) atomicAdd(calong,1u); }
      new=t*smoothstep(NEW_LO,NEW_HI,top(max(l-f,f-h))); } }
  imageStore(BGT,o,vec4(c,v,own,new)); }""".replace("EDGE_N",str(WORDS_EDGE)).replace("WORDS_BAND_N",str(WORDS_BAND)).replace("NEW_LO",str(WORDS_NEW[0])).replace("NEW_HI",str(WORDS_NEW[1])),"1 1 8 8")
    # Taken together with the camera's other answer (good_, carry_): see WORDS_COME.
    p("are they words?",["BGA","CAM","ST"],1,1,"BGC",1,"""void hook(){ if(isnew==1u&&alive==0u&&maybe>1u&&float(cnew)>200.0&&float(chere)>STAY0*float(cnew)&&float(chere-min(chere,calong))>STAY1*float(cnew)){ fades=1u; maybe=0u; good=good_; carry=carry_; wordy=12u; kept=2u; words=0u; }
  imageStore(out_image,ivec2(0),vec4(0.0)); }""".replace("STAY0",str(WORDS_STAY[0])).replace("STAY1",str(WORDS_STAY[1])),"1 1")
    p("behind the words",["BGC","F0","F1","BG0","BG1","BGT","LAY","STS","STL","CAM","ST"],(W+7)//8,(H+7)//8,"BGB",1,LOAD+_SAMPLE+BACK+"""vec4 last(vec2 q, vec3 at_x){ q-=0.5; vec2 b=floor(q), f=q-b; ivec2 o=ivec2(b); vec4 x=w4(f.x), y=w4(f.y); vec3 s=vec3(0.0), lo=vec3(9.0), hi=vec3(-9.0); vec4 g=vec4(0.0); float mn=1.0;
  for(int j=0;j<4;j++)for(int k=0;k<4;k++){ ivec2 n=clamp(o+ivec2(k-1,j-1),ivec2(0),imageSize(BGT)-1); vec3 c=bg(1u-cur,n).rgb; vec4 t=imageLoad(BGT,n); float v= t.b>0.5&&top(abs(c-at_x))<0.1?0.0:t.g; s+=c*x[k]*y[j]; mn=min(mn,v);
    if(j>0&&j<3&&k>0&&k<3){ lo=min(lo,c); hi=max(hi,c); g+=vec4(c,1.0)*v*(k==1?1.0-f.x:f.x)*(j==1?1.0-f.y:f.y); } }
  return g.a<0.01?vec4(0.0):vec4(mn>0.9?clamp(s,lo,hi):g.rgb/g.a,g.a); }
void hook(){ if(isnew==0u||(wordy==0u&&maybe==0u)) return; ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 S=vec2(am_w,am_h), x=vec2(o)+0.5; if(x.x>S.x||x.y>S.y) return; float c=imageLoad(BGT,o).r, nw=0.0; if(young>0u) for(int j=0;j<9;j++) nw=max(nw,imageLoad(BGT,clamp(o+3*ivec2(j%3-1,j/3-1),ivec2(0),imageSize(BGT)-1)).a); c=max(c,nw); vec3 f[2]; f[0]=fr(1u-cur,o).rgb; f[1]=fr(cur,o).rgb; vec4 v=vec4(f[1],1.0-c), lay=vec4(0.0,1.0,0.0,c);
  if(c>0.0){ float R=0.5*max(S.x,S.y); mat2 B=mat2(ca.y,cb.y,ca.z,cb.z)/R; vec2 a=vec2(ca.x,cb.x), z=inverse(mat2(1.0)+0.5*B)*(x-0.5*S-0.5*a), m=a+B*z, e=x-m;
    if((kept>1u||clean>0u||maybe>0u)&&knew<4u&&(carry>0.0||words>1u||maybe>0u)&&all(greaterThan(e,vec2(1.0)))&&all(lessThan(e,S-1.0))){ vec4 w=last(e,f[1]); float n=(1.0-c)+c*w.a; if(n>0.01) v=vec4(((1.0-c)*v.rgb+c*w.a*w.rgb)/n,-n); }
    float s=max(imageLoad(STS,o).r,nw); if(s>0.0){ vec4 b[2]; b[0]=bg(1u-cur,o); vec4 tr=imageLoad(BGT,o); b[0].a= tr.b>0.5||(b[0].a>0.0&&top(abs(f[0]-f[1]))<0.04)?0.0:tr.g; b[1]=v; float n=0.0, d=0.0, near=9.0, off=0.0; for(int i=0;i<2;i++) if(abs(b[i].a)>0.5){ n+=dot(f[i],b[i].rgb); d+=dot(b[i].rgb,b[i].rgb); near=min(near,top(abs(f[i]-b[i].rgb))); }
      float k= d<0.01?1.0:clamp(n/d,0.0,1.0); for(int i=0;i<2;i++) if(abs(b[i].a)>0.5) off=max(off,top(abs(f[i]-k*b[i].rgb)));
      float quick=smoothstep(2.0,5.0,length(m)); lay=vec4(smoothstep(SOFT0,SOFT1,s)*max(smoothstep(0.03,0.1,near),1.0-quick),k,d<0.01?0.0:(1.0-smoothstep(0.06,0.14,off))*smoothstep(0.01,0.06,d)*quick,c);
      // **Ink is held whatever is behind it** (27 December 2026, his second picture of
      // Yozakura S01E08 3:33: white flecks along the frame's lines). `near` asks if the
      // film differs from what is behind; with a window's dark outline behind a black
      // line it does not, the line was let go, and the glass beside the outline showed
      // through between the frames. Ink and the pixel round it are not asked.
      if(inks>0u){ float ink=0.0; for(int j=0;j<9;j++){ ivec2 q=o+ivec2(j%3-1,j/3-1); vec3 a_=fr(0u,q).rgb, b_=fr(1u,q).rgb; if(imageLoad(STL,q).r>0.5&&(((inks&1u)>0u&&top(max(a_,b_))<INK_DARK)||((inks&2u)>0u&&-top(-min(a_,b_))>INK_BRIGHT)||((inks&4u)>0u&&top(b_)>INK_BRIGHT&&top(b_)+top(-b_)>INK_VIVID))) ink=1.0; } if(ink>0.5) lay=vec4(1.0,k,0.0,c); } } }
  if(maybe>0u) lay.a=imageLoad(BGT,o).a; imageStore(LAY,o,lay); if(cur==0u) imageStore(BG0,o,v); else imageStore(BG1,o,v); }""".replace("SOFT0",str(STAY_SOFT[0])).replace("SOFT1",str(STAY_SOFT[1])).replace("INK_DARK",str(INK_DARK)).replace("INK_BRIGHT",str(INK_BRIGHT)).replace("INK_VIVID",str(INK_VIVID)),"1 1 8 8")
    p("draw",["BGB","F0","F1","BG0","BG1","LAY","STS","SUB","CAM","ST"],W,H,None,4,LOAD+_SAMPLE+BACK+"vec4 lay(vec2 q){ return imageLoad(LAY,clamp(ivec2(q),ivec2(0),imageSize(LAY)-1)); }\nfloat still(vec2 q){ return imageLoad(STS,clamp(ivec2(q),ivec2(0),imageSize(STS)-1)).r; }\nfloat soft(vec2 q){ return 1.0-smoothstep(SOFT0,SOFT1,still(q)); }\nvec4 back(uint i, vec2 q){ q-=0.5; vec2 b=floor(q), f=q-b; ivec2 o=ivec2(b); vec4 x=w4(f.x), y=w4(f.y); vec3 s=vec3(0.0), lo=vec3(9.0), hi=vec3(-9.0); vec4 g=vec4(0.0); float mn=1.0; for(int j=0;j<4;j++)for(int k=0;k<4;k++){ vec4 c=bg(i,o+ivec2(k-1,j-1)); float v=abs(c.a); s+=c.rgb*x[k]*y[j]; mn=min(mn,v); if(j>0&&j<3&&k>0&&k<3){ lo=min(lo,c.rgb); hi=max(hi,c.rgb); g+=vec4(c.rgb,1.0)*v*(k==1?1.0-f.x:f.x)*(j==1?1.0-f.y:f.y); } } return g.a<0.01?vec4(0.0):vec4(mn>0.9?clamp(s,lo,hi):g.rgb/g.a,g.a); }\nvec3 sub1(vec2 q){ vec2 h=q*0.5-0.5; ivec2 i=ivec2(floor(h)), n=imageSize(SUB)-1; vec2 f=h-vec2(i); return mix(mix(imageLoad(SUB,clamp(i,ivec2(0),n)).rgb,imageLoad(SUB,clamp(i+ivec2(1,0),ivec2(0),n)).rgb,f.x),mix(imageLoad(SUB,clamp(i+ivec2(0,1),ivec2(0),n)).rgb,imageLoad(SUB,clamp(i+ivec2(1,1),ivec2(0),n)).rgb,f.x),f.y); }\nvec3 sub(vec2 q){ vec3 s=sub1(q); for(int j=0;j<8;j++) s+=sub1(q+4.0*vec2(cos(0.7854*float(j)),sin(0.7854*float(j)))); return s/9.0; }\n".replace("SOFT0",str(STAY_SOFT[0])).replace("SOFT1",str(STAY_SOFT[1]))+f"""void hook(){{ ivec2 o=ivec2(gl_GlobalInvocationID.xy); vec2 x=vec2(o)+0.5, S=vec2(am_w,am_h); float t=clamp(phase,0.0,1.0); uint P=1u-cur, C=cur; bool early=t<0.5; vec3 r=fr(early?P:C,o).rgb;
  vec2 lo=vec2(x0,y0)*2.0, hi=vec2(x1,y1)*2.0+2.0; if(x0>0u) lo.x+=2.0; if(y0>0u) lo.y+=2.0; if(hi.x<S.x) hi.x-=2.0; if(hi.y<S.y) hi.y-=2.0;
  if(carry>0.0&&all(greaterThan(x,lo))&&all(lessThan(x,hi))){{ float u= early?t*carry:1.0-(1.0-t)*carry; float R=0.5*max(S.x,S.y); mat2 B=mat2(ca.y,cb.y,ca.z,cb.z)/R; vec2 a=vec2(ca.x,cb.x);
    vec2 z=inverse(mat2(1.0)+(u-0.5)*B)*(x-0.5*S-(u-0.5)*a); vec2 m=a+B*z; z+=0.5*S; vec2 e=z-0.5*m, l=z+0.5*m;
    bool oe=any(lessThan(e,lo))||any(greaterThan(e,hi)), ol=any(lessThan(l,lo))||any(greaterThan(l,hi));
    vec3 pl,ph,cl,ch; vec3 a_=at(P,clamp(e,lo+0.5,hi-0.5),pl,ph), b_=at(C,clamp(l,lo+0.5,hi-0.5),cl,ch);
    float k= oe&&!ol?1.0:(ol&&!oe?0.0:u);
    bool said= wordy>0u&&trail==0u&&x.y>mix(lo.y,hi.y,1.0-{WORDS_BAND}); float held=0.0, k0=k, he=0.0, hl=0.0, wp=0.0, wc=0.0; vec4 w=vec4(0.0);
    if(said){{ w=lay(x); he=lay(e).a; hl=lay(l).a; wp=(1.0-k)*(1.0-he); wc=k*(1.0-hl); k=wc/max(wp+wc,1e-4); }}
    if(!said){{ held=smoothstep({STAY_SOFT[0]},{STAY_SOFT[1]},still(x)); wp=(1.0-k)*(1.0-smoothstep({STAY_SOFT[0]},{STAY_SOFT[1]},still(e))), wc=k*(1.0-smoothstep({STAY_SOFT[0]},{STAY_SOFT[1]},still(l)));
    held=max(held,1.0-smoothstep(0.0,0.1,wp+wc)); k=wc/max(wp+wc,1e-4); }}
    if(trail>0u){{ vec2 s=vec2(subx,suby), se=x-u*s, sl=x+(1.0-u)*s; bool pe=sub(se).x>0.5, pc=sub(sl).y>0.5, be=sub(e).x<=0.5; vec3 at_l=sub(l); bool bl=at_l.y<=0.5;
      if((pe&&pc)||((pe||pc)&&!(be&&bl&&at_l.z>0.5))||(!be&&!bl)){{ k= pe==pc?u:(pe?0.0:1.0); a_=at(P,clamp(se,lo+0.5,hi-0.5),pl,ph); b_=at(C,clamp(sl,lo+0.5,hi-0.5),cl,ch); }}
      else if(!be) k=1.0; else if(!bl) k=0.0; }}
    if(!said){{
    if(k>=0.0) r= k<0.5?mix(a_,clamp(b_,pl,ph),k):mix(clamp(a_,cl,ch),b_,k); else r=mix(fr(P,o).rgb,fr(C,o).rgb,t);
    if(held>0.0&&k>=0.0) r=mix(r,mix(fr(P,o).rgb,fr(C,o).rgb,t),held); }}
    else {{
    vec3 now=mix(fr(P,o).rgb,fr(C,o).rgb,t); r= k<0.5?mix(a_,clamp(b_,pl,ph),k):mix(clamp(a_,cl,ch),b_,k);
    if(he>0.0&&hl>0.0){{ float miss=1.0-smoothstep(0.0,0.3,1.0-min(he,hl)); if(miss>0.0){{ vec4 g=back(C,l); vec3 q=now; if(g.a<1.0){{ float up=(1.0-k0)*soft(e), uc=k0*soft(l), v=uc/max(up+uc,1e-4); q=mix(now,v<0.5?mix(a_,clamp(b_,pl,ph),v):mix(clamp(a_,cl,ch),b_,v),smoothstep(0.0,0.1,up+uc)); }} r=mix(r,mix(q,g.rgb,g.a),miss); }} }}
    if(w.a>0.0) r=mix(mix(r,now,w.r),r*w.g,w.b);
    if(he>0.0||hl>0.0) r=mix(now,r,smoothstep(0.05,0.1,top(max(abs(fr(P,o).rgb-fr(C,o).rgb),max(abs(a_-now),abs(b_-now)))))); }} }}
  imageStore(out_image,o,vec4(r,1.0)); }}""")


def build(W, H, step, reach=(8, 5)):
    """The shader for a W x H working picture, `step` source frames a refresh."""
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

//!PARAM am_run
//!TYPE DYNAMIC float
1.0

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

//!TEXTURE STS
//!SIZE {W} {H}
//!FORMAT r16f
//!STORAGE

//!TEXTURE BG0
//!SIZE {W} {H}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE BG1
//!SIZE {W} {H}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE BGT
//!SIZE {W} {H}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE LAY
//!SIZE {W} {H}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE STP
//!SIZE {W} {H}
//!FORMAT r16f
//!STORAGE

//!TEXTURE SUB
//!SIZE {W2} {H2}
//!FORMAT rgba16f
//!STORAGE

//!TEXTURE TPL
//!SIZE {W2} {H2}
//!FORMAT rgba16f
//!STORAGE

//!BUFFER ST
//!VAR float phase
//!VAR uint cur
//!VAR uint isnew
//!VAR uint diffcnt
//!VAR uint csum
//!VAR uint ccnt
//!VAR uint seen
//!VAR float began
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
    p("a new frame?",["F0","F1","STS","CAM","ST"],128,128,"NIL",1,LOAD+GRAB+f"""void hook(){{
  vec2 q=(vec2(gl_GlobalInvocationID.xy)+0.5)/128.0; ivec2 i=ivec2(q*vec2(am_w,am_h));
  vec3 n=grab(i); vec3 o=fr(cur,i).rgb; vec3 d=abs(n-o);
  if(max(d.r,max(d.g,d.b))>0.004) atomicAdd(diffcnt,1u);
  if(wordy>0u&&imageLoad(STS,i).r>0.8){{ atomicAdd(nlet,1u); if(max(d.r,max(d.g,d.b))<0.08) atomicAdd(nsame,1u); }}
  imageStore(out_image,ivec2(gl_GlobalInvocationID.xy),vec4(0.0)); }}""","32 32")
    # The clock runs on through a frame that comes a refresh early or late (a
    # file's timestamps are whole milliseconds): the end of one pair of frames
    # and the start of the next are the same picture, so there is a refresh to
    # give. Started again at each frame, 34 steps in 231 were doubled or lost.
    # am_run is another number each time it is switched on (step_option): what
    # is held from before belongs to another moment, or another film.
    p("where between the two",["NIL","CAM","ST"],1,1,"NIL2",1,f"""void hook(){{
  if(am_run!=began){{ began=am_run; seen=0u; phase=0.0; }}
  float st=am_step; phase+=st; isnew=0u;
  if(diffcnt>2u || seen==0u){{ isnew=1u; phase=clamp(phase-1.0,0.0,1.5*st); if(phase>st) phase=max(st,phase-0.1*st); }}
  else if(phase>1.0+1.5*st){{ isnew=1u; phase-=1.0; }}
  if(isnew==1u) stays= nlet>40u&&float(nsame)>0.5*float(nlet)?1u:0u; nlet=0u; nsame=0u;
  if(isnew==1u){{ if(wordy==0u) inks=0u; if(edges>={STAY_MANY}u) inks|=(float(darks)>{INK_MOST[0]}*float(edges)?1u:0u)+(float(brights)>{INK_MOST[1]}*float(edges)?2u:0u)+(float(vivids)>{INK_MOST[2]}*float(edges)?4u:0u); inked= float(edges)>={INK_EDGES*H/1080:.1f}&&float(max(darks,max(brights,vivids)))>{INK_SURE}*float(edges)?min(inked+1u,9u):0u; edges=0u; darks=0u; brights=0u; vivids=0u; }}
  diffcnt=0u; if(isnew==1u){{ cur=1u-cur; csum=0u; ccnt=0u; }}
  seen=min(seen+isnew,9u);
  imageStore(out_image,ivec2(0),vec4(0.0)); }}""","1 1")
    # **The first frame is kept as both of the pair.** The earlier one is what
    # is shown, and with nothing in it the picture was black: 1/24s of it while
    # playing, but switched on while paused it stayed (26 December 2026, found
    # on the first frozen run of the player's button).
    p("keep it",["NIL2","F0","F1","ST"],(W+7)//8,(H+7)//8,"NIL3",1,GRAB+f"""void hook(){{
  if(isnew==0u) return; ivec2 i=ivec2(gl_GlobalInvocationID.xy); if(i.x>=int(am_w)||i.y>=int(am_h)) return;
  vec3 c=grab(i); vec4 v=vec4(c,dot(c,vec3(0.299,0.587,0.114)));
  if(cur==0u||seen==1u) imageStore(F0,i,v); if(cur==1u||seen==1u) imageStore(F1,i,v); }}""","1 1 8 8")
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
    _camera(p, LOAD, W, H, W2, H2)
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
        _digest_text = hashlib.sha1(build(1920, 1080, 0.1).encode("utf-8")).hexdigest()[:10]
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
    """"on" (pictures in between) or "off", as the player's Motion Smoothing
    button was left; "off" for a test run with ATOMIC_NO_MOTION=1.

    The choice is back, in the player (26 December 2026): "make the smoothing
    in the app can be toggled on and off, from inside the player". From 21
    December it had been on for everyone, and the Settings row (On / Motion
    blur / Off) stays gone, as does Motion blur."""
    if os.environ.get("ATOMIC_NO_MOTION") == "1":
        return "off"
    from . import app_settings
    return "on" if app_settings.get_motion_smoothing() else "off"


def enabled() -> bool:
    return mode() != "off"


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
    if pixels * display_fps >= _lost_at and time.monotonic() < _lost_until:
        return "it lost frames a moment ago"
    # **The filter's rate does not follow the speed upwards** (21 December
    # 2026, his 2x hold stuttering at the press and the release). Pictures
    # are made at the screen's rate in video time, so 2x wanted half the
    # rate, and changing it meant rebuilding mpv's filter chain at the very
    # moment of the press: the picture stood still 333-400ms on a steady pan
    # (200ms of it mpv's own, see video_backend's audio_buffer) and dropped
    # 67-75 frames. Above 1x the rate stays the 1x one and only the step
    # changes; mpv shows every other picture it is given at 2x, which
    # measured the same between pictures (median 5.1ms, 99th percentile
    # 8.7ms) with the press at 54-59ms and the release at 9ms.
    return {"rate": display_fps / min(speed, 1.0), "step": 1.0 / refreshes,
            "frame_s": 1.0 / video_fps, "size": size}


# The least work it has been seen to lose frames at, and until when that keeps
# it off. **For a while, not for the rest of the run** (29 December 2026, "on ep
# 22 7:07 the smoothing did not work!"): something else had the GPU for four
# minutes, two bad seconds switched it off until Atomic was opened again, and
# nothing on screen said so. What loads a GPU goes away, so it is tried again
# after RETRY_S, and twice as long after each loss that follows, up to
# RETRY_MOST_S: a machine that never keeps up pays two seconds of it, rarely.
RETRY_S = 60.0
RETRY_MOST_S = 1800.0
_lost_at = float("inf")
_lost_until = 0.0
_wait = 0.0


def too_slow(size, display_fps) -> float:
    """It lost frames at this size and rate. How long it is left off for."""
    global _lost_at, _lost_until, _wait
    now = time.monotonic()
    if now - _lost_until > RETRY_MOST_S:
        _wait = 0.0                     # it has kept up for long since
    _wait = min(max(RETRY_S, 2.0 * _wait), RETRY_MOST_S)
    _lost_at = min(_lost_at, size[0] * size[1] * display_fps)
    _lost_until = now + _wait
    return _wait


def try_again():
    """Forget the frames it lost: he has just pressed On."""
    global _lost_at, _lost_until, _wait
    _lost_at, _lost_until, _wait = float("inf"), 0.0, 0.0


def shader_file(size, step) -> str:
    """The shader on disk for this size. The step is only its first value;
    `step_option` moves it while it runs."""
    width, height = size
    path = _folder() / f"motion-{VERSION}-{_digest()}-{width}x{height}.glsl"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_suffix(".tmp")
        half.write_text(build(width, height, step), encoding="utf-8",
                        newline="\n")
        os.replace(half, path)
    return str(path)


_runs = 0


def step_option(step, begins=False) -> str:
    """The shader's settings while it runs. `begins` when it is being switched
    on: mpv keeps a shader's pictures for the next time the same file is used,
    in this film or another."""
    global _runs
    _runs += bool(begins)
    return f"am_step={step:.8f},am_run={_runs + 1}.0"


_warming = threading.Lock()


def warm(on_done=None):
    """Compile and time the shader in a second copy of the app, once per
    version and machine. Returns at once.

    Switched off as well: pressing On in the player has to start it there and
    then, not after a compile."""
    if (sys.platform != "win32" or os.environ.get("ATOMIC_NO_MOTION") == "1"
            or ready()):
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


def _own_time(passes, stretch=10):
    """What the shader takes a refresh, in ms: the cheapest run of one film
    frame's refreshes (240 a second of a 24 frame card, so every run has the one
    that works on a new frame in it).

    Not mpv's average (24 December 2026). On a first run one refresh of one pass
    read half a second, the card still compiling the next one, and the average
    filed 3.2ms for a shader that takes 0.6: over GPU_SHARE of a 240Hz screen's
    refresh, so smoothing would have been off there for good. A second run, with
    the compiled shader on disk, had read 1.2."""
    rows = [p["samples"] for p in passes if p["samples"]]
    count = min(map(len, rows), default=0)
    if count < 60:
        return None
    each = [sum(row[-1 - i] for row in rows) / 1e6 for i in range(count)]
    return min(sum(each[i:i + stretch])
               for i in range(count - stretch + 1)) / stretch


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
            handle["glsl-shaders"] = shader_file((1920, 1080), 0.1)
            handle["vf"] = f"@{LABEL}:fps=240"
            for card in CARDS:
                handle.play(card)
                wait(0.5)
                for _ in range(40):
                    wait(0.25)
                    try:
                        passes = [p for p in handle.vo_passes["fresh"]
                                  if "atomic motion" in p["desc"]]
                        takes = _own_time(passes)
                        if takes and (handle.time_pos or 0) > 1.0:
                            taken.append(takes)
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
