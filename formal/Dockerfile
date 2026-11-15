# Formal tools for formal/: Yosys, SymbiYosys and SMT solvers from one OSS CAD
# Suite release. The release URL and its sha256 come from config/formal.toml
# through --build-arg; tools/formal.py builds this image.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG OSS_CAD_SUITE_URL
ARG OSS_CAD_SUITE_SHA256
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && curl -fsSL -o /opt/ocs.tgz "${OSS_CAD_SUITE_URL}" \
 && echo "${OSS_CAD_SUITE_SHA256}  /opt/ocs.tgz" | sha256sum -c - \
 && tar -xzf /opt/ocs.tgz -C /opt \
 && rm /opt/ocs.tgz \
 && apt-get purge -y curl && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*
ENV PATH=/opt/oss-cad-suite/bin:${PATH}
WORKDIR /w
