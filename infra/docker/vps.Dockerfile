# syntax=docker/dockerfile:1.7
# ─────────────────────────────────────────────────────────────────────────────
# A stand-in for a developer's own VPS, for the local demo and the tests only: an SSH
# server (key login only) with the Docker package present but its daemon NOT running.
# DeployOne connects over SSH, starts and health-checks Docker, installs its agent and
# the reverse proxy, exactly as it does on a real server. Needs --privileged (it runs a
# Docker daemon of its own).
# ─────────────────────────────────────────────────────────────────────────────
FROM docker:27.5.1-dind
RUN apk add --no-cache --upgrade openssh-server openssh-client-common openssh-client-default curl \
 && sed -i -e 's/^#\?PermitRootLogin.*/PermitRootLogin prohibit-password/' \
           -e 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' \
           -e 's/^#\?KbdInteractiveAuthentication.*/KbdInteractiveAuthentication no/' /etc/ssh/sshd_config \
 && mkdir -p /root/.ssh && chmod 700 /root/.ssh
COPY infra/docker/vps-entrypoint.sh /usr/local/bin/vps-entrypoint.sh
EXPOSE 22 80 443
ENTRYPOINT ["/usr/local/bin/vps-entrypoint.sh"]
