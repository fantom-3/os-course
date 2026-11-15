#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

python3 ../util/graphgen.py -s 10M --seed 427 --topology sequential -o graph-seq.bin
python3 ../util/graphgen.py -s 10M --seed 427 --topology chain \
  -b 0.5 --min-step-pages 2 -o graph-rand.bin
