#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
ASSETS="$ROOT/assets/video-production"
OUTPUT="$ROOT/assets/media/VIGIL_Factual_Alpha_Overview.mp4"
FONT="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"

ffmpeg -y \
  -loop 1 -t 16 -i "$ASSETS/abstract_ref.png" \
  -loop 1 -t 16 -i "$ASSETS/abstract_awakening.png" \
  -loop 1 -t 16 -i "$ASSETS/abstract_memory.png" \
  -loop 1 -t 16 -i "$ASSETS/abstract_threshold.png" \
  -loop 1 -t 16 -i "$ASSETS/abstract_invitation.png" \
  -i "$ASSETS/vigil-factual-narration.wav" \
  -stream_loop -1 -i "$ASSETS/vigil-alpha-bgm.mp3" \
  -filter_complex "
    [0:v]scale=1920:1080,zoompan=z='min(zoom+0.00014,1.045)':x='(iw-iw/zoom)*0.48':y='(ih-ih/zoom)*0.50':d=480:s=1920x1080:fps=30,format=yuv420p[s0];
    [1:v]scale=1920:1080,zoompan=z='min(zoom+0.00014,1.045)':x='(iw-iw/zoom)*0.53':y='(ih-ih/zoom)*0.48':d=480:s=1920x1080:fps=30,format=yuv420p[s1];
    [2:v]scale=1920:1080,zoompan=z='min(zoom+0.00014,1.045)':x='(iw-iw/zoom)*0.50':y='(ih-ih/zoom)*0.50':d=480:s=1920x1080:fps=30,format=yuv420p[s2];
    [3:v]scale=1920:1080,zoompan=z='min(zoom+0.00014,1.045)':x='(iw-iw/zoom)*0.46':y='(ih-ih/zoom)*0.52':d=480:s=1920x1080:fps=30,format=yuv420p[s3];
    [4:v]scale=1920:1080,zoompan=z='min(zoom+0.00014,1.045)':x='(iw-iw/zoom)*0.58':y='(ih-ih/zoom)*0.48':d=480:s=1920x1080:fps=30,format=yuv420p[s4];
    [s0][s1]xfade=transition=fade:duration=0.55:offset=15.45[x1];
    [x1][s2]xfade=transition=fade:duration=0.55:offset=30.90[x2];
    [x2][s3]xfade=transition=fade:duration=0.55:offset=46.35[x3];
    [x3][s4]xfade=transition=fade:duration=0.55:offset=61.80[base];
    [base]drawbox=x=0:y=0:w=iw:h=ih:color=0x03070D@0.48:t=fill,
    drawbox=x=92:y=82:w=860:h=112:color=0x03070D@0.58:t=fill,
    drawtext=fontfile=${FONT}:text='VIGIL':fontcolor=0xF2F5F4:fontsize=55:x=122:y=104,
    drawtext=fontfile=${FONT}:text='Alpha / implementation overview':fontcolor=0x9BB3B5:fontsize=25:x=125:y=173,
    drawbox=x=92:y=828:w=1160:h=126:color=0x03070D@0.67:t=fill:enable='between(t,0,11.5)',
    drawtext=fontfile=${FONT}:text='ローカルで動作する Python プロセス':fontcolor=0xE7EFEE:fontsize=39:x=126:y=861:enable='between(t,0,11.5)',
    drawtext=fontfile=${FONT}:text='設定・ログ・SQLite メモリ・状態を Demesne に保存':fontcolor=0xA9BCBD:fontsize=24:x=128:y=914:enable='between(t,2,11.5)',
    drawbox=x=92:y=828:w=1250:h=126:color=0x03070D@0.67:t=fill:enable='between(t,12,25.5)',
    drawtext=fontfile=${FONT}:text='tick / prompt / state / act':fontcolor=0xE7EFEE:fontsize=39:x=126:y=861:enable='between(t,12,25.5)',
    drawtext=fontfile=${FONT}:text='中核のループで、状態とモデル呼び出しを扱う':fontcolor=0xA9BCBD:fontsize=24:x=128:y=914:enable='between(t,14,25.5)',
    drawbox=x=92:y=828:w=1250:h=126:color=0x03070D@0.67:t=fill:enable='between(t,26,39.5)',
    drawtext=fontfile=${FONT}:text='Executor が実行前の条件を確認':fontcolor=0xE7EFEE:fontsize=39:x=126:y=861:enable='between(t,26,39.5)',
    drawtext=fontfile=${FONT}:text='許可モード・ツール・sandbox ルール':fontcolor=0xA9BCBD:fontsize=24:x=128:y=914:enable='between(t,28,39.5)',
    drawbox=x=92:y=828:w=1310:h=126:color=0x03070D@0.67:t=fill:enable='between(t,40,53.5)',
    drawtext=fontfile=${FONT}:text='Web / CUI / 外部チャネルのアダプター':fontcolor=0xE7EFEE:fontsize=39:x=126:y=861:enable='between(t,40,53.5)',
    drawtext=fontfile=${FONT}:text='コードに実装。ただし、実環境での全チャネル検証を意味しない':fontcolor=0xA9BCBD:fontsize=23:x=128:y=914:enable='between(t,42,53.5)',
    drawbox=x=92:y=803:w=1430:h=151:color=0x03070D@0.72:t=fill:enable='between(t,54,68.5)',
    drawtext=fontfile=${FONT}:text='Alpha の制限':fontcolor=0xF2F5F4:fontsize=39:x=126:y=834:enable='between(t,54,68.5)',
    drawtext=fontfile=${FONT}:text='常駐・完遂・応答品質・外部サービスの可用性は保証されない':fontcolor=0xC1CECD:fontsize=23:x=128:y=889:enable='between(t,56,68.5)',
    drawtext=fontfile=${FONT}:text='sandbox はコンテナや VM ではない':fontcolor=0xC1CECD:fontsize=23:x=128:y=924:enable='between(t,57,68.5)',
    drawbox=x=92:y=794:w=1320:h=160:color=0x03070D@0.75:t=fill:enable='between(t,69,77.36)',
    drawtext=fontfile=${FONT}:text='VIGIL / Alpha':fontcolor=0xF2F5F4:fontsize=48:x=126:y=825:enable='between(t,69,77.36)',
    drawtext=fontfile=${FONT}:text='実装と制限を見ながら、一緒に改善する':fontcolor=0xC1E7E0:fontsize=31:x=128:y=892:enable='between(t,70,77.36)',
    fade=t=in:st=0:d=0.8,fade=t=out:st=76.2:d=1.16,format=yuv420p[v];
    [5:a]volume=1.0,afade=t=in:st=0:d=0.4,afade=t=out:st=75.6:d=1.76[narr];
    [6:a]volume=0.16,afade=t=in:st=0:d=1.0,afade=t=out:st=74.8:d=2.56[bgm];
    [narr][bgm]amix=inputs=2:duration=longest:dropout_transition=1[a]
  " \
  -map "[v]" -map "[a]" -t 77.36 -r 30 \
  -c:v libx264 -preset medium -crf 19 -movflags +faststart \
  -c:a aac -b:a 160k "$OUTPUT"

printf 'Rendered: %s\n' "$OUTPUT"
