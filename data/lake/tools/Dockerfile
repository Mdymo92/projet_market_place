# Small S3 client for the lake: creates the zone buckets and lists objects.
# Replaces the minio/mc image, removed from Docker Hub in September 2026.
FROM python:3.12-slim
RUN pip install --no-cache-dir boto3==1.35.36
COPY lake_tools.py /usr/local/bin/lake_tools.py
ENTRYPOINT ["python", "/usr/local/bin/lake_tools.py"]
