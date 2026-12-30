#!/bin/sh
# Live video through TLS in a private network: sh live.sh <connections> <seconds> <kilobits> <settings of netem>
connections=$1 seconds=$2 kilobits=$3; shift 3
exec unshare -rn sh -c '
  PATH=$PATH:/usr/sbin connections=$0 seconds=$1 kilobits=$2; shift 2
  ip link set lo up && ip link add d0 type dummy && ip addr add 10.99.0.1/24 dev d0 && ip link set d0 up
  tc qdisc add dev lo root netem "$@" && exec v/bin/python live.py view $connections $seconds $kilobits
' "$connections" "$seconds" "$kilobits" "$@"
