# syntax=docker/dockerfile:1.7
# Forecast Studio: R (the original models) + Python in one image. The user does not need to install R.
#
# Reproducibility: fixed (non-latest) tags of rocker/r-ver pin CRAN to the Posit Package Manager snapshot of the R
# release date, so the same R_VERSION => the same R package versions.
ARG R_VERSION=4.5.1
FROM rocker/r-ver:${R_VERSION}

ARG CATBOOST_VERSION=1.2.10
ARG CATBOOST_REQUIRED=0
# Which Python extras to install (e.g. "dev,pyengine,deep").
ARG PY_EXTRAS=dev

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # BLAS/OpenMP threads: avoids oversubscription with mclapply forks and numerical non-reproducibility
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
    TSFSTUDIO_DATA_DIR=/app/data/tsf \
    TSFSTUDIO_RUNS_DIR=/app/runs

# --- system packages (run-time libraries of the Python and R packages)
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv python3-pip curl ca-certificates \
      libcurl4-openssl-dev libssl-dev libxml2-dev libfontconfig1-dev libfreetype6-dev libpng-dev \
      libjpeg-dev libtiff-dev libharfbuzz-dev libfribidi-dev \
    && rm -rf /var/lib/apt/lists/*

# --- R packages (CRAN snapshot; binary packages)
RUN install2.r --error --skipinstalled -n "$(nproc)" forecast jsonlite \
    && Rscript -e 'for (p in c("forecast","jsonlite")) cat(p, as.character(packageVersion(p)), "\n"); cat(R.version.string, "\n")'

# --- CatBoost R (GitHub release asset; if it cannot be installed there is a warning and the image is still built)
COPY docker/install_catboost.sh /tmp/install_catboost.sh
RUN CATBOOST_VERSION=${CATBOOST_VERSION} CATBOOST_REQUIRED=${CATBOOST_REQUIRED} bash /tmp/install_catboost.sh && rm /tmp/install_catboost.sh

# --- Python environment
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -e ".[${PY_EXTRAS}]"

# --- Data (a large layer, copied AFTER the code layer, not before, so a code change does not rebuild it)
# To keep the data out of the image, uncomment the bind mount in docker-compose.yml and remove this COPY.
COPY data/tsf /app/data/tsf

COPY tests ./tests
COPY docs ./docs
COPY scripts ./scripts

VOLUME ["/app/runs", "/app/uploads"]
EXPOSE 8501
# The interface runs locally (python -m tsfstudio app; docs/APP.md). The Docker image is for the command line:
ENTRYPOINT ["python", "-m", "tsfstudio"]
CMD ["--help"]
