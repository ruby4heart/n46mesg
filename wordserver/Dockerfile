# The server for the word lists; see README.md beside this file.
FROM python:3.13-slim-bookworm
# For the certificate of the page behind the password.
RUN command -v openssl >/dev/null || (apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*)
COPY . /app
RUN useradd --uid 4647 --no-create-home --shell /usr/sbin/nologin words && python -m compileall -q /app && install -d -o words -g words -m 700 /data
ENV WORDS_DATA=/data PYTHONUNBUFFERED=1 LANG=C.UTF-8
VOLUME /data
WORKDIR /app
USER words
CMD ["python", "-m", "wordserver"]
