FROM debian:trixie-slim
RUN --mount=type=tmpfs,target=/var/lib/apt/lists --mount=type=tmpfs,target=/var/cache/apt \
    apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates iproute2 python3 transmission-daemon tzdata
COPY . /opt/lastcopy
# The same paths as a normal installation, so the same commands work here.
RUN mv /opt/lastcopy/docker/start.sh /usr/local/bin/lastcopy-start \
 && install -m 755 /opt/lastcopy/account.py /usr/local/sbin/lastcopy-key \
 && ln -s /config /etc/lastcopy && ln -s /config /var/lib/lastcopy
ENV PYTHONDONTWRITEBYTECODE=1
VOLUME /config
ENTRYPOINT ["bash", "/usr/local/bin/lastcopy-start"]
