# The system of a home server, with its own systemd, for prove.py
FROM debian:trixie
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    systemd systemd-sysv dbus sudo iproute2 procps ca-certificates curl git python3
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
