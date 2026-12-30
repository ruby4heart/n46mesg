# sakamichimsg on a server without a screen; see README.md beside this file.
FROM python:3.13-slim-bookworm

# The browser with which the user signs in to the Message sites, and a screen in memory for it.
RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium chromium-l10n xvfb xdotool fonts-noto-cjk fonts-noto-color-emoji \
 && rm -rf /var/lib/apt/lists/*

COPY hosting/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore -r /tmp/requirements.txt

COPY hosting/browser-policy.json /etc/chromium/policies/managed/sakamichimsg.json
COPY . /app
RUN useradd --uid 4646 --create-home --shell /usr/sbin/nologin sakamichi && python -m compileall -q /app \
 && chmod 755 /app/hosting/*.sh

ENV SAKAMICHIMSG_HOME=/data PYTHONUNBUFFERED=1 LANG=C.UTF-8
VOLUME /data
WORKDIR /app
ENTRYPOINT ["/app/hosting/start.sh"]
CMD ["run"]
