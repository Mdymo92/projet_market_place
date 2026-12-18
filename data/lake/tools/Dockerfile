# Petit client S3 pour le lake : crée les buckets des zones et liste les objets.
# Remplace l'image minio/mc, retirée de Docker Hub en septembre 2026.
FROM python:3.12-slim
RUN pip install --no-cache-dir boto3==1.35.36
COPY lake_tools.py /usr/local/bin/lake_tools.py
ENTRYPOINT ["python", "/usr/local/bin/lake_tools.py"]
