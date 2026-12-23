FROM docker:27-cli
RUN apk add --no-cache bash coreutils git tzdata
CMD ["bash", "-c", "git config --global --replace-all safe.directory /repo; while true; do bash /repo/docker/update.sh; sleep 5; done"]
