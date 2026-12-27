FROM python:3.12-slim
WORKDIR /app
COPY . .
# Mount the data folder at /data and outputs at /outputs:
# docker run -e CLINDATA_KEY=... -v /path/to/data:/data -v $PWD/outputs:/outputs clindata-nexus
ENTRYPOINT ["python3", "run_pipeline.py", "--data", "/data", "--out", "/outputs"]
