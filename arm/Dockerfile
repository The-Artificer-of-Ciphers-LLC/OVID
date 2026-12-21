# Pre-baked OVID + Automatic Ripping Machine (ARM) Docker image.
# Built from the repository root:
#   docker build -f arm/Dockerfile -t ovid-arm:latest .

ARG ARM_BASE_IMAGE=automaticrippingmachine/automatic-ripping-machine:latest
FROM ${ARM_BASE_IMAGE}

LABEL org.opencontainers.image.title="OVID ARM (Automatic Ripping Machine)" \
      org.opencontainers.image.description="Automatic Ripping Machine pre-baked with OVID optical disc fingerprinting and metadata integration" \
      org.opencontainers.image.source="https://github.com/The-Artificer-of-Ciphers-LLC/OVID" \
      org.opencontainers.image.url="https://oviddb.org" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"

# Copy local ovid-client and arm packages into a temporary build directory
COPY ovid-client/ /tmp/ovid-src/ovid-client/
COPY arm/ /tmp/ovid-src/arm/

# Install ovid-client and ovid-arm, install the OVID shim into ARM, and clean up
RUN (pip3 install --no-cache-dir --root-user-action=ignore --break-system-packages /tmp/ovid-src/ovid-client /tmp/ovid-src/arm \
     || pip3 install --no-cache-dir --root-user-action=ignore /tmp/ovid-src/ovid-client /tmp/ovid-src/arm) \
    && ovid-arm install --mode bare-metal --target /opt/arm/arm/ripper \
    && mkdir -p /home/arm/ovid/state \
    && rm -rf /tmp/ovid-src

# Build-time verification of CLI, Python imports, and original identify.py backup contract
RUN ovid-arm --help >/dev/null \
    && python3 -c "import ovid, ovid_arm" && python3 -c "import ovid.config" \
    && test -f /opt/arm/arm/ripper/identify_original.py \
    && python3 -c "import ast, sys; tree = ast.parse(open('/opt/arm/arm/ripper/identify_original.py').read()); defs = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}; sys.exit(0 if ('identify' in defs or 'identify_dvd' in defs) else 1)"

ENV OVID_ENABLED=true \
    OVID_API_URL=https://api.oviddb.org \
    OVID_SUBMIT_MODE=register \
    OVID_STATE_DIR=/home/arm/ovid/state

# Upstream ARM ENTRYPOINT and CMD (/sbin/my_init) are preserved.
