#!/bin/sh
# Git does not clone hooks. Run this once in every new clone.
set -e
cd "$(git rev-parse --show-toplevel)"
git config core.hooksPath .githooks
chmod +x .githooks/*
echo "Hooks installed (core.hooksPath=.githooks)."
