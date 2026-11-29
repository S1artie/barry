#!/bin/sh
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
# Invoke with sh; all acquisition is a separate, explicit operation.
set -eu
exec "${PYTHON:-python3}" "$(dirname "$0")/build-smoke.py" "$@"
