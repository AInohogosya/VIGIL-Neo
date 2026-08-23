#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
ASSETS="$ROOT/assets/video-production"
OUTPUT="$ROOT/assets/media/VIGIL_Abstract_Mysterious_Teaser.mp4"
FONT="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"

ffmpeg -y \
  -loop 1 -t 13 -i "$ASSETS/abstract_ref.png" \
  -loop 1 -t 13 -i "$ASSETS/abstract_awakening.png" \
  -loop 1 -t 13 -i "$ASSETS/abstract_memory.png" \
  -loop 1 -t 13 -i "$ASSETS/abstract_threshold.png" \
  -loop 1 -t 13 -i "$ASSETS/abstract_invitation.png" \
  -i "$ASSETS/vigil-abstract-narration.wav" \
  -stream_loop -1 -i "$ASSETS/vigil-alpha-bgm.mp3" \
  -filter_complex "
    [0:v]scale=1920:1080,zoompan=z='min(zoom+0.00030,1.10)':x='(iw-iw/zoom)*0.46':y='(ih-ih/zoom)*0.50':d=390:s=1920x1080:fps=30,format=yuv420p[s0];
    [1:v]scale=1920:1080,zoompan=z='min(zoom+0.00034,1.11)':x='(iw-iw/zoom)*0.56':y='(ih-ih/zoom)*0.46':d=390:s=1920x1080:fps=30,format=yuv420p[s1];
    [2:v]scale=1920:1080,zoompan=z='min(zoom+0.00036,1.12)':x='(iw-iw/zoom)*0.50':y='(ih-ih/zoom)*0.50':d=390:s=1920x1080:fps=30,format=yuv420p[s2];
    [3:v]scale=1920:1080,zoompan=z='min(zoom+0.00030,1.10)':x='(iw-iw/zoom)*0.43':y='(ih-ih/zoom)*0.54':d=390:s=1920x1080:fps=30,format=yuv420p[s3];
    [4:v]scale=1920:1080,zoompan=z='min(zoom+0.00028,1.10)':x='(iw-iw/zoom)*0.68':y='(ih-ih/zoom)*0.42':d=390:s=1920x1080:fps=30,format=yuv420p[s4];
    [s0][s1]xfade=transition=fade:duration=0.8:offset=12.2[x1];
    [x1][s2]xfade=transition=fade:duration=0.8:offset=24.4[x2];
    [x2][s3]xfade=transition=fade:duration=0.8:offset=36.6[x3];
    [x3][s4]xfade=transition=fade:duration=0.8:offset=48.8[base];
    [base]drawbox=x=0:y=0:w=iw:h=ih:color=0x02060D@0.26:t=fill,
    drawbox=x=96:y=758:w=690:h=118:color=0x02060D@0.52:t=fill:enable='between(t,0.5,8.5)',
    drawtext=fontfile=${FONT}:text='まだ、名前のないものがある。':fontcolor=0xEAF7F6:fontsize=45:x=124:y=792:enable='between(t,1,8.5)',
    drawbox=x=96:y=758:w=780:h=118:color=0x02060D@0.52:t=fill:enable='between(t,12.3,23.5)',
    drawtext=fontfile=${FONT}:text='感じる。読み取る。考える。動く。':fontcolor=0xD5F2EF:fontsize=43:x=124:y=792:enable='between(t,12.5,23.5)',
    drawbox=x=96:y=758:w=820:h=118:color=0x02060D@0.52:t=fill:enable='between(t,25.1,35.8)',
    drawtext=fontfile=${FONT}:text='記憶は、次の一手をつくる。':fontcolor=0xE2F1F3:fontsize=45:x=124:y=792:enable='between(t,25.3,35.8)',
    drawbox=x=96:y=742:w=720:h=190:color=0x02060D@0.57:t=fill:enable='between(t,38.5,49.5)',
    drawtext=fontfile=${FONT}:text='VIGIL':fontcolor=0xF1FAFA:fontsize=86:x=124:y=770:enable='between(t,38.8,49.5)',
    drawtext=fontfile=${FONT}:text='境界は、まだ決まっていない。':fontcolor=0x9FCBC8:fontsize=31:x=128:y=874:enable='between(t,39.5,49.5)',
    drawbox=x=94:y=708:w=1000:h=245:color=0x02060D@0.62:t=fill:enable='between(t,51.3,64.68)',
    drawbox=x=94:y=708:w=5:h=245:color=0x62E2D0@0.9:t=fill:enable='between(t,51.3,64.68)',
    drawtext=fontfile=${FONT}:text='これは、完成品ではない。':fontcolor=0xF0F8F8:fontsize=47:x=128:y=750:enable='between(t,51.5,58)',
    drawtext=fontfile=${FONT}:text='次の知性を、一緒につくろう。':fontcolor=0xB7EDE4:fontsize=42:x=128:y=824:enable='between(t,55.5,64.68)',
    drawtext=fontfile=${FONT}:text='VIGIL  /  開発メンバー募集':fontcolor=0x79DCCF:fontsize=28:x=130:y=895:enable='between(t,59,64.68)',
    fade=t=in:st=0:d=1.0,fade=t=out:st=63.3:d=1.38,format=yuv420p[v];
    [5:a]volume=1.05,afade=t=in:st=0:d=0.6,afade=t=out:st=62.7:d=1.98[narr];
    [6:a]volume=0.25,afade=t=in:st=0:d=1.4,afade=t=out:st=62.3:d=2.38[bgm];
    [narr][bgm]amix=inputs=2:duration=longest:dropout_transition=1[a]
  " \
  -map "[v]" -map "[a]" -t 64.68 -r 30 \
  -c:v libx264 -preset medium -crf 18 -movflags +faststart \
  -c:a aac -b:a 192k "$OUTPUT"

printf 'Rendered: %s\n' "$OUTPUT"
