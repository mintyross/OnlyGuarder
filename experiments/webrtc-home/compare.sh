#!/bin/sh
# Every library on connections like those of a phone: sh compare.sh <connections> <turns>
# Two at a time, because more would share the processor of a small home server.
for turn in $(seq "$2"); do
  for library in aiortc libdatachannel wrtc; do
    echo "$library 8 $1 delay 30ms rate 20mbit limit 200 loss 0.01%"
    echo "$library 8 $1 delay 30ms rate 20mbit limit 200 loss 0.5%"
    echo "$library 8 $1 delay 30ms rate 20mbit limit 200 loss 2%"
    echo "$library 8 $1 delay 60ms rate 8mbit limit 150 loss 0.5%"
  done
done | xargs -P 2 -I{} sh -c 'result=$(timeout 100 sh run.sh {} 2>&1 | tail -1); echo "{} => $result"'
