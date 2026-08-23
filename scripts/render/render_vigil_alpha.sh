#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
ASSETS="$ROOT/assets/video-production"
OUTPUT="$ROOT/assets/media/VIGIL_Alpha_Developer_Call_1080p.mp4"
FONT="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"

ffmpeg -y \
  -loop 1 -framerate 30 -i "$ASSETS/vigil-alpha-dashboard.png" \
  -i "$ASSETS/vigil-alpha-narration.wav" \
  -i "$ASSETS/vigil-alpha-bgm.mp3" \
  -filter_complex "
    [0:v]scale=1920:1080,
    zoompan=z='min(zoom+0.00055,1.16)':x='(iw-iw/zoom)*0.52':y='(ih-ih/zoom)*0.46':d=1594:s=1920x1080:fps=30,
    drawbox=x=0:y=0:w=iw:h=ih:color=0x050913@0.80:t=fill:enable='between(t,0,6.8)',
    drawbox=x=80:y=800:w=420:h=3:color=0x4FE3D0@0.92:t=fill:enable='between(t,0,6.8)',
    drawtext=fontfile=${FONT}:text='VIGIL / ALPHA':fontcolor=0xEAF5F6:fontsize=74:x=90:y=710:enable='between(t,0.5,6.8)',
    drawtext=fontfile=${FONT}:text='次世代の AI Agent を、形にする。':fontcolor=0x9FB4C1:fontsize=38:x=92:y=824:enable='between(t,1.0,6.8)',
    drawbox=x=72:y=776:w=816:h=170:color=0x07101D@0.73:t=fill:enable='between(t,7,16)',
    drawbox=x=72:y=776:w=7:h=170:color=0x4FE3D0@0.95:t=fill:enable='between(t,7,16)',
    drawtext=fontfile=${FONT}:text='Observe. Think. Act. Remember.':fontcolor=0xF0F7FA:fontsize=50:x=108:y=812:enable='between(t,7,16)',
    drawtext=fontfile=${FONT}:text='状態を観測し、考え、実行し、記憶へつなぐ。':fontcolor=0xAFC1CC:fontsize=31:x=110:y=882:enable='between(t,7.5,16)',
    drawbox=x=72:y=740:w=1140:h=205:color=0x07101D@0.76:t=fill:enable='between(t,16.2,26)',
    drawbox=x=72:y=740:w=7:h=205:color=0x50C9FF@0.95:t=fill:enable='between(t,16.2,26)',
    drawtext=fontfile=${FONT}:text='複数の入口。ひとつの Core。':fontcolor=0xF0F7FA:fontsize=50:x=108:y=776:enable='between(t,16.2,26)',
    drawtext=fontfile=${FONT}:text='WEB  ·  CLI  ·  TELEGRAM  ·  DISCORD  ·  WHATSAPP  ·  WECHAT':fontcolor=0x90AFC2:fontsize=25:x=110:y=856:enable='between(t,16.8,26)',
    drawtext=fontfile=${FONT}:text='一貫した認知ループを、すべてのチャネルへ。':fontcolor=0xB4C6CE:fontsize=28:x=110:y=900:enable='between(t,17.2,26)',
    drawbox=x=72:y=740:w=1040:h=175:color=0x07101D@0.77:t=fill:enable='between(t,26.2,34.5)',
    drawbox=x=72:y=740:w=7:h=175:color=0xF7D26A@0.96:t=fill:enable='between(t,26.2,34.5)',
    drawtext=fontfile=${FONT}:text='実行は、承認と権限の内側に。':fontcolor=0xF8FAFB:fontsize=50:x=108:y=777:enable='between(t,26.2,34.5)',
    drawtext=fontfile=${FONT}:text='速度を求めるからこそ、制御を設計する。':fontcolor=0xB9C4C6:fontsize=31:x=110:y=855:enable='between(t,26.8,34.5)',
    drawbox=x=72:y=724:w=1080:h=215:color=0x07101D@0.78:t=fill:enable='between(t,34.8,43)',
    drawbox=x=72:y=724:w=7:h=215:color=0xB28CFF@0.96:t=fill:enable='between(t,34.8,43)',
    drawtext=fontfile=${FONT}:text='Alpha は、完成ではない。':fontcolor=0xF5F7FA:fontsize=50:x=108:y=760:enable='between(t,34.8,43)',
    drawtext=fontfile=${FONT}:text='開発者の手で、強くなる。':fontcolor=0xAEE7DB:fontsize=43:x=110:y=832:enable='between(t,35.4,43)',
    drawtext=fontfile=${FONT}:text='AI Agents  ·  Python Systems  ·  Product Design  ·  Security':fontcolor=0xA8BAC5:fontsize=23:x=110:y=895:enable='between(t,35.8,43)',
    drawbox=x=0:y=0:w=iw:h=ih:color=0x050913@0.78:t=fill:enable='between(t,43.2,53.13)',
    drawbox=x=100:y=792:w=520:h=4:color=0x4FE3D0@0.95:t=fill:enable='between(t,43.5,53.13)',
    drawtext=fontfile=${FONT}:text='BUILD VIGIL WITH US':fontcolor=0xF2FAFB:fontsize=70:x=100:y=650:enable='between(t,43.5,53.13)',
    drawtext=fontfile=${FONT}:text='開発メンバー・OSS コントリビューター募集':fontcolor=0xB7CDD5:fontsize=35:x=103:y=830:enable='between(t,44,53.13)',
    drawtext=fontfile=${FONT}:text='github.com/AInohogosya/VIGIL':fontcolor=0x71EBD6:fontsize=33:x=103:y=890:enable='between(t,44.5,53.13)',
    fade=t=in:st=0:d=0.8,fade=t=out:st=51.8:d=1.33,format=yuv420p[v];
    [1:a]volume=1.18,afade=t=in:st=0:d=0.3,afade=t=out:st=45.8:d=1.25[narr];
    [2:a]volume=0.24,afade=t=in:st=0:d=1.2,afade=t=out:st=50.8:d=2.33[bgm];
    [narr][bgm]amix=inputs=2:duration=longest:dropout_transition=1[a]
  " \
  -map "[v]" -map "[a]" \
  -t 53.13 -r 30 \
  -c:v libx264 -preset medium -crf 18 -movflags +faststart \
  -c:a aac -b:a 192k \
  "$OUTPUT"

printf 'Rendered: %s\n' "$OUTPUT"
