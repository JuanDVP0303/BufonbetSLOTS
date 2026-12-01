#!/usr/bin/env bash
# Genera el clip de prueba de transparencia de F0 (docs/PLAN_VIDEOS.md).
#
#   dev/clips/alpha_test.webm      VP9 con alfa (Chrome, Firefox, Edge, Android)
#   dev/clips/alpha_test_opaque.mp4 Control negativo: el mismo clip en H.264, SIN alfa
#                                  (la página de prueba debe marcarlo como ✗)
#   dev/clips/alpha_test_4444.mov  ProRes 4444 con alfa: máster para sacar la versión HEVC
#                                  con alfa en un Mac (no se versiona, pesa mucho):
#     avconvert --preset PresetHEVCHighestQualityWithAlpha \
#               --source alpha_test_4444.mov --output alpha_test_hevc.mov
#
# Bucle exacto de 2 s a 30 fps: anillo que late, halo central semitransparente y 8 rayos
# girando. Las esquinas son 100 % transparentes (la página de prueba las mide).
set -euo pipefail
cd "$(dirname "$0")/clips"

D='hypot(X-270,Y-270)'
A='atan2(Y-270,X-270)'
RING="255*exp(-pow(($D-(150+40*sin(PI*T)))/16,2))"
GLOW="150*exp(-pow($D/90,2))"
RAYS="210*pow(abs(cos(4*($A-PI/4*T))),40)*lt($D,250)*(1-$D/250)"
ALPHA="clip(max(max($RING,$GLOW),$RAYS),0,255)"
SRC="color=c=black@0:s=540x540:r=30:d=2,format=rgba,geq=r='255':g='150+100*exp(-pow($D/120,2))':b='40+180*exp(-pow($D/60,2))':a='$ALPHA'"

ffmpeg -hide_banner -loglevel error -y -f lavfi -i "$SRC" \
  -c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 34 -row-mt 1 -auto-alt-ref 0 -an alpha_test.webm
ffmpeg -hide_banner -loglevel error -y -f lavfi -i "$SRC" \
  -c:v libopenh264 -pix_fmt yuv420p -b:v 600k -an alpha_test_opaque.mp4
ffmpeg -hide_banner -loglevel error -y -f lavfi -i "$SRC" \
  -c:v prores_ks -profile:v 4444 -pix_fmt yuva444p10le -an alpha_test_4444.mov
ls -l alpha_test.webm alpha_test_opaque.mp4 alpha_test_4444.mov
