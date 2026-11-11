#!/bin/sh
# Plny render vsech zaberu slevarny (poradi: kratke napred, at jde hned kontrolovat).
#   sh scripts/foundry/render_all.sh [samples]
cd "$(dirname "$0")/../.." || exit 1
export MSYS_NO_PATHCONV=1
B="${BLENDER:-/f/SteamLibrary/steamapps/common/Blender/blender.exe}"
SAMPLES="${1:-64}"
for SHOT in loop strike finale intro; do
  "$B" -b dist/foundry/foundry.blend -P scripts/foundry/metal.py -P scripts/foundry/render.py -- \
    --shot $SHOT --out dist/foundry/render/$SHOT --samples $SAMPLES > dist/foundry/render_$SHOT.log 2>&1
  echo "$SHOT $(grep -c 'Saved:' dist/foundry/render_$SHOT.log) $(date +%H:%M)"
done
