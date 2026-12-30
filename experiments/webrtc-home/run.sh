#!/bin/sh
# One comparison in a private network of its own: sh run.sh <library> <seconds> <connections> <settings of netem>
# Needs no administrator rights and changes nothing outside.
library=$1 seconds=$2 connections=$3; shift 3
exec unshare -rn sh -c '
  PATH=$PATH:/usr/sbin library=$0 seconds=$1 connections=$2; shift 2
  ip link set lo up && ip link add d0 type dummy && ip addr add 10.99.0.1/24 dev d0 && ip link set d0 up
  tc qdisc add dev lo root netem "$@" && exec v/bin/python view.py $library $seconds $connections
' "$library" "$seconds" "$connections" "$@"
