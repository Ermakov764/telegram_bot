# MinIO binary image — avoids Docker Hub `minio/minio` pull issues (401/denied in some regions).
FROM alpine:3.20

RUN apk add --no-cache ca-certificates curl \
    && curl -fsSL -o /usr/local/bin/minio \
        "https://dl.min.io/server/minio/release/linux-amd64/minio" \
    && chmod +x /usr/local/bin/minio \
    && minio --version

EXPOSE 9000 9001
VOLUME ["/data"]
ENTRYPOINT ["/usr/local/bin/minio"]
CMD ["server", "/data", "--console-address", ":9001"]