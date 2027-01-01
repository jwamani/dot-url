# Encrypts backups (age) and sends them to another place (rclone).
FROM alpine:3.23
RUN apk add --no-cache age rclone
COPY offsite.sh /offsite.sh
ENTRYPOINT ["/bin/sh", "/offsite.sh"]
CMD ["loop"]
