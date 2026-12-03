# Coordinator image. Build from the repository root:
#   docker build -f deploy/Dockerfile -t dlog-coordinator .
#   docker run --rm -p 8000:8000 -v dlog-data:/data -e DLOG_ADMIN_KEY=... dlog-coordinator
# The image refutes conjectures but does not include Lean, so true conjectures stay "survived";
# mount a built lean/ project and a Lean toolchain (DLOG_LEAN_DIR) to prove them.
FROM python:3.12-slim

WORKDIR /app
COPY LICENSE ./
COPY packages ./packages
RUN pip install --no-cache-dir packages/common packages/algebra packages/discovery packages/rho packages/coordinator \
    && useradd --create-home --uid 10001 dlog \
    && mkdir -p /data \
    && chown dlog:dlog /data

ENV DLOG_DATABASE=/data/dlog.db
USER dlog
VOLUME ["/data"]
EXPOSE 8000
CMD ["dlog-server", "--host", "0.0.0.0", "--port", "8000"]
