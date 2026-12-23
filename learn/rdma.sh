#!/usr/bin/env bash

for dev in /sys/class/infiniband/*; do
    echo "=== $(basename $dev) ==="
    for port in $dev/ports/*; do
        echo "  Port $(basename $port): State=$(cat $port/state) | LinkLayer=$(cat $port/link_layer) | Rate=$(cat $port/rate)"
    done
done
