#!/bin/sh
# The video track in a private network: sh track.sh <library> <kilobits> <settings of netem>
library=$1 kilobits=$2; shift 2
exec unshare -rn sh -c '
  PATH=$PATH:/usr/sbin library=$0 kilobits=$1; shift
  ip link set lo up && ip link add d0 type dummy && ip addr add 10.99.0.1/24 dev d0 && ip link set d0 up
  tc qdisc add dev lo root netem "$@" && exec v/bin/python track.py $kilobits 12 $library
' "$library" "$kilobits" "$@"
