#!/usr/bin/env bash
set -eu
mkdir -p data
cp "$(dirname "$0")/files/niches_2026-11-30.json" data/
