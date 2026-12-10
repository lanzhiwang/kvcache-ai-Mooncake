#!/bin/bash

resolve_allocator_script_dir() {
    cd "$(dirname "$(readlink -f "$0")")" &>/dev/null && pwd
    # ++++ readlink -f /workspace/mooncake-transfer-engine/nvlink-allocator/build.sh
    # +++ dirname /workspace/mooncake-transfer-engine/nvlink-allocator/build.sh
    # ++ cd /workspace/mooncake-transfer-engine/nvlink-allocator
    # ++ pwd
}

prepare_allocator_build_env() {
    OUTPUT_DIR=${1:-.}
    # + OUTPUT_DIR=/workspace/build/mooncake-transfer-engine/nvlink-allocator

    local include_list=${2:-}
    # + local include_list=

    SCRIPT_DIR=$(resolve_allocator_script_dir)
    # ++ resolve_allocator_script_dir
    # + SCRIPT_DIR=/workspace/mooncake-transfer-engine/nvlink-allocator

    include_list="${include_list:+${include_list} }${SCRIPT_DIR}/../include"
    # + include_list=/workspace/mooncake-transfer-engine/nvlink-allocator/../include

    INCLUDE_FLAGS=""
    # + INCLUDE_FLAGS=

    if [ -n "$include_list" ]; then
        INCLUDE_FLAGS=$(printf '%s\n' "$include_list" | tr ' ' '\n' | sed '/^$/d; s/^/-I/' | paste -sd' ' -)
    fi
    # + '[' -n /workspace/mooncake-transfer-engine/nvlink-allocator/../include ']'
    # ++ printf '%s\n' /workspace/mooncake-transfer-engine/nvlink-allocator/../include
    # ++ tr ' ' '\n'
    # ++ sed '/^$/d; s/^/-I/'
    # ++ paste '-sd ' -
    # + INCLUDE_FLAGS=-I/workspace/mooncake-transfer-engine/nvlink-allocator/../include

    mkdir -p "$OUTPUT_DIR"
    # + mkdir -p /workspace/build/mooncake-transfer-engine/nvlink-allocator

}
