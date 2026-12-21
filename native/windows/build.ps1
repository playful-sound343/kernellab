# Builds winproc.exe (64-bit) in a Linux container with the MinGW-w64 cross-compiler, so only Docker is needed.
$ErrorActionPreference = "Stop"
docker run --rm -v "${PSScriptRoot}:/src" gcc:13 sh -c "apt-get update -qq && apt-get install -y -qq g++-mingw-w64-x86-64 >/dev/null && x86_64-w64-mingw32-g++ -std=c++17 -O2 -Wall -Wextra -Werror -static -o /src/winproc.exe /src/winproc.cpp -lpsapi"
if ($LASTEXITCODE -ne 0) { throw "build failed" }
Write-Host "Built $PSScriptRoot\winproc.exe"
