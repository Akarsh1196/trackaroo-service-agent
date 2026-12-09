# One container for the live demo: the mock tools (internal only, port 8081) + the agent (public).
# Locally and for grading, use docker-compose.yml instead (two separate containers).
FROM python:3.12-slim
WORKDIR /app
COPY agent/requirements.txt ./agent/requirements.txt
RUN pip install --no-cache-dir -r agent/requirements.txt
COPY mock-tools/app.py ./mock-tools/app.py
COPY mock-tools/data ./mock-tools/data
COPY agent ./agent
COPY deploy/start.sh ./start.sh
RUN rm -rf agent/tests && useradd --create-home --uid 10001 appuser && chmod +x start.sh
USER appuser
ENV MOCK_TOOLS_URL=http://127.0.0.1:8081
EXPOSE 8000
CMD ["./start.sh"]
