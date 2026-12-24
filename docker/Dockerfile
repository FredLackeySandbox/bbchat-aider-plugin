FROM paulgauthier/aider:latest

USER root

RUN mkdir -p /opt/bbchat-aider
WORKDIR /opt/bbchat-aider

COPY pyproject.toml README.md ./
COPY src ./src
COPY skills ./skills
COPY docker/boot-with-bbchat.sh /usr/local/bin/boot-with-bbchat.sh

RUN chmod +x /usr/local/bin/boot-with-bbchat.sh

ENV PYTHONPATH=/opt/bbchat-aider/src

ENTRYPOINT ["/usr/local/bin/boot-with-bbchat.sh"]
