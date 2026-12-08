FROM python:3.12-slim
WORKDIR /app
COPY crop_profiles.json engine.py batch_telemetry.py server.py ./
EXPOSE 8765
CMD ["python", "server.py"]
