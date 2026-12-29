# SPDX-License-Identifier: Apache-2.0
# Supply a reviewed digest-pinned local base containing /usr/bin/python3 and nonroot UID 10001.
ARG BASE
FROM ${BASE}
COPY --chmod=0444 atlas.txt /relay-input/atlas.txt
COPY --chmod=0444 harbor.txt /relay-other/harbor.txt
USER 10001:10001
WORKDIR /sandbox
