FROM mcr.microsoft.com/devcontainers/python:3.12-bookworm

# Install Ollama. Fail the image build if the installer fails.
RUN bash -o pipefail -c "curl -fsSL https://ollama.com/install.sh | sh"

# Install the actual backend package, including its source tree.
COPY backend/ /tmp/backend/
RUN python -m pip install --no-cache-dir -e /tmp/backend/

# Pre-install the exact frontend dependency graph from the committed lockfile.
COPY frontend/package.json frontend/package-lock.json /tmp/frontend/
RUN npm ci --prefix /tmp/frontend

EXPOSE 3000 8000 11434 5432
