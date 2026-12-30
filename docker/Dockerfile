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
# Docker only shows the result: it does not restart a container that is not healthy.
HEALTHCHECK --interval=1m --timeout=30s --start-period=2m --start-interval=5s --retries=3 CMD ["python3", "/opt/lastcopy/alive.py"]
ENTRYPOINT ["bash", "/usr/local/bin/lastcopy-start"]
