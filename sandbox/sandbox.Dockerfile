FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    pandas \
    numpy \
    matplotlib \
    seaborn \
    plotly \
    scipy \
    scikit-learn \
    statsmodels \
    openpyxl \
    kaleido

RUN mkdir -p /sandbox/input /sandbox/output

COPY runner.sh /sandbox/runner.sh
RUN chmod +x /sandbox/runner.sh

WORKDIR /sandbox
