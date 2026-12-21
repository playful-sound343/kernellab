#!/bin/sh
# Build and test twice: with sanitizers, then optimised. Needs g++ and cmake (Linux).
set -e
src=$(cd "$(dirname "$0")" && pwd)
cmake -S "$src" -B /tmp/klmem-san -DKLMEM_SANITIZE=ON >/dev/null
cmake --build /tmp/klmem-san -j
/tmp/klmem-san/test_klmem
cmake -S "$src" -B /tmp/klmem >/dev/null
cmake --build /tmp/klmem -j
/tmp/klmem/test_klmem
/tmp/klmem/klmem bench 200000
